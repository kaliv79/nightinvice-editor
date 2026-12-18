import Cocoa
import Darwin
import UniformTypeIdentifiers
import WebKit

struct LaunchError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate {
    var window: NSWindow!
    var webView: WKWebView!
    var server: Process?
    var stopped = false
    let stopLock = NSLock()

    func applicationDidFinishLaunching(_ notification: Notification) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.mediaTypesRequiringUserActionForPlayback = []

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1120, height: 780),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.title = "ViceCut"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = true
        window.delegate = self
        window.minSize = NSSize(width: 900, height: 640)
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = NSColor(srgbRed: 0.071, green: 0.078, blue: 0.102, alpha: 1)
        window.center()

        webView = WKWebView(frame: window.contentView!.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.setValue(false, forKey: "drawsBackground")
        webView.setValue(false, forKey: "opaque")
        if #available(macOS 13.0, *) {
            webView.underPageBackgroundColor = NSColor(srgbRed: 0.055, green: 0.059, blue: 0.063, alpha: 1)
        }
        webView.navigationDelegate = self
        webView.uiDelegate = self
        window.contentView?.addSubview(webView)
        window.makeKeyAndOrderFront(nil)
        if #available(macOS 14.0, *) {
            NSApp.activate()
        } else {
            NSApp.activate(ignoringOtherApps: true)
        }

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            do {
                let url = try self.launchServer()
                DispatchQueue.main.async {
                    self.webView.load(URLRequest(url: url))
                }
            } catch {
                let text = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
                note(text)
                DispatchQueue.main.async {
                    self.fail(text)
                }
            }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopServer()
    }

    func windowWillClose(_ notification: Notification) {
        stopServer()
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        let host = navigationAction.request.url?.host ?? ""
        if host == "127.0.0.1" || host == "localhost" || navigationAction.request.url == nil {
            decisionHandler(.allow)
        } else {
            decisionHandler(.cancel)
        }
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping () -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "ViceCut"
        alert.informativeText = message
        alert.alertStyle = .informational
        alert.addButton(withTitle: "OK")
        alert.runModal()
        completionHandler()
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (Bool) -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "ViceCut"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "Continua")
        alert.addButton(withTitle: "Annulla")
        let ok = alert.runModal() == .alertFirstButtonReturn
        completionHandler(ok)
    }

    func webView(
        _ webView: WKWebView,
        runJavaScriptTextInputPanelWithPrompt prompt: String,
        defaultText: String?,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (String?) -> Void
    ) {
        let alert = NSAlert()
        alert.messageText = "ViceCut"
        alert.informativeText = prompt
        alert.alertStyle = .informational
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
        field.stringValue = defaultText ?? ""
        alert.accessoryView = field
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Annulla")
        if alert.runModal() == .alertFirstButtonReturn {
            completionHandler(field.stringValue)
        } else {
            completionHandler(nil)
        }
    }

    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.title = "ViceCut"
        panel.prompt = "Scegli"
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        panel.resolvesAliases = true
        if #available(macOS 11.0, *) {
            panel.allowedContentTypes = [
                .movie,
                .video,
                .mpeg4Movie,
                .quickTimeMovie,
                .json,
                .png,
                .jpeg,
                .audio,
                .mp3,
                .wav,
                .xml,
                .plainText,
            ]
            panel.allowsOtherFileTypes = true
        }

        let finish: (NSApplication.ModalResponse) -> Void = { response in
            if response == .OK {
                completionHandler(panel.urls)
            } else {
                completionHandler(nil)
            }
        }
        if let window = webView.window {
            panel.beginSheetModal(for: window, completionHandler: finish)
        } else {
            finish(panel.runModal())
        }
    }

    func launchServer() throws -> URL {
        note("avvio")
        guard let python = findPython() else {
            throw LaunchError(message: "Python 3 non è installato. Su macOS serve python3.")
        }
        note("python " + python)
        let runtime = try prepareRuntime()
        let script = (runtime as NSString).appendingPathComponent("server.py")

        let process = Process()
        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = [script, "--no-browser", "--port", "8765"]
        process.currentDirectoryURL = URL(fileURLWithPath: runtime)
        var env = ProcessInfo.processInfo.environment
        var parts = (env["PATH"] ?? "").split(separator: ":").map(String.init).filter { !$0.isEmpty }
        for extra in ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"] where !parts.contains(extra) {
            parts.append(extra)
        }
        env["PATH"] = parts.joined(separator: ":")
        process.environment = env

        let output = Pipe()
        let errors = Pipe()
        process.standardOutput = output
        process.standardError = errors
        process.standardInput = FileHandle.nullDevice

        let outHandle = output.fileHandleForReading
        let errHandle = errors.fileHandleForReading
        let lock = NSLock()
        var collected = ""
        var errText = ""
        var found: URL?
        let ready = DispatchSemaphore(value: 0)

        outHandle.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty {
                ready.signal()
                return
            }
            let piece = String(data: data, encoding: .utf8) ?? ""
            lock.lock()
            collected += piece
            if found == nil, let url = Self.localURL(in: collected) {
                found = url
                ready.signal()
            }
            lock.unlock()
        }
        errHandle.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty { return }
            let piece = String(data: data, encoding: .utf8) ?? ""
            lock.lock()
            errText += piece
            lock.unlock()
        }

        try process.run()
        note("python partito")
        stopLock.lock()
        let alreadyStopped = stopped
        if !alreadyStopped {
            server = process
        }
        stopLock.unlock()
        if alreadyStopped {
            signalTree(process.processIdentifier, SIGTERM)
            process.terminate()
            throw LaunchError(message: "ViceCut è stato chiuso.")
        }

        let wait = ready.wait(timeout: .now() + 15)
        lock.lock()
        let url = found
        let failure = errText
        lock.unlock()
        if let url = url, process.isRunning {
            return url
        }
        stopServer()
        if wait == .timedOut {
            throw LaunchError(message: "ViceCut non si è avviato. Chiudi e riprova.")
        }
        let detail = failure.trimmingCharacters(in: .whitespacesAndNewlines)
        note(detail.isEmpty ? "server senza messaggio" : detail)
        if detail.isEmpty {
            throw LaunchError(message: "ViceCut non si è avviato. Chiudi e riprova.")
        }
        throw LaunchError(message: detail)
    }

    func stopServer() {
        stopLock.lock()
        stopped = true
        let process = server
        server = nil
        stopLock.unlock()
        guard let process = process else { return }
        let pid = process.processIdentifier
        if process.isRunning {
            signalTree(pid, SIGTERM)
            process.terminate()
            let deadline = Date().addingTimeInterval(1.5)
            while process.isRunning && Date() < deadline {
                Thread.sleep(forTimeInterval: 0.05)
            }
            if process.isRunning {
                signalTree(pid, SIGKILL)
                kill(pid, SIGKILL)
            }
        }
    }

    func fail(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "ViceCut"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "Chiudi")
        alert.runModal()
        NSApp.terminate(nil)
    }

    static func localURL(in text: String) -> URL? {
        let marker = "http://127.0.0.1:"
        guard let range = text.range(of: marker) else { return nil }
        let rest = text[range.lowerBound...]
        let line = rest.prefix { $0 != "\n" && $0 != "\r" && !$0.isWhitespace }
        guard let url = URL(string: String(line)), url.host == "127.0.0.1" else { return nil }
        return url
    }
}

