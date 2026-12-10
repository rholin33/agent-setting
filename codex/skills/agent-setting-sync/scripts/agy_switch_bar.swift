// agy 切号菜单栏图标：显示当前账号与切换阶段，点账号即一键切号。
// 只负责显示和调用 agy_account_sync.py；所有逻辑与状态都在 Python 那边。
import AppKit

let env = ProcessInfo.processInfo.environment
let home = FileManager.default.homeDirectoryForCurrentUser.path
let stateDir = env["AGY_ACCOUNT_SYNC_HOME"] ?? "\(home)/.local/share/agy-account-sync"
let script = env["AGY_SYNC_SCRIPT"] ?? "\(home)/.codex/skills/agent-setting-sync/scripts/agy_account_sync.py"
let statusPollSeconds = 2.0
let accountsRefreshSeconds = 60.0
// 点击后 Python 写出第一份状态前，菜单栏先显示本地的“准备中”，最长保留这么久
let localStatusGraceSeconds = 15.0

struct Status: Decodable {
    let phase: String
    let message: String
    let account: String
    let pending: [String]
    var done: Int? = nil
    var total: Int? = nil
    var updated: Double? = nil
}

struct Account: Decodable {
    let id: String
    let email: String
    let tier: String?
    let disabled: Bool?
    let current: Bool
}

