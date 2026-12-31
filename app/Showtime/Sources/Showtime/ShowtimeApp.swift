import Tracks
import AppKit
import ShowtimeListen
import SwiftUI
import WebKit

/// SHOWTIME, the standalone app. Its window is the Service Panel the spine serves on this Mac
/// (spine/obs/pages/panel.html). The page does the drawing; this app gives it a window of its own,
/// a menu bar item, and listening on the device (Listener) in place of the browser's.
struct ShowtimeApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @StateObject private var spine = Spine.shared
    @StateObject private var screens = Screens.shared

    var body: some Scene {
        Window("SHOWTIME", id: "panel") {
            PanelView(spine: spine)
                .frame(minWidth: 1100, minHeight: 720)
                .toolbar { PresenterToolbar(screens: screens) }
        }
        .defaultSize(width: 1440, height: 920)
        .commands {
            CommandGroup(after: .toolbar) {
                Button("Reload Panel") { spine.reload() }.keyboardShortcut("r")
            }
        }
        Window("Presenter", id: "presenter") {
            Group {
                if let url = spine.url(page: "presenter.html") {
                    PresenterWeb(url: url).frame(minWidth: 1100, minHeight: 700)
                } else {
                    Text(spine.problem ?? "Waiting for the spine…").frame(minWidth: 600, minHeight: 300)
                }
            }
            .toolbar { PresenterToolbar(screens: screens) }
        }
        .defaultSize(width: 1440, height: 900)
        Window("Tracks", id: "tracks") {
            TracksWorkspace()
        }
        .defaultSize(width: 1200, height: 840)
        Window("Mix Check", id: "mix-check") { MixCheck() }
            .defaultSize(width: 740, height: 590)
        Settings { MacSettings(spine: spine, screens: screens) }
        MenuBarExtra {
            ServiceControls(spine: spine)
            Divider()
            ListeningControls(spine: spine)
            Divider()
            ForEach(Screens.kinds, id: \.0) { kind, title in
                OutputPicker(screens: screens, kind: kind, title: title)
            }
            if let problem = screens.problem { Text("⚠ \(problem)") }
            Divider()
            OpenPresenterButton()
            OpenTracksButton()
            OpenMixCheck()
            Button("Open Service Panel") { NSApp.activate(ignoringOtherApps: true); NSApp.windows.first { $0.title == "SHOWTIME" }?.makeKeyAndOrderFront(nil) }
            Button("Open Stage app in browser") { if let u = spine.url(page: "stage.html") { NSWorkspace.shared.open(u) } }
            Divider()
            Button("Quit SHOWTIME") { NSApp.terminate(nil) }
        } label: {
            ShowtimeStatusIcon(running: spine.running)
        }
    }
}

struct ShowtimeStatusIcon: View {
    let running: Bool
    var body: some View {
        let status = running ? "SHOWTIME · Service connected" : "SHOWTIME · Service unavailable"
        Image(systemName: running ? "movieclapper.fill" : "movieclapper")
            .accessibilityLabel(status)
            .help(status)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}

/// The spine on this Mac: whether it answers, and the panel's address with the pairing token.
@MainActor
final class Spine: ObservableObject {
    static let shared = Spine()
    static var port: Int { Int(ProcessInfo.processInfo.environment["SHOWTIME_SPINE_PORT"] ?? "") ?? 8770 }
    /// Where the spine keeps its pairing token. SHOWTIME_SPINE_DIR overrides the checkout.
    static var tokenFile: URL {
        let dir = ProcessInfo.processInfo.environment["SHOWTIME_SPINE_DIR"].map { URL(fileURLWithPath: $0) }
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("github/showtime/spine")
        return dir.appendingPathComponent("obs/pages/media/remote.json")
    }

    @Published private(set) var running = false
    @Published private(set) var problem: String?
    @Published private(set) var reloads = 0
    @Published private(set) var inputs: [AudioInput] = []
    @Published private(set) var obsUp = false
    @Published private(set) var obsLine = "OBS: not known yet"
    @Published private(set) var problems: [String] = []
    private var downSince: Date?
    private var startedOnce = false

    /// The spine runs under launchd (install.py set it up). This asks launchd to start it now.
    func startSpine() {
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        task.arguments = ["kickstart", "gui/\(getuid())/org.streamerkit.spine"]
        try? task.run()
    }

