import XCTest
@testable import Tracks

final class PadTests: XCTestCase {
    @MainActor func testPadFollowsSongAndFailsClosed() async throws {
        let pad = AmbientPad()
        try pad.start(silent: true)
        XCTAssertFalse(pad.active)
        pad.follow(SongKey("G"))
        try pad.start(silent: true)
        XCTAssertEqual(pad.key?.name, "G")
        pad.follow(SongKey("G", shift: -2))
        XCTAssertEqual(pad.key?.name, "F")
        XCTAssertTrue(pad.active)
        pad.follow(SongKey("unknown"))
        XCTAssertFalse(pad.active)
        XCTAssertNil(pad.key)
        XCTAssertEqual(SongKey("A#m"), SongKey("Bb minor"))
        XCTAssertEqual(SongKey("Cm", shift: -1)?.name, "Bm")
    }

    @MainActor func testPadSoundsAtSongRoot() async throws {
        for tone in AmbientPad.Tone.allCases {
            let audio = AmbientPad.buffer(try XCTUnwrap(SongKey("G")), tone)
            let data = audio.floatChannelData![0]
            let energy = (0..<Int(audio.frameLength)).reduce(0.0) { sum, i in
                sum + Double(data[i]) * sin(2 * .pi * Double(i) * 196 / 48000)
            }
            XCTAssertGreaterThan(energy, 7000)
        }
    }
}
