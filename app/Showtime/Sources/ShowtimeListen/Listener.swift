import AVFoundation
import Foundation
import Speech

/// Listens to this Mac's input (the input chosen in AudioInputs, or the system's default input
/// device) and turns speech into text on the device. Nothing is sent off the Mac:
/// requiresOnDeviceRecognition is set, and listening stops with an error if the Mac cannot
/// recognize on the device.
///
/// The call names come in as hints (contextualStrings), so "Pulpit" or "Watch Discuss" are
/// heard as those words. A pause of PAUSE seconds ends a line: the line goes to the page as
/// final, and a new recognition starts, so no single recognition runs long.
///
/// Lines go to onLine as (text, final), and whether it is listening (with any error to show) to
/// onState. SHOWTIME.app passes them to the Service Panel; another app can link this library
/// (the ShowtimeListen product) and use them however it likes. The Listener stores nothing.
///
/// echoCancellation turns on the system's voice processing on the input, with other audio ducked
/// as little as possible, for an app that speaks while it listens and must not hear itself. It is
/// off by default, and stays off for a mixer feed. With it on, the system's default input is used. Set it before start(), or call
/// restartIfListening() after changing it.
@MainActor
public final class Listener {
    public static let shared = Listener()
    /// The app's name, used in the messages sent to onState.
    public let name: String
    public var hints: [String] = [] { didSet { request?.contextualStrings = hints } }
    public var echoCancellation: Bool
    public var onLine: (@MainActor (_ text: String, _ final: Bool) -> Void)?
    public var onState: (@MainActor (_ listening: Bool, _ error: String?) -> Void)?

    public init(name: String = "SHOWTIME", echoCancellation: Bool = false) {
        self.name = name
        self.echoCancellation = echoCancellation
    }

    private static let pause: TimeInterval = 1.2
    public static let channelKey = "listenChannel"

    /// One channel, or every channel averaged, as a mono buffer.
    public nonisolated static func downmix(_ buffer: AVAudioPCMBuffer, to mono: AVAudioFormat, channel: Int) -> AVAudioPCMBuffer? {
        guard let src = buffer.floatChannelData, let out = AVAudioPCMBuffer(pcmFormat: mono, frameCapacity: buffer.frameLength), let dst = out.floatChannelData?[0] else { return nil }
        let frames = Int(buffer.frameLength), count = Int(buffer.format.channelCount)
        out.frameLength = buffer.frameLength
        if channel >= 1 && channel <= count {
            if buffer.stride == 1 {
                dst.update(from: src[channel - 1], count: frames)
            } else {
                for f in 0..<frames { dst[f] = src[channel - 1][f * buffer.stride] }
            }
        } else {
            for f in 0..<frames {
                var sum: Float = 0
                for c in 0..<count { sum += src[c][f * buffer.stride] }
                dst[f] = sum / Float(count)
            }
        }
        return out
    }
    private var engine = AVAudioEngine()
    private var recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var lastText = ""
    private var generation = 0   // which recognition is current; a cancelled one's late callbacks are ignored
    private var quiet: Timer?
    private var startedAt = Date()
    private var failures = 0     // recognitions in a row that failed within a few seconds of starting
    private static let failuresMost = 6
    public private(set) var listening = false

    public func start() {
        guard !listening else { return }
        // Stop or a newer start invalidates either outstanding permission prompt.
        generation += 1
        let mine = generation
        SFSpeechRecognizer.requestAuthorization { status in
            Task { @MainActor in
                guard self.generation == mine else { return }
                guard status == .authorized else { return self.tell(false, "Speech recognition is not allowed. Allow \(self.name) in System Settings > Privacy & Security > Speech Recognition.") }
                AVCaptureDevice.requestAccess(for: .audio) { granted in
                    Task { @MainActor in
                        guard self.generation == mine else { return }
                        guard granted else { return self.tell(false, "The microphone is not allowed. Allow \(self.name) in System Settings > Privacy & Security > Microphone.") }
                        self.begin()
                    }
                }
            }
        }
    }

    /// After the input or channel changes in the menu: listen again from it.
    public func restartIfListening() {
        guard listening else { return }
        stop()
        start()
    }

    public func stop() {
        listening = false
        generation += 1
        quiet?.invalidate()
        finishLine()
        task?.cancel(); task = nil
        request = nil
        if engine.isRunning { engine.stop(); engine.inputNode.removeTap(onBus: 0) }
        tell(false, nil)
    }

