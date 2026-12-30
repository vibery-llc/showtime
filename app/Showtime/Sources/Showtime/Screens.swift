import AppKit
import UniformTypeIdentifiers
import WebKit

/// The presenter's screens on this Mac's displays: the audience screen (what ProPresenter sends to
/// the LED wall through ATEM input 17), the stage display (ATEM input 20), and the fill and key pair
/// for the stream's lyrics and lower thirds (ATEM inputs 18 and 19). Each is a borderless
/// window that fills the display chosen for it in the menu, showing the spine's
/// presenter-output.html with the output key, which can read what is live and nothing else.
/// The choice is kept by a display's own identity (maker, model and serial number when it has
/// one), so two displays with the same name stay apart and the choice comes back after a restart.
@MainActor
final class Screens: ObservableObject {
    static let shared = Screens()
    static let kinds = [("audience", "Audience screen"), ("stage", "Confidence monitor"),
                        ("fill", "Key fill (lyrics, lower thirds)"), ("key", "Key matte")]

    struct Display: Hashable {
        let id: String
        let label: String
        var reserved = false
        var operatorPresent = false
    }

    @Published private(set) var displays: [Display] = []
    @Published private(set) var chosen: [String: String] = [:]   // kind -> display id
    @Published private(set) var problem: String?
    private var windows: [String: (display: String, window: NSWindow)] = [:]
    private var key: String?

    private let defaults: UserDefaults
    private let inventory: @MainActor () -> [Display]

    init(defaults: UserDefaults, inventory: @escaping @MainActor () -> [Display]) {
        self.defaults = defaults
        self.inventory = inventory
        for (kind, _) in Screens.kinds {
            if let name = defaults.string(forKey: "screen." + kind) { chosen[kind] = name }
        }
        displays = inventory()
    }

    private convenience init() {
        self.init(defaults: .standard, inventory: Screens.list)
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { _ in
            Task { @MainActor in Screens.shared.place() }
        }
    }

    /// Apply the same rule on selection, on restore and when macOS changes the layout.
    func blocked(_ kind: String, display: String) -> String? {
        blocked(kind, display: display, active: windows[kind]?.display)
    }

    func blocked(_ kind: String, display: String, active: String?) -> String? {
        let matches = displays.filter { $0.id == display }
        guard let target = matches.first else { return "Disconnected" }
        if matches.count > 1 { return "Duplicate display ID" }
        // A controller dragged behind a running output must never uncover the desktop.
        // Reconnecting or assigning a new display still requires a clear destination.
        if target.reserved || (target.operatorPresent && active != display) { return "Operator or mirrored" }
        if let owner = Self.kinds.first(where: { $0.0 != kind && chosen[$0.0] == display }) {
            return "Used by " + owner.1
        }
        return nil
    }

    func choose(_ kind: String, display: String?) {
        displays = inventory()
        guard Self.kinds.contains(where: { $0.0 == kind }) else { return }
        if let display, blocked(kind, display: display) != nil { return }
        chosen[kind] = display
        defaults.set(display, forKey: "screen." + kind)
        place()
    }

    /// Ask the spine for the output key once it answers, then put each screen on its display.
    func refresh(token: String?) async {
        guard key == nil, let token else { place(); return }
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(Spine.port)/api/presenter")!)
        request.setValue(token, forHTTPHeaderField: "X-Kit-Token")
        request.timeoutInterval = 3
        if let (data, response) = try? await URLSession.shared.data(for: request),
           (response as? HTTPURLResponse)?.statusCode == 200,
           let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let found = json["outputKey"] as? String {
            key = found
            problem = nil
        } else {
            problem = "The presenter is not answering on the spine."
        }
        place()
    }

    /// A display's identity: maker, model and serial number when the display reports a serial,
    /// or else the number macOS gives it, which two identical displays never share.
    static func identity(of screen: NSScreen) -> String {
        guard let number = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber else {
            return "name:" + screen.localizedName
        }
        let display = CGDirectDisplayID(number.uint32Value)
        let serial = CGDisplaySerialNumber(display)
        if serial != 0 { return "\(CGDisplayVendorNumber(display))-\(CGDisplayModelNumber(display))-\(serial)" }
        return "display:\(display)"
    }

    private static var operatorWindows: [NSWindow] {
        NSApp?.windows.filter {
            $0.isVisible && $0.canBecomeMain && $0.level == .normal && $0.styleMask.contains(.titled)
        } ?? []
    }

