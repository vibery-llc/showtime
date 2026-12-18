import AVFoundation
import XCTest
@testable import Tracks

final class RoutingTests: XCTestCase {
    // Different impulse positions make even a quiet cross-feed measurable.
    @MainActor
    func testCueNeverReachesMusic() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let stereo = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
        let engine = AVAudioEngine()
        try engine.enableManualRenderingMode(.offline, format: stereo, maximumFrameCount: 4096)
        let player = Player(engine: engine)
        func write(_ name: String, _ impulses: [Int]) throws -> URL {
            let url = dir.appendingPathComponent(name)
            let format = AVAudioFormat(standardFormatWithSampleRate: 48000,
                                       channels: AVAudioChannelCount(impulses.count))!
            let file = try AVAudioFile(forWriting: url, settings: format.settings)
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 4096)!
            buffer.frameLength = 4096
            for (ch, index) in impulses.enumerated() {
                let data = buffer.floatChannelData![ch]
                data.update(repeating: 0, count: 4096)
                data[index] = 0.4
            }
            try file.write(from: buffer)
            return url
        }
        let urls = try [write("Keys.wav", [800, 900]), write("Click.wav", [1200]),
                        write("Guide.aiff", [1400, 1500])]
        try player.load(urls)
        XCTAssertThrowsError(try player.play())
        XCTAssertFalse(engine.isRunning)
        player.assign(.music, to: 1)
        XCTAssertEqual(player.stems.map(\.role), [.unassigned, .cue, .cue])
        player.assign(.music, to: 0)
        func render() throws -> [[Float]] {
            try player.play()
            defer { player.stop() }
            let buffer = AVAudioPCMBuffer(pcmFormat: stereo, frameCapacity: 4096)!
            let status = try engine.renderOffline(4096, to: buffer)
            XCTAssertEqual(status, .success)
            return (0...1).map { Array(UnsafeBufferPointer(start: buffer.floatChannelData![$0], count: 4096)) }
        }
        let main = try render()
        XCTAssertGreaterThan(main[0][800], 0.1)
        XCTAssertGreaterThan(main[1][900], 0.1)
        for channel in main {
            XCTAssertLessThan(channel[1000...].map(abs).max()!, 0.000001, "Click or Guide leaked into music")
        }

        try player.play()
        player.setMode(.split)
        XCTAssertFalse(player.playing)
        XCTAssertFalse(engine.isRunning)
        XCTAssertThrowsError(try player.play())
        XCTAssertThrowsError(try player.load([dir.appendingPathComponent("missing.wav")]))
        XCTAssertEqual(player.mode, .split)
        XCTAssertThrowsError(try player.play())

        let destination = dir.appendingPathComponent("Split.wav")
        let split = SplitRender(stems: player.stems)
        // A DAW may bounce over the same path between checking and saving.
        _ = try split.run()
        try FileManager.default.removeItem(at: urls[0])
        try FileManager.default.copyItem(at: urls[1], to: urls[0])
        let report = try split.run(to: destination)
        XCTAssertEqual(report.music, 0.2, accuracy: 0.00001)
        XCTAssertEqual(report.cue, 0.4, accuracy: 0.00001)
        let file = try AVAudioFile(forReading: destination)
        XCTAssertEqual(file.length, 4096)
        let result = AVAudioPCMBuffer(pcmFormat: stereo, frameCapacity: 4096)!
        try file.read(into: result)
        let samples = result.floatChannelData!
        for i in 0..<4096 {
            let music: Float = [800, 900].contains(i) ? 0.2 : 0
            let cue: Float = i == 1200 ? 0.4 : [1400, 1500].contains(i) ? 0.2 : 0
            XCTAssertEqual(samples[0][i], music, accuracy: 0.000001)
            XCTAssertEqual(samples[1][i], cue, accuracy: 0.000001)
        }
        XCTAssertThrowsError(try split.run(to: destination), "Never overwrite existing files")
        player.toggleSolo(1)
        let solo = try SplitRender(stems: player.stems).run()
        XCTAssertEqual(solo.music, 0)
        XCTAssertEqual(solo.cue, 0.4, accuracy: 0.00001)
        player.setMode(.stereo)
        let resumed = try render()
        XCTAssertEqual(resumed, main)
        player.assign(.cue, to: 0)
        XCTAssertThrowsError(try player.play())
        try player.load(urls)
        XCTAssertThrowsError(try player.play())
        let locked = Player(engine: engine, offlineOnly: true)
        try locked.load(urls)
        locked.assign(.music, to: 0)
        XCTAssertThrowsError(try locked.play())
        XCTAssertFalse(engine.isRunning)
    }

    @MainActor
    func testOfflineDemoAndIncompatibleInputs() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let urls = try Demo.write(to: dir)
        let player = Player(offlineOnly: true)
        try player.load(urls)
        XCTAssertThrowsError(try SplitRender(stems: player.stems).run())
        for i in 0..<3 { player.assign(.music, to: i) }
        player.setMode(.split)
        let report = try SplitRender(stems: player.stems).run()
        XCTAssertEqual(report.duration, 20)
        XCTAssertGreaterThan(report.music, 0)
        XCTAssertGreaterThan(report.cue, 0)
        player.toggleMute(3)
        XCTAssertEqual(try SplitRender(stems: player.stems).run().cue, 0)
        player.toggleMute(3)
        player.setVolume(3, 0.5)
        XCTAssertEqual(try SplitRender(stems: player.stems).run().cue, report.cue / 2, accuracy: 0.00001)
        for rate in [44100.0, 48000.0] {
            let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1)!
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 882000)!
            buffer.frameLength = rate == 44100 ? 500 : 882000
            let url = dir.appendingPathComponent("Guide-\(rate).wav")
            try AVAudioFile(forWriting: url, settings: format.settings).write(from: buffer)
            if rate == 44100 {
                let short = dir.appendingPathComponent("Short.wav")
                try FileManager.default.copyItem(at: url, to: short)
                try player.load([short, urls[3]])
                player.assign(.music, to: 0)
                XCTAssertEqual(player.duration, 500.0 / rate, accuracy: 0.00001)
                player.seek(15)
                XCTAssertEqual(player.position, 500.0 / rate, accuracy: 0.00001)
            }
            try player.load([urls[0], url])
            player.assign(.music, to: 0)
            player.setMode(.split)
            XCTAssertThrowsError(try SplitRender(stems: player.stems).run()) { error in
                XCTAssertEqual(error as? RoutingError, .incompatible)
            }
            XCTAssertEqual(player.mode, .split)
            XCTAssertThrowsError(try player.play())
        }
        XCTAssertEqual(Role.initial("02_COUNT-IN"), .cue)
        XCTAssertEqual(Role.initial("Vocal Guide 1"), .cue)
        XCTAssertEqual(Role.initial("03-MD"), .unassigned)
        XCTAssertEqual(Role.initial("Rescue_Bass"), .unassigned)
        XCTAssertEqual(Role.initial("Click"), .cue)
        XCTAssertEqual(Role.initial("Count In"), .cue)
    }

    @MainActor
    func testConfigurationChangeStopsWithoutFallback() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let engine = AVAudioEngine()
        let format = AVAudioFormat(standardFormatWithSampleRate: 44100, channels: 2)!
        try engine.enableManualRenderingMode(.offline, format: format, maximumFrameCount: 512)
        let player = Player(engine: engine)
        try player.load(Demo.write(to: dir))
        for i in 0..<3 { player.assign(.music, to: i) }
        try player.play()
        NotificationCenter.default.post(name: .AVAudioEngineConfigurationChange, object: engine)
        for _ in 0..<50 where player.playing {
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertFalse(player.playing)
        XCTAssertFalse(engine.isRunning)
        XCTAssertNotNil(player.playbackError)
        XCTAssertEqual(player.stems.last?.role, .cue)
        XCTAssertEqual(player.position, 0)
    }
}
