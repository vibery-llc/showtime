import Foundation
import XCTest
@testable import BoothCore

final class MenuStateTests: XCTestCase {
    func fixture(_ name: String) throws -> BoothStatus {
        let url = try XCTUnwrap(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
        return try BoothStatus.decode(Data(contentsOf: url))
    }

    func status(tracking: String, reachable: Bool? = true, program: Int = 2, preview: Int = 1, mode: String = "watch", simulating: Bool = false) throws -> BoothStatus {
        let json = """
        {"atem":{"connected":true},"problems":[],
         "mixEffects":[{"me":1,"program":"Camera \(program)","preview":"Camera \(preview)","programInput":\(program),"previewInput":\(preview)}],
         "cameras":[{"name":"Cam 1","host":"a","input":1,"reachable":true},
                    {"name":"Cam 2","host":"192.0.2.95","input":2,"reachable":true,"trackingApp":"Auto_Tracking_RA-AT001"},
                    {"name":"Cam 3","host":"c","input":4,"reachable":false}],
         "fallback":{"mode":"\(mode)","tracked":"Cam 2","fallback":"Cam 1","graceSeconds":3,"simulating":\(simulating),
                     "tracking":{"status":"\(tracking)","reachable":\(reachable.map { String($0) } ?? "null"),"forSeconds":12}}}
        """
        return try BoothStatus.decode(Data(json.utf8))
    }

    let now = Date()

    func testDecodesARealGuardReply() throws {
        let s = try fixture("status-fake-armed")
        XCTAssertEqual(s.cameras.count, 3)
        XCTAssertEqual(s.fallback?.mode, "armed")
        XCTAssertEqual(s.fallback?.lastEvent?.event, "fallback-cut")
        let m = menuState(from: s, fetchedAt: now, now: now)
        XCTAssertEqual(m.mode, .armed)
        XCTAssertEqual(m.title, "CAM2 A")
    }

    func testToneFollowsCam2Tracking() throws {
        let cases: [(String, Bool?, Tone)] = [("tracking", true, .ok), ("searching", true, .warn), ("init", true, .warn),
                                             ("lost", true, .bad), ("standby", true, .bad), ("off", true, .bad), ("tracking", false, .bad)]
        for (st, reach, want) in cases {
            let m = menuState(from: try status(tracking: st, reachable: reach), fetchedAt: now, now: now)
            XCTAssertEqual(m.tone, want, "\(st) reachable=\(String(describing: reach))")
        }
    }

    func testHeadlineAndRows() throws {
        let m = menuState(from: try status(tracking: "lost"), fetchedAt: now, now: now)
        XCTAssertEqual(m.headline, "Cam 2 lost · 12 s")
        XCTAssertEqual(m.cameras[1].detail, "input 2 · ON AIR · tracking: lost")
        XCTAssertEqual(m.cameras[0].detail, "input 1 · preview")
        XCTAssertEqual(m.cameras[2].tone, .bad)
        XCTAssertEqual(m.trackingPageURL?.absoluteString, "http://192.0.2.95/addon/Auto_Tracking_RA-AT001/index.html")
    }

    func testStaleOrMissingMeansGuardDown() throws {
        let s = try status(tracking: "tracking")
        XCTAssertEqual(menuState(from: nil, fetchedAt: nil, now: now).tone, .off)
        let stale = menuState(from: s, fetchedAt: now.addingTimeInterval(-6), now: now)
        XCTAssertEqual(stale.tone, .off)
        XCTAssertEqual(stale.title, "GUARD ✕")
        XCTAssertEqual(menuState(from: s, fetchedAt: now.addingTimeInterval(-4), now: now).tone, .ok)
    }

    func testSimulateOnlyInTestModeAndNotTwice() throws {
        XCTAssertFalse(menuState(from: try status(tracking: "tracking", mode: "armed"), fetchedAt: now, now: now).canSimulate)
        XCTAssertTrue(menuState(from: try status(tracking: "tracking", mode: "test"), fetchedAt: now, now: now).canSimulate)
        XCTAssertFalse(menuState(from: try status(tracking: "tracking", mode: "test", simulating: true), fetchedAt: now, now: now).canSimulate)
    }

    func testOlderGuardWithoutFallbackStillDecodes() throws {
        let s = try BoothStatus.decode(Data(#"{"atem":{"connected":true},"mixEffects":[],"problems":["x"]}"#.utf8))
        let m = menuState(from: s, fetchedAt: now, now: now)
        XCTAssertNil(m.mode)
        XCTAssertEqual(m.headline, "Cam 2 tracking is not being watched")
        XCTAssertEqual(m.problems, ["x"])
    }

    func testControlRequestsCarryTheHeaderAndBody() throws {
        let c = BoothClient(base: URL(string: "http://127.0.0.1:8080")!)
        let r = c.modeRequest(.armed)
        XCTAssertEqual(r.httpMethod, "POST")
        XCTAssertEqual(r.url?.absoluteString, "http://127.0.0.1:8080/control/fallback")
        XCTAssertEqual(r.value(forHTTPHeaderField: "X-Booth-Control"), "1")
        let body = try XCTUnwrap(r.httpBody)
        XCTAssertEqual(try JSONSerialization.jsonObject(with: body) as? [String: String], ["mode": "armed"])
        XCTAssertEqual(c.simulateRequest().url?.path, "/control/simulate")
        XCTAssertEqual(c.simulateRequest().value(forHTTPHeaderField: "X-Booth-Control"), "1")
    }
}
