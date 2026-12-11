import AppKit
import Darwin

@MainActor
final class RunnerWindow: NSObject, NSApplicationDelegate {
    private let window = NSWindow(
        contentRect: NSRect(x: 0, y: 0, width: 430, height: 420),
        styleMask: [.titled, .closable, .miniaturizable],
        backing: .buffered,
        defer: false
    )
    private let heading = NSTextField(labelWithString: "Personal Agent Runner")
    private let status = NSTextField(wrappingLabelWithString: "正在连接…")
    private let details = NSTextField(wrappingLabelWithString: "")
    private lazy var approve = NSButton(title: "允许一次", target: self, action: #selector(allowRequest))
    private lazy var deny = NSButton(title: "拒绝", target: self, action: #selector(denyRequest))
    private let mode = NSPopUpButton()
    private lazy var autoApprove = NSButton(
        checkboxWithTitle: "自动批准完全访问任务（不再逐次确认）",
        target: self,
        action: #selector(changeAutoApprove)
    )
    private let scriptBox = NSScrollView()
    private let scriptView = NSTextView()
    private var approvalID: String?
    private var switchingMode = false
    private var child: Process?
    private var input: FileHandle?
    private var buffered = Data()
    private var lastLine = ""
    private var terminating = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        setupWindow()
        mode.selectItem(at: UserDefaults.standard.integer(forKey: "RunnerCodeMode"))
        autoApprove.state = UserDefaults.standard.bool(forKey: "RunnerAutoApproveFull") ? .on : .off
        updateFullAccessTitle()
        autoApprove.isHidden = mode.indexOfSelectedItem != 1
        startRunner()
    }

    private func startRunner() {
        do {
            try launchRunner()
        } catch {
            status.stringValue = "Runner 启动失败"
            details.stringValue = error.localizedDescription
        }
    }

    private func setupWindow() {
        window.title = "Personal Agent Runner"
        window.center()
        heading.font = .systemFont(ofSize: 20, weight: .semibold)
        status.font = .systemFont(ofSize: 14, weight: .medium)
        details.textColor = .secondaryLabelColor
        approve.bezelStyle = .rounded
        deny.bezelStyle = .rounded
        let buttons = NSStackView(views: [deny, approve])
        buttons.spacing = 8
        mode.addItems(withTitles: ["当前工作区", "完全访问（每次审阅脚本）"])
        mode.target = self
        mode.action = #selector(changeMode)
        autoApprove.target = self
        autoApprove.action = #selector(changeAutoApprove)
        updateFullAccessTitle()
        scriptBox.hasVerticalScroller = true
        scriptBox.borderType = .bezelBorder
        scriptBox.documentView = scriptView
        scriptView.isEditable = false
        scriptView.isRichText = false
        scriptView.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        scriptView.isVerticallyResizable = true
        scriptView.autoresizingMask = [.width]
        scriptView.textContainer?.widthTracksTextView = true
        let stack = NSStackView(views: [heading, mode, autoApprove, status, details, scriptBox, buttons])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        guard let content = window.contentView else { return }
        content.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 24),
            status.widthAnchor.constraint(equalTo: stack.widthAnchor),
            details.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scriptBox.widthAnchor.constraint(equalTo: stack.widthAnchor),
            scriptBox.heightAnchor.constraint(equalToConstant: 205),
        ])
        setConfirmationVisible(false)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func launchRunner() throws {
        let bundle = Bundle.main
        guard let runner = bundle.url(forAuxiliaryExecutable: "runner"),
              let bootstrap = bundle.url(forResource: "runner-bootstrap", withExtension: "json") else {
            throw CocoaError(.fileNoSuchFile)
        }
        let manager = FileManager.default
        let base = try manager.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                   appropriateFor: nil, create: true)
        let directory = base.appendingPathComponent(bundle.bundleIdentifier ?? "com.boringmax.personalagent.runner",
                                                    isDirectory: true)
        try manager.createDirectory(at: directory, withIntermediateDirectories: true,
                                    attributes: [.posixPermissions: 0o700])
        let config = directory.appendingPathComponent("runner.json")
        if !manager.fileExists(atPath: config.path) {
            try Data(contentsOf: bootstrap).write(to: config, options: .atomic)
            try manager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: config.path)
        }

        let process = Process()
        let output = Pipe()
        let stdin = Pipe()
        process.executableURL = runner
        var arguments = mode.indexOfSelectedItem == 1 ? ["--full-access"] : []
        if mode.indexOfSelectedItem == 1 && autoApprove.state == .on {
            arguments.append("--auto-approve-full")
        }
        arguments.append(config.path)
        process.arguments = arguments
        process.environment = ProcessInfo.processInfo.environment.merging(["PERSONALAGENT_GUI": "1"]) { _, requested in requested }
        process.standardOutput = output
        process.standardError = output
        process.standardInput = stdin
        let handle = output.fileHandleForReading
        handle.readabilityHandler = { [weak self] handle in
            let bytes = handle.availableData
            if bytes.isEmpty {
                handle.readabilityHandler = nil
            } else {
                DispatchQueue.main.async {
                    guard self?.child === process else { return }
                    self?.consume(bytes)
                }
            }
        }
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self else { return }
                self.setConfirmationVisible(false)
                if self.terminating {
                    NSApp.reply(toApplicationShouldTerminate: true)
                } else if self.switchingMode {
                    self.switchingMode = false
                    self.mode.isEnabled = true
                    self.buffered.removeAll()
                    self.startRunner()
                } else {
                    self.status.stringValue = "Runner 已退出"
                    self.details.stringValue = self.lastLine
                }
            }
        }
        input = stdin.fileHandleForWriting
        child = process
        try process.run()
    }

    private func consume(_ bytes: Data) {
        buffered.append(bytes)
        while let end = buffered.firstIndex(of: 10) {
            let line = String(decoding: buffered[..<end], as: UTF8.self)
            buffered.removeSubrange(...end)
            if !line.hasPrefix("RUNNER_UI ") {
                lastLine = line
                continue
            }
            guard let event = try? JSONDecoder().decode(Event.self, from: Data(line.dropFirst(10).utf8)) else { continue }
            switch event.type {
            case "connected":
                status.stringValue = "已连接"
                details.stringValue = event.value
            case "code_unavailable":
                status.stringValue = "代码执行不可用"
                details.stringValue = event.value
            case "offline":
                setConfirmationVisible(false)
                status.stringValue = "连接中断，正在重连…"
                details.stringValue = ""
            case "confirm":
                let actions = ["hostname": "设备名称", "system": "系统信息", "time": "系统时间", "disk": "磁盘使用情况"]
                status.stringValue = "等待确认"
                details.stringValue = "网页请求查看" + (actions[event.value] ?? event.value)
                setConfirmationVisible(true)
                window.makeKeyAndOrderFront(nil)
                NSApp.requestUserAttention(.informationalRequest)
            case "confirm_code":
                let request = event.value.split(separator: "\n", maxSplits: 2, omittingEmptySubsequences: false)
                guard request.count == 3 else { continue }
                approvalID = String(request[0])
                status.stringValue = "完全访问请求，等待审阅"
                details.stringValue = String(request[1])
                scriptView.string = String(request[2])
                scriptView.scrollToBeginningOfDocument(nil)
                scriptBox.isHidden = false
                mode.isEnabled = false
                setConfirmationVisible(true)
                window.makeKeyAndOrderFront(nil)
                NSApp.requestUserAttention(.informationalRequest)
            case "confirmation_end":
                setConfirmationVisible(false)
            case "running":
                status.stringValue = "正在执行…"
            case "finished":
                status.stringValue = "已连接"
                details.stringValue = ["ok": "结果已回传", "denied": "操作未执行", "error": "操作失败"][event.value] ?? event.value
            default:
                break
            }
        }
    }

    private func setConfirmationVisible(_ visible: Bool) {
        approve.isHidden = !visible
        deny.isHidden = !visible
        if !visible {
            approvalID = nil
            scriptView.string = ""
            scriptBox.isHidden = true
            mode.isEnabled = !switchingMode
        }
    }

    @objc private func changeMode() {
        UserDefaults.standard.set(mode.indexOfSelectedItem, forKey: "RunnerCodeMode")
        autoApprove.isHidden = mode.indexOfSelectedItem != 1
        restartRunner()
    }

    @objc private func changeAutoApprove() {
        UserDefaults.standard.set(autoApprove.state == .on, forKey: "RunnerAutoApproveFull")
        updateFullAccessTitle()
        restartRunner()
    }

    private func updateFullAccessTitle() {
        mode.item(at: 1)?.title = autoApprove.state == .on ? "完全访问（自动执行）" : "完全访问（每次审阅脚本）"
    }

    private func restartRunner() {
        guard let child, child.isRunning else {
            startRunner()
            return
        }
        switchingMode = true
        setConfirmationVisible(false)
        status.stringValue = "正在切换模式…"
        child.interrupt()
    }

    @objc private func allowRequest() { reply(approvalID.map { "approve " + $0 + "\n" } ?? "y\n") }
    @objc private func denyRequest() { reply(approvalID.map { "deny " + $0 + "\n" } ?? "n\n") }

    private func reply(_ answer: String) {
        if approve.isHidden || child?.isRunning != true { return }
        setConfirmationVisible(false)
        do {
            try input?.write(contentsOf: Data(answer.utf8))
        } catch {
            status.stringValue = "无法发送确认"
            details.stringValue = "请重新打开 Runner。"
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let child, child.isRunning else { return .terminateNow }
        terminating = true
        child.interrupt()
        return .terminateLater
    }

    private struct Event: Decodable {
        let type: String
        let value: String
    }
}

@main
struct Launcher {
    @MainActor static func main() {
        signal(SIGPIPE, SIG_IGN)
        let app = NSApplication.shared
        let controller = RunnerWindow()
        app.delegate = controller
        app.setActivationPolicy(.regular)
        withExtendedLifetime(controller) { app.run() }
    }
}
