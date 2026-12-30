import AVFoundation
import Combine

struct SongKey: Equatable {
    static let names = ["C","D♭","D","E♭","E","F","G♭","G","A♭","A","B♭","B"]
    let root: Int
    let minor: Bool
    var name: String { Self.names[root] + (minor ? "m" : "") }

    init?(_ text: String?, shift: Int = 0) {
        guard var value = text?.trimmingCharacters(in: .whitespacesAndNewlines),
              let first = value.first,
              let natural = ["C":0,"D":2,"E":4,"F":5,"G":7,"A":9,"B":11][first.uppercased()] else { return nil }
        value.removeFirst()
        var accidental = 0
        if value.hasPrefix("#") || value.hasPrefix("♯") { accidental = 1; value.removeFirst() }
        if value.hasPrefix("b") || value.hasPrefix("♭") { accidental = -1; value.removeFirst() }
        switch value.trimmingCharacters(in: .whitespaces) {
        case "", "M", "maj", "major": minor = false
        case "m", "min", "minor": minor = true
        default: return nil
        }
        root = (natural + accidental + shift % 12 + 12) % 12
    }
}

@MainActor final class AmbientPad: ObservableObject {
    enum Tone: String, CaseIterable { case warm = "Warm", air = "Air", glass = "Glass" }
    @Published private(set) var key: SongKey?
    @Published private(set) var active = false
    @Published private(set) var transitioning = false
    @Published var level: Float = 0.24 { didSet { engine?.mainMixerNode.outputVolume = level } }
    @Published var tone = Tone.warm { didSet { if active { fade() } } }
    private var engine: AVAudioEngine?
    private var voice: AVAudioPlayerNode?
    private var task: Task<Void, Never>?
    private var observer: AnyCancellable?

    func follow(_ next: SongKey?) {
        guard next != key else { return }
        key = next
        if next == nil { stop() }
        else if active { fade() }
        else if transitioning { stop() }
    }

    func start(silent: Bool) throws {
        guard key != nil, !active, !transitioning else { return }
        if !silent {
            let output = AVAudioEngine()
            _ = output.mainMixerNode
            try output.start()
            engine = output
            output.mainMixerNode.outputVolume = level
            observer = NotificationCenter.default.publisher(for: .AVAudioEngineConfigurationChange, object: output)
                .receive(on: DispatchQueue.main).sink { [weak self] _ in self?.stop() }
        }
        active = true
        fade()
    }

    func stop() {
        task?.cancel()
        observer = nil
        engine?.stop()
        engine = nil
        voice = nil
        active = false
        transitioning = false
    }

    func fadeOut() {
        if transitioning { stop(); return }
        active = false
        fade()
    }

    // An integral number of cycles per four-second buffer keeps the loop continuous.
    static func buffer(_ key: SongKey, _ tone: Tone) -> AVAudioPCMBuffer {
        let count = 192000
        let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 1)!
        let audio = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count))!
        audio.frameLength = audio.frameCapacity
        let data = audio.floatChannelData![0]
        let root = 130.81278265 * pow(2, Double(key.root) / 12)
        let parts: [Double]
        switch tone {
        case .warm: parts = [1, 1.003, 1.5, 2]
        case .air: parts = [1, 2, 2.006, 3]
        case .glass: parts = [1, 1.5, 3, 4]
        }
        for (index, ratio) in parts.enumerated() {
            let step = 2 * Double.pi * (4 * root * ratio).rounded() / Double(count)
            for i in 0..<count {
                let sample = Float(sin(Double(i) * step)) * (0.08 / Float(index + 1))
                data[i] = index == 0 ? sample : data[i] + sample
            }
        }
        return audio
    }

    private func fade() {
        task?.cancel()
        let previous = voice
        let from = previous?.volume ?? 0
        voice = nil
        if let engine, let key, active {
            let next = AVAudioPlayerNode()
            let audio = Self.buffer(key, tone)
            engine.attach(next)
            engine.connect(next, to: engine.mainMixerNode, format: audio.format)
            next.volume = 0
            next.scheduleBuffer(audio, at: nil, options: .loops)
            next.play()
            voice = next
        }
        transitioning = true
        task = Task { [weak self, weak engine] in
            defer {
                if let previous, let engine { previous.stop(); engine.detach(previous) }
            }
            for step in 1...100 {
                do { try await Task.sleep(for: .milliseconds(20)) } catch { return }
                let amount = Float(step) / 100
                previous?.volume = from * (1 - amount)
                self?.voice?.volume = amount
            }
            self?.transitioning = false
            if self?.active == false { self?.stop() }
        }
    }
}
