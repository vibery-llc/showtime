import XCTest
import TracksHAL
import AVFoundation
@testable import Tracks

final class SectionTests: XCTestCase {
    func testJumpsSplitTheBufferAndKeepMusicAndCueTogether() throws {
        let session = try XCTUnwrap(tr_create(1, 2, 3, 48000, 2))
        defer { tr_destroy(session) }
        let frames: [Float] = [0.1, 0.2, 0.3, 0.4, 0.5]
        let stereo = frames.flatMap { [$0, $0] }
        XCTAssertTrue(tr_add(session, 0, stereo, 5, 0, 1, false))
        XCTAssertTrue(tr_add(session, 1, stereo, 5, 2, 2, true))
        var samples = [Float](repeating: 0, count: 12)
        func check(_ expected: [Float], _ now: UInt64, line: UInt = #line) {
            tr_test_buffer(session, 1, 3, &samples, 4, true, now)
            XCTAssertEqual(samples, expected.flatMap { [$0, $0, $0] }, line: line)
        }
        tr_jump(session, 2, 0, false)
        check([0.1, 0.2, 0.1, 0.2], 1)
        XCTAssertEqual(tr_position(session), 2)
        tr_jump(session, 3, 4, false)
        check([0.3, 0.5, 0, 0], 2)
        XCTAssertTrue(tr_finished(session))
        var metrics = TRDiagnostics()
        tr_snapshot(session, &metrics)
        XCTAssertEqual(metrics.renderedFrames, 6)
    }

    func testEndLoopAndCancellation() throws {
        let session = try XCTUnwrap(tr_create(1, 2, 3, 48000, 1))
        defer { tr_destroy(session) }
        XCTAssertTrue(tr_add(session, 0, [0.1,0.1, 0.2,0.2, 0.3,0.3], 3, 0, 1, false))
        var samples = [Float](repeating: 0, count: 21)
        tr_jump(session, 3, 1, true)
        XCTAssertTrue(tr_render(session, 1, 3, &samples, 7))
        XCTAssertEqual(stride(from: 0, to: 21, by: 3).map { samples[$0] }, [0.1, 0.2, 0.3, 0.2, 0.3, 0.2, 0.3])
        XCTAssertEqual(tr_position(session), 1)
        XCTAssertFalse(tr_finished(session))
        tr_jump(session, 0, 0, false)
        XCTAssertTrue(tr_render(session, 1, 3, &samples, 7))
        XCTAssertTrue(tr_finished(session))
        XCTAssertEqual(samples[0], 0.2)
        XCTAssertEqual(samples[6], 0)
    }
}

extension SectionTests {
    @MainActor
    private func player() throws -> Player {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let url = dir.appendingPathComponent("Piano.wav")
        let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
        let audio = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 480000)!
        audio.frameLength = 480000
        try AVAudioFile(forWriting: url, settings: format.settings).write(from: audio)
        let manifest = SongManifest(stems: ["Piano.wav": "music"], markers: [
            .init(at: 0, label: "Start", slide: nil),
            .init(at: 0, label: "A", slide: 0),
            .init(at: 2.5, label: "B", slide: 1),
            .init(at: 3, label: "Verse", slide: nil),
            .init(at: 6, label: "C", slide: 2),
            .init(at: 7, label: "Bridge", slide: nil),
            .init(at: 7, label: "Duplicate", slide: nil),
            .init(at: 15, label: "Past end", slide: nil),
        ])
        let p = Player(offlineOnly: true)
        try p.load(SongFolder(url: dir, stems: [url], manifest: manifest))
        return p
    }

    @MainActor
    func testPauseDropsPreRolledDestination() async throws {
        let p = try player()
        p.rehearse()
        p.selectSection(2)
        p.advanceRehearsal(by: 2.1)
        XCTAssertEqual(p.lastSlide?.slide, 2)
        p.pause()
        XCTAssertNil(p.queuedSection)
        XCTAssertEqual(p.lastSlide?.slide, 0)
    }

    @MainActor
    func testStoppedSectionSelectionPreviewsOnlyItsOwnLyrics() async throws {
        let p = try player()
        var notes = [Int]()
        p.sendSlide = { notes.append($0) }
        p.rehearse()
        p.advanceRehearsal(by: 7.2)
        XCTAssertEqual(p.lastSlide?.slide, 2)
        p.stop()
        XCTAssertNil(p.lastSlide)
        p.selectSection(1)
        XCTAssertEqual(p.lastSlide?.slide, 1)
        XCTAssertTrue(notes.isEmpty)
    }

    @MainActor
    func testSilentJumpAnticipatesDestinationLyricsAndSuppressesSkippedSlide() async throws {
        let p = try player()
        XCTAssertEqual(p.sections.map(\.label), ["Start", "Verse", "Bridge"])
        var sent: [Int] = []
        p.sendSlide = { sent.append($0) }
        XCTAssertThrowsError(try p.play())
        p.rehearse()
        XCTAssertTrue(p.playing)
        p.selectSection(2)
        XCTAssertEqual(p.position, 0)
        XCTAssertEqual(p.queuedSection, 2)
        p.advanceRehearsal(by: 2.1)
        XCTAssertEqual(p.lastSlide?.slide, 2)
        p.advanceRehearsal(by: 0.5)
        XCTAssertEqual(p.lastSlide?.slide, 2)
        p.cancelCue()
        XCTAssertEqual(p.lastSlide?.slide, 1)
        p.selectSection(2)
        p.advanceRehearsal(by: 0.5)
        XCTAssertEqual(p.position, 7.1, accuracy: 0.001)
        XCTAssertEqual(p.currentSection, 2)
        XCTAssertNil(p.queuedSection)
        XCTAssertEqual(sent, [])
        p.stop()
    }

    @MainActor
    func testRepeatOneLoopAndTransportReset() async throws {
        let p = try player()
        p.selectSection(1)
        p.setRepeat(.once)
        p.rehearse()
        p.advanceRehearsal(by: 4.25)
        XCTAssertEqual(p.position, 3.25)
        XCTAssertEqual(p.repeatMode, .off)
        p.advanceRehearsal(by: 4)
        XCTAssertEqual(p.currentSection, 2)
        p.setRepeat(.loop)
        p.advanceRehearsal(by: 9)
        XCTAssertEqual(p.position, 7.25)
        XCTAssertEqual(p.repeatMode, .loop)
        p.selectSection(0)
        XCTAssertEqual(p.repeatMode, .off)
        p.pause()
        XCTAssertNil(p.queuedSection)
        p.rehearse()
        p.setRepeat(.once)
        p.seek(1)
        XCTAssertTrue(p.playing)
        XCTAssertEqual(p.repeatMode, .off)
        p.selectSection(2)
        p.stop()
        XCTAssertNil(p.queuedSection)
        XCTAssertEqual(p.position, 0)
        XCTAssertFalse(p.playing)
    }
}
