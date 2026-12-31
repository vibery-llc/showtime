import SwiftUI
import UniformTypeIdentifiers
import AVFoundation

struct OpenMixCheck: View {
    @Environment(\.openWindow) private var openWindow
    var body: some View {
        Button {
            NSApp.activate(ignoringOtherApps: true)
            openWindow(id: "mix-check")
        } label: { Label("Open Mix Check", systemImage: "waveform.badge.magnifyingglass") }
    }
}

/// Run independently of the production panel, speech recognition and camera following.
struct MixCheckApp: App {
    var body: some Scene {
        Window("Mix Check", id: "mix-check") { MixCheck() }
            .defaultSize(width: 740, height: 590)
    }
}

struct MixCheck: View {
    @State private var input = MixInput()
    @State private var ports = [MixInput.Port]()
    @State private var result: MixSnapshot?
    @State private var finished: Date?
    @State private var failure: String?
    @State private var busy = false

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Label("Mix Check", systemImage: "waveform").font(.title2.bold())
                Spacer()
                Label("Read only", systemImage: "lock").foregroundStyle(.secondary)
            }
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Picker("Board", selection: $input.board) {
                        ForEach(MixInput.Board.allCases, id: \.self) { Text($0.rawValue) }
                    }.frame(width: 188)
                    Spacer()
                    Picker("Source", selection: $input.live) {
                        Text("WAV file").tag(false)
                        Text("Live input").tag(true)
                    }.pickerStyle(.segmented).labelsHidden().frame(width: 210)
                }
                if input.live {
                    HStack {
                        Picker("Input", selection: $input.device) {
                            Text("Select an input").tag(MixInput.Port?.none)
                            ForEach(ports, id: \.uid) { port in
                                Text("\(port.name) · \(port.channels) in").tag(Optional(port))
                            }
                        }
                        Button { refresh() } label: { Label("Refresh", systemImage: "arrow.clockwise") }
                    }
                } else {
                    fileRow("Choose WAV…", url: $input.wav, type: .wav, hint: "Multichannel PCM · first seconds only")
                }
                fileRow("Choose patch…", url: $input.patch, type: .json,
                        hint: input.board == .cq18t ? "CQ rehearsal · 24 inputs at 48 kHz" : "Required · Dante receive map in JSON")
                if input.board == .cq18t && input.patch == nil {
                    Text("Click 6   ·   Track1 7/8   ·   Track2 15/16   ·   Main LR 23/24\nGuide and in-ears have no direct tap in this map.")
                        .font(.callout).foregroundStyle(.secondary)
                }
                Divider()
                HStack {
                    Stepper("\(input.seconds) s", value: $input.seconds, in: 1...8).fixedSize()
                    Spacer()
                    if let issue = input.issue(ports: ports) {
                        Text(issue).font(.callout).foregroundStyle(.secondary)
                    }
                    Button(input.live ? "Measure input" : "Analyze file") {
                        Task { await measure() }
                    }.buttonStyle(.borderedProminent).disabled(input.issue(ports: ports) != nil || busy)
                }
            }
            .disabled(busy)
            .padding(16).background(.quaternary.opacity(0.45), in: RoundedRectangle(cornerRadius: 12))
            if busy {
                ProgressView("Measuring \(input.seconds) s and analyzing channels…")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if let failure {
                ContentUnavailableView("Measurement unavailable", systemImage: "exclamationmark.triangle",
                                       description: Text(failure))
            } else if let result, let finished {
                readings(result, finished)
            } else {
                ContentUnavailableView("No measurement yet", systemImage: "waveform",
                    description: Text("Check the input map first. Audio stays on this Mac.\nNo playback, console changes or OBS connection."))
            }
        }
        .padding(22).frame(minWidth: 690, minHeight: 570)
        .onAppear { refresh() }
        .onChange(of: input.board) { _, _ in input.device = nil; input.patch = nil }
        .onChange(of: input) { _, _ in clear() }
    }

    private func fileRow(_ title: String, url: Binding<URL?>, type: UTType, hint: String) -> some View {
        HStack {
            Button(title) {
                let chooser = NSOpenPanel()
                chooser.allowedContentTypes = [type]
                chooser.allowsMultipleSelection = false
                if chooser.runModal() == .OK { clear(); url.wrappedValue = chooser.url }
            }.frame(minWidth: 132, alignment: .leading)
            Text(url.wrappedValue?.lastPathComponent ?? hint)
                .foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            Spacer()
            if url.wrappedValue != nil {
                Button("Clear") { url.wrappedValue = nil }.accessibilityLabel("Clear \(type == .wav ? "file" : "patch")")
            }
        }
    }

    private func readings(_ snapshot: MixSnapshot, _ time: Date) -> some View {
        VStack(alignment: .leading) {
            HStack {
                Text("Snapshot").font(.headline)
                Text(time, style: .time)
                Spacer()
                Text("\(snapshot.frames / snapshot.rate) s · \(snapshot.rate) Hz")
            }.foregroundStyle(.secondary)
            ScrollView {
                Grid(alignment: .trailing, horizontalSpacing: 22, verticalSpacing: 10) {
                    GridRow {
                        Text("Bus").gridColumnAlignment(.leading)
                        Text("Inputs")
                        Text("Peak dBFS")
                        Text("True peak dBTP")
                        Text("LUFS")
                    }.font(.caption.bold()).foregroundStyle(.secondary)
                    ForEach(snapshot.buses.keys.sorted(), id: \.self) { name in
                        if let bus = snapshot.buses[name] {
                            GridRow {
                                Text(name).lineLimit(1).truncationMode(.middle).help(name)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                Text(bus.channels.map(String.init).joined(separator: "/"))
                                Text(format(bus.peakDBFS))
                                Text(format(bus.truePeak)).foregroundStyle((bus.truePeak ?? -100) > -1 ? Color.orange : Color.primary)
                                Text(format(bus.lufs))
                            }.monospacedDigit()
                        }
                    }
                }
                Divider().padding(.vertical, 6)
                VStack(alignment: .leading, spacing: 6) {
                    Text("—  No reading for this window").foregroundStyle(.secondary)
                    ForEach(snapshot.notes.indices, id: \.self) { index in
                        Label(snapshot.notes[index], systemImage: "info.circle")
                    }
                }.font(.callout).frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private func format(_ value: Double?) -> String {
        value.map { String(format: "%.1f", $0) } ?? "—"
    }

    private func clear() { result = nil; failure = nil; finished = nil }
    private func refresh() {
        ports = MixInput.Port.available()
        if let device = input.device, !ports.contains(device) { input.device = nil }
        if input.live { clear() }
    }

    @MainActor private func measure() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        clear()
        if input.live, !(await AVCaptureDevice.requestAccess(for: .audio)) {
            failure = "Allow SHOWTIME microphone access in Privacy & Security to measure a live input."
            return
        }
        if let problem = input.issue(ports: input.live ? MixInput.Port.available() : []) {
            failure = problem
            return
        }
        do {
            result = try await MixSnapshot.read(board: input.board == .cq18t ? "cq18t" : "avantis",
                device: input.live ? input.device?.name : nil, wav: input.live ? nil : input.wav,
                patch: input.patch, seconds: input.seconds)
            finished = Date()
        } catch { failure = error.localizedDescription }
    }
}
