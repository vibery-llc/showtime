// Writes the SHOWTIME Tracks demo set: three short songs, each a folder of aligned 48 kHz stems,
// a song.json (roles, default CQ-18T outputs, section markers) and lyrics.txt for the presenter.
//
//   swift tracks/DemoSet/make-demo-set.swift "$HOME/Music/SHOWTIME Demo Set"
//
// Everything is synthesized here. The tunes and words of Amazing Grace (NEW BRITAIN, 1829; John
// Newton, 1779) and the Doxology (Thomas Ken, 1674) are in the public domain; the arrangements and
// the Prelude are original. Spoken guide cues come from macOS `say`.
import AVFoundation
import Foundation

let rate = 48000.0
let out = URL(fileURLWithPath: CommandLine.arguments.count > 1 ? CommandLine.arguments[1]
    : NSHomeDirectory() + "/Music/SHOWTIME Demo Set")

func hz(_ midi: Int) -> Double { 440 * pow(2, Double(midi - 69) / 12) }

struct Note { let beat: Double; let length: Double; let midi: Int }
struct Bar {
    var chord: [Int]            // midi notes, lowest first; the bass plays the first an octave down
    var melody: [Note] = []
    var guide: String? = nil    // spoken one bar ahead of this bar
    var marker: String? = nil   // section marker at the start of this bar
    var slide: Int? = nil       // presenter slide to show, sent one beat before the bar
    var drums = 0               // 0 none, 1 light, 2 full
    var bass = true
    var keys = true
    var lead = true
}

struct Song {
    let folder: String
    let title: String
    let key: String
    let bpm: Double
    let beats: Int
    let countIn: Int        // bars of click before the first bar
    var bars: [Bar]
    let lyrics: String
    var hasLead: Bool { bars.contains { !$0.melody.isEmpty } }
}

// MARK: - songs

let G = [55, 59, 62], C = [48, 52, 55, 60], D = [50, 54, 57, 62], Em = [52, 55, 59, 64], G7 = [55, 59, 62, 65]
let Bm = [47, 50, 54, 59], A = [45, 49, 52, 57], Dm = [50, 53, 57]

func amazingGrace() -> Song {
    // NEW BRITAIN in G, 3/4. Each verse is 16 bars; the pickup "A-" sits on beat 3 of the bar before.
    func n(_ beat: Double, _ length: Double, _ midi: Int) -> Note { Note(beat: beat, length: length, midi: midi) }
    let tune: [[Note]] = [
        [n(0, 2, 67), n(2, 0.5, 71), n(2.5, 0.5, 67)], [n(0, 2, 71), n(2, 1, 69)], [n(0, 2, 67), n(2, 1, 64)],
        [n(0, 2, 62), n(2, 1, 62)], [n(0, 2, 67), n(2, 0.5, 71), n(2.5, 0.5, 67)], [n(0, 2, 71), n(2, 1, 69)],
        [n(0, 3, 74)], [n(0, 2, 74), n(2, 1, 71)], [n(0, 2, 74), n(2, 0.5, 71), n(2.5, 0.5, 67)],
        [n(0, 2, 71), n(2, 1, 69)], [n(0, 2, 67), n(2, 1, 64)], [n(0, 2, 62), n(2, 1, 62)],
        [n(0, 2, 67), n(2, 0.5, 71), n(2.5, 0.5, 67)], [n(0, 2, 71), n(2, 1, 69)], [n(0, 3, 67)], [],
    ]
    let chords = [G, G, C, G, G, G, D, D, G, G7, C, G, G, D, G, G]
    var bars: [Bar] = []
    for i in 0..<4 { bars.append(Bar(chord: [G, C, G, D][i], marker: i == 0 ? "Intro" : nil,
                                     slide: i == 0 ? 0 : nil, bass: false, lead: false)) }
    bars[3].melody = [n(2, 1, 62)]   // pickup into verse 1
    for verse in 0..<3 {
        for i in 0..<16 {
            var bar = Bar(chord: chords[i], melody: tune[i])
            bar.drums = verse == 0 ? 0 : verse == 1 ? 1 : 2
            bar.bass = verse > 0
            if i == 0 { bar.marker = "Verse \(verse + 1)"; bar.slide = 1 + verse * 2; bar.guide = "Verse \(verse + 1)" }
            if i == 8 { bar.slide = 2 + verse * 2 }
            if i == 15 && verse < 2 { bar.melody = [n(2, 1, 62)] }
            bars.append(bar)
        }
    }
    for i in 0..<4 {
        var bar = Bar(chord: [C, D, G, G][i], drums: i < 2 ? 1 : 0, lead: false)
        if i == 0 { bar.marker = "Ending"; bar.slide = 7; bar.guide = "Ending" }
        bars.append(bar)
    }
    let lyrics = """
    Title: Amazing Grace
    Author: John Newton (words, 1779); NEW BRITAIN (tune, 1829). Public domain.
    Key: G

    [Intro]
    (blank)

    [Verse 1]
    Amazing grace, how sweet the sound
    That saved a wretch like me

    I once was lost, but now am found
    Was blind, but now I see

    [Verse 2]
    'Twas grace that taught my heart to fear
    And grace my fears relieved

    How precious did that grace appear
    The hour I first believed

    [Verse 3]
    Through many dangers, toils and snares
    I have already come

    'Tis grace hath brought me safe thus far
    And grace will lead me home

    [Ending]
    (blank)
    """
    return Song(folder: "2 Amazing Grace", title: "Amazing Grace", key: "G", bpm: 76, beats: 3, countIn: 2,
                bars: bars, lyrics: lyrics)
}

