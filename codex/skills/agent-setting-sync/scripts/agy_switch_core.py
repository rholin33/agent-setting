"""agy 切号流程：先记录、再停、再切、最后在原会话拉起并核对。

不变量：切号时不能有旧账号的 agy 进程活着，否则它刷新令牌会把旧账号写回钥匙串。

耗时要点：菜单栏切号不等空闲，所有 agy 同时 SIGTERM（正在进行的一轮会中断，会话保留）；
Orca 席位在原窗格里发 `launch --resume` 同时拉起，不走 orca-sp start（项目锁、整队布局核验，
偶发约 100 秒）；只有原窗格续不上时，下一次尝试才改用 orca-sp 单组恢复。核对统一做，每轮只取一次项目状态。
条目状态：running → stopped → launched → restored，失败为 failed。
"""
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

import agy_orca_presence as presence
import agy_procs as procs
import cockpit_ws as cockpit
from agy_state import (MANAGED_KINDS, STATE_DIR, Busy, clear_run, label, load_run, locked, log, mask, notify,
                       resume_hint, save_run, set_status)

DRAIN_TIMEOUT_SECONDS = 600
REACTIVE_DRAIN_SECONDS = 120
VERIFY_WAIT_SECONDS = 150
VERIFY_POLL_SECONDS = 2
ORCA_START_TIMEOUT_SECONDS = 600
ATTEMPTS_PER_PASS = 3
MAX_TOTAL_ATTEMPTS = 9
POLL_SECONDS = 3
MAX_PARALLEL = 8
BINDING_WAIT_SECONDS = 240

# 已恢复、但 Orca 尚未登记 conversation bound 的席位；释放锁后由 confirm_binding 核对
_awaiting_binding = []


def _matches(item, proc):
    if item["kind"] == "orca":
        return proc["kind"] == "orca" and proc["project"] == item["project"] and proc["seat"] == item["seat"]
    if item.get("conversation"):
        return proc["conversation"] == item["conversation"]
    return proc["tty"] == item["tty"]


def snapshot(mode, target, only_stale=False, seat=None):
    """动手前把要恢复的信息落盘；返回 (run, 无法自动处理的进程)。"""
    found = [p for p in procs.discover() if not (only_stale and p["email"] == target)]
    managed = [p for p in found if p["kind"] in MANAGED_KINDS and seat in (None, label(p))]
    manual = [p for p in found if p["kind"] == "other" and seat is None]
    run = {"id": uuid.uuid4().hex, "created": int(time.time()), "mode": mode, "phase": "draining",
           "from": cockpit.keychain_email(), "target": target,
           "items": [dict(p, state="running", attempts=0, error=None) for p in managed]}
    save_run(run)
    log(f"[{mode}] 记录 {len(run['items'])} 个 agy：" + "，".join(f"{label(i)}={mask(i['email'])}" for i in run["items"]))
    return run, manual


def _stop_when_idle(item, wait_idle):
    if not procs.alive(item["pid"]):
        return True
    # 记下停之前是否在干活：恢复后要发“继续”续上被打断的一轮（见 agy_orca_presence）
    item["busy"] = not procs.idle(item)
    if wait_idle and item["busy"]:
        return False
    # 一律 SIGTERM：与切号路径一致，演练才有代表性
    return procs.stop(item, graceful=False)


def drain(run, seconds, wait_idle, manual=()):
    """各席位并发地在空闲时停止；超时返回 False（已停的保持 stopped，由调用方决定撤回或继续）。"""
    deadline = time.time() + seconds
    told = False
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        while True:
            running = [i for i in run["items"] if i["state"] == "running"]
            futures = {pool.submit(_stop_when_idle, item, wait_idle): item for item in running}
            for future in as_completed(futures):
                item = futures[future]
                if future.result():
                    item["state"] = "stopped"
                    log(f"已停止 {label(item)}（pid {item['pid']}）")
                    set_status("draining", f"已停止 {label(item)}", run)
            save_run(run)
            left_manual = [p for p in manual if procs.alive(p["pid"])]
            if left_manual and not told and not wait_idle:
                # 宿主未知、无法自动拉起的 agy 也必须停，否则会把旧账号写回钥匙串；留下手动续会话的命令
                hints = [f"tty {p['tty']}：cd {p['cwd']} && agy --conversation {p['conversation'] or '<新会话>'}"
                         for p in left_manual]
                log("结束无法自动拉起的 agy，需手动续会话：" + "；".join(hints))
                notify("有 agy 需手动续会话", "；".join(hints))
                for proc in left_manual:
                    procs.stop(proc, graceful=False)
                told = True
                left_manual = [p for p in manual if procs.alive(p["pid"])]
            elif left_manual and not told:
                notify("请手动退出 agy", "无法自动处理：" + "，".join(f"tty {p['tty']}" for p in left_manual))
                told = True
            left = [i for i in run["items"] if i["state"] == "running"]
            if not left and not left_manual:
                return True
            busy = [label(i) for i in left] + [f"tty {p['tty']}" for p in left_manual]
            set_status("draining", "等待空闲：" + "、".join(busy), run)
            if time.time() >= deadline:
                log("停止超时，仍在运行：" + "，".join(busy))
                return False
            time.sleep(POLL_SECONDS)


