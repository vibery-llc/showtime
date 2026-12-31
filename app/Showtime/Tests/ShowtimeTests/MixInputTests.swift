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
}
