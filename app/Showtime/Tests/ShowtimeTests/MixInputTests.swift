import XCTest
@testable import Showtime

final class MixInputTests: XCTestCase {
    func testAvantisRequiresPatchEvenWhenFileIsSelected() {
        let input = MixInput(board: .avantis, wav: URL(fileURLWithPath: "/example.wav"))
        XCTAssertNotNil(input.issue(ports: []))
    }

    func testPortReplacementAndDuplicateNamesRequireReselection() {
        let old = MixInput.Port(uid: "a", name: "CQ18T - Audio", channels: 24)
        let replacement = MixInput.Port(uid: "b", name: old.name, channels: 24)
        let input = MixInput(live: true, device: old)
        XCTAssertNil(input.issue(ports: [old]))
        XCTAssertNotNil(input.issue(ports: [replacement]))
        XCTAssertNotNil(input.issue(ports: [old, replacement]))
        XCTAssertNotNil(input.issue(ports: []))
    }

    func testNoFallbackToDefaultOrAggregate() {
        let other = MixInput.Port(uid: "m", name: "Aggregate", channels: 25)
        XCTAssertNotNil(MixInput(live: true).issue(ports: [other]))
        XCTAssertNotNil(MixInput(live: true, device: other).issue(ports: [other]))
    }

    func testListenerTimeAndDeviceChangesDuringAnalysis() async throws {
        let tools = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tools, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: tools) }
        let stub = tools.appendingPathComponent("board_listen.py")
        let original = MixInput.Port(uid: "a", name: "Desk", channels: 24)
        let replacement = MixInput.Port(uid: "b", name: "Desk", channels: 24)
        let input = MixInput(live: true, device: original)
        try """
        def main():
            print('{"read_at":1700000000.5,"rate":48000,"frames":144000,"buses":{},"notes":[]}')
        """.write(to: stub, atomically: true, encoding: .utf8)
        let snapshot = try await input.measure(ports: { [original] }, listenerDirectory: tools)
        XCTAssertEqual(snapshot.readAt.timeIntervalSince1970, 1700000000.5)
        var current = original
        do {
            _ = try await input.measure(ports: {
                defer { current = replacement }
                return [current]
            }, listenerDirectory: tools)
            XCTFail("Published a reading after device replacement")
        } catch {
            XCTAssertTrue(error.localizedDescription.contains("Input changed"))
        }
        try """
        def main():
            print('{"error":"Missing or ambiguous audio device. Use live_loudness.py --list"}')
            return 1
        """.write(to: stub, atomically: true, encoding: .utf8)
        do {
            _ = try await input.measure(ports: { [original] }, listenerDirectory: tools)
            XCTFail("Accepted missing input")
        } catch {
            XCTAssertTrue(error.localizedDescription.contains("Refresh"), error.localizedDescription)
            XCTAssertFalse(error.localizedDescription.contains(".py"))
        }
    }
}
