// swift-tools-version:5.10
// SHOWTIME: the standalone Mac app for the Service Panel spike (.planning/spikes/010-service-panel).
// A window that hosts the panel the spine serves, plus on-device speech recognition that is fed
// the call names as hints, and a menu bar item that says whether the spine is running.
//
// The listening is its own library, ShowtimeListen (Listener and AudioInputs), so another app on
// this Mac can link it: add this folder as a path dependency and depend on the ShowtimeListen product.
import PackageDescription

let package = Package(
    name: "Showtime",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "Showtime", targets: ["Showtime"]),
        .library(name: "ShowtimeListen", targets: ["ShowtimeListen"]),
    ],
    dependencies: [.package(path: "../../tracks")],
    targets: [
        .target(name: "ShowtimeListen", linkerSettings: [.linkedFramework("Speech"), .linkedFramework("AVFoundation"), .linkedFramework("CoreAudio"), .linkedFramework("AudioToolbox")]),
        .executableTarget(name: "Showtime", dependencies: ["ShowtimeListen", .product(name: "TracksWorkspace", package: "tracks")], linkerSettings: [.linkedFramework("WebKit")]),
        .testTarget(name: "ShowtimeListenTests", dependencies: ["ShowtimeListen"]),
        .testTarget(name: "ShowtimeTests", dependencies: ["Showtime"]),
    ]
)
