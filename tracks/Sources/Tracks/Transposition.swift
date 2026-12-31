import AVFoundation

/// Render only verified music to disposable files, leaving cue and original audio untouched.
struct Transposition {
    let urls: [URL]
    let folder: URL?
    // Keep the imported files alive while the caller reloads unchanged cue URLs.
    private let originals: [Stem]

    func cleanup() {
        if let folder { try? FileManager.default.removeItem(at: folder) }
    }

    static func render(stems: [Stem], semitones: Int) async throws -> Transposition {
        try Task.checkCancellation()
        guard (-12...12).contains(semitones) else { throw SetError("Choose a key within one octave.") }
        guard semitones != 0 else { return Transposition(urls: stems.map(\.url), folder: nil, originals: stems) }
        guard !stems.contains(where: { $0.role == .unassigned }) else { throw RoutingError.unassigned }
        guard stems.contains(where: { $0.role == .music }) else { throw RoutingError.noMusic }
        let manager = FileManager.default
        let folder = manager.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try manager.createDirectory(at: folder, withIntermediateDirectories: false)
        do {
            var urls = stems.map(\.url)
            for i in stems.indices where stems[i].role == .music {
                try Task.checkCancellation()
                let directory = folder.appendingPathComponent(String(i))
                try manager.createDirectory(at: directory, withIntermediateDirectories: false)
                let destination = directory.appendingPathComponent(stems[i].url.lastPathComponent)
                try bounce(stems[i].url, to: destination, semitones: semitones)
                urls[i] = destination
            }
            try Task.checkCancellation()
            return Transposition(urls: urls, folder: folder, originals: stems)
        } catch {
            try? manager.removeItem(at: folder)
            throw error
        }
    }

    private static func bounce(_ source: URL, to destination: URL, semitones: Int) throws {
        let file = try AVAudioFile(forReading: source)
        let format = file.processingFormat
        let engine = AVAudioEngine()
        let player = AVAudioPlayerNode()
        let pitch = AVAudioUnitTimePitch()
        pitch.pitch = Float(semitones * 100)
        let capacity: AVAudioFrameCount = 4096
        engine.attach(player)
        engine.attach(pitch)
        engine.connect(player, to: pitch, format: format)
        engine.connect(pitch, to: engine.mainMixerNode, format: format)
        try engine.enableManualRenderingMode(.offline, format: format, maximumFrameCount: capacity)
        guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else {
            throw RoutingError.changed
        }
        let output = try AVAudioFile(forWriting: destination, settings: file.fileFormat.settings)
        player.scheduleFile(file, at: nil)
        try engine.start()
        defer { engine.stop() }
        player.play()
        // Discard any algorithmic delay without changing the original song or cue duration.
        var skip = AVAudioFramePosition((pitch.auAudioUnit.latency * format.sampleRate).rounded())
        var remaining = file.length
        while remaining > 0 {
            try Task.checkCancellation()
            let count = AVAudioFrameCount(min(skip > 0 ? skip : remaining, AVAudioFramePosition(capacity)))
            guard try engine.renderOffline(count, to: buffer) == .success, buffer.frameLength == count else {
                throw SetError("Could not render the new key.")
            }
            if skip > 0 {
                skip -= AVAudioFramePosition(count)
            } else {
                try output.write(from: buffer)
                remaining -= AVAudioFramePosition(count)
            }
        }
    }
}
