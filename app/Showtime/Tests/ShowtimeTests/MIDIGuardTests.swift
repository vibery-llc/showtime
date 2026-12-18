import XCTest
@testable import Showtime

final class MIDIGuardTests: XCTestCase {
    func testMenuRequiresFreshLocalEvidence() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let now = Date()
        XCTAssertNil(MIDIGuard.line(at: dir, now: now))
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let status = dir.appendingPathComponent("status")
        XCTAssertEqual(MIDIGuard.line(at: dir, now: now), "⚠ Lighting MIDI guard unavailable")
        try Data("listed".utf8).write(to: status)
        XCTAssertEqual(MIDIGuard.line(at: dir, now: now), "Lighting MIDI · ProP-Mac listed, cues unverified")
        XCTAssertEqual(MIDIGuard.line(at: dir, now: now.addingTimeInterval(40)), "Lighting MIDI · ProP-Mac listed, cues unverified", "a guard tick that sends an invitation can take about 32 s")
        XCTAssertEqual(MIDIGuard.line(at: dir, now: now.addingTimeInterval(60)), "⚠ Lighting MIDI guard unavailable")
        try Data("paused".utf8).write(to: status)
        XCTAssertEqual(MIDIGuard.line(at: dir, now: now), "⚠ Lighting MIDI · paused")
    }
}
