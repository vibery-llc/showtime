import Foundation

public enum Tone: String, Equatable { case ok, warn, bad, off }

public enum FallbackMode: String, CaseIterable, Equatable {
    case off, watch, armed, test

    public var label: String {
        switch self {
        case .off: return "Off"
        case .watch: return "Watch (log only)"
        case .armed: return "Armed (cuts program)"
        case .test: return "Test (preview only)"
        }
    }

    /// One letter beside the menu bar icon.
    public var badge: String {
        switch self {
        case .off: return "–"
        case .watch: return "W"
        case .armed: return "A"
        case .test: return "T"
        }
    }
}

public struct CameraRow: Equatable {
    public var name: String
    public var detail: String
    public var tone: Tone
}

/// Everything the menu shows, derived from one status.json read. Pure, so it is tested
/// without a menu bar.
public struct MenuState: Equatable {
    public var tone: Tone
    public var title: String          // short text beside the icon, e.g. "CAM2 W"
    public var headline: String       // first line of the menu
    public var program: String?
    public var preview: String?
    public var cameras: [CameraRow]
    public var mode: FallbackMode?
    public var canSimulate: Bool
    public var lastEvent: String?
    public var problems: [String]
    public var trackingPageURL: URL?
}

/// Older than this, the guard's answer counts as gone.
public let staleAfter: TimeInterval = 5

public func trackingTone(status: String, reachable: Bool?) -> Tone {
    if reachable == false { return .bad }
    switch status {
    case "tracking": return .ok
    case "lost", "off", "standby": return .bad
    default: return .warn // searching, init, fixed, unknown
    }
}

public func menuState(from status: BoothStatus?, fetchedAt: Date?, now: Date) -> MenuState {
    guard let s = status, let fetchedAt, now.timeIntervalSince(fetchedAt) <= staleAfter else {
        return MenuState(tone: .off, title: "GUARD ✕", headline: "atem-guard is not answering on this Mac",
                         program: nil, preview: nil, cameras: [], mode: nil, canSimulate: false,
                         lastEvent: nil, problems: [], trackingPageURL: nil)
    }
    let me1 = s.mixEffects.first
    let fb = s.fallback
    let mode = fb.flatMap { FallbackMode(rawValue: $0.mode) }

    var tone = Tone.off
    var headline = "Cam 2 tracking is not being watched"
    if let fb {
        tone = trackingTone(status: fb.tracking.status, reachable: fb.tracking.reachable)
        let state = fb.tracking.reachable == false ? "not answering" : fb.tracking.status
        let held = fb.tracking.forSeconds.map { " · \($0) s" } ?? ""
        let sim = fb.simulating == true ? " (simulated)" : ""
        headline = "\(fb.tracked) \(state)\(held)\(sim)"
    }
    if s.atem?.connected == false {
        tone = .bad
        headline = "ATEM not connected · " + headline
    }

    let rows = s.cameras.map { c -> CameraRow in
        var parts: [String] = ["input \(c.input)"]
        if c.reachable == false { parts.append("not answering") }
        if me1?.programInput == c.input { parts.append("ON AIR") } else if me1?.previewInput == c.input { parts.append("preview") }
        var rowTone: Tone = c.reachable == false ? .bad : (c.reachable == true ? .ok : .off)
        if let fb, c.name == fb.tracked {
            parts.append("tracking: " + (fb.tracking.reachable == false ? "not answering" : fb.tracking.status))
            rowTone = trackingTone(status: fb.tracking.status, reachable: fb.tracking.reachable)
        }
        return CameraRow(name: c.name, detail: parts.joined(separator: " · "), tone: rowTone)
    }

    let last = fb?.lastEvent.map { e -> String in
        let event = e.event.replacingOccurrences(of: "-", with: " ")
        return [shortTime(e.at), event, e.why.map { "(\($0))" }].compactMap { $0 }.joined(separator: " ")
    }

    var trackingURL: URL?
    if let fb, let cam = s.cameras.first(where: { $0.name == fb.tracked }), let app = cam.trackingApp {
        trackingURL = URL(string: "http://\(cam.host)/addon/\(app)/index.html")
    }

    let camLabel = (fb?.tracked ?? "CAM").replacingOccurrences(of: " ", with: "").uppercased()
    return MenuState(
        tone: tone,
        title: "\(camLabel) \(mode?.badge ?? "")".trimmingCharacters(in: .whitespaces),
        headline: headline,
        program: me1?.program,
        preview: me1?.preview,
        cameras: rows,
        mode: mode,
        canSimulate: mode == .test && fb?.simulating != true,
        lastEvent: last,
        problems: s.problems,
        trackingPageURL: trackingURL
    )
}

func shortTime(_ iso: String) -> String? {
    let f = ISO8601DateFormatter()
    f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    guard let d = f.date(from: iso) ?? ISO8601DateFormatter().date(from: iso) else { return nil }
    let out = DateFormatter()
    out.dateFormat = "h:mm:ss a"
    return out.string(from: d)
}
