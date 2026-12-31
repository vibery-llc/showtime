import CoreMIDI
import Foundation

// A virtual MIDI source named "SHOWTIME Tracks". Any app on this Mac can listen to it; the SHOWTIME
// presenter does when its MIDI input is set to "SHOWTIME Tracks" in index mode, and then shows the
// slide whose number is the note. Tracks sends a note on, then a note off, at each slide marker.
final class MIDIOut {
    static let name = "SHOWTIME Tracks"
    private var client = MIDIClientRef()
    private var source = MIDIEndpointRef()
    private(set) var ready = false

    init() {
        guard MIDIClientCreateWithBlock(Self.name as CFString, &client, nil) == noErr else { return }
        ready = MIDISourceCreateWithProtocol(client, Self.name as CFString, ._1_0, &source) == noErr
    }

    deinit {
        if ready { MIDIEndpointDispose(source) }
        if client != 0 { MIDIClientDispose(client) }
    }

    /// Note on now and note off shortly after, on a channel from 1 to 16.
    func tap(note: Int, channel: Int = 1, velocity: Int = 100) {
        guard ready, (0...127).contains(note), (1...16).contains(channel) else { return }
        send(status: 0x90, channel: channel, data1: note, data2: max(1, min(127, velocity)))
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.08) { [weak self] in
            self?.send(status: 0x80, channel: channel, data1: note, data2: 0)
        }
    }

    private func send(status: Int, channel: Int, data1: Int, data2: Int) {
        let word = MIDI1UPChannelVoiceMessage(0, UInt8(status >> 4), UInt8(channel - 1), UInt8(data1), UInt8(data2))
        var list = MIDIEventList()
        let packet = MIDIEventListInit(&list, ._1_0)
        withUnsafePointer(to: word) { pointer in
            _ = MIDIEventListAdd(&list, MemoryLayout<MIDIEventList>.size, packet, 0, 1, pointer)
        }
        MIDIReceivedEventList(source, &list)
    }
}
