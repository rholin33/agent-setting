"""Cockpit Tools 本地 WebSocket 客户端，以及钥匙串里 agy 账号的只读核对。

只用标准库：macOS 自带的 /usr/bin/python3 没有 websockets 包。
协议见 cockpit-tools 的 src-tauri/src/modules/websocket.rs：消息为 {"type", "payload"}，
get_accounts 与 switch_account 不需要 auth_token。
"""
import base64
import json
import os
import socket
import struct
import subprocess
import time
import uuid
from pathlib import Path

HOME = Path.home()
COCKPIT_DIR = Path(os.environ.get("COCKPIT_HOME", HOME / ".cockpit_tools"))
DEFAULT_PORT = 19528
CONNECT_TIMEOUT_SECONDS = 5
SWITCH_TIMEOUT_SECONDS = 90
OP_TEXT, OP_CLOSE, OP_PING, OP_PONG = 0x1, 0x8, 0x9, 0xA


class CockpitError(RuntimeError):
    pass


def _port():
    for name in ("server.json", "config.json"):
        try:
            return int(json.loads((COCKPIT_DIR / name).read_text())["ws_port"])
        except (OSError, ValueError, KeyError):
            continue
    return DEFAULT_PORT


def _send_frame(sock, opcode, data):
    mask = os.urandom(4)
    header = bytes([0x80 | opcode])
    size = len(data)
    if size < 126:
        header += bytes([0x80 | size])
    elif size < 1 << 16:
        header += bytes([0x80 | 126]) + struct.pack("!H", size)
    else:
        header += bytes([0x80 | 127]) + struct.pack("!Q", size)
    sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


def _recv_exact(sock, size):
    buf = b""
    while len(buf) < size:
        chunk = sock.recv(size - len(buf))
        if not chunk:
            raise CockpitError("Cockpit 关闭了连接")
        buf += chunk
    return buf


def _recv_message(sock):
    """读一条完整的文本消息；顺带应答 ping，遇到 close 抛错。"""
    parts = []
    while True:
        first, second = _recv_exact(sock, 2)
        opcode, size = first & 0x0F, second & 0x7F
        if size == 126:
            size = struct.unpack("!H", _recv_exact(sock, 2))[0]
        elif size == 127:
            size = struct.unpack("!Q", _recv_exact(sock, 8))[0]
        mask = _recv_exact(sock, 4) if second & 0x80 else None
        data = _recv_exact(sock, size)
        if mask:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        if opcode == OP_PING:
            _send_frame(sock, OP_PONG, data)
        elif opcode == OP_CLOSE:
            raise CockpitError("Cockpit 关闭了连接")
        elif opcode in (0x0, OP_TEXT):
            parts.append(data)
            if first & 0x80:
                return json.loads(b"".join(parts).decode())


def _request(message, expect, timeout):
    """发一条请求，返回第一条类型在 expect 内、request_id 相符（事件不带 id）的消息。"""
    request_id = message["payload"]["request_id"]
    try:
        sock = socket.create_connection(("127.0.0.1", _port()), CONNECT_TIMEOUT_SECONDS)
    except OSError as error:
        raise CockpitError(f"连不上 Cockpit（是否已启动？）：{error}") from error
    with sock:
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((f"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        response = b""
        while b"\r\n\r\n" not in response:
            response += _recv_exact(sock, 1)
        if b" 101 " not in response.split(b"\r\n", 1)[0]:
            raise CockpitError("Cockpit WebSocket 握手失败")
        _send_frame(sock, OP_TEXT, json.dumps(message).encode())
        deadline = time.time() + timeout
        while time.time() < deadline:
            sock.settimeout(max(deadline - time.time(), 0.1))
            try:
                reply = _recv_message(sock)
            except socket.timeout:
                break
            payload = reply.get("payload") or {}
            if reply.get("type") == "response.error" and payload.get("request_id") == request_id:
                raise CockpitError(payload.get("error") or "Cockpit 返回错误")
            if reply.get("type") in expect and payload.get("request_id", request_id) == request_id:
                return reply
    raise CockpitError(f"等待 Cockpit 响应超时（{timeout}s）")


def accounts():
    """返回 Cockpit 管理的 Antigravity 账号列表（不含令牌）。"""
    reply = _request({"type": "request.get_accounts", "payload": {"request_id": uuid.uuid4().hex}},
                     ("response.accounts",), CONNECT_TIMEOUT_SECONDS * 2)
    return reply["payload"]["accounts"]


def switch(account_id):
    """让 Cockpit 切到指定账号，只写凭据，不启动 Antigravity 桌面版；返回新账号邮箱。"""
    reply = _request({"type": "request.switch_account", "payload": {
        "request_id": uuid.uuid4().hex, "account_id": account_id,
        "runtime_target": "antigravity", "launch_on_switch": False,
    }}, ("event.account_switched", "event.switch_error"), SWITCH_TIMEOUT_SECONDS)
    if reply["type"] == "event.switch_error":
        raise CockpitError(reply["payload"].get("message") or "Cockpit 切号失败")
    return reply["payload"]["email"]


def account_id_for(email):
    for item in accounts():
        if item["email"] == email:
            return item["id"]
    raise CockpitError(f"Cockpit 里没有账号 {email}")


def cockpit_email():
    """Cockpit 当前选中的账号（current_account.json）。"""
    try:
        data = json.loads((COCKPIT_DIR / "current_account.json").read_text())
    except (OSError, ValueError):
        return None, None
    return data.get("email"), data.get("updated_at")


def keychain_email():
    """agy 实际会读到的账号：解析钥匙串 gemini/antigravity 里的邮箱，不输出任何令牌。"""
    result = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", "gemini", "-a", "antigravity", "-w"],
                            capture_output=True, text=True, timeout=15)
    value = result.stdout.strip()
    if result.returncode != 0 or not value:
        return None
    try:
        raw = value.split(":", 1)[1] if value.startswith("go-keyring-base64:") else value
        data = json.loads(base64.b64decode(raw)) if value.startswith("go-keyring-base64:") else json.loads(raw)
    except (ValueError, IndexError):
        return None
    if data.get("id_token_email"):
        return data["id_token_email"]
    claims = (data.get("id_token") or "").split(".")
    if len(claims) < 2:
        return None
    padded = claims[1] + "=" * (-len(claims[1]) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(padded)).get("email")
    except ValueError:
        return None
