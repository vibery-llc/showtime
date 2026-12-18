import AppKit
import BoothCore
import SwiftUI
import UserNotifications

@main
struct BoothApp: App {
    @StateObject private var model = BoothModel()

    var body: some Scene {
        MenuBarExtra {
            BoothMenu(model: model)
        } label: {
            Image(nsImage: model.icon)
            Text(model.state.title)
        }
        .menuBarExtraStyle(.menu)
    }
}

/// Polls atem-guard once a second and turns the reply into the menu.
@MainActor
final class BoothModel: ObservableObject {
    @Published private(set) var state = menuState(from: nil, fetchedAt: nil, now: Date())
    @Published private(set) var icon = BoothModel.makeIcon(.off)
    private var status: BoothStatus?
    private var fetchedAt: Date?
    private var lastNotified: String?
    private let client = BoothClient()
    private var timer: Timer?

    init() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.poll() }
        }
        Task { await poll() }
    }

    func poll() async {
        if let s = try? await client.fetchStatus() {
            status = s
            fetchedAt = Date()
            notifyIfNew(s.fallback?.lastEvent)
        }
        let next = menuState(from: status, fetchedAt: fetchedAt, now: Date())
        if next != state {
            if next.tone != state.tone { icon = BoothModel.makeIcon(next.tone) }
            state = next
        }
    }

    func setMode(_ mode: FallbackMode) {
        if mode == .armed {
            let a = NSAlert()
            a.messageText = "Arm the Cam 2 fallback?"
            a.informativeText = "While Cam 2 is on program, if its auto-tracking is lost or stops answering for a few seconds, the guard cuts program to Cam 1."
            a.addButton(withTitle: "Arm")
            a.addButton(withTitle: "Cancel")
            NSApp.activate(ignoringOtherApps: true)
            guard a.runModal() == .alertFirstButtonReturn else { return }
        }
        send(client.modeRequest(mode))
    }

    func simulate() { send(client.simulateRequest()) }

    private func send(_ request: URLRequest) {
        Task {
            if let error = await client.send(request) {
                let a = NSAlert()
                a.messageText = "That didn't work"
                a.informativeText = error
                NSApp.activate(ignoringOtherApps: true)
                a.runModal()
            }
            await poll()
        }
    }

    /// One notification per new cut / would-cut event. The first read after launch only
    /// records the current event, so restarting the app doesn't repeat an old alert.
    private func notifyIfNew(_ event: BoothStatus.Fallback.Event?) {
        guard let event else { return }
        let key = event.at + event.event
        defer { lastNotified = key }
        guard let previous = lastNotified, previous != key else { return }
        guard event.event.hasPrefix("fallback-cut") || event.event == "fallback-would-cut" else { return }
        let content = UNMutableNotificationContent()
        content.title = event.event == "fallback-would-cut" ? "Would have cut to Cam 1" : event.event == "fallback-cut" ? "Cut to Cam 1" : "Fallback cut failed"
        content.body = (event.why ?? "") + (event.bus == "preview" ? " (preview, test mode)" : "")
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: key, content: content, trigger: nil))
    }

    static func makeIcon(_ tone: Tone) -> NSImage {
        let color: NSColor = switch tone {
        case .ok: .systemGreen
        case .warn: .systemOrange
        case .bad: .systemRed
        case .off: .secondaryLabelColor
        }
        let config = NSImage.SymbolConfiguration(pointSize: 14, weight: .semibold)
            .applying(.init(paletteColors: [color]))
        let image = NSImage(systemSymbolName: "video.fill", accessibilityDescription: "Cam 2 tracking")?
            .withSymbolConfiguration(config) ?? NSImage()
        image.isTemplate = false
        return image
    }
}

struct BoothMenu: View {
    @ObservedObject var model: BoothModel

    var body: some View {
        let s = model.state
        Text(s.headline)
        if let p = s.program { Text("Program: \(p)   Preview: \(s.preview ?? "–")") }
        if !s.problems.isEmpty {
            Divider()
            ForEach(s.problems, id: \.self) { Text("⚠ \($0)") }
        }
        Divider()
        ForEach(s.cameras, id: \.name) { row in
            Text("\(dot(row.tone)) \(row.name)   \(row.detail)")
        }
        if let mode = s.mode {
            Divider()
            Picker("Cam 1 fallback: \(mode.label)", selection: Binding(get: { mode }, set: { model.setMode($0) })) {
                ForEach(FallbackMode.allCases, id: \.self) { Text($0.label).tag($0) }
            }
            Button("Simulate lost tracking (test mode)") { model.simulate() }
                .disabled(!s.canSimulate)
            if let last = s.lastEvent { Text("Last: \(last)") }
        }
        Divider()
        Button("Open booth page") { open("http://127.0.0.1:8080/") }
        if let url = s.trackingPageURL { Button("Open Cam 2 tracking page") { NSWorkspace.shared.open(url) } }
        if let url = HubLinks.cameras { Button("Open hub: Cameras") { NSWorkspace.shared.open(url) } }
        if let url = HubLinks.room { Button("Open hub: Room") { NSWorkspace.shared.open(url) } }
        Divider()
        Button("Quit Booth") { NSApp.terminate(nil) }
    }

    private func dot(_ tone: Tone) -> String {
        switch tone {
        case .ok: return "🟢"
        case .warn: return "🟠"
        case .bad: return "🔴"
        case .off: return "⚪️"
        }
    }

    private func open(_ s: String) { if let u = URL(string: s) { NSWorkspace.shared.open(u) } }
}
