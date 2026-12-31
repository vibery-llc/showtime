import SwiftUI

/// The menu bar, Presenter and Settings all use the same display assignments.
struct OutputPicker: View {
    @ObservedObject var screens: Screens
    let kind: String
    let title: String

    var body: some View {
        let selected = screens.chosen[kind]
        Picker(title, selection: Binding(get: { screens.chosen[kind] },
                                         set: { screens.choose(kind, display: $0) })) {
            Text("Off").tag(String?.none)
            if let selected, let reason = screens.blocked(kind, display: selected) {
                Text("Paused · " + reason).tag(Optional(selected)).disabled(true)
            }
            ForEach(screens.displays.filter { screens.blocked(kind, display: $0.id) == nil }, id: \.id) {
                Text($0.label).tag(Optional($0.id))
            }
        }
    }
}

struct DisplayRouting: View {
    @ObservedObject var screens: Screens

    var body: some View {
        Section("Screen outputs") {
            ForEach(Screens.kinds, id: \.0) { kind, title in
                OutputPicker(screens: screens, kind: kind, title: title)
            }
            Text("Changes apply immediately. Each output needs its own extended display. The main display and screens with operator windows are reserved.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if let problem = screens.problem {
                Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
            }
        }
    }
}

struct PresenterToolbar: ToolbarContent {
    @ObservedObject var screens: Screens
    @State private var showingOutputs = false

    var body: some ToolbarContent {
        ToolbarItem {
            Button { showingOutputs.toggle() } label: {
                Label("Outputs", systemImage: "rectangle.on.rectangle").labelStyle(.titleAndIcon)
            }
            .popover(isPresented: $showingOutputs) {
                Form { DisplayRouting(screens: screens) }
                    .formStyle(.grouped)
                    .frame(width: 460, height: 340)
            }
        }
        ToolbarItem { AppSettingsLink() }
    }
}

struct AppSettingsLink: View {
    var body: some View {
        SettingsLink {
            Label("Mac settings", systemImage: "gearshape").labelStyle(.titleAndIcon)
        }
    }
}

struct MixerControls: View {
    @ObservedObject var spine: Spine

    var body: some View {
        let names = Set(spine.inputs.map(\.name))
        Picker("Mixer input", selection: Binding(get: { spine.mixerDevice }, set: spine.chooseMixer)) {
            Text("Off").tag("")
            if !spine.mixerDevice.isEmpty && !names.contains(spine.mixerDevice) {
                Text(spine.mixerDevice + " · disconnected").tag(spine.mixerDevice).disabled(true)
            }
            ForEach(names.sorted(), id: \.self) { name in
                let matches = spine.inputs.filter { $0.name == name }
                let detail = matches.count == 1 ? String(matches[0].channels) + " in" : "duplicate name"
                Text(name + " · " + detail).tag(name).disabled(matches.count != 1)
            }
        }
        .disabled(!spine.running)
        if let error = spine.mixerError {
            Label(error, systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
        }
        Label(spine.running ? spine.mixerStatus : "Start the local service to choose an input.", systemImage: "waveform")
            .font(.callout).foregroundStyle(.secondary)
        Text("Feeds Levels and camera following. Choose the microphone for speech separately below.")
            .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
    }
}

struct ListeningControls: View {
    @ObservedObject var spine: Spine

    var body: some View {
        Picker("Listen from", selection: Binding(get: { spine.listenFrom }, set: { spine.choose(input: $0) })) {
            Text("System default input").tag(String?.none)
            ForEach(spine.inputs) { Text("\($0.name) (\($0.channels) in)").tag(Optional($0.uid)) }
        }
        Picker("Channel", selection: Binding(get: { spine.channel }, set: { spine.choose(channel: $0) })) {
            Text("All channels mixed").tag(0)
            ForEach(1..<(max(spine.channelCount, 1) + 1), id: \.self) { Text("Channel \($0)").tag($0) }
        }
    }
}

struct ServiceControls: View {
    @ObservedObject var spine: Spine

    var body: some View {
        Text(spine.running ? "Spine running on port \(String(Spine.port))" : "Spine not running")
        if let problem = spine.problem { Text(problem) }
        if !spine.running { Button("Start the spine") { spine.startSpine() } }
        if spine.running {
            Text(spine.obsLine)
            if !spine.obsUp { Button("Open OBS") { spine.openOBS() } }
            ForEach(spine.problems.prefix(5), id: \.self) { Text("⚠ \($0)") }
        }
    }
}

struct MacSettings: View {
    @ObservedObject var spine: Spine
    @ObservedObject var screens: Screens

    var body: some View {
        Form {
            Section("Mixer input") { MixerControls(spine: spine); OpenMixCheck() }
            Section("Transcription") { ListeningControls(spine: spine) }
            DisplayRouting(screens: screens)
            Section("Local service and OBS") { ServiceControls(spine: spine) }
        }
        .formStyle(.grouped)
        .frame(width: 520, height: 620)
    }
}
