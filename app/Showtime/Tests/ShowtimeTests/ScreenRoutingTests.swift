import XCTest
@testable import Showtime

final class ScreenRoutingTests: XCTestCase {
    @MainActor func testDisplayAssignmentsStayDistinct() async throws {
        let name = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        var displays: [Screens.Display] = [
            .init(id: "desk", label: "Operator", reserved: true),
            .init(id: "wall", label: "Audience display"),
            .init(id: "band", label: "Foldback"),
            .init(id: "aux", label: "Aux")
        ]
        let inventory = { displays }
        let screens = Screens(defaults: defaults, inventory: inventory)
        screens.choose("audience", display: "wall")
        screens.choose("stage", display: "band")
        XCTAssertEqual(screens.chosen, ["audience": "wall", "stage": "band"])
        screens.choose("stage", display: "wall")
        XCTAssertEqual(screens.chosen["stage"], "band", "Never cover Audience with Confidence")
        screens.choose("fill", display: "aux")
        screens.choose("key", display: "aux")
        XCTAssertNil(screens.chosen["key"])
        screens.choose("audience", display: "desk")
        XCTAssertEqual(screens.chosen["audience"], "wall")
        screens.choose("stage", display: "missing")
        XCTAssertEqual(screens.chosen["stage"], "band")
        screens.choose("audience", display: nil)
        let restored = Screens(defaults: defaults, inventory: inventory)
        XCTAssertEqual(restored.chosen, ["stage": "band", "fill": "aux"])

        let band = displays.remove(at: 2)
        restored.place()
        XCTAssertEqual(restored.blocked("stage", display: "band"), "Disconnected")
        XCTAssertEqual(restored.chosen["stage"], "band")
        displays.append(band)
        restored.place()
        XCTAssertNil(restored.blocked("stage", display: "band"))
        displays.append(band)
        restored.place()
        XCTAssertNotNil(restored.blocked("stage", display: "band"))

        defaults.set("aux", forKey: "screen.key")
        let legacy = Screens(defaults: defaults, inventory: inventory)
        XCTAssertNotNil(legacy.blocked("fill", display: "aux"))
        XCTAssertNotNil(legacy.blocked("key", display: "aux"))
        legacy.choose("key", display: nil)
        XCTAssertNil(legacy.blocked("fill", display: "aux"))
    }
}
