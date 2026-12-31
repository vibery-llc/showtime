import Tracks
import Combine
import SwiftUI

struct MIDIGuard {
    static let folder = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Showtime/midi-guard")
    static let unavailable = "⚠ Lighting MIDI guard unavailable"

    static func line(at folder: URL, now: Date) -> String? {
        guard FileManager.default.fileExists(atPath: folder.path) else { return nil }
        let file = folder.appendingPathComponent("status")
        guard let state = try? String(contentsOf: file, encoding: .utf8), !state.isEmpty,
              let modified = try? file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate,
              (-5...45).contains(now.timeIntervalSince(modified)) else { return unavailable }
        if state == "listed" { return "Lighting MIDI · ProP-Mac listed, cues unverified" }
        return "⚠ Lighting MIDI · \(state)"
    }
}

@main
enum ShowtimeEntry {
    @MainActor static func main() {
        if CommandLine.arguments.contains("--lighting") {
            NSApplication.shared.setActivationPolicy(.accessory)
            LightingMenu.main()
        } else if CommandLine.arguments.contains("--mix-check") {
            MixCheckApp.main()
        } else if CommandLine.arguments.contains("--tracks-only") {
            TracksOnlyApp.main()
        } else {
            ShowtimeApp.main()
        }
    }
}

// A dedicated lighting machine needs neither the service panel nor the OBS spine.
private struct LightingMenu: App {
    @State private var line = MIDIGuard.line(at: MIDIGuard.folder, now: Date()) ?? MIDIGuard.unavailable
    private let timer = Timer.publish(every: 5, on: .main, in: .common).autoconnect()

    var body: some Scene {
        MenuBarExtra {
            Text(line)
            Button("Open Audio MIDI Setup") {
                NSWorkspace.shared.open(URL(fileURLWithPath: "/System/Applications/Utilities/Audio MIDI Setup.app"))
            }
            Button("Show Guard Log") {
                NSWorkspace.shared.open(FileManager.default.homeDirectoryForCurrentUser
                    .appendingPathComponent("Library/Logs/com.showtime.lighting-midi-guard.log"))
            }
            Divider()
            Button("Quit SHOWTIME (guard stays active)") { NSApp.terminate(nil) }
        } label: {
            Image(systemName: line.hasPrefix("⚠") ? "exclamationmark.triangle" : "lightbulb")
                .accessibilityLabel(line)
                .onReceive(timer) { _ in
                    line = MIDIGuard.line(at: MIDIGuard.folder, now: Date()) ?? MIDIGuard.unavailable
                }
        }
    }
}

private struct TracksOnlyApp: App {
    var body: some Scene {
        Window("SHOWTIME Tracks", id: "tracks") {
            TracksWorkspace()
        }.defaultSize(width: 1200, height: 840)
    }
}
