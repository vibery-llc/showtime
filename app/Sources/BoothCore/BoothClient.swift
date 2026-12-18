import Foundation

/// Talks to atem-guard on this Mac. Controls carry X-Booth-Control: 1, which the guard
/// requires (and only accepts from 127.0.0.1).
public struct BoothClient {
    public var base: URL
    public var session: URLSession

    public init(base: URL = BoothClient.defaultBase, session: URLSession = .shared) {
        self.base = base
        self.session = session
    }

    /// BOOTH_URL overrides the guard address, e.g. http://127.0.0.1:18080 for fake-booth.js.
    public static var defaultBase: URL {
        if let s = ProcessInfo.processInfo.environment["BOOTH_URL"], let u = URL(string: s) { return u }
        return URL(string: "http://127.0.0.1:8080")!
    }

    public func statusRequest() -> URLRequest {
        var r = URLRequest(url: base.appendingPathComponent("status.json"))
        r.cachePolicy = .reloadIgnoringLocalCacheData
        r.timeoutInterval = 2
        return r
    }

    public func modeRequest(_ mode: FallbackMode) -> URLRequest {
        var r = control("control/fallback")
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try? JSONSerialization.data(withJSONObject: ["mode": mode.rawValue])
        return r
    }

    public func simulateRequest() -> URLRequest { control("control/simulate") }

    func control(_ path: String) -> URLRequest {
        var r = URLRequest(url: base.appendingPathComponent(path))
        r.httpMethod = "POST"
        r.setValue("1", forHTTPHeaderField: "X-Booth-Control")
        r.timeoutInterval = 3
        return r
    }

    public func fetchStatus() async throws -> BoothStatus {
        let (data, _) = try await session.data(for: statusRequest())
        return try BoothStatus.decode(data)
    }

    /// Returns nil on success, or the guard's error message.
    public func send(_ request: URLRequest) async -> String? {
        do {
            let (data, response) = try await session.data(for: request)
            if let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) { return nil }
            let body = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            return (body?["error"] as? String) ?? "The guard said no."
        } catch {
            return "Could not reach atem-guard: \(error.localizedDescription)"
        }
    }
}

/// The site's Team Hub, if it has one. Set its address once per Mac:
/// `defaults write gg.vibery.showtime.booth HubURL https://hub.example.org` (install.sh does this from HUB_URL).
public enum HubLinks {
    public static var base: URL? {
        guard let text = UserDefaults.standard.string(forKey: "HubURL"), !text.isEmpty else { return nil }
        return URL(string: text)
    }
    public static var cameras: URL? { base?.appendingPathComponent("cameras.html") }
    public static var room: URL? { base?.appendingPathComponent("room.html") }
}
