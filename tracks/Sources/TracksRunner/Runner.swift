import Tracks
import SwiftUI

@main struct TracksApp: App {
    var body: some Scene {
        Window("SHOWTIME Tracks", id: "tracks") {
            TracksWorkspace(standalone: true).preferredColorScheme(.dark)
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1200, height: 820)
    }
}

