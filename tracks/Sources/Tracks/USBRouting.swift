import AVFoundation
import TracksHAL

struct USBError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

struct USBRoute {
    let device: USBDevice
    let outputs: [Int] // one-based, zero is deliberately unassigned

    var rehearsal = false

    func validate(_ roles: [Role]) throws {
        guard device.supported else { throw USBError("Unsupported USB stream.") }
        guard roles.count == outputs.count, roles.contains(.music), roles.contains(.cue) else {
            throw USBError("Assign at least one Music and one Cue stem.")
        }
        if device.isCQ && !rehearsal && zip(roles, outputs).contains(where: { $0 == .cue && ($1 == 15 || $1 == 16) }) {
            throw USBError("Cue on Track2. Apply the CQ rehearsal patch or remap the cue.")
        }
        var music = Set<Int>(), cues = Set<Int>()
        for (role, first) in zip(roles, outputs) {
            guard device.options(role, rehearsal: rehearsal).contains(first) else {
                throw USBError("Choose an available output for every stem.")
            }
            if role == .music { music.formUnion([first, first + 1]) }
            else { cues.insert(first) }
        }
        guard music.isDisjoint(with: cues) else {
            throw USBError("Music and Cue overlap. Choose separate outputs.")
        }
    }
}

// No hardware connection until start. One bounded PCM snapshot, one HAL clock.
final class USBSession {
    let device: USBDevice
    private let handle: OpaquePointer
    var fault: Bool { tr_fault(handle) }
    var finished: Bool { tr_finished(handle) }
    var seconds: Double { Double(tr_position(handle)) / device.rate }

    var cursor: (seconds: Double, jumps: UInt32) {
        let value = tr_cursor(handle)
        return (Double(UInt32(truncatingIfNeeded: value)) / device.rate, UInt32(value >> 32))
    }

    func schedule(_ jump: (boundary: Double, target: Double)?, loop: Bool) {
        guard let jump else { tr_jump(handle, 0, 0, false); return }
        let boundary = UInt32((jump.boundary * device.rate).rounded())
        let target = UInt32((jump.target * device.rate).rounded())
        tr_jump(handle, boundary, target, loop)
    }

    init(route: USBRoute, stems: [Stem]) throws {
        try route.validate(stems.map(\.role))
        device = route.device
        guard let session = tr_create(device.id, device.stream, UInt32(device.channels),
                                      device.rate, UInt32(stems.count)) else {
            throw USBError("Cannot allocate USB session.")
        }
        handle = session
        // A fully initialized throwing class initializer runs deinit on failure.
        var remaining = 512 * 1024 * 1024
        for (i, stem) in stems.enumerated() {
            let file = try AVAudioFile(forReading: stem.url)
            let format = file.processingFormat
            guard format.sampleRate == device.rate, (1...2).contains(format.channelCount) else {
                throw USBError("Export mono or stereo stems at \(Int(device.rate)) Hz. Device rate unchanged.")
            }
            let n = Int(file.length)
            guard n > 0, n <= remaining / 8, n <= 16_777_216 else {
                throw USBError("USB preload limit exceeded (512 MiB total, 128 MiB per stereo part).")
            }
            remaining -= n * 8
            guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 8192) else {
                throw USBError("Cannot allocate PCM buffer.")
            }
            var stereo = [Float](repeating: 0, count: 2*n)
            var offset = 0
            while offset < n {
                try Task.checkCancellation()
                let requested = min(8192, n - offset)
                try file.read(into: buffer, frameCount: AVAudioFrameCount(requested))
                let count = Int(buffer.frameLength)
                guard count > 0, count <= requested, let data = buffer.floatChannelData else {
                    throw RoutingError.changed
                }
                let left = data[0], right = data[Int(format.channelCount) - 1]
                for j in 0..<count {
                    guard left[j].isFinite, right[j].isFinite else { throw RoutingError.changed }
                    stereo[(offset+j)*2] = left[j]
                    stereo[(offset+j)*2+1] = right[j]
                }
                offset += count
            }
            let channel = UInt32(route.outputs[i] - 1)
            let cue = stem.role == .cue
            let dualMono = cue && route.rehearsal && channel == 18
            let right = cue && !dualMono ? channel : channel + 1
            guard tr_add(session, UInt32(i), stereo, UInt32(n), channel, right, cue)
            else { throw USBError("USB route rejected.") }
        }
        mix(stems)
    }

    deinit { tr_destroy(handle) }

    func mix(_ stems: [Stem]) {
        let solo = stems.contains(where: \.solo)
        for (i, stem) in stems.enumerated() {
            tr_gain(handle, UInt32(i), stem.gain(soloing: solo))
        }
    }

    func diagnostics(final: Bool = false) -> HALReport {
        if final { tr_end(handle) }
        var data = TRDiagnostics()
        tr_snapshot(handle, &data)
        return HALReport(device: device, data: data, stopped: final)
    }

    func start(at seconds: Double) throws {
        guard USBDevice.inspect(device.id) == device, seconds.isFinite, seconds >= 0,
              (seconds * device.rate).rounded() < Double(UInt32.max),
              // Rounded, so a pause and resume lands on the same frame rather than one earlier.
              tr_start(handle, UInt32((seconds * device.rate).rounded()), device.uid) else {
            throw USBError("USB start refused. Recheck device, format and routing. No fallback.")
        }
    }

    // Consume a fresh session in memory. It is discarded after inspection.
    func preview() throws -> [Float] {
        var peaks = [Float](repeating: 0, count: device.channels)
        var block = [Float](repeating: 0, count: device.channels * 512)
        while !finished {
            try Task.checkCancellation()
            guard tr_render(handle, device.id, UInt32(device.channels), &block, 512)
            else { throw USBError("USB simulation failed.") }
            for i in block.indices {
                let ch = i % device.channels
                peaks[ch] = max(peaks[ch], abs(block[i]))
            }
        }
        return peaks
    }
}
