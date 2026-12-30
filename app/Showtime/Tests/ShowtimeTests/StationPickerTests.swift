import WebKit
import XCTest
@testable import Showtime

final class StationPickerTests: XCTestCase {
    @MainActor
    func testStationNavigationRetainsFileChooserAndPanelBridge() async {
        let bridge = PanelWeb.Bridge()
        let web = PanelWeb.makeStationView(bridge: bridge)
        XCTAssertTrue(web.navigationDelegate === bridge)
        XCTAssertTrue(bridge.web === web)
        XCTAssertTrue(web.uiDelegate?.responds(to: #selector(WKUIDelegate.webView(_:runOpenPanelWith:initiatedByFrame:completionHandler:))) == true,
                      "Presenter opened from the station bar needs a native file chooser")
    }
}