    func openOBS() {
        if let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.obsproject.obs-studio") {
            NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration())
        }
    }

    private func health() async {
        guard let token = token() else { return }
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(Spine.port)/api/health")!)
        request.setValue(token, forHTTPHeaderField: "X-Kit-Token")
        request.timeoutInterval = 2
        guard let (data, _) = try? await URLSession.shared.data(for: request),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
        let obs = json["obs"] as? [String: Any]
        let up = obs?["connected"] as? Bool ?? false
        obsUp = up
        obsLine = up ? "OBS Program · \((obs?["live"] as? String) ?? "?")" : "OBS is not answering"
        let follow = json["follow"] as? [String: Any]
        let capture = follow?["mixer"] as? [String: Any]
        let device = capture?["device"] as? String ?? ""
        let saved = (try? Data(contentsOf: Self.mixerFile))
            .flatMap { try? JSONDecoder().decode([String: String].self, from: $0) }?["device"]
        mixerDevice = saved ?? device
        problems = (json["problems"] as? [String]) ?? []
        guard mixerDevice == device else {
            mixerStatus = "Waiting for Levels to switch inputs…"
            return
        }
        switch capture?["state"] as? String {
        case "listening": mixerStatus = "Receiving " + String(capture?["count"] as? Int ?? 0) + " channels"
        case "no-device": mixerStatus = "Choose an input to see channel levels."
        case "no-mixer": mixerStatus = "No audio received. Check the connection and microphone permission."
        case "no-ffmpeg": mixerStatus = "Audio capture requires ffmpeg on this Mac."
        case "starting": mixerStatus = "Connecting…"
        default: mixerStatus = "Mixer unavailable"
        }
    }

    @Published private(set) var mixerDevice = ""
    @Published private(set) var mixerStatus = "Checking mixer…"
    @Published private(set) var mixerError: String?

    static var mixerFile: URL { tokenFile.deletingLastPathComponent().appendingPathComponent("mixer-input.json") }

    func chooseMixer(_ name: String) {
        do {
            let data = try JSONEncoder().encode(["device": name])
            try data.write(to: Self.mixerFile, options: .atomic)
            mixerError = nil
            mixerDevice = name
            mixerStatus = "Applying mixer choice…"
        } catch {
            mixerError = "Could not save the mixer choice. " + error.localizedDescription
        }
    }

    @Published private(set) var listenFrom: String? = UserDefaults.standard.string(forKey: AudioInputs.chosenKey)
    @Published private(set) var channel = UserDefaults.standard.integer(forKey: Listener.channelKey)
    var channelCount: Int { inputs.first { $0.uid == listenFrom }?.channels ?? 2 }

    func choose(input uid: String?) {
        AudioInputs.choose(inputs.first { $0.uid == uid })
        listenFrom = uid
        choose(channel: 0)
    }

    func choose(channel: Int) {
        UserDefaults.standard.set(channel, forKey: Listener.channelKey)
        self.channel = channel
        Listener.shared.restartIfListening()
    }
    private var timer: Timer?

    init() {
        timer = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { _ in Task { @MainActor in await Spine.shared.ping() } }
        Task { await ping() }
    }

    func token() -> String? {
        guard let data = try? Data(contentsOf: Spine.tokenFile),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let token = json["token"] as? String, !token.isEmpty else { return nil }
        return token
    }

    func url(page: String = "panel.html") -> URL? {
        guard let token = token() else { return nil }
        return URL(string: "http://127.0.0.1:\(Spine.port)/obs/pages/\(page)#\(token)")
    }

    func reload() { reloads += 1 }

    func ping() async {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(Spine.port)/api/ping")!)
        request.timeoutInterval = 2
        let ok = (try? await URLSession.shared.data(for: request)).map { ($0.1 as? HTTPURLResponse)?.statusCode == 200 } ?? false
        let now = AudioInputs.all()
        if now != inputs { inputs = now }
        let wasRunning = running
        running = ok
        problem = ok ? (token() == nil ? "No pairing token at \(Spine.tokenFile.path)" : nil) : "Start the spine (launchd org.streamerkit.spine)."
        if ok && !wasRunning { reload() }   // the spine came up: load the panel
        if ok {
            downSince = nil
            await health()
            await Screens.shared.refresh(token: token())
        } else {
            // Down for ten seconds: ask launchd to start it, once per run of the app, unless
            // SHOWTIME_SPINE_AUTOSTART=0. That stops only this start: the app still pings its port,
            // reads the token and restores its output windows, and the menu button still starts it.
            if downSince == nil { downSince = Date() }
            let allowed = AutoStart.allowed(in: ProcessInfo.processInfo.environment)
            if AutoStart.due(allowed: allowed, startedOnce: startedOnce, downSince: downSince, now: Date()) { startedOnce = true; startSpine() }
        }
    }
}

struct OpenTracksButton: View {
    @Environment(\.openWindow) private var openWindow
    var body: some View {
        Button("Open Tracks") { NSApp.activate(ignoringOtherApps: true); openWindow(id: "tracks") }
    }
}

struct OpenPresenterButton: View {
    @Environment(\.openWindow) private var openWindow
    var body: some View {
        Button("Open Presenter") { NSApp.activate(ignoringOtherApps: true); openWindow(id: "presenter") }
    }
}

