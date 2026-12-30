import Foundation

// Decisions the app makes about loading its window and starting the spine, kept apart from
// AppKit, WebKit and launchd so tests can check them without launching anything.

/// What to do when a page finishes loading in the main window.
enum PageLoad: Equatable {
    case panel, station, again

    /// Run in the page: the panel, another station (the top bar links to them), or neither.
    static let probe = "document.getElementById('pg') ? 'panel' : document.getElementById('showtime-bar') ? 'station' : ''"
    static let retryLimit = 20

    /// From the probe's answer. No answer, or any other answer, loads the panel again.
    init(probed result: Any?) {
        switch result as? String {
        case "panel": self = .panel
        case "station": self = .station
        default: self = .again
        }
    }

    static func mayRetry(after retries: Int) -> Bool { retries < retryLimit }
}

/// Whether the app asks launchd to start the spine by itself.
enum AutoStart {
    static let variable = "SHOWTIME_SPINE_AUTOSTART"
    static let wait: TimeInterval = 10

    /// On unless SHOWTIME_SPINE_AUTOSTART is 0, false, no or off. The menu's own
    /// "Start the spine" button is not affected.
    static func allowed(in environment: [String: String]) -> Bool {
        guard let value = environment[variable] else { return true }
        return !["0", "false", "no", "off"].contains(value.trimmingCharacters(in: .whitespacesAndNewlines).lowercased())
    }

    /// Due once per run of the app, when the spine has been down for more than ten seconds.
    static func due(allowed: Bool, startedOnce: Bool, downSince: Date?, now: Date) -> Bool {
        guard allowed, !startedOnce, let downSince else { return false }
        return now.timeIntervalSince(downSince) > wait
    }
}