    /// The displays as the menu shows them; a name two displays share gets a number.
    static func list() -> [Display] {
        var seen: [String: Int] = [:]
        let screens = NSScreen.screens
        let operators = operatorWindows.compactMap(\.screen)
        return screens.map { screen in
            let name = screen.localizedName
            seen[name, default: 0] += 1
            let count = screens.filter { $0.localizedName == name }.count
            let number = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber
            let mirrored = number.map { CGDisplayIsInMirrorSet($0.uint32Value) != 0 } ?? true
            let reserved = screen == screens.first || mirrored
            let label = count > 1 ? "\(name) (\(seen[name]!))" : name
            return Display(id: identity(of: screen), label: label, reserved: reserved, operatorPresent: operators.contains(screen))
        }
    }

    func place() {
        displays = inventory()
        for (kind, _) in Screens.kinds {
            guard let id = chosen[kind], blocked(kind, display: id) == nil, let key,
                  let screen = NSScreen.screens.first(where: { Screens.identity(of: $0) == id }) else {
                windows[kind]?.window.orderOut(nil)
                windows[kind] = nil
                continue
            }
            let window = windows[kind]?.window ?? make(kind: kind, key: key)
            windows[kind] = (id, window)
            window.setFrame(screen.frame, display: true)
            window.orderFrontRegardless()
            // Keep the controls accessible without ever lowering the output window.
            if let desk = NSScreen.screens.first, desk != screen {
                let frame = desk.visibleFrame
                for control in Self.operatorWindows where control.screen == screen {
                    control.setFrameTopLeftPoint(NSPoint(x: frame.minX, y: frame.maxY))
                }
            }
        }
    }

    private func make(kind: String, key: String) -> NSWindow {
        let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.backgroundColor = .black
        window.hasShadow = false
        // Above ordinary windows, so a dialog on the operator's Mac never lands on the LED wall.
        window.level = .statusBar
        window.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        window.title = "SHOWTIME " + kind
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []   // a video slide plays with its sound
        let web = OutputWeb(frame: .zero, configuration: config)
        web.setValue(false, forKey: "drawsBackground")
        web.address = URL(string: "http://127.0.0.1:\(Spine.port)/obs/pages/presenter-output.html?screen=\(kind)#\(key)")!
        web.navigationDelegate = web
        web.load(URLRequest(url: web.address))
        window.contentView = web
        return window
    }
}

/// A screen's page, loaded again if it fails or its web process quits, so the wall never stays blank.
/// It also opens a file chooser for the page's file inputs (the presenter's Import, picture, video,
/// PowerPoint and ProPresenter buttons), which a WKWebView on the Mac does not do by itself.
final class OutputWeb: WKWebView, WKNavigationDelegate, WKUIDelegate {
    var address: URL!

    var openTracks: (() -> Void)?

    func routeToTracks(_ action: WKNavigationAction) -> Bool {
        guard let openTracks, action.navigationType == .linkActivated,
              action.sourceFrame.isMainFrame, action.targetFrame?.isMainFrame == true,
              let target = action.request.url, target.host == "127.0.0.1",
              target.port == url?.port, target.scheme == "http",
              target.path == "/obs/pages/tracks.html" else { return false }
        openTracks()
        return true
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(routeToTracks(action) ? .cancel : .allow)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        // The page puts the input's accept list (".pro,.probundle") in window.showtimeAccept before
        // it opens the chooser, so the chooser offers only those kinds of file.
        webView.evaluateJavaScript("var a = window.showtimeAccept || ''; window.showtimeAccept = ''; a") { result, _ in
            let panel = NSOpenPanel()
            panel.canChooseFiles = true
            panel.canChooseDirectories = parameters.allowsDirectories
            panel.allowsMultipleSelection = parameters.allowsMultipleSelection
            let kinds = OutputWeb.kinds(result as? String ?? "")
            if !kinds.isEmpty { panel.allowedContentTypes = kinds }
            if let window = webView.window {
                panel.beginSheetModal(for: window) { answer in completionHandler(answer == .OK ? panel.urls : nil) }
            } else {
                completionHandler(panel.runModal() == .OK ? panel.urls : nil)
            }
        }
    }

    /// ".jpg,.png" to file types. Anything that isn't a file extension leaves the chooser open to all files.
    static func kinds(_ accept: String) -> [UTType] {
        let parts = accept.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
        guard !parts.isEmpty, parts.allSatisfy({ $0.hasPrefix(".") && $0.count > 1 }) else { return [] }
        return parts.compactMap { UTType(filenameExtension: String($0.dropFirst())) }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { again() }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { again() }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { again() }

    private func again() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
            guard let self else { return }
            self.load(URLRequest(url: self.address))
        }
    }
}
