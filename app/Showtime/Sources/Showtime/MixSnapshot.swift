import Foundation

struct MixSnapshot: Decodable, Sendable {
    enum CodingKeys: String, CodingKey {
        case rate, frames, buses, notes
        case readAt = "read_at"
    }
    let readAt: Date
    let rate: Int
    let frames: Int
    let buses: [String: Bus]
    let notes: [String]

    struct Bus: Decodable, Sendable {
        let channels: [Int]
        let peakDBFS: Double?
        let truePeak: Double?
        let lufs: Double?

        enum CodingKeys: String, CodingKey {
            case channels
            case peakDBFS = "peak_dbfs"
            case truePeak = "true_peak_dbtp"
            case lufs = "integrated_lufs"
        }
    }

    private struct Failure: Decodable, LocalizedError {
        let error: String
        var errorDescription: String? {
            if error.hasPrefix("Missing or ambiguous audio device") {
                return "Input unavailable. Click Refresh and select a uniquely named device."
            }
            return error
        }
    }

    static func read(board: String, device: String?, wav: URL?, patch: URL?, seconds: Int, listenerDirectory: URL? = nil) async throws -> MixSnapshot {
        guard board == "cq18t" || board == "avantis" else {
            throw Failure(error: "Choose CQ-18T or Avantis.")
        }
        guard board != "avantis" || patch != nil else {
            throw Failure(error: "Choose a verified Dante patch for Avantis.")
        }
        guard (1...8).contains(seconds) else {
            throw Failure(error: "Choose a window of 1–8 seconds.")
        }
        var args = ["--board", board, "--seconds", String(seconds)]
        if let wav, device == nil {
            args += ["--wav", wav.path]
        } else if let device, wav == nil, !device.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            args.append("--device=\(device)")
        } else {
            throw Failure(error: "Choose exactly one named audio input or WAV file.")
        }
        if let patch { args += ["--patch", patch.path] }
        let arguments = args
        return try await withCheckedThrowingContinuation { continuation in
            DispatchQueue.global(qos: .userInitiated).async {
                continuation.resume(with: Result { try run(arguments, listenerDirectory: listenerDirectory) })
            }
        }
    }

    private static func run(_ arguments: [String], listenerDirectory: URL?) throws -> MixSnapshot {
        let bins = ["/opt/homebrew/bin", "/usr/local/bin"]
        let installed = FileManager.default.isExecutableFile(atPath:)
        guard let python = bins.map({ $0 + "/python3" }).first(where: installed),
              bins.contains(where: { installed($0 + "/ffmpeg") }) else {
            throw Failure(error: "Install Python 3.12 or newer and ffmpeg with Homebrew.")
        }
        let task = Process()
        task.executableURL = URL(fileURLWithPath: python)
        task.environment = ["PATH": (bins + ["/usr/bin", "/bin"]).joined(separator: ":")]
        var directory = listenerDirectory ?? Bundle.main.url(forResource: "Listener", withExtension: nil)
        #if DEBUG
        if directory == nil {
            directory = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
                .appendingPathComponent("../../../../spine/tools").standardizedFileURL
        }
        #endif
        guard let tools = directory else {
            throw Failure(error: "Listener missing. Rebuild or reinstall SHOWTIME.")
        }
        // Isolate imports, including site startup hooks. Never write caches into the signed bundle.
        let start = """
        import sys
        sys.path.append(sys.argv.pop(1))
        import board_listen
        sys.exit(board_listen.main())
        """
        task.arguments = ["-ISB", "-c", start, tools.path] + arguments
        task.currentDirectoryURL = tools
        task.standardInput = FileHandle.nullDevice
        task.standardError = FileHandle.nullDevice
        let output = Pipe()
        task.standardOutput = output
        try task.run()
        DispatchQueue.global().asyncAfter(deadline: .now() + 45) { [weak task] in
            guard let task, task.isRunning else { return }
            // Stop capture/measurement children along with their parent on a stall.
            let pid = task.processIdentifier
            guard pid > 1 else { return }
            kill(getpgid(pid) == pid ? -pid : pid, SIGKILL)
        }
        // Drain while running: a large patch can fill the pipe before the process exits.
        let data = try output.fileHandleForReading.readToEnd() ?? Data()
        task.waitUntilExit()
        if task.terminationReason == .uncaughtSignal {
            throw Failure(error: "Listening timed out or stopped. Check the input and try again.")
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .secondsSince1970
        if let failure = try? decoder.decode(Failure.self, from: data), !failure.error.isEmpty {
            throw failure
        }
        guard task.terminationStatus == 0, let result = try? decoder.decode(Self.self, from: data) else {
            throw Failure(error: "Could not read the mix. Check the WAV or input, Python 3.12+ and ffmpeg.")
        }
        return result
    }
}
