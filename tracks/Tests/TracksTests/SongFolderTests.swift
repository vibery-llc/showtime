import XCTest
import AVFoundation
@testable import Tracks

final class SongFolderTests: XCTestCase {
    private var root: URL!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws { try? FileManager.default.removeItem(at: root) }

    private func song(_ folder: String, stems: [String], json: String?) throws -> URL {
        let dir = root.appendingPathComponent(folder)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
        for name in stems {
            let file = try AVAudioFile(forWriting: dir.appendingPathComponent(name), settings: format.settings)
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 4800)!
            buffer.frameLength = 4800
            try file.write(from: buffer)
        }
        if let json { try json.write(to: dir.appendingPathComponent("song.json"), atomically: true, encoding: .utf8) }
        return dir
    }

    private let manifest = """
    { "title": "Amazing Grace", "bpm": 76, "key": "G",
      "stems": { "01 Keys.wav": "music", "90 Click.wav": "music" },
      "usb": { "CQ18T": { "01 Keys.wav": 19, "90 Click.wav": 16 } },
      "markers": [ { "at": 0, "label": "Count-in" }, { "at": 1.0, "label": "Verse 1" },
                   { "at": 0.9, "label": "Slide 2", "slide": 1 }, { "at": 0.5, "label": "Slide 1", "slide": 0 },
                   { "at": 1.5, "label": "Slide 3", "slide": 2 } ] }
    """

    func testSetListsSongFoldersInNameOrder() throws {
        _ = try song("2 Amazing Grace", stems: ["01 Keys.wav", "90 Click.wav"], json: manifest)
        _ = try song("10 Last", stems: ["Pad.wav"], json: nil)
        _ = try song("1 Prelude", stems: ["Pad.aiff"], json: nil)
        _ = try song("empty", stems: [], json: nil)
        let songs = try SongFolder.set(root)
        XCTAssertEqual(songs.map(\.title), ["1 Prelude", "Amazing Grace", "10 Last"])
        XCTAssertEqual(songs[1].manifest?.subtitle, "76 BPM  ·  Key of G")
        XCTAssertEqual(songs[1].manifest?.slides.map(\.slide), [0, 1, 2])
        XCTAssertEqual(songs[1].manifest?.sections.map(\.label), ["Count-in", "Verse 1"])
    }

    func testBrokenSongJsonIsNamed() throws {
        _ = try song("Bad", stems: ["Keys.wav"], json: "{ not json")
        XCTAssertThrowsError(try SongFolder.set(root)) { error in
            XCTAssertTrue(error.localizedDescription.contains("Bad/song.json"))
        }
    }

    @MainActor
    func testSavedRolesKeepCueNamesLockedAndOutputsApplyToTheNamedDevice() throws {
        let folder = try SongFolder.read(try song("Grace", stems: ["01 Keys.wav", "90 Click.wav"], json: manifest))
        let cq = USBDevice(id: 7, uid: "cq", stream: 8, name: "CQ18T - Audio", manufacturer: "Allen&Heath Ltd",
                           channels: 24, rate: 48000)
        let other = USBDevice(id: 9, uid: "x", stream: 10, name: "Other USB", manufacturer: "X", channels: 24, rate: 48000)
        let player = Player(benchEnabled: true, inspectDevice: { $0 == 7 ? cq : $0 == 9 ? other : nil })
        try player.load(folder)
        // song.json says Click is music, but a click is always a cue
        XCTAssertEqual(player.stems.map(\.role), [.music, .cue])
        player.selectUSB(cq)
        XCTAssertEqual(player.outputs, [19, 16])
        XCTAssertNotNil(player.usbProblem, "The legacy demo would put click on Track2")
        player.applyCQPatch()
        XCTAssertEqual(player.outputs, [7, 6])
        XCTAssertNil(player.usbProblem)
        try player.load(folder)
        player.selectUSB(cq)
        XCTAssertEqual(player.outputs, [7, 6], "The next song must not revive legacy outputs")
        player.selectUSB(other)
        XCTAssertEqual(player.outputs, [0, 0])
    }

    @MainActor
    func testSlideMarkersGoOutOnceAndOnlyTheLatestWhenSeveralAreDue() throws {
        let folder = try SongFolder.read(try song("Grace", stems: ["01 Keys.wav", "90 Click.wav"], json: manifest))
        let player = Player()
        try player.load(folder)
        var sent: [Int] = []
        player.sendSlide = { sent.append($0) }
        player.fireMarkers(upTo: 0.4)
        XCTAssertEqual(sent, [])
        player.fireMarkers(upTo: 0.6)
        player.fireMarkers(upTo: 0.7)
        XCTAssertEqual(sent, [0])
        player.fireMarkers(upTo: 2)          // slides 2 and 3 both due: only 3 goes out
        XCTAssertEqual(sent, [0, 2])
        XCTAssertEqual(player.lastSlide?.label, "Slide 3")
        try player.load([folder.stems[0]])   // plain stems: no markers, nothing sent
        player.fireMarkers(upTo: 5)
        XCTAssertEqual(sent, [0, 2])
        XCTAssertNil(player.lastSlide)
    }
}

extension SongFolderTests {
    @MainActor
    func testLegacyDemoUsesBothMusicPairsWithoutEditingTheManifest() throws {
        let json = """
        {"stems":{"01 Keys.wav":"music","02 Bass.wav":"music","03 Drums.wav":"music"},
         "usb":{"CQ18T":{"01 Keys.wav":19,"02 Bass.wav":19,"03 Drums.wav":19,"90 Click.wav":16,"91 Guide.wav":16}}}
        """
        let url = try song("Demo", stems: ["01 Keys.wav","02 Bass.wav","03 Drums.wav","90 Click.wav","91 Guide.wav"], json: json)
        let player = Player(offlineOnly: true)
        try player.load(SongFolder.read(url))
        player.setMode(.usb)
        player.selectUSB(USBDevice(id: 7, uid: "cq", stream: 8, name: "CQ18T - Audio",
                                   manufacturer: "Allen&Heath Ltd", channels: 24, rate: 48000))
        player.applyCQPatch()
        XCTAssertEqual(player.outputs, [7,15,15,6,19])
        XCTAssertEqual(try String(contentsOf: url.appendingPathComponent("song.json"), encoding: .utf8), json)
    }
}
