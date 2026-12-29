import Foundation

// A song is a folder of aligned stems with an optional song.json beside them:
//
//   { "title": "Amazing Grace", "bpm": 76, "key": "G",
//     "stems": { "01 Keys.wav": "music", "90 Click.wav": "cue" },
//     "usb": { "CQ18T": { "01 Keys.wav": 19, "90 Click.wav": 16 } },
//     "markers": [ { "at": 14.2, "label": "Verse 1" }, { "at": 13.0, "label": "Slide 2", "slide": 1 } ] }
//
// Roles in song.json are the operator's saved assignment. A file whose name marks it as a cue
// stays a cue whatever the file says. USB outputs only apply to a device whose name holds the key.
struct SongManifest: Decodable, Equatable {
    struct Marker: Decodable, Equatable {
        let at: Double
        let label: String
        let slide: Int?
    }
    var title: String?
    var bpm: Double?
    var key: String?
    var stems: [String: String]?
    var usb: [String: [String: Int]]?
    var markers: [Marker]?

    func role(for file: String) -> Role? {
        switch stems?[file]?.lowercased() {
        case "music": return .music
        case "cue": return .cue
        default: return nil
        }
    }

    func outputs(for deviceName: String) -> [String: Int]? {
        usb?.first { deviceName.localizedCaseInsensitiveContains($0.key) }?.value
    }

    /// Markers that move the lyrics, in time order.
    var slides: [Marker] { (markers ?? []).filter { $0.slide != nil }.sorted { $0.at < $1.at } }
    /// Section names for the transport, in time order.
    var sections: [Marker] { (markers ?? []).filter { $0.slide == nil }.sorted { $0.at < $1.at } }

    var subtitle: String {
        [bpm.map { "\(Int($0)) BPM" }, key.map { "Key of \($0)" }].compactMap { $0 }.joined(separator: "  ·  ")
    }
}

struct SongFolder: Identifiable, Hashable {
    let url: URL
    var id: URL { url }
    let stems: [URL]
    let manifest: SongManifest?

    var title: String { manifest?.title ?? url.lastPathComponent }

    static let audio: Set = ["wav", "aif", "aiff"]

    static func read(_ url: URL) throws -> SongFolder {
        let manager = FileManager.default
        let names = try manager.contentsOfDirectory(at: url, includingPropertiesForKeys: [.isRegularFileKey])
        let stems = names.filter { audio.contains($0.pathExtension.lowercased()) }
            .sorted { $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending }
        var manifest: SongManifest?
        let file = url.appendingPathComponent("song.json")
        if manager.fileExists(atPath: file.path) {
            do { manifest = try JSONDecoder().decode(SongManifest.self, from: Data(contentsOf: file)) }
            catch { throw SetError("\(url.lastPathComponent)/song.json could not be read: \(error.localizedDescription)") }
        }
        return SongFolder(url: url, stems: stems, manifest: manifest)
    }

    /// A set is a folder of song folders, in name order ("1 Prelude", "2 Amazing Grace" …).
    static func set(_ url: URL) throws -> [SongFolder] {
        let folders = try FileManager.default.contentsOfDirectory(at: url, includingPropertiesForKeys: [.isDirectoryKey])
            .filter { (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true }
            .sorted { $0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending }
        let songs = try folders.map(read).filter { !$0.stems.isEmpty }
        guard !songs.isEmpty else { throw SetError("No song folders with WAV or AIFF stems in \(url.lastPathComponent).") }
        return songs
    }

    static func == (a: SongFolder, b: SongFolder) -> Bool { a.url == b.url }
    func hash(into hasher: inout Hasher) { hasher.combine(url) }
}

struct SetError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}