func doxology() -> Song {
    // OLD HUNDREDTH words over an original 4/4 chord arrangement, sung through twice, then Amen.
    let line: [[Int]] = [G, D, Em, D, G, C, G, D, Em, C, G, D, G, C, D, G]
    var bars: [Bar] = []
    for i in 0..<4 { bars.append(Bar(chord: [G, Em, C, D][i], marker: i == 0 ? "Intro" : nil,
                                     slide: i == 0 ? 0 : nil, drums: i >= 2 ? 1 : 0, bass: i >= 2)) }
    for pass in 0..<2 {
        for i in 0..<16 {
            var bar = Bar(chord: line[i], drums: pass == 0 ? 1 : 2)
            if i == 0 { bar.marker = pass == 0 ? "Verse" : "Verse (again)"; bar.slide = 1; bar.guide = pass == 0 ? "Verse" : "All together" }
            if i == 8 { bar.slide = 2 }
            bars.append(bar)
        }
    }
    for i in 0..<4 {
        var bar = Bar(chord: [C, C, G, G][i], drums: i < 2 ? 1 : 0)
        if i == 0 { bar.marker = "Amen"; bar.slide = 3; bar.guide = "Amen" }
        bars.append(bar)
    }
    let lyrics = """
    Title: Doxology
    Author: Thomas Ken (words, 1674). Public domain. Original arrangement.
    Key: G

    [Intro]
    (blank)

    [Verse]
    Praise God, from whom all blessings flow
    Praise Him, all creatures here below

    Praise Him above, ye heavenly host
    Praise Father, Son, and Holy Ghost

    [Amen]
    Amen
    """
    return Song(folder: "3 Doxology", title: "Doxology", key: "G", bpm: 84, beats: 4, countIn: 2, bars: bars, lyrics: lyrics)
}

