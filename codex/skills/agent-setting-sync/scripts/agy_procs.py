"""发现本机 agy 进程并归类，以及对 Orca 席位 / Terminal.app 标签的停止与拉起操作。

归类依据：
- Orca 席位：父进程是 `orca-team.mjs launch --home H --project P --role R`；
  handle 取自 H/projects/<sha256(P)[:16]>/state.json。
- Terminal.app 标签：祖先进程是 Terminal.app。
- 后台：没有 tty（如 Cockpit 自己拉起的探测进程），不参与停止，只核对。
- 其他：有 tty 但宿主未知（iTerm 等），无法自动停止和拉起，需要用户处理。
"""
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
AGY_LOG_DIR = Path(os.environ.get("AGY_LOG_DIR", HOME / ".gemini/antigravity-cli/log"))
ORCA_TEAM_HOME = Path(os.environ.get("ORCA_TEAM_HOME", HOME / ".orca/roles/ccb-team"))
LOG_MATCH_SECONDS = 3
EXIT_WAIT_SECONDS = 20
IDLE_PROBE_MS = 1500
LOG_QUIET_SECONDS = 45
BUSY_MARKER = "esc to cancel"


def sh(args, timeout=60, **kwargs):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, **kwargs)


def ps_field(pid, field):
    return sh(["/bin/ps", "-o", f"{field}=", "-p", str(pid)]).stdout.strip()


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _log_file(pid, start):
    """优先用进程打开的日志文件；拿不到再按启动时间匹配 cli-YYYYMMDD_HHMMSS.log。

    -n -P：不做 DNS/端口名反查。agy 有大量网络连接，反查曾让单次 lsof 卡约 30 秒，
    拖慢每轮核对。"""
    for line in sh(["/usr/sbin/lsof", "-n", "-P", "-p", str(pid), "-Fn"]).stdout.splitlines():
        if line.startswith("n") and str(AGY_LOG_DIR) in line and line.endswith(".log"):
            return Path(line[1:])
    best = None
    for path in AGY_LOG_DIR.glob("cli-*.log"):
        match = re.match(r"cli-(\d{8}_\d{6})\.log$", path.name)
        if match:
            delta = abs((datetime.strptime(match.group(1), "%Y%m%d_%H%M%S") - start).total_seconds())
            if delta <= LOG_MATCH_SECONDS and (best is None or delta < best[0]):
                best = (delta, path)
    return best[1] if best else None


def _last(path, pattern):
    if not path or not path.exists():
        return None
    found = re.findall(pattern, path.read_text(errors="replace"))
    return found[-1] if found else None


def _seat_handle(home, project, role):
    digest = hashlib.sha256(project.encode()).hexdigest()[:16]
    try:
        state = json.loads((Path(home) / "projects" / digest / "state.json").read_text())
    except (OSError, ValueError):
        return None
    return (state.get("agents", {}).get(role) or {}).get("handle")


def launcher_for(home):
    """profiles/sp 档案用 orca-sp，其余用 orca-team；两者都在 ORCA_TEAM_HOME/bin。"""
    name = "orca-sp" if Path(home).name == "sp" else "orca-team"
    return str(ORCA_TEAM_HOME / "bin" / name)


def _host(pid):
    """返回 ('orca', {home, project, role}) / ('terminal', {}) / ('other', {})。"""
    current = pid
    for depth in range(12):
        current = int(ps_field(current, "ppid") or 1)
        if current <= 1:
            break
        argv = ps_field(current, "command")
        if depth == 0 and "orca-team.mjs launch" in argv:
            opts = dict(re.findall(r"--(home|project|role) (\S+)", argv))
            if {"home", "project", "role"} <= opts.keys():
                return "orca", dict(opts, launch=argv.split())
        if "Terminal.app" in argv:
            return "terminal", {}
    return "other", {}


