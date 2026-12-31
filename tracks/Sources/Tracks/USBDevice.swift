import CoreAudio
import Foundation

// Identity includes the current object and stream, not just a friendly name or UID.
// A newly enumerated device requires a new selection.
struct USBDevice: Hashable, Identifiable {
    let id: UInt32
    let uid: String
    let stream: UInt32
    let name: String
    let manufacturer: String
    let channels: Int
    let rate: Double

    var isCQ: Bool { name == "CQ18T - Audio" && manufacturer == "Allen&Heath Ltd" }
    var label: String { "\(name) · \(channels) out · \(Int(rate)) Hz · ID \(id)" }
    var supported: Bool {
        id != 0 && stream != 0 && !uid.isEmpty && (3...64).contains(channels) &&
            (8000...192000).contains(rate) && (!isCQ || channels == 24)
    }

    func options(_ role: Role, rehearsal: Bool = false) -> [Int] {
        guard supported else { return [] }
        if rehearsal {
            guard isCQ else { return [] }
            switch role {
            case .music: return [7, 15]
            case .cue: return [6, 19]
            case .unassigned: return []
            }
        }
        switch role {
        case .music: return stride(from: 1, to: channels, by: 2).filter { !isCQ || $0 != 21 }
        case .cue: return Array(1...(isCQ ? 16 : channels))
        case .unassigned: return []
        }
    }

    func channelName(_ first: Int, role: Role, rehearsal: Bool = false) -> String {
        if rehearsal && isCQ {
            return [6:"Click · 6", 7:"Track1 · 7/8", 15:"Track2 · 15/16", 19:"Guide · 19/20"][first] ?? "Unassigned"
        }
        if role == .cue { return "Out \(first) · mono" }
        let suffix = isCQ ? [17:" ST1", 19:" USB", 23:" BT"][first] ?? "" : ""
        return "Out \(first)/\(first + 1)\(suffix)"
    }

    static func available() -> [USBDevice] {
        objects(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDevices)
            .compactMap(inspect)
    }

    private static func objects(_ id: UInt32, _ key: UInt32,
                                _ scope: UInt32 = kAudioObjectPropertyScopeGlobal) -> [UInt32] {
        var addr = AudioObjectPropertyAddress(mSelector: key, mScope: scope, mElement: 0)
        var bytes: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &bytes) == noErr,
              bytes > 0, bytes % 4 == 0 else { return [] }
        var result = [UInt32](repeating: 0, count: Int(bytes / 4))
        guard AudioObjectGetPropertyData(id, &addr, 0, nil, &bytes, &result) == noErr,
              Int(bytes) == result.count * 4 else { return [] }
        return result
    }

    private static func read<T>(_ id: UInt32, _ key: UInt32, _ value: inout T) -> Bool {
        var addr = AudioObjectPropertyAddress(mSelector: key, mScope: kAudioObjectPropertyScopeGlobal, mElement: 0)
        var bytes = UInt32(MemoryLayout<T>.size)
        return withUnsafeMutablePointer(to: &value) {
            AudioObjectGetPropertyData(id, &addr, 0, nil, &bytes, $0) == noErr &&
                bytes == MemoryLayout<T>.size
        }
    }

    private static func string(_ id: UInt32, _ key: UInt32) -> String? {
        var text: Unmanaged<CFString>?
        guard read(id, key, &text) else { return nil }
        return text?.takeRetainedValue() as String?
    }

    static func inspect(_ id: UInt32) -> USBDevice? {
        var transport: UInt32 = 0, alive: UInt32 = 0
        guard read(id, kAudioDevicePropertyTransportType, &transport),
              transport == kAudioDeviceTransportTypeUSB,
              read(id, kAudioDevicePropertyDeviceIsAlive, &alive), alive == 1,
              let uid = string(id, kAudioDevicePropertyDeviceUID),
              let manufacturer = string(id, kAudioObjectPropertyManufacturer),
              let name = string(id, kAudioObjectPropertyName) else { return nil }
        let streams = objects(id, kAudioDevicePropertyStreams, kAudioDevicePropertyScopeOutput)
        var f = AudioStreamBasicDescription()
        var nominal = 0.0
        guard streams.count == 1, read(streams[0], kAudioStreamPropertyVirtualFormat, &f),
              read(id, kAudioDevicePropertyNominalSampleRate, &nominal), nominal == f.mSampleRate,
              f.mFormatID == kAudioFormatLinearPCM, f.mFormatFlags == kAudioFormatFlagsNativeFloatPacked,
              f.mBitsPerChannel == 32, f.mChannelsPerFrame <= 64,
              f.mBytesPerFrame == 4 * f.mChannelsPerFrame else { return nil }
        let device = USBDevice(id: id, uid: uid, stream: streams[0], name: name, manufacturer: manufacturer,
                               channels: Int(f.mChannelsPerFrame), rate: f.mSampleRate)
        return device.supported ? device : nil
    }
}
