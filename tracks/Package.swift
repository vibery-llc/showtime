// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "Tracks",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "TracksWorkspace", targets: ["Tracks"]),
        .executable(name: "Tracks", targets: ["TracksRunner"])
    ],
    targets: [
        .target(name: "TracksHAL", linkerSettings: [.linkedFramework("CoreAudio")]),
        .executableTarget(name: "TracksRunner", dependencies: ["Tracks"]),
        .target(name: "Tracks", dependencies: ["TracksHAL"]),
        .testTarget(name: "TracksTests", dependencies: ["Tracks", "TracksHAL"])
    ]
)
