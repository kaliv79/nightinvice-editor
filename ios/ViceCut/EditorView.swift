import SwiftUI
import WebKit

struct EditorView: View {
    @StateObject private var model = EditorModel()

    var body: some View {
        ZStack {
            Color(red: 0.055, green: 0.063, blue: 0.078).ignoresSafeArea()
            if let url = model.url {
                EditorWebView(url: url)
                    .ignoresSafeArea()
            } else if let message = model.message {
                Text(message)
                    .font(.body)
                    .foregroundStyle(Color(red: 0.95, green: 0.94, blue: 0.90))
                    .multilineTextAlignment(.center)
                    .padding(24)
            }
        }
    }
}

final class EditorModel: ObservableObject {
    @Published var url: URL?
    @Published var message: String?
    private var server: LocalServer?

    init() {
        do {
            let server = try LocalServer()
            self.server = server
            url = server.url
        } catch {
            message = (error as? LocalizedError)?.errorDescription ?? "ViceCut non si è avviato."
        }
    }

    deinit {
        server?.stop()
    }
}

struct EditorWebView: UIViewRepresentable {
    let url: URL

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        let web = WKWebView(frame: .zero, configuration: config)
        web.isOpaque = false
        web.backgroundColor = UIColor(red: 0.055, green: 0.063, blue: 0.078, alpha: 1)
        web.scrollView.backgroundColor = web.backgroundColor
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.load(URLRequest(url: url))
        return web
    }

    func updateUIView(_ webView: WKWebView, context: Context) {}
}