def stop_background():
    """会写回钥匙串的非会话进程：后台 agy、Antigravity 桌面版及其遗留 sidecar。"""
    for proc in [p for p in procs.discover() if p["kind"] == "background"]:
        log(f"结束后台 agy pid {proc['pid']}（{mask(proc['email'])}）")
        procs.stop(proc)
    stopped = procs.stop_desktop()
    if stopped:
        log("已停止会写回钥匙串的进程：" + "，".join(stopped))


def ensure_keychain(target):
    """确保钥匙串是目标账号；被写回时先停掉所有非目标账号的 agy，再让 Cockpit 重写。"""
    if cockpit.keychain_email() == target:
        return
    for proc in procs.discover():
        if proc["email"] not in (None, target) and proc["kind"] != "other":
            procs.stop(proc)
    log(f"钥匙串为 {mask(cockpit.keychain_email())}，请 Cockpit 重新写入 {mask(target)}")
    cockpit.switch(cockpit.account_id_for(target))
    for _ in range(10):
        if cockpit.keychain_email() == target:
            return
        time.sleep(1)
    raise cockpit.CockpitError(f"Cockpit 切号后钥匙串仍是 {mask(cockpit.keychain_email())}")


def _launch(item, target, found):
    """账号不对的旧进程先停，没在跑就拉起；不等核对。

    返回 None（已拉起或本来就在跑）、"orca-sp"（原窗格续不上，需改走 orca-sp），或失败原因。
    """
    live = [p for p in found if _matches(item, p)]
    if live and all(p["email"] in (None, target) for p in live):
        return None
    for proc in live:
        procs.stop(proc, graceful=False)
    if item["kind"] != "orca":
        return None if procs.start_terminal(item) else "Terminal 标签无法重开"
    error = procs.resume_in_pane(item)
    log(f"原窗格拉起 {label(item)}：{error or '已发送'}")
    return "orca-sp" if error else None


def _launch_with_orca_sp(item):
    code, notes = procs.start_orca(item, STATE_DIR / f"start-{item['seat']}.out", ORCA_START_TIMEOUT_SECONDS)
    log(f"orca-sp 恢复 {label(item)} 退出码 {code}" + (f"：{'；'.join(notes)}" if notes else ""))
    return None if code == 0 else f"orca-sp 退出码 {code}：{'；'.join(notes)}"


def _verify(items, target, run):
    """统一核对：新进程在、会话 ID 一致、日志账号是目标。这三项满足席位即可用，几秒内完成。

    Orca 的 conversation bound 按它自己的周期刷新（实测约 100 秒后全队同时出现），
    不在这里等，交给 confirm_binding 在释放锁之后核对。
    """
    pending = list(items)
    reasons = {id(i): "未见新进程" for i in pending}
    deadline = time.time() + VERIFY_WAIT_SECONDS
    while pending and time.time() < deadline:
        found = procs.discover()
        for item in list(pending):
            live = [p for p in found if _matches(item, p)]
            if not live or not live[0]["email"]:
                continue
            proc = live[0]
            if proc["email"] != target or (item.get("conversation") and proc["conversation"] != item["conversation"]):
                item["state"] = "failed"
                item["error"] = (f"登录的是 {mask(proc['email'])}" if proc["email"] != target
                                 else f"会话变了：{proc['conversation']}")
                pending.remove(item)
                continue
            item.update(state="restored", error=None, pid=proc["pid"])
            pending.remove(item)
            log(f"{label(item)} 第 {item['attempts']} 次恢复：通过")
            if item["kind"] == "orca":
                _awaiting_binding.append(item)
            set_status("restoring", f"{label(item)} 已恢复", run)
        save_run(run)
        if pending:
            time.sleep(VERIFY_POLL_SECONDS)
    for item in pending:
        item.update(state="failed", error=reasons[id(item)])
        log(f"{label(item)} 第 {item['attempts']} 次恢复：{item['error']}")
    save_run(run)


