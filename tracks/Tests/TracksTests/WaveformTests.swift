import XCTest
import AVFoundation
@testable import Tracks

final class WaveformTests: XCTestCase {
    func testRightChannelPeakAndSilentTailUseSharedSongTime() async throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString+".wav")
        defer { try? FileManager.default.removeItem(at: url) }
        let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 48000)!
        buffer.frameLength = 48000
        for c in 0..<2 { buffer.floatChannelData![c].update(repeating: 0, count: 48000) }
        buffer.floatChannelData![1][30000] = -0.75
        try AVAudioFile(forWriting: url, settings: format.settings).write(from: buffer)
        let stem = Stem(source: try ImportedFile(url), role: .music)
        let peaks = try await Waveform.read(stem, duration: 2, bins: 4)
        XCTAssertEqual(peaks, [0, 0.75, 0, 0])
    }
}
