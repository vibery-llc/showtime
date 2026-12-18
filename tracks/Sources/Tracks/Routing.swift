import AVFoundation

enum Role: String, CaseIterable {
    case unassigned = "Assign…"
    case music = "Music"
    case cue = "Cue"

    // Never infer Music. Treat even ambiguous cue-like names conservatively.
    // Whole words only, so "Rescue_Bass" stays unassigned while "02_COUNT-IN" is a cue.
    static func initial(_ name: String) -> Role {
        let words = name.lowercased().split(whereSeparator: { !$0.isLetter }).map(String.init)
        let cue: Set = ["click", "clicks", "guide", "guides", "cue", "cues", "countin", "metronome", "split", "splits"]
        let pairs = zip(words, words.dropFirst()).map { $0 + $1 }
        return (words + pairs).contains(where: cue.contains) ? .cue : .unassigned
    }
}

enum OutputMode: String, CaseIterable {
    case stereo = "Stereo music"
    case usb = "USB multichannel"
    case split = "Split mono · offline"
}

enum RoutingError: LocalizedError {
    case unassigned, offline, noMusic, incompatible, changed, noCue
    var errorDescription: String? {
        switch self {
        case .unassigned: return "Assign every stem to Music or Cue before continuing."
        case .offline: return "Hardware playback is disabled in offline mode."
        case .noMusic: return "Assign at least one music stem."
        case .incompatible: return "Split requires matching sample rates and frame counts. Export one common range."
        case .changed: return "A source changed or could not be read. Reopen the stems."
        case .noCue: return "Assign at least one cue stem for split mono."
        }
    }
}

struct SplitReport {
    let duration: Double
    var music: Float = 0
    var cue: Float = 0

    var summary: String {
        func peak(_ x: Float) -> String {
            x == 0 ? "silent" : String(format: "%.1f dBFS", 20 * log10(x))
        }
        return String(format: "%.2f s", duration) + "   •   L Music " + peak(music) +
            "   •   R Cue " + peak(cue) + (max(music, cue) >= 1 ? "   •   Reduce gain" : "")
    }
}

// No output node or device in this path. Each frame has exactly one destination per stem.
struct SplitRender {
    let stems: [Stem]

    func run(to destination: URL? = nil) throws -> SplitReport {
        guard let destination else { return try render(to: nil) }
        let manager = FileManager.default
        let folder = manager.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try manager.createDirectory(at: folder, withIntermediateDirectories: false)
        defer { try? manager.removeItem(at: folder) }
        let temp = folder.appendingPathComponent("Split.wav")
        let report = try render(to: temp)
        try Task.checkCancellation()
        // copyItem refuses existing files, including any of the source stems.
        try manager.copyItem(at: temp, to: destination)
        return report
    }

    private func render(to destination: URL?) throws -> SplitReport {
        guard !stems.contains(where: { $0.role == .unassigned }) else { throw RoutingError.unassigned }
        guard stems.contains(where: { $0.role == .music }) else { throw RoutingError.noMusic }
        guard stems.contains(where: { $0.role == .cue }) else { throw RoutingError.noCue }
        let inputs = try stems.map { try AVAudioFile(forReading: $0.url) }
        let rate = inputs[0].processingFormat.sampleRate
        let length = inputs[0].length
        guard length > 0, inputs.allSatisfy({
            $0.length == length && $0.processingFormat.sampleRate == rate &&
                (1...2).contains($0.processingFormat.channelCount)
        }) else { throw RoutingError.incompatible }
        let capacity: AVAudioFrameCount = 8192
        let buffers = try inputs.map { file in
            guard let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: capacity)
            else { throw RoutingError.incompatible }
            return buffer
        }
        guard let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 2),
              let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity)
        else { throw RoutingError.incompatible }
        var report = SplitReport(duration: Double(length) / rate)
        let file = try destination.map { try AVAudioFile(forWriting: $0, settings: format.settings) }
        let soloing = stems.contains(where: \.solo)   // offline check: any solo isolates it
        var remaining = length
        while remaining > 0 {
            try Task.checkCancellation()
            let count = min(Int(remaining), Int(capacity))
            output.frameLength = AVAudioFrameCount(count)
            let channels = output.floatChannelData!
            for channel in 0...1 { channels[channel].update(repeating: 0, count: count) }
            for (i, stem) in stems.enumerated() {
                let gain = stem.gain(soloing: soloing)
                if gain == 0 { continue }
                let buffer = buffers[i]
                try inputs[i].read(into: buffer, frameCount: output.frameLength)
                guard buffer.frameLength == output.frameLength else { throw RoutingError.changed }
                let left = buffer.floatChannelData![0]
                let right = buffer.format.channelCount == 2 ? buffer.floatChannelData![1] : left
                let target = channels[stem.role == .music ? 0 : 1]
                for frame in 0..<count {
                    target[frame] += (left[frame] + right[frame]) * 0.5 * gain
                }
            }
            for i in 0..<count {
                guard channels[0][i].isFinite, channels[1][i].isFinite else { throw RoutingError.changed }
                report.music = max(report.music, abs(channels[0][i]))
                report.cue = max(report.cue, abs(channels[1][i]))
            }
            try file?.write(from: output)
            remaining -= Int64(count)
        }
        return report
    }
}
