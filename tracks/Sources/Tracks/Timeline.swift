import SwiftUI
import AVFoundation

struct Waveform: Equatable {
    let urls: [URL]
    let duration: Double

    nonisolated static func read(_ stem: Stem, duration: Double, bins: Int = 1200) async throws -> [Float] {
        let file = try AVAudioFile(forReading: stem.url)
        let format = file.processingFormat
        guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 8192),
              duration > 0, let data = buffer.floatChannelData else { throw RoutingError.changed }
        let scale = Double(bins) / (duration * format.sampleRate)
        var peaks = [Float](repeating: 0, count: bins)
        while file.framePosition < file.length {
            try Task.checkCancellation()
            let start = Int(file.framePosition)
            try file.read(into: buffer)
            guard buffer.frameLength > 0 else { break }
            for i in 0..<Int(buffer.frameLength) {
                let index = Int(Double(start + i) * scale)
                if index >= bins { return peaks }
                let sample = max(abs(data[0][i]), abs(data[Int(format.channelCount)-1][i]))
                if sample.isFinite { peaks[index] = max(peaks[index], min(1, sample)) }
            }
        }
        return peaks
    }
}

struct Timeline: View {
    @ObservedObject var player: Player
    @State private var peaks: [[Float]] = []
    @State private var failed = false

    private var source: Waveform { Waveform(urls: player.stems.map(\.url), duration: player.duration) }
    private var rows: CGFloat { min(196, max(98, CGFloat(player.stems.count) * 26)) }
    private var sections: [SongManifest.Marker] { player.sections }

    var body: some View {
        VStack(spacing: 10) {
            if !sections.isEmpty { controls }
            HStack(alignment: .bottom, spacing: 8) {
                VStack(alignment: .leading, spacing: 1) {
                    ForEach(player.stems.indices, id: \.self) { i in
                        let stem = player.stems[i]
                        Text(stem.name).lineLimit(1).truncationMode(.middle).font(.caption)
                            .foregroundStyle(stemColors[i % stemColors.count])
                            .frame(maxHeight: .infinity)
                            .help(stem.name)
                    }
                }.frame(width: 96, height: rows, alignment: .leading).clipped()
            GeometryReader { proxy in
                let width = proxy.size.width
                let head: CGFloat = sections.isEmpty ? 0 : 36
                ZStack(alignment: .topLeading) {
                    waves.frame(height: rows).offset(y: head)
                    ForEach(sections.indices, id: \.self) { i in
                        let start = sections[i].at
                        let end = i+1 < sections.count ? sections[i+1].at : player.duration
                        let span = width * ((end-start) / player.duration)
                        let queued = player.queuedSection == i
                        let current = player.currentSection == i
                        let tint: Color = queued ? .orange : current ? .mint : .white
                        Button {
                            if queued { player.cancelCue() } else { player.selectSection(i) }
                        } label: {
                            VStack(alignment: .leading, spacing: 0) {
                                Text(sections[i].label).font(.callout.weight(.semibold)).lineLimit(1)
                                    .foregroundStyle(tint).padding(.horizontal, min(7,span/6))
                                    .frame(width: span, height: head, alignment: .leading)
                                    .background(tint.opacity(current || queued ? 0.19 : 0.055))
                                Rectangle().fill(tint.opacity(current || queued ? 0.07 : 0.001))
                                    .frame(width: span, height: rows)
                            }.clipped().contentShape(Rectangle())
                                .overlay(alignment: .leading) { Rectangle().fill(tint.opacity(0.24)).frame(width: 1) }
                        }
                        .buttonStyle(.plain)
                        .help("\(sections[i].label) · \(String(format: "%.1f", end-start)) seconds")
                        .accessibilityLabel(sections[i].label)
                        .offset(x: width * start / player.duration)
                    }
                    Rectangle().fill(.white).frame(width: 2).shadow(radius: 2)
                        .offset(x: max(0, width * player.position / player.duration - 1)).allowsHitTesting(false)
                }.clipped()
            }.frame(height: rows + (sections.isEmpty ? 0 : 36))
            }
            if failed { Text("Waveform unavailable for one or more stems").font(.caption) }
        }
        .task(id: source) {
            peaks = []
            failed = false
            let duration = player.duration
            for stem in player.stems {
                do {
                    let row = try await Waveform.read(stem, duration: duration)
                    try Task.checkCancellation()
                    peaks.append(row)
                } catch {
                    if Task.isCancelled { return }
                    peaks.append([])
                    failed = true
                }
            }
        }
    }

    private var controls: some View {
        let next = player.queuedSection ?? ((player.currentSection ?? -1) + 1)
        return HStack {
            if player.repeatMode != .off {
                Text(player.repeatMode == .once ? "Repeating once" : "Looping").foregroundStyle(.orange)
            } else {
                Text(sections.indices.contains(next) ? "Next   " + sections[next].label : "End of song")
                    .foregroundStyle(player.queuedSection == nil ? Color.secondary : .orange)
            }
            Text("in \(Int(ceil(max(0,player.sectionEnd-player.position))))s").monospacedDigit()
            Spacer()
            if player.queuedSection != nil || player.repeatMode != .off {
                Button("Cancel cue") { player.cancelCue() }
            }
            Button { player.setRepeat(player.repeatMode == .once ? .off : .once) } label: {
                Label("Once", systemImage: "repeat.1")
            }.tint(player.repeatMode == .once ? .orange : .gray)
            Button { player.setRepeat(player.repeatMode == .loop ? .off : .loop) } label: {
                Label("Loop", systemImage: "repeat")
            }.tint(player.repeatMode == .loop ? .orange : .gray)
        }.buttonStyle(.borderedProminent).lineLimit(1)
    }

    private var waves: some View {
        let stereo = player.mode == .stereo
        let solo = player.stems.contains { $0.solo && (!stereo || $0.role == .music) }
        return VStack(spacing: 1) {
            ForEach(player.stems.indices, id: \.self) { i in
                let stem = player.stems[i]
                let gain = stereo && stem.role != .music ? 0 : stem.gain(soloing: solo)
                let samples = peaks.indices.contains(i) ? peaks[i] : []
                let color = stemColors[i % stemColors.count]
                Canvas { context, size in
                    guard !samples.isEmpty else { return }
                    let mid = size.height / 2
                    var path = Path()
                    for (j, peak) in samples.enumerated() where peak > 0 {
                        let x = size.width * (CGFloat(j)+0.5) / CGFloat(samples.count)
                        let height = mid * min(1, sqrt(CGFloat(peak * (gain == 0 ? 1 : gain))) * 1.8)
                        path.move(to: CGPoint(x: x, y: mid-height))
                        path.addLine(to: CGPoint(x: x, y: mid+height))
                    }
                    context.stroke(path, with: .color(color), lineWidth: max(1, size.width / CGFloat(samples.count)))
                }
                .background(color.opacity(0.05))
                .opacity(gain == 0 ? 0.16 : 0.88)
                .accessibilityLabel(stem.name + (gain == 0 ? " excluded" : ""))
            }
        }
    }
}
