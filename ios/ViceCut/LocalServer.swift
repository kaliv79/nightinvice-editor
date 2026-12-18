import Darwin
import Foundation

enum ServerError: LocalizedError {
    case socket
    case page

    var errorDescription: String? {
        switch self {
        case .socket:
            return "ViceCut non riesce ad aprire la pagina sul telefono."
        case .page:
            return "ViceCut non trova la pagina dell'editor."
        }
    }
}

final class LocalServer {
    let url: URL
    private var listenFD: Int32 = -1
    private let html: Data
    private let queue = DispatchQueue(label: "vicecut.http", qos: .userInitiated, attributes: .concurrent)

    init() throws {
        guard let page = Bundle.main.url(forResource: "index", withExtension: "html") else {
            throw ServerError.page
        }
        html = try Data(contentsOf: page)
        signal(SIGPIPE, SIG_IGN)

        let fd = socket(AF_INET, SOCK_STREAM, 0)
        if fd < 0 { throw ServerError.socket }
        listenFD = fd
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))

        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = 0
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        let bound = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        if bound != 0 || listen(fd, 16) != 0 {
            close(fd)
            listenFD = -1
            throw ServerError.socket
        }

        var actual = sockaddr_in()
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        let named = withUnsafeMutablePointer(to: &actual) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                getsockname(fd, $0, &length)
            }
        }
        if named != 0 {
            close(fd)
            listenFD = -1
            throw ServerError.socket
        }
        let port = Int(UInt16(bigEndian: actual.sin_port))
        guard let ready = URL(string: "http://127.0.0.1:\(port)/") else {
            throw ServerError.socket
        }
        url = ready
        queue.async { [weak self] in
            self?.acceptLoop()
        }
    }

    func stop() {
        let fd = listenFD
        listenFD = -1
        if fd >= 0 { close(fd) }
    }

    private func acceptLoop() {
        while listenFD >= 0 {
            let client = accept(listenFD, nil, nil)
            if client < 0 { break }
            var yes: Int32 = 1
            setsockopt(client, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout<Int32>.size))
            var timeout = timeval(tv_sec: 20, tv_usec: 0)
            setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
            setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
            queue.async { [weak self] in
                self?.serve(client)
                close(client)
            }
        }
    }

    private func serve(_ fd: Int32) {
        guard let (head, already) = readHead(fd) else { return }
        let lines = head.split(separator: "\r\n", omittingEmptySubsequences: false)
        guard let request = lines.first else { return }
        let parts = request.split(separator: " ")
        guard parts.count >= 2 else { return }
        let method = String(parts[0])
        let path = String(parts[1].split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)[0])
        var length = 0
        for line in lines where line.lowercased().hasPrefix("content-length:") {
            let raw = line.split(separator: ":", maxSplits: 1).last ?? ""
            length = Int(raw.trimmingCharacters(in: .whitespaces)) ?? 0
        }
        let pending = max(0, length - already)
        if pending > 0 { discard(fd, pending) }
        writeAll(fd, reply(method: method, path: path))
    }

    private func readHead(_ fd: Int32) -> (String, Int)? {
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        let marker = Data("\r\n\r\n".utf8)
        while data.count < 65_536 {
            if let range = data.range(of: marker) {
                let header = data.subdata(in: 0..<range.upperBound)
                guard let text = String(data: header, encoding: .utf8) else { return nil }
                return (text, data.count - range.upperBound)
            }
            let count = read(fd, &buffer, buffer.count)
            if count <= 0 { return nil }
            data.append(buffer, count: count)
        }
        return nil
    }

    private func discard(_ fd: Int32, _ count: Int) {
        var left = min(count, 8_000_000)
        var buffer = [UInt8](repeating: 0, count: 8192)
        while left > 0 {
            let count = read(fd, &buffer, min(buffer.count, left))
            if count <= 0 { return }
            left -= count
        }
    }

    private func reply(method: String, path: String) -> Data {
        if method == "GET" && (path == "/" || path == "/index.html") {
            return http(200, "OK", "text/html; charset=utf-8", html)
        }
        if method == "GET" && path == "/api/defaults" {
            return json(200, "OK", [
                "platform": "ios",
                "logo": false,
                "music": false,
                "deviceNote": "Su iPhone puoi montare e vedere l'anteprima. L'export MP4, lo stabilizzatore, i sottotitoli automatici, l'XML per Premiere o DaVinci e i link dei video si fanno con ViceCut sul Mac.",
            ])
        }
        let blocked = [
            "/api/export": "L'export MP4 si fa con ViceCut sul Mac. Su iPhone restano il montaggio e l'anteprima.",
            "/api/transcribe": "I sottotitoli automatici si fanno con ViceCut sul Mac.",
            "/api/transcribe/whisper": "Whisper locale si usa con ViceCut sul Mac.",
            "/api/xml": "L'XML per Premiere e DaVinci si fa con ViceCut sul Mac.",
            "/api/otio": "L'OTIO si esporta con ViceCut sul Mac.",
            "/api/edl": "L'EDL si esporta con ViceCut sul Mac.",
            "/api/xml/import": "Aprire un XML si fa con ViceCut sul Mac.",
            "/api/import": "I link YouTube e Twitch si scaricano con ViceCut sul Mac.",
            "/api/reveal": "La cartella degli export si apre con ViceCut sul Mac.",
        ]
        if method == "POST", let message = blocked[path] {
            return json(400, "Bad Request", ["error": message])
        }
        return http(404, "Not Found", "text/plain; charset=utf-8", Data("Non trovato.\n".utf8))
    }

    private func json(_ code: Int, _ text: String, _ object: [String: Any]) -> Data {
        let body = (try? JSONSerialization.data(withJSONObject: object)) ?? Data("{}".utf8)
        return http(code, text, "application/json; charset=utf-8", body)
    }

    private func http(_ code: Int, _ text: String, _ type: String, _ body: Data) -> Data {
        var data = Data("HTTP/1.1 \(code) \(text)\r\nContent-Type: \(type)\r\nContent-Length: \(body.count)\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n".utf8)
        data.append(body)
        return data
    }

    private func writeAll(_ fd: Int32, _ data: Data) {
        data.withUnsafeBytes { raw in
            guard let base = raw.bindMemory(to: UInt8.self).baseAddress else { return }
            var sent = 0
            while sent < data.count {
                let count = write(fd, base + sent, data.count - sent)
                if count <= 0 { return }
                sent += count
            }
        }
    }
}
