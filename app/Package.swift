// swift-tools-version:5.10
// Booth — the Camera Mac's menu bar view of atem-guard: Cam 2 auto-tracking, the Cam 1
// fallback mode, program/preview, and links to the booth page and the Team Hub.
// All device logic stays in atem-guard; this app only reads http://127.0.0.1:8080/status.json
// and posts the two on-site controls.
import PackageDescription

let package = Package(
    name: "Booth",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "BoothApp", targets: ["BoothApp"])],
    targets: [
        .target(name: "BoothCore"),
        .executableTarget(name: "BoothApp", dependencies: ["BoothCore"]),
        .testTarget(name: "BoothCoreTests", dependencies: ["BoothCore"], resources: [.copy("Fixtures")]),
    ]
)
