#!/usr/bin/env python3
"""Antigravity 切号助手（仅 macOS）：先停全部 agy，再让 Cockpit 切号，最后在原会话拉起并核对。

背景：agy 只从钥匙串读账号；运行中的旧进程刷新令牌时会把旧账号写回钥匙串，
覆盖 Cockpit 刚写入的新账号。所以切号时不能有任何旧账号的 agy 进程活着。

用法：
  agy_account_sync.py install            安装 LaunchAgent 与菜单栏图标，清理旧版遗留文件
  agy_account_sync.py uninstall          卸载两者（日志保留）
  agy_account_sync.py status [--json]    钥匙串账号、各 agy 进程、未完成的恢复
  agy_account_sync.py accounts --json    Cockpit 账号列表（菜单栏用）
  agy_account_sync.py switch ACCOUNT_ID  一键切号：等空闲 → 停 → 切 → 原会话拉起 → 核对
  agy_account_sync.py resume             重试未完成的恢复
  agy_account_sync.py abandon            放弃未完成的恢复并删除记录
  agy_account_sync.py tick               LaunchAgent 入口：补做恢复，或补救直接在 Cockpit 里的切号
  agy_account_sync.py drill SEAT [--stop-only]  演练：只停一个席位再拉起，不切号

可用环境变量覆盖路径：COCKPIT_HOME、AGY_LOG_DIR、ORCA_TEAM_HOME、AGY_ACCOUNT_SYNC_HOME。
需要 Python 3.9+（兼容 macOS 自带的 /usr/bin/python3）。
"""
import argparse
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_procs as procs  # noqa: E402
import agy_state as state  # noqa: E402
import agy_switch_core as core  # noqa: E402
import cockpit_ws as cockpit  # noqa: E402

HOME = Path.home()
SCRIPT = Path(__file__).resolve()
AGENTS_DIR = HOME / "Library/LaunchAgents"
SYNC_LABEL = "com.agent-setting.agy-account-sync"
BAR_LABEL = "com.agent-setting.agy-switch-bar"
LEGACY_LABELS = ("com.gs.agy-account-sync",)
BAR_APP = HOME / "Applications/AgySwitchBar.app"
BAR_SOURCE = SCRIPT.parent / "agy_switch_bar.swift"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
CHECK_INTERVAL_SECONDS = 300
BOOTOUT_WAIT_SECONDS = 15
# 旧版脚本留在状态目录里的文件：脚本副本、旧 plist 备份、旧状态。
# skill-backups/ 是配置同步留下的 AGENTS/SKILL 备份，不属于本脚本，不清理。
LEGACY_FILES = ("agy_account_sync.py", "com.gs.agy-account-sync.plist.bak", "state.json")


def launchctl(*args):
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True)


def agent_env():
    # LaunchAgent 不继承登录 shell 的 PATH；把安装时能找到的 node/orca 目录写进去
    dirs = [str(Path(found).parent) for found in (shutil.which("node"), shutil.which("orca")) if found]
    orca_app = Path("/Applications/Orca.app/Contents/Resources/bin")
    dirs += [str(orca_app)] if orca_app.is_dir() else []
    env = {"PATH": ":".join(dict.fromkeys(dirs + SYSTEM_PATH.split(":"))), "AGY_SYNC_SCRIPT": str(SCRIPT)}
    for name in ("COCKPIT_HOME", "AGY_LOG_DIR", "ORCA_TEAM_HOME", "AGY_ACCOUNT_SYNC_HOME"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    return env


def write_agent(label, program, env, **extra):
    plist = AGENTS_DIR / f"{label}.plist"
    launchctl("bootout", f"gui/{os.getuid()}/{label}")
    # bootout 是异步的；旧任务没卸干净就 bootstrap 会报 5: Input/output error
    deadline = time.time() + BOOTOUT_WAIT_SECONDS
    while launchctl("print", f"gui/{os.getuid()}/{label}").returncode == 0 and time.time() < deadline:
        time.sleep(0.5)
    plist.write_bytes(plistlib.dumps({
        "Label": label, "ProgramArguments": program, "EnvironmentVariables": env,
        "StandardOutPath": str(state.LOG_FILE), "StandardErrorPath": str(state.LOG_FILE),
        "WorkingDirectory": str(HOME), **extra,
    }))
    result = launchctl("bootstrap", f"gui/{os.getuid()}", str(plist))
    if result.returncode != 0:
        raise RuntimeError(f"launchctl bootstrap {label} 失败：{result.stderr.strip()}")


def build_bar():
    """编译菜单栏小程序；LSUIElement 让它只出现在菜单栏，不占 Dock。"""
    binary = BAR_APP / "Contents/MacOS/AgySwitchBar"
    binary.parent.mkdir(parents=True, exist_ok=True)
    (BAR_APP / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": BAR_LABEL, "CFBundleName": "AgySwitchBar", "CFBundleExecutable": "AgySwitchBar",
        "CFBundlePackageType": "APPL", "LSUIElement": True,
    }))
    result = subprocess.run(["/usr/bin/swiftc", "-O", "-o", str(binary), str(BAR_SOURCE)], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"菜单栏程序编译失败：{result.stderr[-600:]}")
    return binary


