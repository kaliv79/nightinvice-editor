import Cocoa
import Darwin
import UniformTypeIdentifiers
import WebKit

struct LaunchError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

final class VicecutSaveScriptHandler: NSObject, WKScriptMessageHandler {
    weak var host: AppDelegate?

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        host?.handleSaveScriptMessage(message)
    }
}

final class VicecutThemeScriptHandler: NSObject, WKScriptMessageHandler {
    weak var host: AppDelegate?

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        host?.handleThemeScriptMessage(message)
    }
}

final class DropWebView: WKWebView {
    weak var adoptHost: AppDelegate?
    private let adoptThreshold = 64 * 1024 * 1024
    private let videoExts: Set<String> = ["mp4", "mov", "m4v", "webm", "mkv", "avi"]

    override init(frame: CGRect, configuration: WKWebViewConfiguration) {
        super.init(frame: frame, configuration: configuration)
        registerForDraggedTypes([.fileURL])
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    private func fileURLs(from info: NSDraggingInfo) -> [URL] {
        let pasteboard = info.draggingPasteboard
        guard let items = pasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] else {
            return []
        }
        return items
    }

    private func largeVideoURLs(from info: NSDraggingInfo) -> [URL] {
        fileURLs(from: info).filter { url in
            guard videoExts.contains(url.pathExtension.lowercased()) else { return false }
            let size = (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            return size >= adoptThreshold
        }
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        if !largeVideoURLs(from: sender).isEmpty { return .copy }
        return super.draggingEntered(sender)
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        if !largeVideoURLs(from: sender).isEmpty { return .copy }
        return super.draggingUpdated(sender)
    }

    override func prepareForDragOperation(_ sender: NSDraggingInfo) -> Bool {
        if !largeVideoURLs(from: sender).isEmpty { return true }
        return super.prepareForDragOperation(sender)
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let bigVideos = largeVideoURLs(from: sender)
        if !bigVideos.isEmpty {
            adoptHost?.offerLargeVideosForAdopt(bigVideos)
            return true
        }
        return super.performDragOperation(sender)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    var window: NSWindow!
    var webView: DropWebView!
    var server: Process?
    var stopped = false
    let stopLock = NSLock()
    private var saveScriptHandler: VicecutSaveScriptHandler?
    private var themeScriptHandler: VicecutThemeScriptHandler?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.mediaTypesRequiringUserActionForPlayback = []
        let saveHandler = VicecutSaveScriptHandler()
        saveHandler.host = self
        saveScriptHandler = saveHandler
        config.userContentController.add(saveHandler, name: "vicecutSave")
        let themeHandler = VicecutThemeScriptHandler()
        themeHandler.host = self
        themeScriptHandler = themeHandler
        config.userContentController.add(themeHandler, name: "vicecutTheme")
        if let boot = savedSessionBootScript() {
            config.userContentController.addUserScript(boot)
        }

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
        applyNativeUiTheme(readSavedUiTheme())
        window.center()

        webView = DropWebView(frame: window.contentView!.bounds, configuration: config)
        webView.adoptHost = self
        webView.autoresizingMask = [.width, .height]
        webView.setValue(false, forKey: "drawsBackground")
        webView.setValue(false, forKey: "opaque")
        webView.navigationDelegate = self
        webView.uiDelegate = self
        window.contentView?.addSubview(webView)
        applyNativeUiTheme(readSavedUiTheme())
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
                    var request = URLRequest(url: url)
                    request.cachePolicy = .reloadIgnoringLocalAndRemoteCacheData
                    self.webView.load(request)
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

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        applyNativeUiTheme(readSavedUiTheme())
        syncWebUiThemeFromPrefs()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
            self?.syncWebUiThemeFromPrefs()
        }
        for delay in [1.0, 2.5, 4.5] {
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
                self?.injectSavedSessionIfNeeded()
            }
        }
    }

    func syncWebUiThemeFromPrefs() {
        guard let webView = webView else { return }
        let theme = readSavedUiTheme()
        let applyJs: String
        if theme == "light" {
            applyJs = """
            (function(){
              if (typeof applyUiTheme === 'function') { applyUiTheme('light'); return 'fn'; }
              document.documentElement.dataset.theme = 'light';
              if (typeof syncThemeChrome === 'function') syncThemeChrome();
              return 'dom';
            })();
            """
        } else {
            applyJs = """
            (function(){
              if (typeof applyUiTheme === 'function') { applyUiTheme('dark'); return 'fn'; }
              try { delete document.documentElement.dataset.theme; } catch (e) {}
              if (typeof syncThemeChrome === 'function') syncThemeChrome();
              return 'dom';
            })();
            """
        }
        webView.evaluateJavaScript(applyJs, completionHandler: nil)
    }

    func runtimeSessionURL() -> URL? {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
        return support?
            .appendingPathComponent("ViceCut/runtime/autosave.vicecut.json", isDirectory: false)
    }

    func savedSessionBootScript() -> WKUserScript? {
        guard let fileURL = runtimeSessionURL(),
              let data = try? Data(contentsOf: fileURL),
              let doc = try? JSONSerialization.jsonObject(with: data),
              JSONSerialization.isValidJSONObject(doc),
              let docData = try? JSONSerialization.data(withJSONObject: doc) else {
            return nil
        }
        let b64 = docData.base64EncodedString()
        let source =
            "try { window.__VICECUT_BOOT_DOC__ = JSON.parse(atob(\"\(b64)\")); } catch (e) {}"
        return WKUserScript(source: source, injectionTime: .atDocumentStart, forMainFrameOnly: true)
    }

    func injectSavedSessionIfNeeded() {
        guard let webView = webView else { return }
        let probe =
            "(function(){"
                + "var clips=document.querySelectorAll('.lane .clip').length;"
                + "return Boolean(window.vicecutDidIngest && clips>0);"
                + "})()"
        webView.evaluateJavaScript(probe) { [weak self] value, _ in
            if (value as? Bool) == true { return }
            self?.injectSavedSession(into: webView)
        }
    }

    func injectSavedSession(into webView: WKWebView) {
        guard let fileURL = runtimeSessionURL(),
              let data = try? Data(contentsOf: fileURL),
              let doc = try? JSONSerialization.jsonObject(with: data),
              JSONSerialization.isValidJSONObject(doc),
              let docData = try? JSONSerialization.data(withJSONObject: doc) else {
            webView.evaluateJavaScript(
                "window.restoreAutosavedSession && window.restoreAutosavedSession().catch(function(){});",
                completionHandler: nil
            )
            return
        }
        let b64 = docData.base64EncodedString()
        let script =
            "try {"
                + "var d=JSON.parse(atob(\"\(b64)\"));"
                + "if(window.ingestProjectDocument){window.ingestProjectDocument(d,'Sessione ripristinata.');}"
                + "else if(window.restoreAutosavedSession){window.restoreAutosavedSession();}"
                + "} catch(e){ if(window.restoreAutosavedSession) window.restoreAutosavedSession().catch(function(){}); }"
        webView.evaluateJavaScript(script) { _, error in
            if let error = error {
                note("inject: " + error.localizedDescription)
            }
        }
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
        decidePolicyFor navigationAction: WKNavigationAction,
        preferences: WKWebpagePreferences,
        decisionHandler: @escaping (WKNavigationActionPolicy, WKWebpagePreferences) -> Void
    ) {
        if #available(macOS 11.3, *), navigationAction.shouldPerformDownload {
            decisionHandler(.download, preferences)
            return
        }
        let host = navigationAction.request.url?.host ?? ""
        if host == "127.0.0.1" || host == "localhost" || navigationAction.request.url == nil {
            decisionHandler(.allow, preferences)
        } else {
            decisionHandler(.cancel, preferences)
        }
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationResponse: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
    ) {
        if #available(macOS 11.3, *), navigationResponse.canShowMIMEType == false {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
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

        let finish: (NSApplication.ModalResponse) -> Void = { [weak self] response in
            if response == .OK {
                self?.offerLargeVideosForAdopt(panel.urls)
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

    func savedUiPrefsURL() -> URL? {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?
            .appendingPathComponent("ViceCut/runtime/ui-prefs.json", isDirectory: false)
    }

    func readSavedUiTheme() -> String {
        guard let url = savedUiPrefsURL(),
              let data = try? Data(contentsOf: url),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let theme = root["theme"] as? String,
              theme == "light" || theme == "dark" else {
            return "dark"
        }
        return theme
    }

    func applyNativeUiTheme(_ theme: String) {
        let light = theme == "light"
        if light {
            window?.appearance = NSAppearance(named: .aqua)
            window?.backgroundColor = NSColor(srgbRed: 0.941, green: 0.941, blue: 0.961, alpha: 1)
            if #available(macOS 13.0, *) {
                webView?.underPageBackgroundColor = NSColor(srgbRed: 0.949, green: 0.949, blue: 0.969, alpha: 1)
            }
        } else {
            window?.appearance = NSAppearance(named: .darkAqua)
            window?.backgroundColor = NSColor(srgbRed: 0.071, green: 0.078, blue: 0.102, alpha: 1)
            if #available(macOS 13.0, *) {
                webView?.underPageBackgroundColor = NSColor(srgbRed: 0.055, green: 0.059, blue: 0.063, alpha: 1)
            }
        }
    }

    func handleThemeScriptMessage(_ message: WKScriptMessage) {
        guard message.name == "vicecutTheme",
              let body = message.body as? [String: Any],
              let theme = body["theme"] as? String else { return }
        DispatchQueue.main.async {
            self.applyNativeUiTheme(theme)
        }
    }

    func handleSaveScriptMessage(_ message: WKScriptMessage) {
        guard message.name == "vicecutSave",
              let body = message.body as? [String: Any],
              let action = body["action"] as? String else { return }
        let suggested = (body["name"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
        let hostWindow = webView?.window
        switch action {
        case "saveText":
            guard let text = body["text"] as? String else {
                completeSaveToPage(cancelled: true)
                return
            }
            runSavePanel(
                suggestedName: suggested?.isEmpty == false ? suggested! : "progetto.vicecut.json",
                types: saveTypes(for: suggested ?? "file.json"),
                window: hostWindow
            ) { [weak self] dest in
                guard let self = self else { return }
                guard let dest = dest else {
                    self.completeSaveToPage(cancelled: true)
                    return
                }
                do {
                    try text.write(to: dest, atomically: true, encoding: .utf8)
                    self.completeSaveToPage(cancelled: false, path: dest.path, name: dest.lastPathComponent)
                } catch {
                    self.completeSaveToPage(cancelled: true, error: "Non riesco a scrivere il file.")
                }
            }
        case "savePath":
            guard let source = body["sourcePath"] as? String, !source.isEmpty else {
                completeSaveToPage(cancelled: true)
                return
            }
            let sourceURL = URL(fileURLWithPath: source)
            guard FileManager.default.isReadableFile(atPath: sourceURL.path) else {
                completeSaveToPage(cancelled: true, error: "File non trovato.")
                return
            }
            let defaultName = suggested?.isEmpty == false ? suggested! : sourceURL.lastPathComponent
            runSavePanel(
                suggestedName: defaultName,
                types: saveTypes(for: defaultName),
                window: hostWindow
            ) { [weak self] dest in
                guard let self = self else { return }
                guard let dest = dest else {
                    self.completeSaveToPage(cancelled: true)
                    return
                }
                do {
                    if FileManager.default.fileExists(atPath: dest.path) {
                        try FileManager.default.removeItem(at: dest)
                    }
                    try FileManager.default.copyItem(at: sourceURL, to: dest)
                    self.completeSaveToPage(cancelled: false, path: dest.path, name: dest.lastPathComponent)
                } catch {
                    self.completeSaveToPage(cancelled: true, error: "Non riesco a copiare il file.")
                }
            }
        default:
            completeSaveToPage(cancelled: true)
        }
    }

    func saveTypes(for filename: String) -> [UTType] {
        let ext = (filename as NSString).pathExtension.lowercased()
        switch ext {
        case "json":
            return [.json]
        case "xml":
            return [.xml]
        case "otio":
            return [.json]
        case "edl", "srt", "vtt":
            return [.plainText]
        default:
            if filename.lowercased().hasSuffix(".vicecut.json") {
                return [.json]
            }
            return [.data]
        }
    }

    func runSavePanel(
        suggestedName: String,
        types: [UTType],
        window: NSWindow?,
        completion: @escaping (URL?) -> Void
    ) {
        DispatchQueue.main.async {
            let panel = NSSavePanel()
            panel.title = "ViceCut"
            panel.prompt = "Salva"
            panel.nameFieldStringValue = suggestedName
            panel.canCreateDirectories = true
            panel.isExtensionHidden = false
            if #available(macOS 11.0, *) {
                panel.allowedContentTypes = types
                panel.allowsOtherFileTypes = true
            }
            let finish: (NSApplication.ModalResponse) -> Void = { response in
                completion(response == .OK ? panel.url : nil)
            }
            if let window = window {
                panel.beginSheetModal(for: window, completionHandler: finish)
            } else {
                finish(panel.runModal())
            }
        }
    }

    func completeSaveToPage(cancelled: Bool, path: String? = nil, name: String? = nil, error: String? = nil) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            var payload: [String: Any] = ["cancelled": cancelled, "native": true]
            if let path = path { payload["path"] = path }
            if let name = name { payload["name"] = name }
            if let error = error { payload["error"] = error }
            guard let data = try? JSONSerialization.data(withJSONObject: payload),
                  let json = String(data: data, encoding: .utf8) else { return }
            let script = "window.vicecutSaveComplete && window.vicecutSaveComplete(" + json + ")"
            self.webView.evaluateJavaScript(script, completionHandler: nil)
        }
    }

    @available(macOS 11.3, *)
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    @available(macOS 11.3, *)
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    @available(macOS 11.3, *)
    func download(
        _ download: WKDownload,
        decideDestinationUsing response: URLResponse,
        suggestedFilename: String,
        completionHandler: @escaping (URL?) -> Void
    ) {
        runSavePanel(
            suggestedName: suggestedFilename,
            types: saveTypes(for: suggestedFilename),
            window: webView?.window
        ) { url in
            completionHandler(url)
        }
    }

    @available(macOS 11.3, *)
    func downloadDidFinish(_ download: WKDownload) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.webView.evaluateJavaScript(
                "window.vicecutSaveComplete && window.vicecutSaveComplete({\"cancelled\":false,\"native\":true,\"download\":true})",
                completionHandler: nil
            )
        }
    }

    @available(macOS 11.3, *)
    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        let ns = error as NSError
        let cancelled = ns.domain == NSCocoaErrorDomain && ns.code == NSUserCancelledError
        completeSaveToPage(cancelled: cancelled)
    }

    func offerLargeVideosForAdopt(_ urls: [URL]) {
        let videoExts: Set<String> = ["mp4", "mov", "m4v", "webm", "mkv", "avi"]
        let audioExts: Set<String> = ["mp3", "wav", "m4a", "aac", "flac", "ogg", "aif", "aiff", "caf"]
        let adoptThreshold = 64 * 1024 * 1024
        for url in urls {
            let ext = url.pathExtension.lowercased()
            if audioExts.contains(ext) {
                adoptMusicPath(url.path, displayName: url.lastPathComponent)
                continue
            }
            guard videoExts.contains(ext) else { continue }
            let size = (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            guard size >= adoptThreshold else { continue }
            adoptVideoPath(url.path, displayName: url.lastPathComponent)
        }
    }

    func adoptMusicPath(_ path: String, displayName: String) {
        guard let endpoint = URL(string: "http://127.0.0.1:8765/api/adopt-music-path") else { return }
        var request = URLRequest(url: endpoint)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        guard let body = try? JSONSerialization.data(withJSONObject: ["path": path]) else { return }
        request.httpBody = body
        URLSession.shared.dataTask(with: request) { [weak self] data, _, _ in
            guard let self = self,
                  let data = data,
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let importId = json["importId"] as? String else { return }
            let media = json["media"] as? String ?? ("/music-media/" + importId)
            let name = json["name"] as? String ?? displayName
            let payload: [String: Any] = [
                "importId": importId,
                "id": importId,
                "name": name,
                "media": media,
            ]
            guard let payloadData = try? JSONSerialization.data(withJSONObject: payload),
                  let payloadJson = String(data: payloadData, encoding: .utf8) else { return }
            let script = "window.vicecutAdoptMusicPath && window.vicecutAdoptMusicPath(" + payloadJson + ")"
            DispatchQueue.main.async {
                self.webView.evaluateJavaScript(script, completionHandler: nil)
            }
        }.resume()
    }

    func adoptVideoPath(_ path: String, displayName: String) {
        guard let endpoint = URL(string: "http://127.0.0.1:8765/api/adopt-path") else { return }
        var request = URLRequest(url: endpoint)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        guard let body = try? JSONSerialization.data(withJSONObject: ["path": path]) else { return }
        request.httpBody = body
        URLSession.shared.dataTask(with: request) { [weak self] data, _, _ in
            guard let self = self,
                  let data = data,
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let importId = json["importId"] as? String else { return }
            let media = json["media"] as? String ?? ("/media/" + importId)
            let name = json["name"] as? String ?? displayName
            let payload: [String: Any] = [
                "importId": importId,
                "id": importId,
                "name": name,
                "media": media,
            ]
            guard let payloadData = try? JSONSerialization.data(withJSONObject: payload),
                  let payloadJson = String(data: payloadData, encoding: .utf8) else { return }
            let script = "window.vicecutAdoptPath && window.vicecutAdoptPath(" + payloadJson + ")"
            DispatchQueue.main.async {
                self.webView.evaluateJavaScript(script, completionHandler: nil)
            }
        }.resume()
    }

    func launchServer() throws -> URL {
        note("avvio")
        guard let python = findPython() else {
            throw LaunchError(message: "Python 3 non è installato. Mac: xcode-select --install oppure brew install python. Windows: python.org e py -3. Linux: sudo apt install python3.")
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
        for extra in bundledToolDirs(runtime: runtime) + ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"] where !parts.contains(extra) {
            parts.insert(extra, at: 0)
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
    let fontsSource = resources.appendingPathComponent("fonts", isDirectory: true)
    if FileManager.default.fileExists(atPath: fontsSource.path) {
        let fontsDest = runtime.appendingPathComponent("fonts", isDirectory: true)
        try FileManager.default.createDirectory(at: fontsDest, withIntermediateDirectories: true)
        if let items = try? FileManager.default.contentsOfDirectory(at: fontsSource, includingPropertiesForKeys: nil) {
            for item in items {
                try copyNewer(
                    item,
                    fontsDest.appendingPathComponent(item.lastPathComponent),
                    required: false
                )
            }
        }
    }
    let vendorSource = resources.appendingPathComponent("vendor", isDirectory: true)
    if FileManager.default.fileExists(atPath: vendorSource.path) {
        let vendorDest = runtime.appendingPathComponent("vendor", isDirectory: true)
        try copyVendorTree(vendorSource, vendorDest)
    }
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

func bundledPythonCandidates() -> [String] {
    var roots: [String] = []
    if let resources = Bundle.main.resourceURL?.path {
        roots.append(resources)
    }
    if let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first {
        roots.append(support.appendingPathComponent("ViceCut/runtime").path)
    }
    let machine = utsMachine()
    let keys = machine == "arm64" || machine == "aarch64"
        ? ["macos-arm64", "macos-x64"]
        : ["macos-x64", "macos-arm64"]
    var out: [String] = []
    for root in roots {
        out.append((root as NSString).appendingPathComponent("vendor/python/bin/python3"))
        for key in keys {
            out.append((root as NSString).appendingPathComponent("vendor/python/\(key)/python/bin/python3"))
        }
    }
    return out
}

func bundledToolDirs(runtime: String) -> [String] {
    let machine = utsMachine()
    let keys = machine == "arm64" || machine == "aarch64"
        ? ["macos-arm64", "macos-x64"]
        : ["macos-x64", "macos-arm64"]
    var dirs = [
        (runtime as NSString).appendingPathComponent("vendor/ffmpeg"),
    ]
    for key in keys {
        dirs.append((runtime as NSString).appendingPathComponent("vendor/ffmpeg/\(key)"))
    }
    if let resources = Bundle.main.resourceURL?.path {
        dirs.append((resources as NSString).appendingPathComponent("vendor/ffmpeg"))
        for key in keys {
            dirs.append((resources as NSString).appendingPathComponent("vendor/ffmpeg/\(key)"))
        }
    }
    return dirs.filter { FileManager.default.fileExists(atPath: $0) }
}

func utsMachine() -> String {
    var info = utsname()
    uname(&info)
    return withUnsafePointer(to: &info.machine) {
        $0.withMemoryRebound(to: CChar.self, capacity: 1) {
            String(cString: $0)
        }
    }
}

func copyVendorTree(_ source: URL, _ dest: URL) throws {
    let fm = FileManager.default
    try fm.createDirectory(at: dest, withIntermediateDirectories: true)
    guard let enumerator = fm.enumerator(at: source, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles]) else {
        return
    }
    for case let item as URL in enumerator {
        let relative = item.path.replacingOccurrences(of: source.path + "/", with: "")
        let target = dest.appendingPathComponent(relative)
        var isDir: ObjCBool = false
        if fm.fileExists(atPath: item.path, isDirectory: &isDir), isDir.boolValue {
            try fm.createDirectory(at: target, withIntermediateDirectories: true)
            continue
        }
        try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
        try copyNewer(item, target, required: false)
        if fm.isExecutableFile(atPath: item.path) {
            try? fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: target.path)
        }
    }
}

func findPython() -> String? {
    var candidates = bundledPythonCandidates()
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
