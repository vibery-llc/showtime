import AVFoundation

enum Demo {
    // Eight bars of original audio at 96 bpm. All four parts start on frame zero.
    static func write(to directory: URL, rate: Double = 44100) throws -> [URL] {
        let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1)!
        let frames = AVAudioFrameCount(rate * 20)
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames)!
        buffer.frameLength = frames
        let samples = buffer.floatChannelData![0]
        let roots = [130.813, 98, 110, 87.307]
        return try ["Keys", "Bass", "Kick", "Click"].enumerated().map { part, name in
            let url = directory.appendingPathComponent(name + ".wav")
            let file = try AVAudioFile(forWriting: url, settings: format.settings)
            for i in 0..<Int(frames) {
                let time = Double(i) / rate
                let beat = Int(time * 1.6)
                let t = time - Double(beat) * 0.625
                let chord = beat / 4 % 4
                let phase = 2 * Double.pi * roots[chord] * t
                let value: Double
                switch part {
                case 0:
                    let ratio = [2, chord == 2 ? 2.3784 : 2.5198, 3, 4][beat % 4]
                    value = sin(phase * ratio) * (1 - exp(-80*t)) * exp(-9*t)
                case 1:
                    value = sin(phase / 2) * (1 - exp(-90*t)) * exp(-8*t)
                case 2:
                    value = sin(330*t + 8*(1 - exp(-60*t))) * exp(-16*t)
                default:
                    value = sin((beat % 4 == 0 ? 8800 : 6600)*t) * exp(-100*t) * 0.45
                }
                samples[i] = Float(0.14 * value)
            }
            try file.write(from: buffer)
            return url
        }
    }
}
