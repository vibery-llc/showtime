import AVFoundation
import Combine

// An in-place DAW bounce must never change the audio behind an assigned role.
// The render worker keeps its own strong reference for the duration of the job.
final class ImportedFile: Equatable {
    let url: URL
    private let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)

    init(_ source: URL) throws {
        let manager = FileManager.default
        guard source.isFileURL, try source.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true
        else { throw RoutingError.changed }
        url = folder.appendingPathComponent(source.lastPathComponent)
        try manager.createDirectory(at: folder, withIntermediateDirectories: false)
        do {
            try manager.copyItem(at: source, to: url)
            guard try url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true
            else { throw RoutingError.changed }
        } catch {
            try? manager.removeItem(at: folder)
            throw error
        }
    }

    static func == (lhs: ImportedFile, rhs: ImportedFile) -> Bool { lhs === rhs }
    deinit { try? FileManager.default.removeItem(at: folder) }
}

struct Stem: Equatable {
    let source: ImportedFile
    var url: URL { source.url }
    var name: String { url.deletingPathExtension().lastPathComponent }
    var role: Role
    func gain(soloing: Bool) -> Float { muted || (soloing && !solo) ? 0 : volume }
    var volume: Float = 1
    var muted = false
    var solo = false
}

enum SectionRepeat { case off, once, loop }

@MainActor
final class Player: ObservableObject {
    @Published private(set) var playing = false
    @Published private(set) var position: Double = 0
    @Published private(set) var duration: Double = 0
    @Published private(set) var stems: [Stem] = []

    @Published private(set) var mode: OutputMode = .stereo
    let offlineOnly: Bool
    let benchEnabled: Bool
    private let inspectDevice: (UInt32) -> USBDevice?
    @Published private(set) var device: USBDevice?
    @Published private(set) var rehearsalDevice: USBDevice?
    var cqPatch: Bool { rehearsalDevice != nil && rehearsalDevice == device }
    @Published private(set) var outputs: [Int] = []
    @Published private(set) var armed = false
    @Published private(set) var usbNotice: String?
    private var usb: USBSession?
    @Published private(set) var preparingUSB = false
    private var preload: Task<USBSession, Error>?
    private var requestID = UUID()

    // One confirmed Arm keeps USB output ready for the rest of the session: after a new song, Stop,
    // pause, seek or a remap the player prepares the route again by itself. It still checks every
    // route before it plays. Losing or changing the device, a fault, a mode change or Stop USB output ends it.
    @Published private var confirmedDevice: USBDevice?
    var stayArmed: Bool { confirmedDevice != nil }
    private(set) var playWhenReady = false

    /// The operator's one confirmed Arm.
    func goLive() throws {
        guard mode == .usb, benchEnabled, !offlineOnly else { throw RoutingError.offline }
        try armUSB()
        confirmedDevice = device
    }

    /// Stop USB output and stop re-arming.
    func endLive() {
        confirmedDevice = nil
        playWhenReady = false
        stop()
    }

    /// Prepare the route again if the operator armed earlier and nothing has ended that.
    private func rearmSoon() {
        guard stayArmed else { return }
        DispatchQueue.main.async { [weak self] in
            guard let self, self.stayArmed, self.mode == .usb, !self.playing, !self.armed, !self.preparingUSB,
                  self.device != nil, !self.stems.isEmpty, self.usbProblem == nil else { return }
            try? self.armUSB()
        }
    }

    private func disarm() {
        requestID = UUID()
        preload?.cancel()
        preload = nil
        preparingUSB = false
        armed = false
        usb = nil
    }

    @Published private(set) var halReport: HALReport?

    // A song folder's song.json: saved roles, outputs and markers. Slide markers go out as MIDI notes.
    @Published private(set) var manifest: SongManifest?
    @Published private(set) var lastSlide: SongManifest.Marker?
    var sendSlide: ((Int) -> Void)?
    private var firedThrough = -1.0
    private var nextReading = 0.0
    private var lastProgress = 0.0
    private var drainUntil: Double?

    @Published private(set) var repeatMode: SectionRepeat = .off
    @Published private(set) var queuedSection: Int?
    private var jump: (boundary: Double, target: Double)?
    private var observedJumps: UInt32 = 0
    private var rehearsalTick = 0.0