def install():
    for label in LEGACY_LABELS:
        launchctl("bootout", f"gui/{os.getuid()}/{label}")
        (AGENTS_DIR / f"{label}.plist").unlink(missing_ok=True)
    for name in LEGACY_FILES:
        path = state.STATE_DIR / name
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
        else:
            continue
        state.log(f"已清理旧版遗留：{path}")
    AGENTS_DIR.mkdir(parents=True, exist_ok=True)
    env = agent_env()
    python = shutil.which("python3", path="/usr/bin") or sys.executable
    write_agent(SYNC_LABEL, [python, str(SCRIPT), "tick"], env,
                WatchPaths=[str(cockpit.COCKPIT_DIR / "current_account.json")], StartInterval=CHECK_INTERVAL_SECONDS,
                # 默认后台调度会被限速；直接在 Cockpit 切号后要抢在旧进程写回钥匙串之前停掉它们
                ProcessType="Interactive")
    write_agent(BAR_LABEL, [str(build_bar())], env, RunAtLoad=True, KeepAlive={"SuccessfulExit": False})
    state.set_status("failed" if state.load_run() else "idle")
    state.log(f"已安装 {SYNC_LABEL} 与 {BAR_LABEL}，PATH={env['PATH']}")
    print(f"已安装；菜单栏程序：{BAR_APP}")
    return 0


def uninstall():
    for label in (SYNC_LABEL, BAR_LABEL):
        launchctl("bootout", f"gui/{os.getuid()}/{label}")
        (AGENTS_DIR / f"{label}.plist").unlink(missing_ok=True)
    shutil.rmtree(BAR_APP, ignore_errors=True)
    state.log("已卸载 LaunchAgent 与菜单栏程序；日志保留")
    return 0


def status(as_json):
    found = procs.discover()
    run = state.load_run()
    if as_json:
        print(json.dumps({"keychain": cockpit.keychain_email(), "cockpit": cockpit.cockpit_email()[0],
                          "procs": [{k: p.get(k) for k in ("kind", "pid", "seat", "tty", "email")} for p in found],
                          "run": run}, ensure_ascii=False))
        return 0
    print(f"钥匙串账号：{state.mask(cockpit.keychain_email())}；Cockpit 选中：{state.mask(cockpit.cockpit_email()[0])}")
    for proc in found:
        print(f"  {proc['kind']:<10} {state.label(proc) if proc['kind'] in state.MANAGED_KINDS else 'tty ' + proc['tty']:<18}"
              f" pid {proc['pid']:<6} 账号 {state.mask(proc['email'])}")
    if run:
        print(f"未完成的恢复（{run['mode']}，阶段 {run['phase']}）：")
        for item in run["items"]:
            print(f"  {state.label(item)}：{item['state']} {item['error'] or ''}")
    return 0


def accounts():
    current = cockpit.keychain_email()
    print(json.dumps([{"id": a["id"], "email": a["email"], "tier": a.get("subscription_tier"),
                       "disabled": a.get("disabled"), "current": a["email"] == current}
                      for a in cockpit.accounts()], ensure_ascii=False))
    return 0


def main():
    parser = argparse.ArgumentParser(description="Antigravity 切号助手")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("install", "uninstall", "resume", "abandon", "tick"):
        sub.add_parser(name)
    sub.add_parser("status").add_argument("--json", action="store_true")
    sub.add_parser("accounts").add_argument("--json", action="store_true")
    sub.add_parser("switch").add_argument("account_id")
    drill = sub.add_parser("drill")
    drill.add_argument("seat")
    drill.add_argument("--stop-only", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin":
        print("agy_account_sync 只支持 macOS（依赖 launchd、osascript 和钥匙串）", file=sys.stderr)
        return 2
    try:
        if args.command == "install":
            return install()
        if args.command == "uninstall":
            return uninstall()
        if args.command == "status":
            return status(args.json)
        if args.command == "accounts":
            try:
                return accounts()
            except cockpit.CockpitError as error:
                # 菜单栏每分钟拉一次；Cockpit 未启动时只回报给菜单栏，不写日志，免得刷掉有用的记录
                print(error, file=sys.stderr)
                return 1
        if args.command == "tick":
            code = core.tick()
            core.confirm_binding()
            return code
        if args.command == "abandon":
            core.abandon()
            return 0
        if args.command == "switch":
            done = core.planned_switch(args.account_id)
        elif args.command == "resume":
            done = core.resume()
        else:
            done = core.drill(args.seat, args.stop_only)
        # 恢复记录已清、锁已释放；Orca 登记在这之后核对，不阻塞菜单栏
        return 0 if core.confirm_binding() and done else 1
    except (state.Busy, cockpit.CockpitError, ValueError) as error:
        state.log(f"{args.command} 未执行：{error}")
        print(error, file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 — 后台入口：完整记录后以非零退出，不静默吞掉
        state.log(f"{args.command} 异常：\n{traceback.format_exc()}")
        state.set_status("failed", f"{args.command} 异常，详见 sync.log", state.load_run())
        raise


if __name__ == "__main__":
    sys.exit(main())
