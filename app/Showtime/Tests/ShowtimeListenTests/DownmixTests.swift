import AVFoundation
import XCTest
@testable import ShowtimeListen

/// Listener.downmix turns a mixer's many channels into the one the recognizer wants.
final class DownmixTests: XCTestCase {
    private func buffer(_ channels: [[Float]]) -> AVAudioPCMBuffer {
        // More than two channels needs a layout, or AVAudioFormat returns nil.
        let layout = AVAudioChannelLayout(layoutTag: kAudioChannelLayoutTag_DiscreteInOrder | AudioChannelLayoutTag(channels.count))!
        let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48_000, interleaved: false, channelLayout: layout)
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(channels[0].count))!
        buffer.frameLength = AVAudioFrameCount(channels[0].count)
        for (c, samples) in channels.enumerated() {
            for (f, value) in samples.enumerated() { buffer.floatChannelData![c][f] = value }
        }
        return buffer
    }
    private let mono = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48_000, channels: 1, interleaved: false)!
    private func samples(_ b: AVAudioPCMBuffer) -> [Float] { (0..<Int(b.frameLength)).map { b.floatChannelData![0][$0] } }

    func testInterleavedStereoUsesFrameStride() {
        let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48_000, channels: 2, interleaved: true)!
        let input = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 2)!
        input.frameLength = 2
        for (i, sample) in [Float(1), 10, 2, 20].enumerated() { input.floatChannelData![0][i] = sample }
        XCTAssertEqual(samples(Listener.downmix(input, to: mono, channel: 1)!), [1, 2])
        XCTAssertEqual(samples(Listener.downmix(input, to: mono, channel: 0)!), [5.5, 11])
    }

    func testChannelZeroAveragesEveryChannel() {
        let out = Listener.downmix(buffer([[1, 0, 0.5], [0, 1, 0.5]]), to: mono, channel: 0)!
        XCTAssertEqual(samples(out), [0.5, 0.5, 0.5])
    }

    func testAChannelNumberPicksThatChannel() {
        let out = Listener.downmix(buffer([[1, 1], [0.25, 0.75], [0, 0]]), to: mono, channel: 2)!
        XCTAssertEqual(samples(out), [0.25, 0.75])
    }

    func testAChannelPastTheLastAveragesEveryChannel() {
        let out = Listener.downmix(buffer([[1, 0], [0, 1]]), to: mono, channel: 5)!
        XCTAssertEqual(samples(out), [0.5, 0.5])
    }

    func testANewListenerHasEchoCancellationOffAndIsNotListening() async {
        await MainActor.run {
            let listener = Listener(name: "Test")
            XCTAssertFalse(listener.echoCancellation)
            XCTAssertFalse(listener.listening)
            XCTAssertEqual(Listener.shared.name, "SHOWTIME")
        }
    }
}