func prelude() -> Song {
    let line = [D, Bm, G, A]
    var bars: [Bar] = []
    for pass in 0..<4 {
        for i in 0..<4 {
            var bar = Bar(chord: line[i], drums: pass == 0 ? 0 : pass == 3 ? 2 : 1, bass: pass > 0)
            if i == 0 { bar.marker = ["Pad", "Groove", "Build", "Full"][pass]; bar.guide = pass == 0 ? nil : bar.marker }
            if pass == 0 && i == 0 { bar.slide = 0 }
            bars.append(bar)
        }
    }
    bars.append(Bar(chord: D, marker: "End", bass: false))
    let lyrics = """
    Title: Prelude
    Author: SHOWTIME demo (original)

    [Welcome]
    Welcome home
    We're glad you're here
    """
    return Song(folder: "1 Prelude", title: "Prelude", key: "D", bpm: 72, beats: 4, countIn: 0, bars: bars, lyrics: lyrics)
}

// MARK: - synthesis

final class Track {
    var left: [Float], right: [Float]
    init(frames: Int) { left = Array(repeating: 0, count: frames); right = left }
    func add(_ at: Int, _ value: Double, pan: Double = 0) {
        guard at >= 0, at < left.count else { return }
        left[at] += Float(value * (1 - max(0, pan)))
        right[at] += Float(value * (1 + min(0, pan)))
    }
}

var noiseState: UInt64 = 0x9E3779B97F4A7C15
func noise() -> Double {
    noiseState ^= noiseState << 13; noiseState ^= noiseState >> 7; noiseState ^= noiseState << 17
    return Double(noiseState % 2_000_001) / 1_000_000 - 1
}

