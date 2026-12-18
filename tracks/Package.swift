// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "Tracks",
    platforms: [.macOS(.v14)],
    targets: [
        .target(name: "TracksHAL", linkerSettings: [.linkedFramework("CoreAudio")]),
        .executableTarget(name: "Tracks", dependencies: ["TracksHAL"]),
        .testTarget(name: "TracksTests", dependencies: ["Tracks", "TracksHAL"])
    ]
)