    var sections: [SongManifest.Marker] {
        var seen = Set<Double>()
        return (manifest?.sections ?? []).filter { marker in
            marker.at >= 0 && marker.at < duration && seen.insert(marker.at).inserted
        }
    }
    var currentSection: Int? { sections.lastIndex { $0.at <= position } }
    var sectionEnd: Double { sections.first { $0.at > position }?.at ?? duration }

    func selectSection(_ index: Int) {
        guard sections.indices.contains(index) else { return }
        let target = sections[index].at
        guard playing else { seek(target); return }
        repeatMode = .off
        queuedSection = index
        jump = (sectionEnd, target)
        updateCue()
    }

    func setRepeat(_ mode: SectionRepeat) {
        guard mode != .off, let currentSection, position < duration else { cancelCue(); return }
        queuedSection = nil
        repeatMode = mode
        jump = (sectionEnd, sections[currentSection].at)
        updateCue()
    }

    func cancelCue() {
        resetCue()
        updateCue()
    }

    private func resetCue() {
        jump = nil
        repeatMode = .off
        queuedSection = nil
    }

    private func updateCue() {
        usb?.schedule(jump, loop: repeatMode == .loop)
        guard playing else { return }
        // The operator can change their mind after a lyric has already pre-rolled.
        fireMarkers(upTo: position, resync: true)
    }

    /// A clock only. No AVAudioEngine, HAL session or external MIDI in rehearsal.
    func rehearse() {
        guard offlineOnly, !playing, mode != .split, duration > 0 else { return }
        if position >= duration { position = 0 }
        rehearsalTick = ProcessInfo.processInfo.systemUptime
        startClock()
    }

    func advanceRehearsal(by seconds: Double) {
        guard offlineOnly, playing, seconds.isFinite, seconds >= 0 else { return }
        rehearsalTick = ProcessInfo.processInfo.systemUptime
        let next = position + seconds
        if let jump, next >= jump.boundary {
            let over = next - jump.boundary
            if repeatMode == .loop {
                position = jump.target + over.truncatingRemainder(dividingBy: jump.boundary - jump.target)
            } else {
                position = jump.target + over
                resetCue()
            }
            fireMarkers(upTo: position, resync: true)
        } else {
            position = next
            fireMarkers(upTo: position)
        }
        if position >= duration { stop() }
    }

    var usbProblem: String? {
        guard let device else { return "No USB device assigned." }
        do { try USBRoute(device: device, outputs: outputs, rehearsal: cqPatch).validate(stems.map(\.role)) }
        catch { return error.localizedDescription }
        guard files.allSatisfy({ $0.processingFormat.sampleRate == device.rate })
        else { return "All stems must be \(Int(device.rate)) Hz." }
        return nil
    }

    func selectUSB(_ next: USBDevice?) {
        guard mode == .usb else { return }
        if next != confirmedDevice { confirmedDevice = nil }
        stop()
        device = next
        if next != rehearsalDevice { rehearsalDevice = nil }
        outputs = Array(repeating: 0, count: stems.count)
        usbNotice = nil
        if cqPatch, let next { fillCQPatch(next); return }
        if let next, let saved = manifest?.outputs(for: next.name) {
            for (i, stem) in stems.enumerated() {
                if let channel = saved[stem.url.lastPathComponent], next.options(stem.role).contains(channel) {
                    outputs[i] = channel
                }
            }
        }
    }

    func mapUSB(_ channel: Int, to i: Int) {
        guard mode == .usb, outputs.indices.contains(i) else { return }
        stop()
        outputs[i] = channel
        usbNotice = nil
    }

    func refreshUSB(_ devices: [USBDevice]) {
        guard let device = device ?? confirmedDevice, !devices.contains(device) else { return }
        failUSB("Selected USB device unavailable or changed. Reassign outputs.")
    }

    private func failUSB(_ message: String, stalled: Bool = false) {
        confirmedDevice = nil
        playWhenReady = false
        let attempted = usb != nil && (playing || !armed)
        if attempted && !playing { halReport = usb?.diagnostics(final: true) }
        selectUSB(nil)
        if attempted {
            halReport?.failure = message
            halReport?.watchdogStall = stalled && halReport?.data.stalls == 0
        }
        usbNotice = message
    }