def restore(run, target, started=None):
    """恢复所有未恢复的条目；全部通过就删除记录，否则保留供补做。

    started：计时起点；补做旧记录时传本次开始时间，否则用时会从当初切号算起。
    """
    run["phase"] = "restoring"
    for _ in range(ATTEMPTS_PER_PASS):
        todo = [i for i in run["items"] if i["state"] != "restored" and i["attempts"] < MAX_TOTAL_ATTEMPTS]
        if not todo:
            break
        set_status("restoring", f"拉起 {len(todo)} 个 agy", run)
        found = procs.discover()
        for item in todo:
            item["attempts"] += 1
        # 原窗格续会话互不影响，同时进行；续不上的改走 orca-sp，它自带项目锁，逐个执行
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
            for item, error in zip(todo, pool.map(lambda entry: _launch(entry, target, found), todo)):
                item["error"] = error
        for item in [i for i in todo if i["error"] == "orca-sp"]:
            item["error"] = _launch_with_orca_sp(item)
        for item in todo:
            item["state"] = "failed" if item["error"] else "launched"
        save_run(run)
        set_status("restoring", "核对账号与会话", run)
        _verify([i for i in todo if i["state"] == "launched"], target, run)
    failed = [i for i in run["items"] if i["state"] != "restored"]
    if not failed:
        clear_run()
        took = int(time.time() - (started or run["created"]))
        log(f"完成：{len(run['items'])} 个 agy 已在原会话恢复，账号 {mask(target)}，耗时 {took}s")
        set_status("idle", f"{len(run['items'])} 个 agy 已恢复，用时 {took // 60} 分 {took % 60} 秒")
        notify("agy 已恢复", f"{len(run['items'])} 个会话，账号 {mask(target)}，用时 {took}s")
        return True
    run["phase"] = "failed"
    save_run(run)
    set_status("failed", "；".join(f"{label(i)}：{i['error']}" for i in failed), run)
    for item in failed:
        log(f"未恢复 {label(item)}：{item['error']}；手动命令：{resume_hint(item)}")
    notify("agy 未完全恢复", f"{len(failed)} 个未恢复，菜单栏可重试；详见 sync.log")
    return False


def confirm_binding():
    """在锁外核对 Orca 登记并把标签改回席位名；不阻塞菜单栏，也不挡下一次切号。

    多个席位同时启动时 Orca 忙于识别会话，terminal rename 会排队约 100 秒，所以改名放在这里。
    没登记上就通知并记日志。
    """
    items = list(_awaiting_binding)
    _awaiting_binding.clear()
    if not items:
        return True
    done = list(items)
    deadline = time.time() + BINDING_WAIT_SECONDS
    lines = {}
    while items and time.time() < deadline:
        for home, project in {(i["home"], i["project"]) for i in items}:
            lines.update({(home, project, seat): line for seat, line in procs.project_status(home, project).items()})
        items = [i for i in items if not procs.bound(lines.get((i["home"], i["project"], i["seat"])))]
        if items:
            time.sleep(POLL_SECONDS)
    done = [i for i in done if i not in items]
    for item in done:
        procs.show_role_title(item)
    # 用户要求所有席位都显示在 worktree 里；停掉后 Orca 条目会消失，要补回来
    hidden = presence.show_in_worktree(done, log)
    if hidden:
        log(f"Orca worktree 列表里仍看不到：{'，'.join(hidden)}")
        notify("worktree 里缺少席位", "，".join(hidden))
    else:
        log("恢复的席位都已出现在 Orca worktree 列表里")
    if not items:
        log("Orca 已登记全部恢复的席位（conversation bound）")
        return True
    left = "，".join(f"{i['seat']}（{lines.get((i['home'], i['project'], i['seat'])) or '未登记'}）" for i in items)
    log(f"Orca 登记超时：{left}；进程与会话已恢复，可在 Orca 里检查该席位")
    notify("Orca 未登记部分席位", left)
    return False


def _adopt(run, old):
    """上次没恢复完的条目并入本次切号，一起按新账号拉起；否则菜单栏会一直卡在“未完全恢复”，无法切号。"""
    for item in (old or {}).get("items", []):
        if item["state"] == "restored" or any(_matches(item, i) for i in run["items"]):
            continue
        run["items"].append(dict(item, state="stopped", attempts=0, error=None))
        log(f"并入上次未恢复的 {label(item)}")
    save_run(run)


