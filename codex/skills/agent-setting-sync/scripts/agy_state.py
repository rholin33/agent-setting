"""切号助手的本地状态：恢复记录、菜单栏状态、日志与互斥锁。

数据只保留未处理完的部分：
- run.json：本次切换的恢复记录（席位/会话 ID/tty，不含对话内容）；全部核对通过即删除。
  未恢复完的记录保留到补做成功或用户放弃，保证能完全恢复。
- status.json：当前阶段与进度，覆盖写，供菜单栏显示。
- sync.log：超过 LOG_MAX_BYTES 轮转为 sync.log.1，只留一份。
"""
import fcntl
import json
import os
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import agy_procs as procs
import cockpit_ws as cockpit

HOME = Path.home()
STATE_DIR = Path(os.environ.get("AGY_ACCOUNT_SYNC_HOME", HOME / ".local/share/agy-account-sync"))
RUN_FILE = STATE_DIR / "run.json"
STATUS_FILE = STATE_DIR / "status.json"
LOG_FILE = STATE_DIR / "sync.log"
LOCK_FILE = STATE_DIR / "run.lock"
LOG_MAX_BYTES = 512 * 1024
MANAGED_KINDS = ("orca", "terminal")
# 各阶段里算作“已完成”的条目状态，用于菜单栏进度
DONE_STATES = {"draining": ("stopped", "restored"), "restoring": ("restored",)}

# 停止阶段多线程并发写日志/状态，串行化写入
_write_lock = threading.Lock()


class Busy(RuntimeError):
    pass


def mask(email):
    """保留本地部分首 4 位和末 3 位，避免 rholin238 / rholin241 这类账号打码后无法区分。"""
    if not email or "@" not in email:
        return str(email)
    local, domain = email.split("@", 1)
    return f"{local[:4]}…{local[-3:]}@{domain}" if len(local) > 7 else f"{local}@{domain}"


def log(msg):
    with _write_lock:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_MAX_BYTES:
            LOG_FILE.replace(LOG_FILE.with_name("sync.log.1"))
        with LOG_FILE.open("a") as handle:
            handle.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def notify(title, body):
    script = f"display notification {json.dumps(body[:200])} with title {json.dumps(title)}"
    subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, timeout=15)


def _write_json(path, data):
    with _write_lock:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        tmp.replace(path)


def set_status(phase, message="", run=None, account=None):
    """写菜单栏状态；带 run 时附上进度（已完成/总数）与未恢复的条目。"""
    items = (run or {}).get("items", [])
    done_states = DONE_STATES.get(phase, ())
    _write_json(STATUS_FILE, {
        "phase": phase, "message": message, "account": mask(account or cockpit.keychain_email()),
        "pending": [label(i) for i in items if i["state"] != "restored"],
        "done": sum(i["state"] in done_states for i in items), "total": len(items),
        "updated": time.time(),
    })


def load_run():
    try:
        return json.loads(RUN_FILE.read_text())
    except (OSError, ValueError):
        return None


def save_run(run):
    _write_json(RUN_FILE, run)


def clear_run():
    RUN_FILE.unlink(missing_ok=True)


@contextmanager
def locked(block):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if block else fcntl.LOCK_NB))
        except BlockingIOError:
            raise Busy("已有切换或恢复在进行，菜单栏图标会显示进度") from None
        yield


def label(item):
    return item.get("seat") or f"Terminal {item['tty']}"


def resume_hint(item):
    if item["kind"] == "orca":
        return f"{procs.launcher_for(item['home'])} --project {item['project']} --group {item['seat']} --no-pick --no-repair"
    return f"cd {item['cwd']} && agy --conversation {item.get('conversation') or '<新会话>'}"
