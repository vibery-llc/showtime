import SwiftUI
import UniformTypeIdentifiers

public struct TracksWorkspace: View {
    private let standalone: Bool
    public init(standalone: Bool = false) { self.standalone = standalone }

    public var body: some View {
        Mixer(standalone: standalone).preferredColorScheme(.dark)
    }
}

private let mint = Color(red: 0.32, green: 0.93, blue: 0.76)
let stemColors: [Color] = [.mint, .cyan, .indigo, .pink, .yellow, .orange, .purple, .blue]

private let simulated = CommandLine.arguments.contains("--simulate-usb")
private let midiOut = MIDIOut()
/// `--set PATH` opens a set folder at launch; otherwise the last set opened.
private let launchSet: URL? = {
    let args = CommandLine.arguments
    if let i = args.firstIndex(of: "--set"), i + 1 < args.count { return URL(fileURLWithPath: args[i + 1]) }
    return UserDefaults.standard.string(forKey: "setPath").map { URL(fileURLWithPath: $0) }
}()
private let simulation = USBDevice(id: 9999, uid: "simulation", stream: 9998,
    name: "CQ18T - Audio", manufacturer: "Allen&Heath Ltd", channels: 24, rate: 48000)

struct Mixer: View {
    @StateObject private var player: Player
    @StateObject private var pad = AmbientPad()
    @State private var showRouting = false
    @State private var showMixer = false
    @State private var suppliedKey: String?
    @State private var shift = 0
    @State private var originals: [Stem] = []
    @State private var renderingKey: Task<Void, Never>?

    init(standalone: Bool = true) {
        let bench = CommandLine.arguments.contains("--usb-bench")
        let silent = simulated || CommandLine.arguments.contains("--offline") ||
            (!standalone && !bench && !CommandLine.arguments.contains("--tracks-stereo"))
        _player = StateObject(wrappedValue: Player(offlineOnly: silent, benchEnabled: bench))
    }

    @State private var devices: [USBDevice] = []
    @State private var showHAL = false
    @State private var confirmArm = false
    @State private var renderTask: Task<Void, Never>?
    @State private var result: String?
    @State private var title = "No song loaded"
    @State private var demoTask: Task<Void, Never>?
    private var preparing: Bool { demoTask != nil || renderingKey != nil }
    @State private var demoFolder: URL?
    @State private var error: String?
    @State private var picking = false
    @State private var scrubbing = false
    @State private var preview = 0.0
    @State private var songs: [SongFolder] = []
    @State private var setURL: URL?
    @State private var current: SongFolder?
    @State private var pickingSet = false

    var body: some View {
        HStack(spacing: 0) {
            setList.disabled(renderingKey != nil || renderTask != nil)
            main
        }
        .background(Color(red: 0.065, green: 0.073, blue: 0.094))
        .onAppear {
            if !player.offlineOnly { player.sendSlide = { midiOut.tap(note: $0) } }
            if let launchSet, songs.isEmpty { openSet(launchSet) }
        }
    }