    func armUSB() throws {
        guard mode == .usb, !playing, benchEnabled, !offlineOnly else { throw RoutingError.offline }
        disarm()
        guard let device, usbProblem == nil, inspectDevice(device.id) == device else {
            let message = "Route unavailable. Select and check all outputs again."
            failUSB(message)
            throw USBError(message)
        }
        halReport = nil
        let id = requestID
        let route = USBRoute(device: device, outputs: outputs, rehearsal: cqPatch)
        let snapshot = stems
        preparingUSB = true
        let job = Task.detached { try USBSession(route: route, stems: snapshot) }
        preload = job
        Task { [weak self] in
            let result = await job.result
            guard let self, self.requestID == id else { return }
            self.preload = nil
            self.preparingUSB = false
            guard self.mode == .usb, !self.playing, self.device == device,
                  self.inspectDevice(device.id) == device, self.outputs == route.outputs else {
                self.failUSB("USB configuration changed while preparing.")
                return
            }
            switch result {
            case .success(let session):
                session.mix(self.stems)
                self.usb = session
                self.armed = true
                if self.playWhenReady {
                    self.playWhenReady = false
                    try? self.startUSB()
                }
            case .failure(let error):
                self.failUSB(error.localizedDescription)
            }
        }
    }

    func previewUSB() async throws -> [Float] {
        guard mode == .usb, !playing, let device else { throw USBError("No stopped USB route.") }
        playWhenReady = false
        disarm()
        let route = USBRoute(device: device, outputs: outputs, rehearsal: cqPatch)
        let snapshot = stems
        let job = Task.detached {
            try USBSession(route: route, stems: snapshot).preview()
        }
        let peaks = try await withTaskCancellationHandler {
            try await job.value
        } onCancel: { job.cancel() }
        try Task.checkCancellation()
        guard mode == .usb, device == self.device, outputs == route.outputs,
              stems == snapshot, !playing else { throw CancellationError() }
        return peaks
    }

    private func startUSB() throws {
        guard benchEnabled, armed, let session = usb, session.device == device else { throw USBError("USB output is not armed.") }
        armed = false
        do {
            if position >= duration { position = 0 }
            observedJumps = 0
            session.schedule(jump, loop: repeatMode == .loop)
            try session.start(at: position)
            halReport = session.diagnostics()
            nextReading = 0
            drainUntil = nil
            lastProgress = ProcessInfo.processInfo.systemUptime
            startClock()
        } catch {
            failUSB(error.localizedDescription)
            throw error
        }
    }

    private let engine: AVAudioEngine
    private var configuration: AnyCancellable?
    private var songMixer: AVAudioMixerNode?
    private var files: [AVAudioFile] = []
    private var nodes: [AVAudioPlayerNode] = []

    init(engine: AVAudioEngine = AVAudioEngine(), offlineOnly: Bool = false, benchEnabled: Bool = false,
         inspectDevice: @escaping (UInt32) -> USBDevice? = USBDevice.inspect) {
        self.inspectDevice = inspectDevice
        self.benchEnabled = benchEnabled && !offlineOnly
        self.offlineOnly = offlineOnly
        if self.benchEnabled { mode = .usb }
        self.engine = engine
        configuration = NotificationCenter.default.publisher(
            for: .AVAudioEngineConfigurationChange, object: engine
        ).receive(on: DispatchQueue.main).sink { [weak self] _ in
            guard let self, !self.nodes.isEmpty else { return }
            self.stop()
            self.discardGraph()
            self.playbackError = "Audio configuration changed. Verify the device before restarting."
        }
    }

    /// Load a song folder: its stems, then the roles saved in its song.json.
    func load(_ song: SongFolder) throws {
        try load(song.stems)
        manifest = song.manifest
        for i in stems.indices {
            if let role = song.manifest?.role(for: stems[i].url.lastPathComponent) { assign(role, to: i) }
        }
    }

    // Prepare all replacement files before switching, retaining the current mix and route.
    func replaceMusic(_ urls: [URL]) throws {
        guard urls.count == stems.count, !playing, !stayArmed, !armed, !preparingUSB else {
            throw RoutingError.changed
        }
        let imported = try urls.map(ImportedFile.init)
        let tracks = try imported.map { try AVAudioFile(forReading: $0.url) }
        guard files.indices.allSatisfy({ i in
            files[i].length == tracks[i].length &&
            files[i].processingFormat.sampleRate == tracks[i].processingFormat.sampleRate &&
            (stems[i].role == .music || urls[i] == stems[i].url)
        }) else { throw RoutingError.changed }
        stop()
        discardGraph()
        files = tracks
        stems = stems.enumerated().map { i, stem in
            guard stem.role == .music else { return stem }
            return Stem(source: imported[i], role: stem.role, volume: stem.volume, muted: stem.muted, solo: stem.solo)
        }
    }

