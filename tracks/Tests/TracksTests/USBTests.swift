import XCTest
import TracksHAL
@testable import Tracks

final class USBTests: XCTestCase {
    func testPinnedInterleavedRenderer() throws {
        let s = try XCTUnwrap(tr_create(112, 113, 24, 48000, 3))
        defer { tr_destroy(s) }
        // Stereo music on 5/6, mono click on 11 and guide on 13.
        XCTAssertTrue(tr_add(s, 0, [0.2,-0.3,0,0,0,0], 3, 4,5,false))
        XCTAssertTrue(tr_add(s, 1, [0,0,0.8,0.4,0,0], 3, 10,10,true))
        XCTAssertTrue(tr_add(s, 2, [0,0,0,0,0.5,0.5], 3, 12,12,true))
        for i in 0..<3 { tr_gain(s, UInt32(i), 1) }
        var samples = [Float](repeating: 1, count: 48)
        XCTAssertTrue(tr_render(s, 112,24,&samples,2))
        XCTAssertEqual(samples[4],0.2,accuracy: 1e-7)
        XCTAssertEqual(samples[5],-0.3,accuracy: 1e-7)
        XCTAssertEqual(samples[34],0.5623413,accuracy: 1e-7)
        XCTAssertEqual(samples.filter { $0 != 0 }.count, 3)
        XCTAssertEqual(tr_position(s),2)
        XCTAssertTrue(tr_render(s,112,24,&samples,2))
        XCTAssertEqual(samples[12],0.5,accuracy: 1e-7)
        XCTAssertEqual(samples.filter { $0 != 0 }.count, 1)
        XCTAssertTrue(tr_finished(s))
    }

    func testFaultSilencesEntireBufferAndLatches() throws {
        for (id, count): (UInt32,UInt32) in [(113,24),(112,1),(112,2),(112,23)] {
            let s = try XCTUnwrap(tr_create(112,113,24,48000,2))
            defer { tr_destroy(s) }
            XCTAssertTrue(tr_add(s,0,[1,1],1,0,1,false))
            XCTAssertTrue(tr_add(s,1,[1,1],1,2,2,true))
            var samples = [Float](repeating: 1,count:24)
            XCTAssertFalse(tr_render(s,id,count,&samples,1))
            XCTAssertTrue(samples.prefix(Int(count)).allSatisfy { $0 == 0 })
            XCTAssertTrue(tr_fault(s))
            XCTAssertFalse(tr_render(s,112,24,&samples,1))
            XCTAssertTrue(samples.allSatisfy { $0 == 0 })
        }
    }
}

extension USBTests {
    private func device(_ name: String = "CQ18T - Audio", maker: String = "Allen&Heath Ltd",
                        count: Int = 24, uid: String = "fixture") -> USBDevice {
        USBDevice(id: 990001, uid: uid, stream: 990002, name: name,
                  manufacturer: maker, channels: count, rate: 48000)
    }

    func testModelScopeAndRouteValidation() throws {
        let cq = device()
        XCTAssertFalse(cq.options(.music).contains(21))
        XCTAssertTrue(cq.channelName(17, role: .music).contains("ST1"))
        XCTAssertEqual(cq.options(.cue), Array(1...16))
        for other in [device("CQ20B"),device("Not CQ18T - Audio"),device(maker: "Other")] {
            XCTAssertTrue(other.options(.music).contains(21))
            XCTAssertTrue(other.options(.cue).contains(24))
            XCTAssertEqual(other.channelName(17, role: .music), "Out 17/18")
        }
        for pair in [[1,1],[1,2],[5,0],[0,5],[21,1],[17,19],[1,25],[24,3],[-1,3]] {
            XCTAssertThrowsError(try USBRoute(device: cq, outputs: pair).validate([.music,.cue]))
        }
        for count in [0,1,2,23,25] {
            XCTAssertThrowsError(try USBRoute(device: device(count: count), outputs: [1,3]).validate([.music,.cue]))
        }
        try USBRoute(device: cq, outputs: [17,17,1,2]).validate([.music,.music,.cue,.cue])
        try USBRoute(device: device("Other"), outputs: [21,24]).validate([.music,.cue])
    }

    func testKernelRejectsCollisionEvenIfMutedAndRejectsCorruptAudio() throws {
        for cueFirst in [true,false] {
            let s = try XCTUnwrap(tr_create(1,2,24,48000,2))
            defer { tr_destroy(s) }
            XCTAssertTrue(tr_add(s,0,[1,1],1, cueFirst ? 1 : 0,1,cueFirst))
            tr_gain(s,0,0)
            XCTAssertFalse(tr_add(s,1,[1,1],1, cueFirst ? 0 : 1,1,!cueFirst))
            XCTAssertTrue(tr_fault(s))
        }
        let s = try XCTUnwrap(tr_create(1,2,24,48000,2))
        defer { tr_destroy(s) }
        XCTAssertTrue(tr_add(s,0,[1,1],1,0,1,false))
        XCTAssertTrue(tr_add(s,1,[.nan,1],1,2,2,true))
        var out = [Float](repeating: 1, count:24)
        XCTAssertFalse(tr_render(s,1,24,&out,1))
        XCTAssertTrue(out.allSatisfy { $0 == 0 })
    }