func render(_ song: Song) -> (stems: [String: Track], markers: [[String: Any]], seconds: Double) {
    let beat = 60 / song.bpm
    let barLength = beat * Double(song.beats)
    let start = Double(song.countIn) * barLength
    let seconds = start + Double(song.bars.count) * barLength + 2.5
    let frames = Int(seconds * rate)
    var stems: [String: Track] = [:]
    func track(_ name: String) -> Track {
        if let t = stems[name] { return t }
        let t = Track(frames: frames); stems[name] = t; return t
    }
    func tone(_ t: Track, at: Double, length: Double, freq: Double, level: Double, pan: Double = 0,
              attack: Double = 0.005, decay: Double = 3, release: Double = 0.08, shape: (Double) -> Double) {
        let first = Int(at * rate), count = Int((length + release) * rate)
        for i in 0..<count {
            let time = Double(i) / rate
            var env = min(1, time / attack) * exp(-decay * time)
            if time > length { env *= max(0, 1 - (time - length) / release) }
            t.add(first + i, level * env * shape(2 * .pi * freq * time), pan: pan)
        }
    }
    let piano: (Double) -> Double = { sin($0) + 0.35 * sin(2 * $0) + 0.12 * sin(3 * $0) }
    let pad: (Double) -> Double = { sin($0) + 0.3 * sin(2.003 * $0) + 0.18 * sin(3.01 * $0) }
    var markers: [[String: Any]] = []

    // click and count-in through the whole song
    let click = track("90 Click")
    let totalBeats = (song.countIn + song.bars.count) * song.beats
    for b in 0..<totalBeats {
        let at = Double(b) * beat
        let accent = b % song.beats == 0
        tone(click, at: at, length: 0.03, freq: accent ? 1760 : 1320, level: accent ? 0.35 : 0.22,
             attack: 0.0005, decay: 60, release: 0.01, shape: sin)
    }
    var spoken: [(Double, String)] = []
    if song.countIn > 0 {
        markers.append(["at": 0.0, "label": "Count-in"])
        let words = ["One", "Two", "Three", "Four"]
        for b in 0..<song.beats { spoken.append((Double(song.beats * (song.countIn - 1) + b) * beat, words[b])) }
    }

    for (index, bar) in song.bars.enumerated() {
        let at = start + Double(index) * barLength
        if let label = bar.marker {
            markers.append(["at": (at * 1000).rounded() / 1000, "label": label])
        }
        if let slide = bar.slide {
            // lyrics go up a beat and a half early, as a lyrics operator would advance them
            let early = max(0, at - 1.5 * beat)
            markers.append(["at": (early * 1000).rounded() / 1000, "label": "Slide \(slide + 1)", "slide": slide])
        }
        if let guide = bar.guide, index > 0 || song.countIn > 0 {
            // spoken in the bar before, early enough to finish before beat 1
            spoken.append((at - barLength + 0.05, guide))
        }
        // pad: whole bar, slow swell
        for (k, midi) in bar.chord.enumerated() {
            tone(track("04 Pad"), at: at, length: barLength, freq: hz(midi + 12), level: 0.05, pan: k % 2 == 0 ? -0.6 : 0.6,
                 attack: 0.35, decay: 0.15, release: 0.5, shape: pad)
        }
        // keys: arpeggio in eighths
        if bar.keys {
            let notes = bar.chord + [bar.chord[0] + 12]
            for e in 0..<(song.beats * 2) {
                let midi = notes[(e % 2 == 0 ? e / 2 : e) % notes.count] + 12
                tone(track("01 Keys"), at: at + Double(e) * beat / 2, length: beat * 0.9, freq: hz(midi),
                     level: e % 2 == 0 ? 0.075 : 0.055, pan: -0.25, decay: 2.2, shape: piano)
            }
        }
        // bass: root on 1, fifth on the last beat in 4/4
        if bar.bass {
            let root = bar.chord[0] - 12
            tone(track("02 Bass"), at: at, length: beat * Double(song.beats == 4 ? 3 : 3) * 0.95, freq: hz(root),
                 level: 0.22, decay: 0.6, shape: { sin($0) + 0.25 * sin(2 * $0) })
            if song.beats == 4 {
                tone(track("02 Bass"), at: at + 3 * beat, length: beat * 0.9, freq: hz(root + 7), level: 0.18,
                     decay: 0.8, shape: { sin($0) + 0.25 * sin(2 * $0) })
            }
        }
        // drums
        let drums = track("03 Drums")
        if bar.drums > 0 {
            for b in 0..<song.beats {
                let t0 = at + Double(b) * beat
                let kick = b == 0 || (song.beats == 4 && b == 2 && bar.drums == 2)
                if kick {
                    let first = Int(t0 * rate)
                    for i in 0..<Int(0.35 * rate) {
                        let time = Double(i) / rate
                        drums.add(first + i, 0.5 * sin(2 * .pi * (48 * time + 9 * (1 - exp(-35 * time)))) * exp(-9 * time))
                    }
                }
                let snare = song.beats == 4 ? (b == 1 || b == 3) : (b != 0 && bar.drums == 2)
                if snare {
                    let first = Int(t0 * rate)
                    let level = bar.drums == 2 ? 0.22 : 0.1
                    for i in 0..<Int(0.2 * rate) {
                        let time = Double(i) / rate
                        drums.add(first + i, level * (0.7 * noise() + 0.3 * sin(2 * .pi * 190 * time)) * exp(-22 * time), pan: 0.1)
                    }
                }
                for h in 0..<2 where bar.drums == 2 || h == 0 {
                    let first = Int((t0 + Double(h) * beat / 2) * rate)
                    for i in 0..<Int(0.05 * rate) {
                        drums.add(first + i, 0.05 * noise() * exp(-90 * Double(i) / rate), pan: 0.35)
                    }
                }
            }
        }
        // lead melody (a soft flute-like line)
        if song.hasLead && bar.lead {
            let lead = track("05 Lead")
            for note in bar.melody {
                tone(lead, at: at + note.beat * beat, length: note.length * beat * 0.96, freq: hz(note.midi), level: 0.16,
                     pan: 0.15, attack: 0.04, decay: 0.25, release: 0.12,
                     shape: { sin($0) + 0.12 * sin(2 * $0) + 0.02 * sin(3 * $0) })
            }
        }
        if song.hasLead && !bar.lead { _ = track("05 Lead") }
    }
    if !song.hasLead { stems["05 Lead"] = nil }
    if song.bars.allSatisfy({ !$0.bass }) { stems["02 Bass"] = nil }

    // spoken guide from `say`, placed at each cue
    let guide = track("91 Guide")
    let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("tracks-guide-" + UUID().uuidString)
    try? FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: scratch) }
    var cache: [String: [Float]] = [:]
    for (time, words) in spoken {
        if cache[words] == nil {
            let file = scratch.appendingPathComponent("\(cache.count).aiff")
            let say = Process()
            say.executableURL = URL(fileURLWithPath: "/usr/bin/say")
            say.arguments = ["-v", "Samantha", "-r", "210", "-o", file.path, "--data-format=BEF32@48000", words]
            try? say.run(); say.waitUntilExit()
            if let f = try? AVAudioFile(forReading: file),
               let buffer = AVAudioPCMBuffer(pcmFormat: f.processingFormat, frameCapacity: AVAudioFrameCount(f.length)) {
                try? f.read(into: buffer)
                cache[words] = Array(UnsafeBufferPointer(start: buffer.floatChannelData![0], count: Int(buffer.frameLength)))
            } else { cache[words] = [] }
        }
        let first = Int(max(0, time) * rate)
        for (i, s) in cache[words]!.enumerated() { guide.add(first + i, Double(s) * 0.6) }
    }
    return (stems, markers, seconds)
}

