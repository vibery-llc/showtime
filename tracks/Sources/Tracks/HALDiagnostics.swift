import Foundation
import TracksHAL

// Snapshot and dB conversion live on the control side. No HAL calls here.
struct HALReport {
    let device: USBDevice
    let timestamp = Date()
    let data: TRDiagnostics
    var stopped = false
    var failure: String?
    var watchdogStall = false

    var fault: String? {
        switch Int(data.faultCode) {
        case TRFaultNone: return failure
        case TRFaultLayout: return "Invalid output buffer layout"
        case TRFaultDevice: return "Wrong callback device"
        case TRFaultStall: return "Callback gap or invalid clock"
        case TRFaultConfiguration: return "Device or stream configuration changed"
        case TRFaultRender: return "Render failed or session invalidated"
        case TRFaultStart: return "HAL start failed"
        default: return "Unknown HAL fault"
        }
    }

    var summary: String {
        let label = stopped ? "Last run" : "Live HAL"
        return "\(label) · \(data.callbacks) callbacks · \(data.renderedFrames) rendered frames"
    }

    struct Level {
        let peak, rms, heldPeak, runRMS: Double?
        static func db(_ amplitude: Double?) -> String {
            guard let amplitude else { return "—" }
            return amplitude > 0 ? String(format: "%.1f", 20 * log10(amplitude)) : "−∞"
        }
    }

    var levels: [Level] {
        var copy = data
        return (0..<device.channels).map { i in
            let l = tr_level(&copy, UInt32(i))
            return Level(
                peak: data.frames > 0 ? Double(l.peak) : nil,
                rms: data.frames > 0 ? sqrt(l.squares / Double(data.frames)) : nil,
                heldPeak: data.measuredFrames > 0 ? Double(l.heldPeak) : nil,
                runRMS: data.measuredFrames > 0 ? sqrt(l.totalSquares / Double(data.measuredFrames)) : nil)
        }
    }
}