    @MainActor
    func testOfflinePathRemappingAndDisconnect() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let player = Player(offlineOnly: true, benchEnabled: true)
        let urls = try Demo.write(to: dir, rate: 48000)
        try player.load(urls)
        for i in 0..<3 { player.assign(.music, to:i) }
        player.setMode(.usb)
        XCTAssertNil(player.device)
        do { _ = try await player.previewUSB(); XCTFail("Expected invalid route") } catch is USBError {}
        player.selectUSB(device())
        XCTAssertEqual(player.outputs, [0,0,0,0])
        for (i,c) in [5,5,7,11].enumerated() { player.mapUSB(c,to:i) }
        XCTAssertNil(player.usbProblem)
        XCTAssertThrowsError(try player.armUSB())
        XCTAssertThrowsError(try player.play())
        XCTAssertFalse(player.armed)
        func signal() async throws -> [Int] {
            let peaks = try await player.previewUSB()
            XCTAssertLessThanOrEqual(Double(peaks.max()!),pow(10.0,-5.0/20.0))
            return peaks.indices.filter { peaks[$0] > 0 }.map { $0 + 1 }
        }
        let active0 = try await signal()
        XCTAssertEqual(active0,[5,6,7,8,11])
        player.toggleSolo(3)
        let active1 = try await signal()
        XCTAssertEqual(active1,[11])
        player.mapUSB(8,to:3)
        do { _ = try await player.previewUSB(); XCTFail("Expected invalid route") } catch is USBError {}
        player.mapUSB(14,to:3)
        let active2 = try await signal()
        XCTAssertEqual(active2,[14])
        player.refreshUSB([device(uid:"replacement")])
        XCTAssertNil(player.device)
        XCTAssertEqual(player.outputs,[0,0,0,0])
        XCTAssertFalse(player.playing)
        XCTAssertEqual(player.mode,.usb)
        player.selectUSB(device())
        player.refreshUSB([])
        XCTAssertNil(player.device)
        player.setMode(.stereo)
        player.setMode(.usb)
        do { _ = try await player.previewUSB(); XCTFail("Expected invalid route") } catch is USBError {}
    }
}

extension USBTests {
    func testCallbackGapCannotRestartAudio() throws {
        let s = try XCTUnwrap(tr_create(1,2,4,48000,2))
        defer { tr_destroy(s) }
        let source: [Float] = Array(repeating: 1, count: 8)
        XCTAssertTrue(tr_add(s,0,source,4,0,1,false))
        XCTAssertTrue(tr_add(s,1,source,4,3,3,true))
        var out = [Float](repeating: 0, count:4)
        XCTAssertTrue(tr_render_at(s,1,4,&out,1,100))
        XCTAssertEqual(out,[0.56234127,0.56234127,0,0.56234127])
        XCTAssertFalse(tr_render_at(s,1,4,&out,1,1_000_000_101))
        XCTAssertEqual(out,[0,0,0,0])
        XCTAssertTrue(tr_fault(s))
        XCTAssertEqual(tr_position(s),1)
    }
}

