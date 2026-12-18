import Foundation
import Speech
import AppKit

struct Cue {
    var start: Double
    var end: Double
    var words: [String]
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

let arguments = CommandLine.arguments
if arguments.count < 2 {
    fputs("Manca il file audio.\n", stderr)
    exit(2)
}

let file = URL(fileURLWithPath: arguments[1])
let localeId = arguments.count > 2 ? arguments[2] : "it-IT"
let outputPath = arguments.count > 3 ? arguments[3] : ""
guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: localeId)), recognizer.isAvailable else {
    fputs("Riconoscimento vocale non disponibile.\n", stderr)
    exit(1)
}

var done = false
var failed = false

func report(_ message: String) {
    fputs(message + "\n", stderr)
    if !outputPath.isEmpty {
        try? message.write(toFile: outputPath + ".err", atomically: true, encoding: .utf8)
    }
}

func finish(_ cues: [Cue]) {
    let payload: [[String: Any]] = cues.map { cue in
        [
            "start": cue.start,
            "end": max(cue.end, cue.start + 0.2),
            "text": cue.words.joined(separator: " "),
        ]
    }
    if let data = try? JSONSerialization.data(withJSONObject: payload) {
        if !outputPath.isEmpty {
            try? data.write(to: URL(fileURLWithPath: outputPath))
        }
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
    }
    done = true
}

func transcribe() {
    let request = SFSpeechURLRecognitionRequest(url: file)
    request.shouldReportPartialResults = false
    if !recognizer.supportsOnDeviceRecognition {
        report("Questo Mac non trascrive in locale per l'italiano. Attiva il riconoscimento vocale sul dispositivo.")
        failed = true
        done = true
        return
    }
    request.requiresOnDeviceRecognition = true
    recognizer.recognitionTask(with: request) { result, error in
        if let error = error {
            report(error.localizedDescription)
            failed = true
            done = true
            return
        }
        guard let result = result, result.isFinal else { return }
        var cues: [Cue] = []
        var current: Cue?
        for segment in result.bestTranscription.segments {
            let word = segment.substring.trimmingCharacters(in: .whitespacesAndNewlines)
            if word.isEmpty { continue }
            let start = segment.timestamp
            let end = segment.timestamp + max(0.15, segment.duration)
            let gap = current == nil ? 0 : start - (current?.end ?? start)
            let crowded = (current?.words.count ?? 0) >= 7
            let long = current != nil && end - (current?.start ?? end) > 4.0
            if current == nil || gap > 0.55 || crowded || long {
                if let cue = current { cues.append(cue) }
                current = Cue(start: start, end: end, words: [word])
            } else {
                current?.words.append(word)
                current?.end = end
            }
        }
        if let cue = current { cues.append(cue) }
        finish(cues)
    }
}

SFSpeechRecognizer.requestAuthorization { status in
    if status != .authorized {
        report("Autorizza il riconoscimento vocale per ViceCut in Impostazioni di Sistema, Privacy e sicurezza, Riconoscimento vocale.")
        failed = true
        done = true
        return
    }
    transcribe()
}

let deadline = Date().addingTimeInterval(90)
while !done && Date() < deadline {
    RunLoop.current.run(mode: .default, before: Date(timeIntervalSinceNow: 0.2))
}
if !done {
    report("Il riconoscimento vocale non ha risposto.")
    exit(1)
}
exit(failed ? 1 : 0)
