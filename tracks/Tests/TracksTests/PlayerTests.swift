import XCTest
import AVFoundation
@testable import Tracks

final class PlayerTests: XCTestCase {
    @MainActor
    func testAlignedSeekAndMix() async throws {
        let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
        let engine = AVAudioEngine()
        try engine.enableManualRenderingMode(.offline, format: format, maximumFrameCount: 512)
        let player = Player(engine: engine)
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }

        func impulse(_ name: String, _ amplitude: Float) throws -> URL {
            let url = dir.appendingPathComponent(name + ".caf")
            let file = try AVAudioFile(forWriting: url, settings: format.settings)
            let samples = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 1024)!
            samples.frameLength = 1024
            for channel in 0..<2 {
                let data = samples.floatChannelData![channel]
                data.update(repeating: 0, count: 1024)
                data[600] = amplitude
            }
            try file.write(from: samples)
            return url
        }

        try player.load([impulse("A", 0.25), impulse("B", 0.5)])
        player.assign(.music, to: 0)
        player.assign(.music, to: 1)
        XCTAssertThrowsError(try player.load([dir.appendingPathComponent("missing.wav")]))
        XCTAssertEqual(player.stems.map(\.name), ["A", "B"])

        func checkMix(_ expected: Float, line: UInt = #line) throws {
            player.seek(512 / 48000)
            try player.play()
            let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 512)!
            defer { player.stop() }
            let status = try engine.renderOffline(512, to: output)
            XCTAssertEqual(status, .success)
            XCTAssertEqual(output.floatChannelData![0][88], expected, accuracy: 0.001, line: line)
        }
        try checkMix(0.75)
        player.setVolume(1, 0.5)
        try checkMix(0.5)
        player.toggleSolo(0)
        try checkMix(0.25)
        player.toggleMute(0)
        try checkMix(0)
        player.toggleSolo(0)
        try checkMix(0.25)
    }
}

extension PlayerTests {
    @MainActor
    func testReloadKeepsMonoLevel() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let urls = try Demo.write(to: dir)
        let engine = AVAudioEngine()
        let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
        try engine.enableManualRenderingMode(.offline, format: format, maximumFrameCount: 512)
        let player = Player(engine: engine)
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 512)!
        func level() throws -> Float {
            try player.load(urls)
            for i in 0..<3 { player.assign(.music, to: i) }
            try player.play()
            defer { player.stop() }
            var energy: Float = 0
            for _ in 0..<50 {
                let status = try engine.renderOffline(512, to: buffer)
                XCTAssertEqual(status, .success)
                for i in 0..<512 {
                    let value = buffer.floatChannelData![0][i]
                    energy += value * value
                }
            }
            return sqrt(energy / 25600)
        }
        let first = try level()
        XCTAssertGreaterThan(first, 0.01)
        XCTAssertEqual(try level(), first, accuracy: 0.0001)
    }
}