// 同步运行脚本子命令，返回 (成功, 标准输出, 错误信息)；调用方负责放到后台线程
func runScript(_ args: [String]) -> (Bool, Data, String) {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    process.arguments = ["-B", script] + args
    let out = Pipe(), err = Pipe()
    process.standardOutput = out
    process.standardError = err
    do { try process.run() } catch { return (false, Data(), "无法启动 python3：\(error)") }
    let data = out.fileHandleForReading.readDataToEndOfFile()
    let message = String(data: err.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
    process.waitUntilExit()
    return (process.terminationStatus == 0, data, message.trimmingCharacters(in: .whitespacesAndNewlines))
}

final class BarController: NSObject, NSMenuDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    var status: Status?
    var accounts: [Account] = []
    // 读不到账号列表的原因（多为 Cockpit 未启动）；菜单里要说明，不能只显示空列表
    var accountsError: String? = nil
    var localSince: Double? = nil

    override init() {
        super.init()
        let menu = NSMenu()
        // 关掉自动启用，否则带 action 的项会无视 isEnabled，切换进行中也显示为可点
        menu.autoenablesItems = false
        menu.delegate = self
        item.menu = menu
        refreshStatus()
        refreshAccounts()
        Timer.scheduledTimer(withTimeInterval: statusPollSeconds, repeats: true) { [weak self] _ in self?.refreshStatus() }
        Timer.scheduledTimer(withTimeInterval: accountsRefreshSeconds, repeats: true) { [weak self] _ in self?.refreshAccounts() }
    }

    var busy: Bool { ["draining", "switching", "restoring"].contains(status?.phase ?? "") }

    func refreshStatus() {
        let url = URL(fileURLWithPath: "\(stateDir)/status.json")
        let loaded = (try? Data(contentsOf: url)).flatMap { try? JSONDecoder().decode(Status.self, from: $0) }
        // 本地“准备中”期间，忽略点击之前写的旧状态，避免图标闪回
        if let since = localSince {
            let fresh = (loaded?.updated ?? 0) >= since
            if !fresh && Date().timeIntervalSince1970 - since < localStatusGraceSeconds { render(); return }
            localSince = nil
        }
        status = loaded
        render()
    }

    func render() {
        let symbol: String
        switch status?.phase {
        case "failed": symbol = "exclamationmark.triangle.fill"
        case "draining", "switching", "restoring": symbol = "arrow.triangle.2.circlepath"
        default: symbol = "person.crop.circle.badge.checkmark"
        }
        item.button?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: "agy 账号")
        item.button?.imagePosition = .imageLeading
        let account = status?.account ?? "未知"
        let name = String(account.prefix(while: { $0 != "@" }))
        let steps = ["draining": "停止", "switching": "切号", "restoring": "恢复"]
        if let step = steps[status?.phase ?? ""] {
            let progress = (status?.total ?? 0) > 0 ? " \(status?.done ?? 0)/\(status?.total ?? 0)" : "…"
            item.button?.title = " \(step)\(progress)"
        } else {
            item.button?.title = " " + name
        }
    }

    func refreshAccounts() {
        DispatchQueue.global().async {
            let (ok, data, message) = runScript(["accounts", "--json"])
            let list = ok ? try? JSONDecoder().decode([Account].self, from: data) : nil
            DispatchQueue.main.async {
                if let list = list {
                    self.accounts = list
                    self.accountsError = nil
                } else {
                    self.accounts = []
                    self.accountsError = ok ? "账号列表格式无法解析" : (message.isEmpty ? "读取失败，详见日志" : message)
                }
            }
        }
    }

    // 后台执行会改变状态的命令；失败时弹窗说明原因，不能静默
    func launch(_ args: [String], failureTitle: String, preparing: String) {
        // 立即给反馈：不等 Python 启动、连 Cockpit、扫描进程
        localSince = Date().timeIntervalSince1970
        status = Status(phase: "draining", message: preparing, account: status?.account ?? "未知", pending: status?.pending ?? [])
        render()
        DispatchQueue.global().async {
            let (ok, _, message) = runScript(args)
            guard !ok else { return }
            DispatchQueue.main.async {
                self.localSince = nil
                self.refreshStatus()
                NSApp.activate(ignoringOtherApps: true)
                let alert = NSAlert()
                alert.messageText = failureTitle
                alert.informativeText = message.isEmpty ? "详见日志 \(stateDir)/sync.log" : message
                alert.runModal()
            }
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let phaseNames = ["idle": "正常", "draining": "等待空闲", "switching": "切号中", "restoring": "恢复中", "failed": "未完全恢复"]
        let phase = phaseNames[status?.phase ?? ""] ?? "未知"
        menu.addItem(disabled("agy 账号：\(status?.account ?? "未知") · \(phase)"))
        if let message = status?.message, !message.isEmpty { menu.addItem(disabled(message)) }
        if let total = status?.total, total > 0, busy { menu.addItem(disabled("进度：\(status?.done ?? 0)/\(total)")) }
        let showPending = ["restoring", "failed"].contains(status?.phase ?? "")
        for name in showPending ? (status?.pending ?? []) : [] { menu.addItem(disabled("  待恢复：\(name)")) }
        menu.addItem(.separator())
        menu.addItem(disabled(busy ? "切换进行中…" : "切换到："))
        if let error = accountsError { menu.addItem(disabled("  无法读取账号：\(error)")) }
        for account in accounts {
            let tier = account.tier.map { " · \($0)" } ?? ""
            let entry = NSMenuItem(title: account.email + tier, action: #selector(switchTo(_:)), keyEquivalent: "")
            entry.target = self
            entry.representedObject = account
            entry.state = account.current ? .on : .off
            // 有未恢复的记录也允许切号：未恢复的会并入本次一起拉起
            entry.isEnabled = !busy && !account.current && account.disabled != true
            menu.addItem(entry)
        }
        menu.addItem(.separator())
        if status?.phase == "failed" {
            menu.addItem(action("重试恢复", #selector(resume)))
            menu.addItem(action("放弃本次恢复…", #selector(abandon)))
        }
        menu.addItem(action("打开日志", #selector(openLog)))
        menu.addItem(action("退出菜单栏图标", #selector(quit)))
        refreshAccounts()
    }

    func disabled(_ title: String) -> NSMenuItem {
        let entry = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        entry.isEnabled = false
        return entry
    }

    func action(_ title: String, _ selector: Selector) -> NSMenuItem {
        let entry = NSMenuItem(title: title, action: selector, keyEquivalent: "")
        entry.target = self
        return entry
    }

    func confirm(_ title: String, _ text: String) -> Bool {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        alert.addButton(withTitle: "确定")
        alert.addButton(withTitle: "取消")
        return alert.runModal() == .alertFirstButtonReturn
    }

    @objc func switchTo(_ sender: NSMenuItem) {
        guard let account = sender.representedObject as? Account else { return }
        let leftover = status?.phase == "failed" ? "上次未恢复的会话也会一并拉起。" : ""
        let text = "会立即停止所有 agy（正在进行的这一轮会中断，会话保留），让 Cockpit 切号，再在原窗格续上原会话并核对账号。\(leftover)"
        if confirm("切换到 \(account.email)？", text) { launch(["switch", account.id], failureTitle: "切换未完成", preparing: "准备切换到 \(account.email)") }
    }

    @objc func resume() { launch(["resume"], failureTitle: "恢复未完成", preparing: "准备重试恢复") }

    @objc func abandon() {
        if confirm("放弃本次恢复？", "未恢复的 agy 会话不会再自动拉起，恢复记录会被删除。") {
            launch(["abandon"], failureTitle: "放弃失败", preparing: "正在放弃")
        }
    }

    @objc func openLog() { NSWorkspace.shared.open(URL(fileURLWithPath: "\(stateDir)/sync.log")) }

    @objc func quit() { NSApp.terminate(nil) }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let controller = BarController()
app.run()
