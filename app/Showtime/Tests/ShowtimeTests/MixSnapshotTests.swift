import AVFoundation
import XCTest
@testable import Showtime

final class MixSnapshotTests: XCTestCase {
    func testRequiresExplicitSourceAndAvantisPatch() async {
        let wav = URL(fileURLWithPath: "/unused.wav")
        for (board, device, file, reason) in [
            ("cq18t", nil, nil, "exactly one"),
            ("cq18t", "   ", nil, "exactly one"),
            ("cq18t", "Desk", wav, "exactly one"),
            ("avantis", nil, wav, "verified Dante patch")
        ] {
            do {
                _ = try await MixSnapshot.read(board: board, device: device, wav: file, patch: nil, seconds: 1)
                XCTFail("Invalid selections must fail before launching the listener")
            } catch {
                XCTAssertTrue(error.localizedDescription.contains(reason), error.localizedDescription)
            }
        }
    }

    private func writeTone(_ url: URL) throws {
        let format = try XCTUnwrap(AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 48000,
                                                  channels: 2, interleaved: true))
        let file = try AVAudioFile(forWriting: url, settings: format.settings,
                                   commonFormat: .pcmFormatInt16, interleaved: true)
        let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 48000))
        buffer.frameLength = 48000
        let samples = try XCTUnwrap(buffer.int16ChannelData)[0]
        for i in 0..<48000 {
            samples[i * 2] = 0
            samples[i * 2 + 1] = Int16(8192 * sin(Double(i) * .pi / 24))
        }
        try file.write(from: buffer)
    }

    func testOfflineSnapshotAndShortRead() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: directory) }
        let wav = directory.appendingPathComponent("desk sample.wav")
        let patch = directory.appendingPathComponent("patch.json")
        try writeTone(wav)
        try #"{"channels":2,"rate":48000,"buses":{"cue":[1],"keys":[2]}}"#
            .write(to: patch, atomically: true, encoding: .utf8)
        // SwiftPM test hosts lack the app's Resources directory in both configurations.
        let tools = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../../spine/tools").standardizedFileURL
        let snapshot = try await MixSnapshot.read(board: "avantis", device: nil, wav: wav, patch: patch, seconds: 1, listenerDirectory: tools)
        XCTAssertEqual(snapshot.rate, 48000)
        XCTAssertEqual(snapshot.frames, 48000)
        let keys = try XCTUnwrap(snapshot.buses["keys"])
        XCTAssertEqual(keys.channels, [2])
        XCTAssertEqual(try XCTUnwrap(keys.peakDBFS), -12.04, accuracy: 0.1)
        XCTAssertEqual(try XCTUnwrap(keys.truePeak), -12, accuracy: 0.1)
        XCTAssertNotNil(keys.lufs)
        XCTAssertNil(try XCTUnwrap(snapshot.buses["cue"]).peakDBFS)
        XCTAssertTrue(snapshot.notes.contains { $0.contains("cue below") })
        do {
            _ = try await MixSnapshot.read(board: "avantis", device: nil, wav: wav, patch: patch, seconds: 2, listenerDirectory: tools)
            XCTFail("Short reads must never return the previous measurement")
        } catch {
            XCTAssertTrue(error.localizedDescription.contains("shorter"), error.localizedDescription)
        }
    }
}