    func load(_ urls: [URL]) throws {
        if mode == .usb {
            // Only the song transition may temporarily clear the selection without
            // revoking consent. selectUSB checks the next song’s exact device.
            stop()
            device = nil
            outputs = Array(repeating: 0, count: stems.count)
            usbNotice = nil
        }
        let imported = try urls.map(ImportedFile.init)
        let tracks = try imported.map { try AVAudioFile(forReading: $0.url) }
        guard !tracks.isEmpty, tracks.allSatisfy({
            (1...2).contains($0.processingFormat.channelCount) && $0.length > 0 &&
                $0.length <= Int64(UInt32.max) && $0.processingFormat.sampleRate > 0
        }) else {
            throw NSError(domain: "Tracks", code: 1, userInfo: [
                NSLocalizedDescriptionKey: "Choose nonempty mono or stereo stems under 4 billion frames."
            ])
        }
        stop()
        manifest = nil
        lastSlide = nil
        playbackError = nil
        if mode != .usb { mode = .stereo }
        outputs = Array(repeating: 0, count: tracks.count)
        files = tracks
        stems = imported.map { Stem(source: $0, role: Role.initial($0.url.deletingPathExtension().lastPathComponent)) }
        duration = songEnd
        discardGraph()
    }

    func unload() {
        selectUSB(nil)
        stop()
        discardGraph()
        files = []
        manifest = nil
        lastSlide = nil
        stems = []
        duration = 0
    }

    func setMode(_ next: OutputMode) {
        guard next != mode else { return }
        confirmedDevice = nil
        stop()
        discardGraph()
        mode = next
        rehearsalDevice = nil
        device = nil
        usbNotice = nil
        outputs = Array(repeating: 0, count: stems.count)
        duration = songEnd
    }

    func assign(_ role: Role, to index: Int) {
        guard stems.indices.contains(index), stems[index].role != role,
              Role.initial(stems[index].name) != .cue else { return }
        stop()
        discardGraph()
        outputs[index] = 0
        stems[index].role = role
        duration = songEnd
    }

    private func discardGraph() {
        for node in nodes { engine.detach(node) }
        nodes.removeAll()
        if let songMixer { engine.detach(songMixer) }
        songMixer = nil
    }

    private func prepareMusic() throws {
        guard nodes.isEmpty else { return }
        let output = engine.isInManualRenderingMode ? engine.manualRenderingFormat :
            engine.outputNode.inputFormat(forBus: 0)
        guard output.sampleRate > 0, output.channelCount > 0,
              let stereo = AVAudioFormat(standardFormatWithSampleRate: output.sampleRate, channels: 2)
        else {
            throw NSError(domain: "Tracks", code: 2, userInfo: [
                NSLocalizedDescriptionKey: "Connect an audio output and try again."
            ])
        }
        let mixer = AVAudioMixerNode()
        engine.attach(mixer)
        engine.connect(mixer, to: engine.mainMixerNode, format: stereo)
        songMixer = mixer
        nodes = files.map { file in
            let node = AVAudioPlayerNode()
            engine.attach(node)
            engine.connect(node, to: mixer, format: file.processingFormat)
            return node
        }
        updateMix()
    }

    @Published var playbackError: String?
    private var clock: AnyCancellable?
    private var anchor: Double = 0
    private var reference: AVAudioPlayerNode?

