import JavaScriptCore
import XCTest
@testable import Showtime

/// The app's load, retry and auto-start decisions. Nothing here makes a window, a web view, a
/// request or a process: the probe runs in a bare JavaScript context with a stand-in document.
final class LaunchPolicyTests: XCTestCase {
    private func load(ids: [String]) throws -> PageLoad {
        let context = try XCTUnwrap(JSContext())
        context.setObject(ids, forKeyedSubscript: "ids" as NSString)
        context.evaluateScript("var document = { getElementById: function (id) { return ids.indexOf(id) >= 0 ? {} : null; } };")
        let answer = context.evaluateScript(PageLoad.probe)?.toObject()
        XCTAssertNil(context.exception)
        return PageLoad(probed: answer)
    }

    func testPanelAndStationsAreKept() throws {
        XCTAssertEqual(try load(ids: ["pg", "showtime-bar"]), .panel)
        XCTAssertEqual(try load(ids: ["pg"]), .panel)
        XCTAssertEqual(try load(ids: ["showtime-bar"]), .station)
    }

    func testBlankOrUnknownPagesLoadAgain() throws {
        XCTAssertEqual(try load(ids: []), .again)
        XCTAssertEqual(try load(ids: ["something-else"]), .again)
        XCTAssertEqual(PageLoad(probed: nil), .again)
        XCTAssertEqual(PageLoad(probed: true), .again, "the old probe's answer")
        XCTAssertEqual(PageLoad(probed: "PANEL"), .again)
    }

    func testRetriesStopAtTwenty() {
        XCTAssertTrue(PageLoad.mayRetry(after: 0))
        XCTAssertTrue(PageLoad.mayRetry(after: 19))
        XCTAssertFalse(PageLoad.mayRetry(after: 20))
        XCTAssertFalse(PageLoad.mayRetry(after: 21))
    }

    func testAutoStartStaysOnUnlessTurnedOff() {
        XCTAssertTrue(AutoStart.allowed(in: [:]))
        XCTAssertTrue(AutoStart.allowed(in: ["SHOWTIME_SPINE_PORT": "8790"]), "a custom port alone changes nothing")
        for value in ["", "1", "true", "yes"] {
            XCTAssertTrue(AutoStart.allowed(in: ["SHOWTIME_SPINE_AUTOSTART": value]), value)
        }
        for value in ["0", "false", "no", "off", "OFF", " 0 "] {
            XCTAssertFalse(AutoStart.allowed(in: ["SHOWTIME_SPINE_AUTOSTART": value]), value)
        }
    }

    func testAutoStartIsDueOnceAfterTenSeconds() {
        let down = Date(timeIntervalSinceReferenceDate: 0)
        func due(_ seconds: TimeInterval, allowed: Bool = true, startedOnce: Bool = false) -> Bool {
            AutoStart.due(allowed: allowed, startedOnce: startedOnce, downSince: down, now: down.addingTimeInterval(seconds))
        }
        XCTAssertFalse(due(0))
        XCTAssertFalse(due(10))
        XCTAssertTrue(due(10.5))
        XCTAssertFalse(due(60, startedOnce: true))
        XCTAssertFalse(due(60, allowed: false), "opted out")
        XCTAssertFalse(AutoStart.due(allowed: true, startedOnce: false, downSince: nil, now: down), "the spine is up")
    }
}