    private func begin() {
        guard let recognizer, recognizer.isAvailable else { return tell(false, "Speech recognition is not available on this Mac right now.") }
        guard recognizer.supportsOnDeviceRecognition else { return tell(false, "This Mac cannot recognize English speech on the device, and \(name) sends no audio off it. Download the dictation language in System Settings > Keyboard > Dictation.") }
        // A fresh engine each time, so choosing "System default input" after another device really
        // goes back to the default: a reused engine stays bound to the last device it was given.
        if engine.isRunning { engine.stop(); engine.inputNode.removeTap(onBus: 0) }
        engine = AVAudioEngine()
        let input = engine.inputNode
        if echoCancellation {
            // Voice processing first: it swaps the input's audio unit, so a device set before it is lost.
            do {
                try input.setVoiceProcessingEnabled(true)
            } catch {
                return tell(false, "Echo cancellation could not start: \(error.localizedDescription)")
            }
            input.voiceProcessingOtherAudioDuckingConfiguration = AVAudioVoiceProcessingOtherAudioDuckingConfiguration(enableAdvancedDucking: false, duckingLevel: .min)
            _ = engine.mainMixerNode   // voice processing needs the output side of the graph to exist
        }
        // With voice processing the system's default input is used: macOS does not reliably let the
        // voice processing unit be pointed at another device.
        if !echoCancellation, let chosen = AudioInputs.chosen() {
            guard let unit = input.audioUnit, AudioInputs.use(chosen, on: unit) else { return tell(false, "\(name) could not listen to \(chosen.name). Pick another input in the menu bar.") }
        }
        let format = input.outputFormat(forBus: 0)
        guard format.channelCount > 0, format.sampleRate > 0, let mono = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: format.sampleRate, channels: 1, interleaved: false) else {
            return tell(false, "The input has no audio channels.")
        }
        // 0: every channel mixed, else that channel (1-based). With voice processing the first
        // channel carries the cleaned voice, so it is the one heard.
        let channel = echoCancellation ? 1 : UserDefaults.standard.integer(forKey: Listener.channelKey)
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            // The audio thread. A mixer sends many channels; the recognizer wants one.
            guard let down = Listener.downmix(buffer, to: mono, channel: channel) else { return }
            Task { @MainActor in self?.request?.append(down) }
        }
        do {
            engine.prepare()
            try engine.start()
        } catch {
            return tell(false, "The microphone could not start: \(error.localizedDescription)")
        }
        listening = true
        newRecognition()
        tell(true, nil)
    }

    private func newRecognition() {
        guard listening, let recognizer else { return }
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = true
        request.contextualStrings = hints
        request.addsPunctuation = true
        self.request = request
        lastText = ""
        generation += 1
        let mine = generation
        startedAt = Date()
        task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            Task { @MainActor in
                guard let self, mine == self.generation else { return }
                if let result {
                    let text = result.bestTranscription.formattedString
                    if !text.isEmpty && text != self.lastText {
                        self.lastText = text
                        self.send(text, final: false)
                        self.quiet?.invalidate()
                        self.quiet = Timer.scheduledTimer(withTimeInterval: Listener.pause, repeats: false) { _ in
                            Task { @MainActor in self.nextLine() }
                        }
                    }
                    if result.isFinal { self.nextLine() }
                } else if error != nil, self.listening {
                    // A recognition that ends with an error (a long silence, say) is replaced. One that
                    // fails as soon as it starts is retried more slowly each time, and after a few
                    // listening stops, so a recognizer that cannot run never spins the app.
                    if Date().timeIntervalSince(self.startedAt) > 5 { self.failures = 0 }
                    self.failures += 1
                    if self.failures > Listener.failuresMost {
                        self.failures = 0
                        self.stop()
                        self.tell(false, "Speech recognition keeps failing, so listening stopped. Press Listen to try again.")
                        return
                    }
                    if self.failures == 1 { self.nextLine(); return }
                    self.quiet?.invalidate()
                    self.quiet = Timer.scheduledTimer(withTimeInterval: Double(min(self.failures, 5)), repeats: false) { _ in
                        Task { @MainActor in if mine == self.generation && self.listening { self.nextLine() } }
                    }
                }
            }
        }
    }

    /// The pause ended the line: send it as final and start a new recognition.
    private func nextLine() {
        quiet?.invalidate()
        finishLine()
        task?.cancel(); task = nil
        request?.endAudio()
        request = nil
        newRecognition()
    }

    private func finishLine() {
        let text = lastText.trimmingCharacters(in: .whitespaces)
        lastText = ""
        if !text.isEmpty { send(text, final: true) }
    }

    private func send(_ text: String, final: Bool) { onLine?(text, final) }

    /// Sends whether listening is on to onState again, as for a newly loaded page.
    public func announce() { tell(listening, nil) }

    private func tell(_ on: Bool, _ error: String?) { onState?(on, error) }
}