    func play() throws {
        guard !playing, !files.isEmpty else { return }
        if mode == .usb && !offlineOnly {
            if stayArmed && !armed {
                // still preparing after a song change or a stop: play as soon as it is ready
                playWhenReady = true
                if !preparingUSB { try armUSB() }
                return
            }
            try startUSB()
            return
        }
        guard mode == .stereo, !offlineOnly, !benchEnabled else { throw RoutingError.offline }
        guard !stems.contains(where: { $0.role == .unassigned }) else { throw RoutingError.unassigned }
        guard stems.contains(where: { $0.role == .music }) else { throw RoutingError.noMusic }
        try prepareMusic()
        playbackError = nil
        if position >= duration { position = 0 }
        anchor = position
        var longest: Double = 0
        var active: [AVAudioPlayerNode] = []
        // No cue samples are ever scheduled, even on startup, solo or a device fallback.
        for i in files.indices where stems[i].role == .music {
            let (node, file) = (nodes[i], files[i])
            let rate = file.processingFormat.sampleRate
            let start = AVAudioFramePosition(anchor * rate)
            guard start < file.length else { continue }
            let count = AVAudioFrameCount(file.length - start)
            node.scheduleSegment(file, startingFrame: start, frameCount: count, at: nil)
            active.append(node)
            let remaining = Double(count) / rate
            if remaining > longest {
                reference = node
                longest = remaining
            }
        }
        guard !active.isEmpty else { stop(); return }
        do { try engine.start() }
        catch {
            pause()
            throw error
        }
        // Share a hardware deadline across sample rates. Offline rendering waits
        // for renderOffline, so all nodes start on its first frame.
        let deadline = engine.isInManualRenderingMode ? nil :
            AVAudioTime(hostTime: mach_absolute_time() + AVAudioTime.hostTime(forSeconds: 0.08))
        for node in active { node.play(at: deadline) }
        startClock()
    }

    private func startClock() {
        playing = true
        // The lyrics catch up to wherever play starts, then follow each marker.
        firedThrough = -1
        fireMarkers(upTo: position)
        clock = Timer.publish(every: 1 / 30, on: .main, in: .common).autoconnect()
            .sink { [weak self] _ in self?.tick() }
    }

    private func tick() {
        guard playing else { return }
        if offlineOnly {
            advanceRehearsal(by: ProcessInfo.processInfo.systemUptime - rehearsalTick)
            return
        }
        if mode == .usb {
            guard let usb, !usb.fault else {
                failUSB("USB output stopped. Verify the device and assignments.")
                return
            }
            let now = ProcessInfo.processInfo.systemUptime
            if now >= nextReading {
                halReport = usb.diagnostics()
                nextReading = now + 0.2
            }
            let cursor = usb.cursor
            let jumped = cursor.jumps != observedJumps
            if position != cursor.seconds || jumped { lastProgress = now }
            observedJumps = cursor.jumps
            position = cursor.seconds
            // A cue arriving after its boundary missed the callback. Don't suppress
            // lyrics for the rest of the song or leave a stale loop in the UI.
            if let jump, position >= jump.boundary || (jumped && repeatMode != .loop) {
                resetCue()
                usb.schedule(nil, loop: false)
            }
            fireMarkers(upTo: position, resync: jumped)
            if usb.finished {
                // The HAL counts a frame as rendered when it fills the buffer, before the device plays it.
                // Let the last buffers reach the speakers before stopping the device.
                let frames = Double(max(halReport?.data.frames ?? 0, 512))
                let until = drainUntil ?? now + 3 * frames / usb.device.rate
                drainUntil = until
                if now >= until { stop() }
            }
            else if now - lastProgress > 1 { failUSB("USB playback stalled. Recheck the device.", stalled: true) }
            return
        }
        guard engine.isRunning else {
            pause()
            discardGraph()
            playbackError = "Audio stopped. Check the output device before resuming."
            return
        }
        updatePosition()
        // System-output preview has no shared HAL callback. Restart all music
        // nodes together at the next timer tick after the section ends.
        if let jump, position >= jump.boundary {
            let looping = repeatMode == .loop
            seek(jump.target)
            if looping && playing { setRepeat(.loop) }
            return
        }
        fireMarkers(upTo: position)
        if position >= duration { stop() }
    }

    private var songEnd: Double {
        files.indices.filter { mode == .usb || stems[$0].role == .music }.map {
            Double(files[$0].length) / files[$0].processingFormat.sampleRate
        }.max() ?? 0
    }

    private func updatePosition() {
        guard let node = reference, let time = node.lastRenderTime,
              time.isSampleTimeValid || time.isHostTimeValid,
              let cursor = node.playerTime(forNodeTime: time) else { return }
        position = min(duration, anchor + max(0, Double(cursor.sampleTime) / cursor.sampleRate))
    }