def discover():
    """列出所有 agy 进程；列出后进程随时可能退出，调用方要容忍 pid 已不存在。"""
    procs = []
    for pid in [int(p) for p in sh(["/usr/bin/pgrep", "-x", "agy"]).stdout.split()]:
        lstart = ps_field(pid, "lstart")
        if not lstart:
            continue
        argv = ps_field(pid, "command")
        tty = ps_field(pid, "tty")
        log = _log_file(pid, datetime.strptime(lstart, "%a %b %d %H:%M:%S %Y"))
        conv = re.search(r"--conversation[ =]([0-9a-f-]{36})", argv)
        kind, opts = _host(pid) if tty and tty != "??" else ("background", {})
        cwd = next((line[1:] for line in sh(["/usr/sbin/lsof", "-n", "-P", "-a", "-p", str(pid), "-d", "cwd", "-Fn"]).stdout.splitlines()
                    if line.startswith("n")), "")
        model = re.search(r"--model[ =](\S+)", argv)
        item = {
            "kind": kind, "pid": pid, "tty": tty, "cwd": cwd, "log": str(log) if log else None,
            "email": _last(log, r"applyAuthResult: email=([^,\s]+)"),
            "conversation": conv.group(1) if conv else _last(log, r"cascade_id:([0-9a-f-]{36})"),
            "model": model.group(1) if model else None,
        }
        if kind == "orca":
            item.update(home=opts["home"], project=opts["project"], seat=opts["role"], launch=opts["launch"][:2],
                        handle=_seat_handle(opts["home"], opts["project"], opts["role"]))
        procs.append(item)
    return procs


def find_by_conversation(conversation):
    return [p for p in discover() if p["conversation"] == conversation]


def _orca(args, timeout=30):
    result = sh(["orca", "terminal", *args, "--json"], timeout)
    try:
        return json.loads(result.stdout)
    except ValueError:
        return {"ok": False, "error": (result.stderr or result.stdout)[-300:]}


def idle(item):
    """席位空闲 = Orca 判定 tui-idle 且屏幕上没有 'esc to cancel'；Terminal 标签按日志静默判断。"""
    if item["kind"] == "orca" and item.get("handle"):
        waited = _orca(["wait", "--terminal", item["handle"], "--for", "tui-idle", "--timeout-ms", str(IDLE_PROBE_MS)], 15)
        if not ((waited.get("result") or {}).get("wait") or {}).get("satisfied"):
            return False
        screen = _orca(["read", "--terminal", item["handle"], "--screen", "--limit", "6"])
        tail = ((screen.get("result") or {}).get("terminal") or {}).get("tail") or []
        return not any(BUSY_MARKER in line for line in tail)
    log = Path(item["log"]) if item.get("log") else None
    if not log or not log.exists() or time.time() - log.stat().st_mtime < LOG_QUIET_SECONDS:
        return False
    return not sh(["/usr/bin/pgrep", "-P", str(item["pid"])]).stdout.strip()


def _wait_gone(pid, seconds):
    deadline = time.time() + seconds
    while alive(pid) and time.time() < deadline:
        time.sleep(1)
    return not alive(pid)


def stop(item, graceful=True):
    """graceful 时 Orca 席位先发 /exit，退不掉再 SIGTERM；否则直接 SIGTERM。进程已不在视为成功。

    忙碌中的 agy 不能发 /exit：输入会被当成排队消息，所以不等空闲时一律 SIGTERM。
    """
    pid = item["pid"]
    if not alive(pid):
        return True
    if graceful and item["kind"] == "orca" and item.get("handle"):
        _orca(["send", "--terminal", item["handle"], "--text", "/exit", "--enter"])
        if _wait_gone(pid, EXIT_WAIT_SECONDS):
            return True
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    return _wait_gone(pid, EXIT_WAIT_SECONDS)


SLOW_STEP_SECONDS = 5


