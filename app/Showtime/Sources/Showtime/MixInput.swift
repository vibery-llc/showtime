import Foundation
import ShowtimeListen

/// A check has its own selection. It never changes the mixer or speech preferences.
struct MixInput: Equatable {
    enum Board: String, CaseIterable { case cq18t = "CQ-18T", avantis = "Avantis" }
    struct Port: Hashable {
        let uid: String
        let name: String
        let channels: Int
        static func available() -> [Self] {
            AudioInputs.all().map { Self(uid: $0.uid, name: $0.name, channels: $0.channels) }
        }
    }
    var board = Board.cq18t
    var live = false
    var device: Port?
    var wav: URL?
    var patch: URL?
    var seconds = 3

    func issue(ports: [Port]) -> String? {
        if live {
            guard let device else { return "Choose a multichannel input." }
            guard ports.contains(device), ports.filter({ $0.name == device.name }).count == 1 else {
                return "Input changed or name duplicated. Refresh and select a unique device."
            }
            if board == .cq18t && device.channels != 24 {
                return "Choose the CQ in 24-channel multitrack mode."
            }
        }
        if board == .avantis && patch == nil { return "Load a verified Dante receive patch." }
        if !live && wav == nil { return "Choose a multichannel WAV file." }
        return nil
    }

    func measure(ports: () -> [Port] = Port.available, listenerDirectory: URL? = nil) async throws -> MixSnapshot {
        func validateSelection() throws {
            guard let issue = issue(ports: live ? ports() : []) else { return }
            throw NSError(domain: "MixCheck", code: 1, userInfo: [NSLocalizedDescriptionKey: issue])
        }
        try validateSelection()
        let snapshot = try await MixSnapshot.read(board: board == .cq18t ? "cq18t" : "avantis",
            device: live ? device?.name : nil, wav: live ? nil : wav, patch: patch,
            seconds: seconds, listenerDirectory: listenerDirectory)
        // The listener resolves by name. A reconnect can reuse both name and index.
        try validateSelection()
        return snapshot
    }
}