func write(_ track: Track, to url: URL, stereo: Bool, gain: Float) throws {
    let channels: AVAudioChannelCount = stereo ? 2 : 1
    let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: channels)!
    let settings: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: rate,
                                   AVNumberOfChannelsKey: channels, AVLinearPCMBitDepthKey: 24,
                                   AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false]
    let file = try AVAudioFile(forWriting: url, settings: settings, commonFormat: .pcmFormatFloat32, interleaved: false)
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(track.left.count))!
    buffer.frameLength = AVAudioFrameCount(track.left.count)
    let mono = zip(track.left, track.right).map { ($0 + $1) / 2 }
    for (c, source) in (stereo ? [track.left, track.right] : [mono]).enumerated() {
        let dest = buffer.floatChannelData![c]
        for i in source.indices { dest[i] = max(-0.98, min(0.98, source[i] * gain)) }
    }
    try file.write(from: buffer)
}

try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
for song in [prelude(), amazingGrace(), doxology()] {
    let folder = out.appendingPathComponent(song.folder)
    try? FileManager.default.removeItem(at: folder)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    let (stems, markers, seconds) = render(song)
    var roles: [String: String] = [:], usb: [String: Int] = [:]
    for (name, track) in stems.sorted(by: { $0.key < $1.key }) {
        let cue = name.hasPrefix("9")
        // music parts sum on one stereo pair under Tracks' −5 dBFS USB ceiling: keep the full mix near −9 dBFS
        try write(track, to: folder.appendingPathComponent(name + ".wav"), stereo: !cue, gain: cue ? 1 : 0.45)
        roles[name + ".wav"] = cue ? "cue" : "music"
        switch name {
        case "90 Click": usb[name + ".wav"] = 6
        case "91 Guide": usb[name + ".wav"] = 19
        case "02 Bass", "03 Drums": usb[name + ".wav"] = 15
        default: if !cue { usb[name + ".wav"] = 7 }
        }
    }
    let manifest: [String: Any] = [
        "title": song.title, "key": song.key, "bpm": song.bpm, "meter": "\(song.beats)/4",
        "seconds": (seconds * 10).rounded() / 10, "stems": roles,
        "usb": ["CQ18T": usb], "markers": markers,
        "midi": ["channel": 1, "note": "slide"],
    ]
    let json = try JSONSerialization.data(withJSONObject: manifest, options: [.prettyPrinted, .sortedKeys])
    try json.write(to: folder.appendingPathComponent("song.json"))
    try (song.lyrics + "\n").write(to: folder.appendingPathComponent("lyrics.txt"), atomically: true, encoding: .utf8)
    print("\(song.folder): \(stems.count) stems, \(Int(seconds)) s, \(markers.count) markers")
}
print("Demo set written to \(out.path)")
