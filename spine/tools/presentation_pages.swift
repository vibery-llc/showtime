import AppKit
import PDFKit

let input = URL(fileURLWithPath: CommandLine.arguments[1])
let directory = URL(fileURLWithPath: CommandLine.arguments[2])
guard let document = PDFDocument(url: input), (1...100).contains(document.pageCount) else { exit(1) }
for index in 0..<document.pageCount {
    guard let page = document.page(at: index) else { exit(1) }
    let size = page.bounds(for: .mediaBox).size
    let scale = min(1920 / size.width, 1080 / size.height)
    let image = page.thumbnail(of: CGSize(width: size.width * scale, height: size.height * scale), for: .mediaBox)
    guard let tiff = image.tiffRepresentation,
          let jpeg = NSBitmapImageRep(data: tiff)?.representation(using: .jpeg, properties: [.compressionFactor: 0.9])
    else { exit(1) }
    try jpeg.write(to: directory.appendingPathComponent(String(format: "slide-%03d.jpg", index)))
}