extension USBTests {
    @MainActor
    func testArmWaitsForPreloadAndRemapCancelsIt() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let fixture = device()
        let player = Player(benchEnabled: true, inspectDevice: { _ in fixture })
        try player.load(Demo.write(to: dir, rate: 48000))
        for i in 0..<3 { player.assign(.music, to: i) }
        player.selectUSB(fixture)
        for (i,c) in [5,5,7,11].enumerated() { player.mapUSB(c,to:i) }
        try player.armUSB()
        XCTAssertFalse(player.armed, "Cannot arm before PCM preparation completes")
        player.mapUSB(13, to:3)
        try await Task.sleep(nanoseconds: 150_000_000)
        XCTAssertFalse(player.armed)
        XCTAssertFalse(player.playing)
        try player.armUSB()
        for _ in 0..<150 where !player.armed { try await Task.sleep(nanoseconds: 20_000_000) }
        XCTAssertTrue(player.armed)
        XCTAssertFalse(player.playing)
        player.refreshUSB([])
        XCTAssertFalse(player.armed)
        XCTAssertNil(player.device)
    }

    @MainActor
    func testOneArmLastsAcrossSongsAndStopsUntilTheDeviceGoes() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let fixture = device()
        let player = Player(benchEnabled: true, inspectDevice: { _ in fixture })
        func song() throws {
            try player.load(Demo.write(to: dir, rate: 48000))
            for i in 0..<3 { player.assign(.music, to: i) }
            player.selectUSB(fixture)
            for (i, c) in [5, 5, 7, 11].enumerated() { player.mapUSB(c, to: i) }
        }
        func waitArmed() async throws {
            for _ in 0..<250 where !player.armed { try await Task.sleep(nanoseconds: 20_000_000) }
        }
        try song()
        try player.goLive()
        try await waitArmed()
        XCTAssertTrue(player.armed)
        player.stop()
        XCTAssertFalse(player.armed)
        try await waitArmed()
        XCTAssertTrue(player.armed, "Stop re-arms by itself after one Arm")
        try song()                       // the next song: new stems, same device
        try await waitArmed()
        XCTAssertTrue(player.armed, "A new song re-arms by itself")
        XCTAssertTrue(player.stayArmed)
        player.refreshUSB([])            // the device goes away
        XCTAssertFalse(player.stayArmed)
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertFalse(player.armed)
        player.selectUSB(fixture)
        for (i, c) in [5, 5, 7, 11].enumerated() { player.mapUSB(c, to: i) }
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertFalse(player.armed, "After a device change the operator arms again")
    }
}

extension USBTests {
    @MainActor
    func testQueuedPlayDoesNotSurviveStopRemapOrSongChange() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let fixture = device()
        let player = Player(benchEnabled: true, inspectDevice: { _ in fixture })
        defer { player.endLive() }
        let files = try Demo.write(to: dir, rate: 48000)
        try player.load(files)
        for i in 0..<3 { player.assign(.music, to: i) }
        player.selectUSB(fixture)
        for (i,c) in [5,5,7,11].enumerated() { player.mapUSB(c,to:i) }
        // Stay on the main actor so no preload can finish before each cancellation.
        try player.goLive()
        try player.play()
        XCTAssertTrue(player.playWhenReady)
        player.stop()
        XCTAssertFalse(player.playWhenReady, "Stop cancels queued playback")
        try player.play()
        player.mapUSB(13, to:3)
        XCTAssertFalse(player.playWhenReady, "Remapping cancels queued playback")
        try player.play()
        try player.load(files)
        XCTAssertFalse(player.playWhenReady, "Changing songs cancels queued playback")
    }

    @MainActor
    func testDeviceConfirmationCannotTransferToAnotherInterface() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        let fixture = device()
        let replacement = device(uid: "different-interface")
        let files = try Demo.write(to: dir, rate: 48000)
        for changeSong in [false, true] {
            let player = Player(benchEnabled: true, inspectDevice: { _ in fixture })
            defer { player.endLive() }
            try player.load(files)
            for i in 0..<3 { player.assign(.music, to: i) }
            player.selectUSB(fixture)
            for (i,c) in [5,5,7,11].enumerated() { player.mapUSB(c,to:i) }
            try player.goLive()
            XCTAssertTrue(player.stayArmed)
            if changeSong { try player.load(files) }
            player.selectUSB(replacement)
            XCTAssertFalse(player.stayArmed, "Different UID requires confirmation even when selected from a song")
            player.selectUSB(fixture)
            XCTAssertFalse(player.stayArmed, "Returning after an interface change requires fresh confirmation")
        }
    }
}

extension USBTests {
    @MainActor
    func testCQRehearsalThroughPlayer() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: dir) }
        var urls = try Demo.write(to: dir, rate: 48000)
        let guide = dir.appendingPathComponent("91 Guide.wav")
        try FileManager.default.copyItem(at: urls[3], to: guide)
        urls.append(guide)
        let player = Player(offlineOnly: true)
        try player.load(urls)
        for i in 0..<3 { player.assign(.music, to: i) }
        player.setMode(.usb)
        player.selectUSB(device())
        player.applyCQPatch()
        XCTAssertEqual(player.outputs, [7,7,7,6,19])
        player.mapUSB(15, to: 1)
        XCTAssertNil(player.usbProblem)
        let peaks = try await player.previewUSB()
        XCTAssertEqual(peaks.indices.filter { peaks[$0] > 0 }.map { $0 + 1 }, [6,7,8,15,16,19,20])
        player.toggleSolo(4)
        let isolated = try await player.previewUSB()
        XCTAssertEqual(isolated.indices.filter { isolated[$0] > 0 }, [18,19])
        XCTAssertEqual(isolated[18], isolated[19])
        player.mapUSB(19, to: 0)
        XCTAssertNotNil(player.usbProblem)
        player.selectUSB(device("Other"))
        player.applyCQPatch()
        XCTAssertEqual(player.outputs, [0,0,0,0,0])
        XCTAssertFalse(player.armed)
    }
}
