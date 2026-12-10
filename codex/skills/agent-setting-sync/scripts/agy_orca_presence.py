"""恢复后让 agy 席位重新出现在 Orca 的 worktree 智能体列表里。

Orca 的列表靠 agy 的 hook 上报（~/.gemini/config/hooks.json 里的 PreInvocation/Stop 等），
只在一轮对话开始或结束时触发。席位被停掉后条目随之消失，原会话续上后若没有新一轮，就一直不显示。
- 停之前正在干活的席位：发“继续”，既续上被打断的这一轮，也会触发真实 hook。
- 空闲席位：用该 agy 进程自己的 Orca 环境补报一次 PreInvocation + Stop（与 agy 每轮结束时执行的
  命令相同），条目以空闲（done）出现，不往对话里写任何内容。
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

import agy_procs as procs

HOOK_SCRIPT = Path.home() / ".orca/agent-hooks/antigravity-hook.sh"
HOOK_EVENTS = ("PreInvocation", "Stop")
HOOK_TIMEOUT_SECONDS = 15
READY_WAIT_MS = 30000
LIST_WAIT_SECONDS = 20
CONTINUE_TEXT = "继续"
# ps eww 输出里形如 NAME=value 的环境变量；值可能含空格（Application Support），以下一个 NAME= 为界
ENV_PATTERN = re.compile(r"(ORCA_[A-Z0-9_]+)=(.*?)(?= [A-Za-z_][A-Za-z0-9_]*=|$)")


def _orca_env(pid):
    raw = procs.sh(["/bin/ps", "eww", "-o", "command=", "-p", str(pid)]).stdout.strip()
    return dict(ENV_PATTERN.findall(raw))


def _announce(pid):
    """补报 agy 的 hook 事件；返回失败原因或 None。令牌只在子进程环境里传递，不落日志。"""
    env = _orca_env(pid)
    if not env.get("ORCA_PANE_KEY") or not env.get("ORCA_AGENT_HOOK_PORT"):
        return "agy 进程里没有 Orca hook 环境"
    if not os.access(HOOK_SCRIPT, os.X_OK):
        return f"缺少 {HOOK_SCRIPT}"
    env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin", HOME=str(Path.home()), ORCA_HOOK_AGENT_PID=str(pid))
    for event in HOOK_EVENTS:
        result = subprocess.run(["/bin/sh", str(HOOK_SCRIPT)], input="{}", text=True, capture_output=True,
                                env=dict(env, ORCA_ANTIGRAVITY_EVENT=event), timeout=HOOK_TIMEOUT_SECONDS)
        if result.returncode != 0:
            return f"hook {event} 退出码 {result.returncode}：{result.stderr.strip()[-200:]}"
    return None


def _continue(item):
    procs._orca(["wait", "--terminal", item["handle"], "--for", "tui-idle", "--timeout-ms", str(READY_WAIT_MS)],
                READY_WAIT_MS // 1000 + 15)
    sent = procs._orca(["send", "--terminal", item["handle"], "--text", CONTINUE_TEXT, "--enter"])
    return None if ((sent.get("result") or {}).get("send") or {}).get("accepted") else f"发送“继续”未确认：{sent}"


def _listed_names():
    out = procs.sh(["orca", "worktree", "ps", "--json"], 60).stdout
    worktrees = (json.loads(out or "{}").get("result") or {}).get("worktrees") or []
    return {(w["path"], a.get("conversationName")) for w in worktrees for a in w.get("agents") or []}


def _listed(item, names):
    # 席位窗格可能在项目根，也可能在项目内的 .worktrees/<席位>；其他项目的同名席位不算
    return any(name == item["seat"] and (path == item["project"] or path.startswith(item["project"] + "/"))
               for path, name in names)


def show_in_worktree(items, log):
    """对恢复好的 Orca 席位逐个处理，返回仍未出现在列表里的席位名。"""
    for item in items:
        if item.get("busy"):
            error = _continue(item)
            log(f"{item['seat']} 停止前在工作，已发“继续”续上被打断的一轮" if not error else f"{item['seat']}：{error}")
        else:
            error = _announce(item["pid"])
            if error:
                log(f"{item['seat']} 补报 Orca 状态失败：{error}")
    deadline = time.time() + LIST_WAIT_SECONDS
    missing = [i["seat"] for i in items]
    while missing and time.time() < deadline:
        names = _listed_names()
        missing = [i["seat"] for i in items if not _listed(i, names)]
        if missing:
            time.sleep(2)
    return missing
