import AVFoundation
import XCTest
@testable import Tracks

final class TranspositionTests: XCTestCase {
    private func tone(_ name: String, channels: AVAudioChannelCount, role: Role) throws -> Stem {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: folder) }
        let url = folder.appendingPathComponent(name)
        let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: channels)!
        do {
            var settings = format.settings
            settings[AVLinearPCMIsNonInterleaved] = false
            let file = try AVAudioFile(forWriting: url, settings: settings)
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 48000)!
            buffer.frameLength = 48000
            for channel in 0..<Int(channels) {
                let data = buffer.floatChannelData![channel]
                data.update(repeating: 0, count: 48000)
                for i in 6000..<48000 {
                    data[i] = 0.2 * Float(sin(2 * .pi * 440 * Double(i) / 48000))
                }
            }
            try file.write(from: buffer)
        }
        return Stem(source: try ImportedFile(url), role: role)
    }

    func testPitchChangesOnlyMusicAndPreservesTiming() async throws {
        let cue = try tone("Guide.wav", channels: 1, role: .cue)
        let music = try tone("Keys.wav", channels: 2, role: .music)
        let original = try Data(contentsOf: music.url)
        for shift in [5, -5] {
            let result = try await Transposition.render(stems: [cue, music], semitones: shift)
            defer { result.cleanup() }
            XCTAssertEqual(result.urls.first, cue.url)
            let url = try XCTUnwrap(result.urls.last)
            XCTAssertEqual(url.lastPathComponent, "Keys.wav")
            let file = try AVAudioFile(forReading: url)
            XCTAssertEqual(file.length, 48000)
            XCTAssertEqual(file.processingFormat.sampleRate, 48000)
            XCTAssertEqual(file.processingFormat.channelCount, 2)
            let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 48000)!
            try file.read(into: buffer)
            guard buffer.frameLength == 48000 else { return XCTFail("Incomplete bounce") }
            for channel in 0..<2 {
                let data = buffer.floatChannelData![channel]
                let crossings = (12000..<36000).filter { data[$0] <= 0 && data[$0 + 1] > 0 }
                XCTAssertEqual(Double(crossings.count * 2), 440 * pow(2, Double(shift) / 12), accuracy: 5)
                let onset = try XCTUnwrap((0..<48000).first { abs(data[$0]) > 0.1 })
                XCTAssertEqual(onset, 6000, accuracy: 480)
                XCTAssertTrue((47760..<48000).contains { abs(data[$0]) > 0.05 })
            }
            XCTAssertNotEqual(url, music.url)
            XCTAssertEqual(try Data(contentsOf: music.url), original)
        }
    }
}