    private var setList: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("RUNDOWN").tracking(2).bold().font(.caption).padding(.top, 34)
            if songs.isEmpty {
                Text("Open a folder of song folders.").foregroundStyle(.secondary).font(.callout)
            }
            ScrollView {
                ForEach(Array(songs.enumerated()), id: \.element.id) { n, song in
                    Button { choose(song) } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Text("\(n + 1)").monospacedDigit().foregroundStyle(.secondary)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(song.title).font(.headline).lineLimit(1)
                                if current == song, let key = pad.key, shift != 0 {
                                    Text("Key " + key.name + " · Transposed").font(.caption).foregroundStyle(mint)
                                } else if let sub = song.manifest?.subtitle, !sub.isEmpty {
                                    Text(sub).font(.caption).foregroundStyle(.secondary)
                                }
                            }
                            Spacer()
                        }
                        .padding(10)
                        .background(current == song ? mint.opacity(0.18) : .white.opacity(0.04),
                                    in: RoundedRectangle(cornerRadius: 8))
                    }.buttonStyle(.plain)
                }
                .disabled(player.playing || preparing)
            }
            Button("Open set…") { pickingSet = true }.disabled(player.playing)
            Text(player.offlineOnly ? "Silent rehearsal · MIDI off" : midiOut.ready ? "Lyrics follow over MIDI · \(MIDIOut.name)" : "MIDI unavailable")
                .font(.caption).foregroundStyle(.secondary)
        }
        .padding(.horizontal, 16).padding(.bottom, 24)
        .frame(width: 230)
        .background(.black.opacity(0.25))
        .fileImporter(isPresented: $pickingSet, allowedContentTypes: [.folder]) { result in
            if case .success(let url) = result { openSet(url) }
        }
    }

    private func openSet(_ url: URL) {
        do {
            songs = try SongFolder.set(url)
            setURL = url
            UserDefaults.standard.set(url.path, forKey: "setPath")
        } catch { self.error = error.localizedDescription }
    }

    private func choose(_ song: SongFolder) {
        guard !player.playing else { return }
        do {
            let fresh = try SongFolder.read(song.url)
            try player.load(fresh)
            newSong()
            current = fresh
            title = fresh.title
            clearDemo()
            if player.mode == .usb {
                refresh()
                if let prior = player.rehearsalDevice, devices.contains(prior) {
                    player.selectUSB(prior)
                } else if let saved = fresh.manifest?.usb?.keys,
                   let match = devices.first(where: { d in saved.contains { d.name.localizedCaseInsensitiveContains($0) } }) {
                    player.selectUSB(match)
                }
            }
        } catch { self.error = error.localizedDescription }
    }

    private var recordedKey: String? { suppliedKey ?? player.manifest?.key }

    private func newSong() {
        originals = player.stems
        shift = 0
        suppliedKey = nil
        pad.follow(SongKey(player.manifest?.key))
        showMixer = player.mode != .stereo || player.stems.contains { $0.role == .unassigned }
    }

    private var keyPicker: some View {
        Menu {
            if SongKey(recordedKey) == nil {
                Section("Confirm recorded key") {
                    ForEach(["Major", "Minor"], id: \.self) { quality in
                        Menu(quality) {
                            ForEach(SongKey.names, id: \.self) { root in
                                let name = root + (quality == "Minor" ? "m" : "")
                                Button(name) { suppliedKey = name; pad.follow(SongKey(name)) }
                            }
                        }
                    }
                }
            } else {
                Section("Transpose music and pad · check Presenter separately") {
                    ForEach(-6...6, id: \.self) { offset in
                        let name = SongKey(recordedKey, shift: offset)?.name ?? ""
                        Button(name + (offset == 0 ? " · Original" : String(format: "   %+.0f", Double(offset)))) {
                            transpose(offset)
                        }
                    }
                }
            }
        } label: {
            Text(pad.key.map { "Key  " + $0.name } ?? "Set key")
        }.fixedSize().disabled(player.playing || player.stayArmed || player.preparingUSB || player.armed)
    }

    private func transpose(_ offset: Int) {
        guard offset != shift, let key = SongKey(recordedKey, shift: offset), !player.playing,
              !player.stayArmed, !player.armed, !player.preparingUSB, !preparing else { return }
        if shift == 0 { originals = player.stems }
        let stems = originals
        renderingKey = Task {
            defer { renderingKey = nil }
            do {
                let result = try await Transposition.render(stems: stems, semitones: offset)
                defer { result.cleanup() }
                try Task.checkCancellation()
                try player.replaceMusic(result.urls)
                shift = offset
                pad.follow(key)
            } catch is CancellationError { }
            catch { self.error = error.localizedDescription }
        }
    }

    private var padStrip: some View {
        HStack(spacing: 14) {
            Button {
                if pad.active { pad.fadeOut() }
                else {
                    do { try pad.start(silent: player.offlineOnly) }
                    catch { self.error = error.localizedDescription }
                }
            } label: {
                Label(pad.active ? "Fade pad" : "Start pad", systemImage: "waveform")
            }.disabled(pad.key == nil || pad.transitioning)
            .buttonStyle(.borderedProminent).tint(pad.active ? mint : .gray)
            if let key = pad.key {
                Label("Key " + key.name, systemImage: "lock.fill").foregroundStyle(mint)
            } else { Text("Set the recorded song key first").foregroundStyle(.secondary) }
            if pad.transitioning { ProgressView().controlSize(.small) }
            Spacer()
            Picker("Pad sound", selection: $pad.tone) {
                ForEach(AmbientPad.Tone.allCases, id: \.self) { Text($0.rawValue) }
            }.labelsHidden().frame(width: 112).disabled(pad.transitioning)
            Image(systemName: "speaker.wave.2").foregroundStyle(.secondary)
            Slider(value: $pad.level, in: 0...1).frame(width: 120).tint(mint).accessibilityLabel("Pad level")
            Text("\(Int(pad.level * 100))%").monospacedDigit().frame(width: 38)
        }.padding(12).background(.white.opacity(0.055), in: RoundedRectangle(cornerRadius: 12))
    }

    private var section: String? {
        player.currentSection.map { player.sections[$0].label }
    }

    private var main: some View {
        VStack(spacing: 14) {
            HStack {
                Image(systemName: "waveform").foregroundStyle(mint).font(.title)
                Text("SHOWTIME").bold().tracking(2)
                Text("Tracks").foregroundStyle(.secondary)
                Spacer()
                Button("Load demo", action: demo)
                Button("Open stems…") { picking = true }
                    .keyboardShortcut("o")
            }
            .controlSize(.large)
            .disabled(preparing || player.playing)
            ScrollView {
                VStack(spacing: 14) {
                    if player.stems.isEmpty {
                        ContentUnavailableView("Select a song from the rundown", systemImage: "waveform",
                            description: Text("Or open a set folder to see its songs, sections and stems."))
                            .frame(height: 300)
                    } else {
                        if player.mode != .split { transport }
                        if player.mode == .stereo && !player.benchEnabled { padStrip }
                        DisclosureGroup("Stem mixer  ·  \(player.stems.count)", isExpanded: $showMixer) {
                            ForEach(player.stems.indices, id: \.self) { row($0) }
                        }.padding(14).background(.white.opacity(0.045), in: RoundedRectangle(cornerRadius: 12))
                    }
                    DisclosureGroup("Routing  ·  " + player.mode.rawValue, isExpanded: $showRouting) {
                        routing.padding(.top, 10)
                    }.padding(14).background(.white.opacity(0.045), in: RoundedRectangle(cornerRadius: 12))
                }.padding(1)
            }
            .disabled(renderingKey != nil)
            if renderingKey != nil { ProgressView("Rendering music in the new key…").controlSize(.small) }
            HStack {
                Label(outputStatus, systemImage: "speaker.wave.2")
                Spacer()
                Text("Presenter key is separate").foregroundStyle(shift == 0 ? Color.secondary : .orange)
                Button("Stop all") { player.endLive(); pad.stop() }.foregroundStyle(.red)

            }.font(.callout).foregroundStyle(.secondary)
        }
        .disabled(renderTask != nil)
        .onAppear { if player.mode == .usb { refresh() } }
        .onReceive(Timer.publish(every: 1, on: .main, in: .common).autoconnect()) { _ in
            if player.mode == .usb { refresh() }
        }
        .onChange(of: player.stems) { _, _ in result = nil }
        .padding(22)
        .frame(minWidth: 850, minHeight: 630)
        .fileImporter(isPresented: $picking, allowedContentTypes: [.wav, .aiff],
                      allowsMultipleSelection: true) { result in
            do {
                let urls = try result.get()
                guard let first = urls.first else { return }
                try player.load(urls)
                newSong()
                current = nil
                title = urls.count == 1 ? first.deletingPathExtension().lastPathComponent :
                    first.deletingLastPathComponent().lastPathComponent
                clearDemo()
            } catch { self.error = error.localizedDescription }
        }
        .alert("Tracks", isPresented: Binding(get: { error != nil || player.playbackError != nil },
              set: { if !$0 { error = nil; player.playbackError = nil } })) {
            Button("OK") {}
        } message: { Text(error ?? player.playbackError ?? "") }
        .onDisappear { pad.stop(); renderingKey?.cancel(); renderTask?.cancel(); demoTask?.cancel(); player.unload(); clearDemo() }
    }

    private var routing: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Picker("Output", selection: Binding(get: { player.mode }, set: {
                    result = nil
                    pad.stop()
                    player.setMode($0)
                    showMixer = $0 != .stereo
                    refresh()
                })) {
                    ForEach(OutputMode.allCases, id: \.self) { Text($0.rawValue) }
                }.pickerStyle(.segmented).frame(width: 475).disabled(preparing)
                Spacer()
                if player.mode == .split {
                    Group {
                        Button("Check split") { render(nil) }
                        Button("Save WAV…", action: save)
                    }.disabled(preparing || player.stems.isEmpty)
                } else if player.mode == .stereo {
                    Text("Cue unavailable · excluded from stereo").foregroundStyle(.orange)
                }
            }
            if player.mode == .split {
                Text(preparing ? "Preparing demo…" : title).font(.headline).lineLimit(1)
                Text("L  Music   /   R  Click + guide     •     Stereo is downmixed to mono on each side.")
                Text("One stereo file, not independent multichannel routing. Never send a summed mix to FOH.")
                    .foregroundStyle(.orange)
                Text(renderTask != nil ? "Rendering…" : result ?? "Check the full song silently, with current mute, solo and gain.")
                    .monospacedDigit()
            }
            if player.mode == .usb { usbPanel }
            if player.stems.contains(where: { $0.role == .unassigned }) {
                Text("Assign every stem. Only mark files Music after checking they contain no cues.")
                    .foregroundStyle(.orange)
            }
        }.font(.callout)
    }

    private var outputStatus: String {
        if player.mode == .split || player.offlineOnly { return "Offline · No device playback" }
        if player.mode == .stereo { return player.benchEnabled ? "Stereo disabled in bench mode" : "System output · Music only" }
        if player.playing { return "USB running · −5 dBFS ceiling" }
        if player.preparingUSB { return "Preparing USB · No playback" }
        if player.stayArmed { return player.armed ? "USB armed · stays armed between songs" : "USB preparing next song…" }
        return player.armed ? "USB armed · −5 dBFS ceiling" : "USB disarmed"
    }

    private func refresh() {
        let current = simulated ? [simulation] : USBDevice.available()
        if current != devices { devices = current }
        if let selected = player.device, !current.contains(selected) {
            renderTask?.cancel()
            result = nil
        }
        player.refreshUSB(current)
    }

    private var usbPanel: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Picker("Device", selection: Binding(get: { player.device }, set: {
                    result = nil
                    player.selectUSB($0)
                })) {
                    Text(devices.isEmpty ? "No supported USB interface" : "Select USB interface…")
                        .tag(nil as USBDevice?)
                    ForEach(devices, id: \.self) { device in
                        Text(simulated ? "Simulated CQ-18T · 24 outputs" : device.label).tag(Optional(device))
                    }
                }.frame(maxWidth: 465)
                Spacer()
                Button("Check silently") {
                    result = "Checking silently…"
                    renderTask = Task {
                        defer { renderTask = nil }
                        do {
                            let peaks = try await player.previewUSB()
                            let active = peaks.indices.filter { peaks[$0] > 0 }.map { String($0+1) }
                            result = "Simulated signal · " + (active.isEmpty ? "silent" : "outputs " + active.joined(separator: ", "))
                        } catch is CancellationError { result = nil }
                        catch { result = nil; self.error = error.localizedDescription }
                    }
                }.disabled(player.playing || player.usbProblem != nil)
                if player.benchEnabled {
                    Button(player.stayArmed ? "Stop USB output" : player.preparingUSB ? "Cancel preload" : "Arm USB…") {
                        if player.stayArmed || player.preparingUSB { player.endLive() } else { confirmArm = true }
                    }.disabled((player.playing && !player.stayArmed) || (player.usbProblem != nil && !player.stayArmed))
                    .alert("Arm USB output for this session?", isPresented: $confirmArm) {
                        Button("Cancel", role: .cancel) {}
                        Button("Arm USB") {
                            do { try player.goLive() } catch { self.error = error.localizedDescription }
                        }
                    } message: {
                        Text("It stays armed for every song until you press Stop USB output, change device or mode, or the device faults. Verify speaker isolation, low gain and cue routing. USB peaks are capped at −5 dBFS. Play starts audio.")
                    }
                } else { Text("USB playback locked").foregroundStyle(.orange) }
            }
            if player.device?.isCQ == true {
                HStack(spacing: 12) {
                    Button {
                        result = nil
                        player.applyCQPatch()
                        showMixer = true
                    } label: {
                        Label(player.cqPatch ? "Reset CQ patch" : "Apply CQ patch", systemImage: "slider.horizontal.3")
                    }.disabled(player.playing || player.stems.isEmpty || player.stayArmed || player.preparingUSB)
                    Text("Track1  7/8     Track2  15/16     Click  6     Guide  19/20")
                        .font(.callout.monospacedDigit()).foregroundStyle(player.cqPatch ? mint : .secondary)
                }
            }
            Text(player.usbNotice ?? player.usbProblem ?? result ?? "Music in stereo · Cue in mono · −5 dBFS ceiling")
                .foregroundStyle(player.usbProblem == nil ? mint : .orange)
            HStack {
                Button("HAL diagnostics") { showHAL = true }
                    .popover(isPresented: $showHAL) { HALPanel(player: player) }
                Text(player.halReport?.summary ?? "No HAL measurements")
                if let fault = player.halReport?.fault {
                    Text(fault).foregroundStyle(.orange).lineLimit(1)
                }
            }
            Text(player.device?.isCQ == true ?
                (player.cqPatch ? "CQ patch active · Guide is dual mono. Verify Click and Guide are off Main LR and sent only to Out 5/6." :
                 "Custom routing · Apply CQ patch for separate click and guide. Check sends on the desk.") :
                "Choose a stereo pair per Music stem and a separate mono output per Cue. Physical routing unverified.")
                .foregroundStyle(.secondary)
        }.disabled(preparing)
    }

    private func save() {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.wav]
        panel.nameFieldStringValue = "Split - Music L - Cue R.wav"
        panel.message = "Choose a new filename. Existing files will not be replaced."
        if panel.runModal() == .OK, let url = panel.url { render(url) }
    }

    private func render(_ destination: URL?) {
        let job = SplitRender(stems: player.stems)
        result = nil
        renderTask = Task {
            defer { renderTask = nil }
            let worker = Task.detached { try job.run(to: destination) }
            do {
                let report = try await withTaskCancellationHandler {
                    try await worker.value
                } onCancel: { worker.cancel() }
                result = (destination == nil ? "" : "Saved  •  ") + report.summary
            } catch { self.error = error.localizedDescription }
        }
    }

    private var transport: some View {
        VStack(spacing: 12) {
            HStack(spacing: 14) {
                Button {
                    do {
                        if player.playing { player.pause() }
                        else if player.offlineOnly { player.rehearse() }
                        else { try player.play() }
                    } catch { self.error = error.localizedDescription }
                } label: {
                    Image(systemName: player.playing ? "pause.fill" : "play.fill")
                        .font(.title2).frame(width: 52, height: 52)
                        .foregroundStyle(.black).background(mint, in: Circle())
                }.keyboardShortcut(.space, modifiers: [])
                    .disabled(!player.playing && (pad.transitioning ||
                        (player.mode == .usb && !player.offlineOnly && !player.armed && !player.stayArmed)))
                    .accessibilityLabel(player.playing ? "Pause" : "Play")
                Button { player.stop() } label: {
                    Image(systemName: "stop.fill").font(.title3).frame(width: 36, height: 36)
                }.accessibilityLabel("Stop")
                VStack(alignment: .leading, spacing: 5) {
                    Text(preparing ? "Preparing demo…" : title).font(.title2.bold()).lineLimit(1)
                    HStack(spacing: 10) {
                        Text(player.playing ? "PLAYING" : player.position > 0 ? "PAUSED" : "STOPPED")
                            .font(.caption.bold()).tracking(1.5).foregroundStyle(mint)
                        if let section { Text(section.uppercased()).font(.caption.bold()).tracking(1.5) }
                        if let slide = player.lastSlide?.slide {
                            Text("Lyrics → slide \(slide + 1)").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
                Spacer()
                keyPicker
                Text(clock(scrubbing ? preview : player.position)).font(.system(size: 30, weight: .medium))
                Text("/  " + clock(player.duration)).foregroundStyle(.secondary)
            }.buttonStyle(.plain).monospacedDigit()
            if player.duration > 0 {
                Timeline(player: player)
                    .disabled(player.preparingUSB)
            }
            Slider(value: Binding(
                get: { scrubbing ? preview : player.position },
                set: { if scrubbing { preview = $0 } else { player.seek($0) } }
            ), in: 0...max(0.001, player.duration), onEditingChanged: { editing in
                if editing { preview = player.position } else { player.seek(preview) }
                scrubbing = editing
            })
                .padding(.leading,104).accessibilityLabel("Song position").tint(mint)
        }
        .disabled(player.duration == 0 || preparing ||
                  (player.mode == .stereo && player.benchEnabled) ||
                  player.stems.contains(where: { $0.role == .unassigned }))
        .padding(18).background(.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 16))
    }

    private func row(_ i: Int) -> some View {
        let stem = player.stems[i]
        let color = stemColors[i % stemColors.count]
        return HStack(spacing: 12) {
            Capsule().fill(color).frame(width: 4, height: 29)
            Text(String(format: "%02d", i+1)).monospacedDigit().foregroundStyle(.secondary)
            Text(stem.name).font(.headline).lineLimit(1).help(stem.name)
            Spacer()
            if player.mode == .usb {
                Picker("Output for " + stem.name, selection: Binding(
                    get: { player.outputs.indices.contains(i) ? player.outputs[i] : 0 },
                    set: { result = nil; player.mapUSB($0, to: i) }
                )) {
                    Text("Unassigned").tag(0)
                    if player.device?.isCQ == true && stem.role == .cue && player.outputs.indices.contains(i) && [15, 16].contains(player.outputs[i]) {
                        Text("Remap cue").tag(player.outputs[i]).disabled(true)
                    }
                    if let device = player.device {
                        ForEach(device.options(stem.role, rehearsal: player.cqPatch).filter { first in
                            !device.isCQ || stem.role != .cue || first < 15 || first == 19
                        }, id: \.self) { first in
                            Text(device.channelName(first, role: stem.role, rehearsal: player.cqPatch)).tag(first)
                        }
                    }
                }.labelsHidden().frame(width: 142)
                    .disabled(player.device == nil || stem.role == .unassigned || player.playing)
            }
            Picker("Route", selection: Binding(get: { stem.role }, set: { result = nil; player.assign($0, to: i) })) {
                ForEach(Role.allCases, id: \.self) { Text($0.rawValue) }
            }.labelsHidden().frame(width: 105)
                .disabled(Role.initial(stem.name) == .cue || player.playing || shift != 0)
                .help("Click, guide, count-in, cue, split and metronome names are locked to Cue.")
            Group {
                mixButton("M", stem.muted, .orange) { player.toggleMute(i) }
                    .accessibilityLabel("Mute " + stem.name)
                mixButton("S", stem.solo, mint) { player.toggleSolo(i) }
                    .accessibilityLabel("Solo " + stem.name)
                Slider(value: Binding(get: { player.stems.indices.contains(i) ? player.stems[i].volume : 0 },
                                      set: { player.setVolume(i, $0) }), in: 0...1)
                    .frame(width: 166).tint(color).accessibilityLabel(stem.name + " volume")
                Text("\(Int((stem.volume * 100).rounded()))%").monospacedDigit()
                    .frame(width: 48, alignment: .trailing)
            }.disabled(stem.role == .cue && player.mode == .stereo)
        }.padding(12).background(.white.opacity(0.045), in: RoundedRectangle(cornerRadius: 10))
    }

    private func mixButton(_ label: String, _ active: Bool, _ color: Color,
                           action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(label).bold().frame(width: 36, height: 30)
                .foregroundStyle(active ? .black : .white)
                .background(active ? color : .white.opacity(0.09), in: RoundedRectangle(cornerRadius: 6))
        }.buttonStyle(.plain).accessibilityValue(active ? "On" : "Off")
    }

    private func clock(_ seconds: Double) -> String {
        String(format: "%02d:%02d", Int(seconds)/60, Int(seconds)%60)
    }

    private func clearDemo() {
        if let demoFolder { try? FileManager.default.removeItem(at: demoFolder) }
        demoFolder = nil
    }

    private func demo() {
        demoTask = Task {
            defer { demoTask = nil }
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            do {
                try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
                let urls = try await Task.detached { try Demo.write(to: folder, rate: 48000) }.value
                try Task.checkCancellation()
                try player.load(urls)
                newSong()
                clearDemo()
                demoFolder = folder
                for i in 0..<3 { player.assign(.music, to: i) }
                title = "First Light  ·  96 BPM"
                current = nil
            } catch {
                try? FileManager.default.removeItem(at: folder)
                self.error = error.localizedDescription
            }
        }
    }
}