def start_orca(item, out_path, timeout):
    """在原会话拉起单个席位，返回 (退出码, 耗时较长的步骤)。

    不带 start 子命令：按 orca-team 的约定，此时跳过 CLI 更新检查。否则全部 agy 停下时
    它会顺手安装 agy 更新，单个席位拉起要多等约 100 秒。
    输出先落文件再读，避免管道断开打断启动。
    """
    with open(out_path, "w") as out:
        try:
            code = subprocess.run([launcher_for(item["home"]), "--project", item["project"],
                                   "--group", item["seat"], "--no-pick", "--no-repair"],
                                  stdout=out, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            code = None
    text = Path(out_path).read_text(errors="replace")
    Path(out_path).unlink(missing_ok=True)
    slow = [line.strip() for line in text.splitlines()
            if (m := re.search(r": (\d+(?:\.\d+)?)s$", line.strip())) and float(m.group(1)) >= SLOW_STEP_SECONDS]
    problems = [line.strip() for line in text.splitlines() if re.search(r"incomplete|failed|locked|error", line, re.I)
                and "Warning" not in line]
    return code, slow + problems[-2:]


# oh-my-zsh robbyrussell 在干净的 git 工作区里结尾是 `git:(dev)`，没有 ✗/✔，也要认作提示符
SHELL_PROMPT = re.compile(r"(?:[$#%>]|^➜\s+\S+(?: git:\([^)]*\))?(?: [✗✔])?)\s*$")


def resume_in_pane(item):
    """照 orca-team 的 recoverInPane：在席位原窗格的 shell 里发 `launch --resume`。

    不经过 orca-sp start，没有项目锁和整队布局核验，各席位可同时进行。返回失败原因或 None。
    窗格最后一行不是 shell 提示符时不发送，避免把命令粘进别的程序。
    """
    if not item.get("handle") or not item.get("launch"):
        return "缺少窗格 handle 或启动命令"
    screen = _orca(["read", "--terminal", item["handle"], "--screen", "--limit", "20"])
    tail = [line for line in ((screen.get("result") or {}).get("terminal") or {}).get("tail") or [] if line.strip()]
    if not tail or not SHELL_PROMPT.search(tail[-1]):
        return f"窗格不在 shell 提示符：{(tail[-1] if tail else '无输出')[-60:]}"
    command = shlex.join([*item["launch"], "launch", "--home", item["home"], "--project", item["project"],
                          "--role", item["seat"], "--resume"])
    sent = _orca(["send", "--terminal", item["handle"], "--text", command, "--enter"])
    if not ((sent.get("result") or {}).get("send") or {}).get("accepted"):
        return f"发送启动命令未确认：{sent.get('error') or sent}"
    return None


def show_role_title(item):
    """agy 不设置终端标题，标签会显示 node 命令；改回席位名，保证在 worktree 里能认出来。"""
    _orca(["rename", "--terminal", item["handle"], "--title", item["seat"]])


def project_status(home, project):
    """一次取回整个项目各席位的 Orca 状态：{席位: 状态行}。"""
    out = sh([launcher_for(home), "status", "--project", project], 60).stdout
    return {line.split(":", 1)[0]: line.split(":", 1)[1].strip() for line in out.splitlines()
            if ":" in line and not line.startswith(("(", "Total"))}


def bound(line):
    return "agent running" in (line or "") and "conversation bound" in (line or "")


def start_terminal(item):
    """在原 tty 的 Terminal 标签里重开会话；标签不在了就新开一个窗口。"""
    parts = [f"cd {json.dumps(item['cwd'])}", "&&", "agy"]
    parts += [f"--model {item['model']}"] if item.get("model") else []
    parts += [f"--conversation {item['conversation']}"] if item.get("conversation") else []
    command = json.dumps(" ".join(parts))
    script = f'''tell application "Terminal"
  repeat with w in windows
    repeat with t in (tabs of w)
      if (get tty of t) is "/dev/{item['tty']}" then
        do script {command} in t
        return "ok"
      end if
    end repeat
  end repeat
  do script {command}
  return "new"
end tell'''
    try:
        return sh(["/usr/bin/osascript", "-e", script], 30).stdout.strip() in ("ok", "new")
    except subprocess.TimeoutExpired:
        return False


SIDECAR_MARKER = "sidecar_sdk/register_loader.js"
DESKTOP_QUIT_SECONDS = 20


def stop_desktop():
    """Antigravity 桌面版与 agy 共用钥匙串项，退出时会写回自己的令牌；切号前必须先关。

    每次 Cockpit 切号重启桌面版都会留下一个父进程为 launchd 的 sidecar，它们同样持有旧令牌。
    返回被结束的进程说明，供日志记录。
    """
    stopped = []
    if sh(["/usr/bin/pgrep", "-x", "Antigravity"]).stdout.strip():
        sh(["/usr/bin/osascript", "-e", 'tell application "Antigravity" to quit'], 30)
        deadline = time.time() + DESKTOP_QUIT_SECONDS
        while sh(["/usr/bin/pgrep", "-x", "Antigravity"]).stdout.strip() and time.time() < deadline:
            time.sleep(1)
        for pid in sh(["/usr/bin/pgrep", "-x", "Antigravity"]).stdout.split():
            os.kill(int(pid), signal.SIGTERM)
        stopped.append("Antigravity 桌面版")
    for pid in [int(p) for p in sh(["/usr/bin/pgrep", "-f", SIDECAR_MARKER]).stdout.split()]:
        if ps_field(pid, "ppid") == "1":
            try:
                os.kill(pid, signal.SIGTERM)
                stopped.append(f"遗留 sidecar {pid}")
            except ProcessLookupError:
                pass
    return stopped


def orca_available():
    return shutil.which("orca") is not None
