import SwiftUI

struct HALPanel: View {
    @ObservedObject var player: Player

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("HAL output diagnostics").font(.headline)
            Text("App buffers at return · Physical receipt by the mixer is unverified.")
                .foregroundStyle(.orange)
            if let report = player.halReport {
                details(report)
            } else {
                Text("No HAL run captured. Arming and silent checks do not deliver audio.")
                Text(player.device?.label ?? "No device selected").foregroundStyle(.secondary)
            }
        }
        .font(.callout).padding(18).frame(width: 570, alignment: .leading)
        .textSelection(.enabled)
    }

    private func details(_ report: HALReport) -> some View {
        let d = report.data
        let levels = report.levels
        return VStack(alignment: .leading, spacing: 7) {
            Text(report.summary).bold()
            if report.stopped {
                Text("Frozen at \(report.timestamp.formatted()) · Previous route").foregroundStyle(.orange)
            }
            Text(report.device.label + " · Stream \(report.device.stream)")
            Text("UID  " + report.device.uid).font(.caption).foregroundStyle(.secondary)
            if d.callbacks == 0 {
                Text("No output callback observed. Buffer layout unknown.")
            } else {
                Text("Callback device \(d.device) · \(d.buffers) buffer(s) · \(d.channels) channels · First buffer \(d.firstBytes) B")
                Text(d.validLayout ? "Interleaved Float32 · \(d.frames) frames per buffer" : "Rejected callback · No valid level reading")
            }
            Text("Stalls \(d.stalls + (report.watchdogStall ? 1 : 0)) · Max observed gap \(Double(d.maxGapNS) / 1e6, specifier: "%.2f") ms")
            Text(report.fault ?? "No fault reported").foregroundStyle(report.fault == nil ? Color.secondary : .orange)
            Divider()
            Text("After −5 dBFS ceiling · dBFS · \(d.measuredFrames) measured frames")
            Grid(horizontalSpacing: 10, verticalSpacing: 4) {
                GridRow {
                    ForEach(["Output", "Peak", "RMS", "Run peak", "Run RMS"], id: \.self) {
                        Text($0).frame(width: 90, alignment: .trailing)
                    }
                }.font(.caption.bold())
            }
            ScrollView {
                VStack(spacing: 4) {
                    ForEach(levels.indices, id: \.self) { index in
                        let level = levels[index]
                        HStack(spacing: 10) {
                            Text("\(index+1)").frame(width: 90, alignment: .trailing)
                            ForEach(Array([level.peak, level.rms, level.heldPeak, level.runRMS].enumerated()), id: \.offset) { _, value in
                                Text(HALReport.Level.db(value)).frame(width: 90, alignment: .trailing)
                                    .foregroundStyle((value ?? 0) > 0 ? Color.primary : .secondary)
                            }
                        }
                    }
                }.monospacedDigit()
            }.frame(height: 175)
            Text("Peak and RMS show the latest buffer. −∞ means silence. — means no measurement.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }
}