def planned_switch(account_id):
    """菜单栏一键切号：停全部 agy → Cockpit 切号 → 原会话拉起 → 核对；上次未恢复的一并拉起。"""
    with locked(block=False):
        leftover = load_run()
        set_status("draining", "准备中：读取账号与会话")
        target = next((a["email"] for a in cockpit.accounts() if a["id"] == account_id), None)
        if not target:
            set_status("idle")
            raise cockpit.CockpitError("Cockpit 里找不到该账号")
        run, manual = snapshot("planned", target)
        _adopt(run, leftover)
        # 用户决定（2026-11-28）：切号不等空闲，直接停；会话在原窗格续上即可
        if not drain(run, REACTIVE_DRAIN_SECONDS, False, manual):
            log("撤回：有 agy 结束不掉，按原账号恢复已停止的 agy")
            notify("切号已撤回", "有 agy 结束不掉，已按原账号恢复")
            return restore(run, run["from"]) and False
        run["phase"] = "switching"
        save_run(run)
        set_status("switching", f"Cockpit 切到 {mask(target)}", run)
        stop_background()
        try:
            cockpit.switch(account_id)
            ensure_keychain(target)
        except cockpit.CockpitError as error:
            log(f"切号失败，撤回：{error}")
            notify("切号失败", str(error))
            return restore(run, cockpit.keychain_email()) and False
        log(f"钥匙串已是 {mask(target)}")
        return restore(run, target)


def reactive_switch(target):
    """用户直接在 Cockpit 切了号：立即停掉旧账号的 agy，必要时让 Cockpit 重写钥匙串，再恢复。"""
    run, manual = snapshot("reactive", target, only_stale=True)
    drain(run, REACTIVE_DRAIN_SECONDS, False, manual)
    stop_background()
    run["phase"] = "switching"
    save_run(run)
    ensure_keychain(target)
    return restore(run, target)


def tick():
    """LaunchAgent 入口：补做未完成的恢复，或在 Cockpit 被直接切号时补救。"""
    try:
        with locked(block=False):
            target, _ = cockpit.cockpit_email()
            run = load_run()
            if run:
                if any(i["attempts"] < MAX_TOTAL_ATTEMPTS for i in run["items"] if i["state"] != "restored"):
                    log(f"补做未完成的恢复（{run['mode']}，阶段 {run['phase']}）")
                    stop_background()
                    ensure_keychain(target)
                    restore(run, target, time.time())
                if load_run():
                    return 0
                # 旧记录补完后继续检查：Cockpit 可能已切号，其余席位仍是旧账号
            found = procs.discover()
            stale = [p for p in found if p["kind"] != "background" and p["email"] and p["email"] != target]
            if stale:
                log(f"Cockpit 已切到 {mask(target)}，{len(stale)} 个 agy 仍是旧账号")
                reactive_switch(target)
            elif not any(p["kind"] != "background" for p in found) and cockpit.keychain_email() not in (None, target):
                ensure_keychain(target)
            return 0
    except Busy:
        return 0


def resume():
    with locked(block=False):
        run = load_run()
        if not run:
            return True
        for item in run["items"]:
            item["attempts"] = min(item["attempts"], MAX_TOTAL_ATTEMPTS - ATTEMPTS_PER_PASS)
        target, _ = cockpit.cockpit_email()
        stop_background()
        ensure_keychain(target)
        return restore(run, target, time.time())


def drill(seat, stop_only=False):
    """演练：只停一个席位再按当前账号拉起，不切号；stop_only 模拟停完就崩溃，留给 tick/resume 补做。"""
    with locked(block=False):
        if load_run():
            raise Busy("还有未完成的恢复，请先恢复或放弃")
        target = cockpit.keychain_email()
        run, _ = snapshot("drill", target, seat=seat)
        if not run["items"]:
            clear_run()
            raise ValueError(f"没有正在运行的 agy 席位 {seat}")
        if not drain(run, DRAIN_TIMEOUT_SECONDS, True):
            return restore(run, target) and False
        if stop_only:
            log(f"演练：{seat} 已停止，模拟中断，留待补做")
            return True
        return restore(run, target)


def abandon():
    with locked(block=False):
        run = load_run()
        if run:
            left = [label(i) for i in run["items"] if i["state"] != "restored"]
            log(f"用户放弃恢复：{'，'.join(left) or '无'}")
        clear_run()
        set_status("idle", "已放弃未完成的恢复")
