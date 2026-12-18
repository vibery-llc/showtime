import Foundation
import Vision

let input = FileHandle.standardInput.readDataToEndOfFile()
let frames = try JSONDecoder().decode([String: String].self, from: input)
let visible = frames.compactMap { name, image -> String? in
    guard let payload = image.split(separator: ",", maxSplits: 1).last,
          let jpeg = Data(base64Encoded: String(payload)) else { return nil }
    let request = VNDetectHumanRectanglesRequest()
    let handler = VNImageRequestHandler(data: jpeg)
    do {
        try handler.perform([request])
        return request.results?.contains { $0.confidence >= 0.6 } == true ? name : nil
    } catch {
        return nil
    }
}
FileHandle.standardOutput.write(try JSONEncoder().encode(visible))