/// The presenter's operator page in a window of its own. Its keys (Space, the arrows, F1 to F3,
/// a clicker) work while the window is in front.
struct PresenterWeb: NSViewRepresentable {
    @Environment(\.openWindow) private var openWindow
    let url: URL

    func makeNSView(context: Context) -> OutputWeb {
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        let web = OutputWeb(frame: .zero, configuration: config)
        web.openTracks = { openWindow(id: "tracks") }
        web.address = url
        web.navigationDelegate = web
        web.uiDelegate = web   // file chooser for Import and the add buttons
        web.load(URLRequest(url: url))
        return web
    }

    func updateNSView(_ web: OutputWeb, context: Context) {
        if web.address != url {
            web.address = url
            web.load(URLRequest(url: url))
        }
    }
}

struct PanelView: View {
    @ObservedObject var spine: Spine

    var body: some View {
        // The panel stays loaded while the spine is briefly away, so a missed ping does not put it
        // back in Rehearsal or lose its suggestions and log; the notice covers it meanwhile.
        ZStack {
            if let url = spine.url() {
                PanelWeb(url: url, reloads: spine.reloads)
            }
            if !spine.running {
                VStack(spacing: 12) {
                    Image(systemName: "exclamationmark.triangle").font(.system(size: 40))
                    Text("The spine is not running on this Mac").font(.title2)
                    Text(spine.problem ?? "Waiting for it…").foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(.regularMaterial)
            }
        }
    }
}

/// The panel page in a WKWebView, with a message handler named "showtime" for listening.
struct PanelWeb: NSViewRepresentable {
    @Environment(\.openWindow) private var openWindow
    let url: URL
    let reloads: Int

    func makeCoordinator() -> Bridge { Bridge() }

    func makeNSView(context: Context) -> WKWebView {
        let web = Self.makeStationView(bridge: context.coordinator)
        (web as? OutputWeb)?.openTracks = { openWindow(id: "tracks") }
        web.load(URLRequest(url: url))
        context.coordinator.loaded = (url, reloads)
        return web
    }

    static func makeStationView(bridge: Bridge) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.add(bridge, name: "showtime")
        let web = OutputWeb(frame: .zero, configuration: config)
        web.uiDelegate = web   // Presenter file inputs also run inside the station panel.
        web.navigationDelegate = bridge
        web.setValue(false, forKey: "drawsBackground")
        bridge.web = web
        bridge.hear(in: web)
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {
        if context.coordinator.loaded?.0 != url || context.coordinator.loaded?.1 != reloads {
            context.coordinator.loaded = (url, reloads)
            web.load(URLRequest(url: url))
        }
    }

    @MainActor
    final class Bridge: NSObject, WKScriptMessageHandler, WKNavigationDelegate {
        weak var web: WKWebView?
        let listener = Listener.shared
        var loaded: (URL, Int)?
        private var retries = 0

        /// The Listener's lines and state go to the page, as window.showtimeHeard(text, final)
        /// and window.showtimeListening(on, error).
        func hear(in web: WKWebView) {
            listener.onLine = { [weak web] text, final in
                guard let text = Bridge.js(text) else { return }
                web?.evaluateJavaScript("window.showtimeHeard && window.showtimeHeard(\(text), \(final))")
            }
            listener.onState = { [weak web] on, error in
                web?.evaluateJavaScript("window.showtimeListening && window.showtimeListening(\(on), \(error.flatMap(Bridge.js) ?? "null"))")
            }
        }

        /// A string as a JavaScript string literal.
        nonisolated static func js(_ text: String) -> String? {
            guard let data = try? JSONSerialization.data(withJSONObject: [text]), let json = String(data: data, encoding: .utf8) else { return nil }
            return "\(json)[0]"
        }

        // A window that stays blank is loaded again: after a failed load, a page that is neither the
        // panel nor another station (the top bar links to them), or a web process that quit. Seen once
        // on the first launch on Charlie's Mac.
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            decisionHandler((webView as? OutputWeb)?.routeToTracks(action) == true ? .cancel : .allow)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            webView.evaluateJavaScript(PageLoad.probe) { [weak self] result, _ in
                Task { @MainActor in
                    switch PageLoad(probed: result) {
                    case .panel: self?.retries = 0; self?.listener.announce()
                    case .station: self?.retries = 0
                    case .again: self?.again(webView)
                    }
                }
            }
        }
        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { again(webView) }
        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { again(webView) }
        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { again(webView) }

        private func again(_ webView: WKWebView) {
            guard PageLoad.mayRetry(after: retries), let url = loaded?.0 else { return }
            retries += 1
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { webView.load(URLRequest(url: url)) }
        }

        /// From the page: {"listen": true|false} and {"hints": [words]}.
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard let body = message.body as? [String: Any] else { return }
            if let hints = body["hints"] as? [String] { listener.hints = hints }
            if let listen = body["listen"] as? Bool { listen ? listener.start() : listener.stop() }
        }
    }
}