    func pause() {
        resetCue()
        playWhenReady = false
        clock = nil
        if playing, let usb {
            halReport = usb.diagnostics(final: true)
            position = usb.seconds
        }
        disarm()
        rearmSoon()
        if playing && !offlineOnly && mode == .stereo { updatePosition() }
        reference = nil
        if !nodes.isEmpty { engine.stop() }
        for node in nodes { node.stop() }
        playing = false
        lastSlide = manifest?.slides.last { $0.at <= position }
    }

    func stop() {
        pause()
        position = 0
        lastSlide = nil
    }

    /// Send the slide markers passed since the last call. When several are due at once (a start in the
    /// middle of a song, a late timer), only the latest goes out, so the screens never flash through slides.
    func fireMarkers(upTo now: Double, resync: Bool = false) {
        guard let marks = manifest?.slides, !marks.isEmpty else { return }
        var mark = marks.last { $0.at <= now }
        if let jump {
            // The set format puts each opening slide shortly before its section.
            // Remap the destination's lead time onto the outgoing section and
            // suppress the skipped section's own lead. A slide at the start of
            // the current section is never the following section's lead.
            let start = currentSection.map { sections[$0].at } ?? 0
            let lead = min(2, (jump.boundary - start) * 0.5)
            if let opening = marks.last(where: { $0.at < jump.boundary }),
               opening.at >= jump.boundary - lead, opening.at <= now, jump.boundary < duration {
                mark = marks.last { $0.at < opening.at }
            }
            if let target = marks.last(where: { $0.at <= jump.target }),
               now >= jump.boundary - min(lead, jump.target - target.at) {
                mark = target
            }
        }
        defer { firedThrough = now }
        guard let mark, let slide = mark.slide else { lastSlide = nil; return }
        guard mark != lastSlide || (!resync && firedThrough < 0) else { return }
        lastSlide = mark
        if !offlineOnly { sendSlide?(slide) }
    }

    func seek(_ seconds: Double) {
        guard seconds.isFinite else { return }
        let resume = playing
        resetCue()
        if resume { pause() }
        position = min(duration, max(0, seconds))
        // Preview the stopped selection without sending a live MIDI cue.
        lastSlide = manifest?.slides.last { $0.at <= position }
        if resume && offlineOnly {
            if position < duration { rehearse() }
            return
        }
        if resume && mode == .usb && stayArmed && position < duration { playWhenReady = true }
        if resume && mode != .usb && position < duration {
            do { try play() }
            catch { playbackError = error.localizedDescription }
        }
    }

    func setVolume(_ index: Int, _ value: Float) {
        guard stems.indices.contains(index), value.isFinite else { return }
        stems[index].volume = min(1, max(0, value))
        updateMix()
    }

    func toggleMute(_ index: Int) {
        guard stems.indices.contains(index) else { return }
        stems[index].muted.toggle()
        updateMix()
    }

    func toggleSolo(_ index: Int) {
        guard stems.indices.contains(index) else { return }
        stems[index].solo.toggle()
        updateMix()
    }

    private func updateMix() {
        usb?.mix(stems)
        let soloing = stems.contains { $0.role == .music && $0.solo }
        for (node, stem) in zip(nodes, stems) {
            node.volume = stem.role == .music ? stem.gain(soloing: soloing) : 0
        }
    }
}

extension Player {
    func applyCQPatch() {
        guard mode == .usb, let device, device.isCQ, device.supported, !playing else { return }
        endLive()
        rehearsalDevice = device
        fillCQPatch(device)
    }

    private func fillCQPatch(_ device: USBDevice) {
        let saved = manifest?.outputs(for: device.name)
        outputs = stems.map { stem in
            let ch = saved?[stem.url.lastPathComponent]
            switch stem.role {
            case .unassigned: return 0
            case .music:
                // Original demo exports put the entire band on the USB strip.
                let rhythm = ["02 Bass.wav", "03 Drums.wav"].contains(stem.url.lastPathComponent)
                return ch == 15 || (ch == 19 && rhythm) ? 15 : 7
            case .cue:
                let words = Set(stem.name.lowercased().split { !$0.isLetter })
                let guide = !words.isDisjoint(with: ["guide", "guides"])
                let click = !words.isDisjoint(with: ["click", "clicks", "metronome"])
                if guide != click { return guide ? 19 : 6 }
                return !guide && (ch == 6 || ch == 19) ? (ch ?? 0) : 0
            }
        }
        usbNotice = nil
    }
}