func prepareRuntime() throws -> String {
    guard let resources = Bundle.main.resourceURL else {
        throw LaunchError(message: "ViceCut non trova i suoi file.")
    }
    let support = try FileManager.default.url(
        for: .applicationSupportDirectory,
        in: .userDomainMask,
        appropriateFor: nil,
        create: true
    )
    let runtime = support.appendingPathComponent("ViceCut/runtime", isDirectory: true)
    try FileManager.default.createDirectory(at: runtime, withIntermediateDirectories: true)
    for name in ["server.py", "README.md", "icon.png"] {
        try copyNewer(
            resources.appendingPathComponent(name),
            runtime.appendingPathComponent(name),
            required: name == "server.py"
        )
    }
    try copyFresh(
        resources.appendingPathComponent("index.html"),
        runtime.appendingPathComponent("index.html")
    )
    let helpers = runtime.appendingPathComponent("helpers", isDirectory: true)
    try FileManager.default.createDirectory(at: helpers, withIntermediateDirectories: true)
    try copyNewer(
        resources.appendingPathComponent("helpers/transcribe.swift"),
        helpers.appendingPathComponent("transcribe.swift"),
        required: false
    )
    try copyHelperApp(
        resources.appendingPathComponent("helpers/ViceTranscribe.app"),
        helpers.appendingPathComponent("ViceTranscribe.app")
    )
    let binary = helpers.appendingPathComponent("ViceTranscribe.app/Contents/MacOS/transcribe")
    if FileManager.default.isExecutableFile(atPath: binary.path) {
        try? FileManager.default.setAttributes(
            [.posixPermissions: 0o755, .modificationDate: Date()],
            ofItemAtPath: binary.path
        )
    }
    return runtime.path
}

