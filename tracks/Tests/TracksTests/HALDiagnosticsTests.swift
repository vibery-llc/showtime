import XCTest
import TracksHAL
@testable import Tracks

final class HALDiagnosticsTests: XCTestCase {
    private func fixture() throws -> OpaquePointer {
        let s = try XCTUnwrap(tr_create(111,112,24,48000,2))
        XCTAssertTrue(tr_add(s,0,[2,-0.5, 0,0, 0.25,0],3,0,1,false))
        XCTAssertTrue(tr_add(s,1,[0,0, 1,1, 0,0],3,5,5,true))
        return s
    }

    func testReturnedSamplesAndFinalPadding() throws {
        let s = try fixture()
        defer { tr_destroy(s) }
        var d = TRDiagnostics()
        var b = [Float](repeating: 1, count: 48)
        tr_test_buffer(s,111,24,&b,2,false,1)
        XCTAssertEqual(b.filter { $0 != 0 }, [])
        tr_snapshot(s,&d)
        XCTAssertEqual(d.callbacks,1)
        XCTAssertEqual(d.renderedFrames,0)
        XCTAssertEqual(d.measuredFrames,2)
        tr_test_buffer(s,111,24,&b,2,true,100)
        XCTAssertEqual(b[0],0.56234127)
        XCTAssertEqual(b[1],-0.5)
        XCTAssertEqual(b[29],0.56234127)
        tr_snapshot(s,&d)
        XCTAssertEqual(d.device,111)
        XCTAssertTrue(d.validLayout)
        XCTAssertEqual(d.buffers,1)
        XCTAssertEqual(d.channels,24)
        XCTAssertEqual(d.firstBytes,192)
        XCTAssertEqual(d.frames,2)
        XCTAssertEqual(d.renderedFrames,2)
        for ch in 0..<24 {
            let level = tr_level(&d, UInt32(ch))
            let samples = [b[ch],b[24+ch]].map(Double.init)
            XCTAssertEqual(Double(level.peak),samples.map(abs).max()!)
            XCTAssertEqual(level.squares,samples.reduce(0) { $0 + $1*$1 },accuracy:1e-13)
        }
        tr_test_buffer(s,111,24,&b,2,true,200)
        tr_snapshot(s,&d)
        XCTAssertEqual(d.callbacks,3)
        XCTAssertEqual(d.renderedFrames,3)
        XCTAssertEqual(d.measuredFrames,6)
        XCTAssertEqual(tr_level(&d,0).peak,0.25)
        XCTAssertEqual(tr_level(&d,0).heldPeak,0.56234127)
        XCTAssertEqual(tr_level(&d,0).totalSquares,pow(Double(Float(0.56234127)),2)+0.0625,accuracy:1e-10)
        XCTAssertEqual(d.faultCode,0)
    }

    func testStallFaultAndInvalidLayout() throws {
        for wrongLayout in [false,true] {
            let s = try fixture()
            defer { tr_destroy(s) }
            var d = TRDiagnostics()
            var b = [Float](repeating: 1,count:24)
            tr_test_buffer(s,111,24,&b,1,true,10)
            tr_test_buffer(s,111,wrongLayout ? 1 : 24,&b,1,true,1_000_000_011)
            tr_snapshot(s,&d)
            XCTAssertTrue(tr_fault(s))
            XCTAssertEqual(b[0],0)
            XCTAssertEqual(d.callbacks,2)
            XCTAssertEqual(d.channels,wrongLayout ? 1 : 24)
            XCTAssertEqual(d.validLayout,!wrongLayout)
            XCTAssertEqual(d.stalls,wrongLayout ? 0 : 1)
            XCTAssertEqual(d.renderedFrames,1)
            XCTAssertNotEqual(d.faultCode,0)
            XCTAssertEqual(tr_level(&d,0).peak,0)
            XCTAssertEqual(tr_position(s),1)
        }
    }
}

extension HALDiagnosticsTests {
    func testPostSumCeilingUnityAndNoPreviewContamination() throws {
        let s = try XCTUnwrap(tr_create(111,112,4,48000,3))
        defer { tr_destroy(s) }
        for i in 0...1 {
            XCTAssertTrue(tr_add(s,UInt32(i),[0,0, 0.4,-0.4, 0.05,-0.05],3,0,1,false))
        }
        XCTAssertTrue(tr_add(s,2,[0,0, -2,-2, 0.02,0.02],3,3,3,true))
        var b = [Float](repeating:1,count:8)
        XCTAssertTrue(tr_render(s,111,4,&b,1))
        var d = TRDiagnostics()
        tr_snapshot(s,&d)
        XCTAssertEqual(d.callbacks,0)
        tr_test_buffer(s,111,4,&b,2,true,100)
        tr_snapshot(s,&d)
        XCTAssertEqual(d.renderedFrames,2)
        XCTAssertEqual(d.callbacks,1)
        XCTAssertEqual(b[4...7],[0.1,-0.1,0,0.02])
        XCTAssertEqual(b[0],-b[1])
        XCTAssertEqual(b[1],b[3])
        XCTAssertLessThanOrEqual(20*log10(Double(b[0])),-5)
        XCTAssertGreaterThan(20*log10(Double(b[0])),-5.00001)
        XCTAssertEqual(tr_level(&d,3).peak,b[0])
        XCTAssertEqual(tr_level(&d,2).squares,0)
        let device = USBDevice(id:111,uid:"mock",stream:112,name:"Test",manufacturer:"Fixture",channels:4,rate:48000)
        let levels = HALReport(device:device,data:d).levels
        XCTAssertEqual(HALReport.Level.db(levels[0].peak),"-5.0")
        XCTAssertEqual(HALReport.Level.db(levels[2].rms),"−∞")
        XCTAssertEqual(try XCTUnwrap(levels[0].rms),sqrt((Double(b[0])*Double(b[0])+0.01)/2),accuracy:1e-7)
    }
}