func copyFresh(_ source: URL, _ dest: URL) throws {
    guard FileManager.default.fileExists(atPath: source.path) else {
        throw LaunchError(message: "ViceCut non trova i suoi file.")
    }
    if FileManager.default.fileExists(atPath: dest.path) {
        try FileManager.default.removeItem(at: dest)
    }
    try FileManager.default.copyItem(at: source, to: dest)
}

func copyNewer(_ source: URL, _ dest: URL, required: Bool) throws {
    guard FileManager.default.fileExists(atPath: source.path) else {
        if required {
            throw LaunchError(message: "ViceCut non trova i suoi file.")
        }
        return
    }
    if FileManager.default.fileExists(atPath: dest.path) {
        let sourceDate = modificationDate(source) ?? .distantPast
        let destDate = modificationDate(dest) ?? .distantPast
        if destDate >= sourceDate {
            return
        }
        try FileManager.default.removeItem(at: dest)
    }
    try FileManager.default.copyItem(at: source, to: dest)
}

func copyHelperApp(_ source: URL, _ dest: URL) throws {
    let sourceBinary = source.appendingPathComponent("Contents/MacOS/transcribe")
    guard FileManager.default.isExecutableFile(atPath: sourceBinary.path) else { return }
    let destBinary = dest.appendingPathComponent("Contents/MacOS/transcribe")
    if FileManager.default.fileExists(atPath: dest.path) {
        let sourceDate = modificationDate(sourceBinary) ?? .distantPast
        let destDate = modificationDate(destBinary) ?? .distantPast
        if destDate >= sourceDate {
            return
        }
        try FileManager.default.removeItem(at: dest)
    }
    try FileManager.default.copyItem(at: source, to: dest)
}

func modificationDate(_ url: URL) -> Date? {
    try? FileManager.default.attributesOfItem(atPath: url.path)[.modificationDate] as? Date
}

func note(_ message: String) {
    let url = URL(fileURLWithPath: "/tmp/vicecut-launch.txt")
    let line = message + "\n"
    guard let data = line.data(using: .utf8) else { return }
    if FileManager.default.fileExists(atPath: url.path), let handle = try? FileHandle(forWritingTo: url) {
        handle.seekToEndOfFile()
        handle.write(data)
        try? handle.close()
    } else {
        try? data.write(to: url)
    }
}

func findPython() -> String? {
    var candidates: [String] = []
    let path = ProcessInfo.processInfo.environment["PATH"] ?? ""
    for dir in path.split(separator: ":") where !dir.isEmpty {
        candidates.append((dir as NSString).appendingPathComponent("python3"))
    }
    candidates.append(contentsOf: [
        "/usr/bin/python3",
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
    ])
    for item in candidates where FileManager.default.isExecutableFile(atPath: item) && pythonCanRun(item) {
        return item
    }
    return nil
}

func pythonCanRun(_ path: String) -> Bool {
    let task = Process()
    task.executableURL = URL(fileURLWithPath: path)
    task.arguments = ["-c", "import cgi"]
    task.standardOutput = FileHandle.nullDevice
    task.standardError = FileHandle.nullDevice
    do {
        try task.run()
    } catch {
        return false
    }
    task.waitUntilExit()
    return task.terminationStatus == 0
}

func signalTree(_ pid: Int32, _ signal: Int32) {
    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
    task.arguments = ["-P", String(pid)]
    let pipe = Pipe()
    task.standardOutput = pipe
    task.standardError = FileHandle.nullDevice
    do {
        try task.run()
    } catch {
        return
    }
    task.waitUntilExit()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    let text = String(data: data, encoding: .utf8) ?? ""
    for line in text.split(whereSeparator: { $0 == "\n" || $0 == "\r" }) {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        if let child = Int32(trimmed), child > 0 {
            signalTree(child, signal)
            kill(child, signal)
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.setActivationPolicy(.regular)
app.delegate = delegate
app.run()
