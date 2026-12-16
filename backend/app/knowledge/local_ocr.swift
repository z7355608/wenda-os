// Read a PDF from stdin. Emit text only if every page was recognized locally.
import Foundation
import CoreGraphics
import Vision

func extract(_ page: CGPDFPage) throws -> String? {
    let box = page.getBoxRect(.mediaBox)
    let scale = min(3.0, 2400.0 / max(box.width, box.height))
    guard box.width.isFinite, box.height.isFinite, box.width > 0, box.height > 0 else { return nil }
    var width = Int((box.width * scale).rounded())
    var height = Int((box.height * scale).rounded())
    if page.rotationAngle % 180 != 0 { swap(&width, &height) }
    guard width > 0, height > 0,
          let canvas = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                                bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
    let area = CGRect(x: 0, y: 0, width: width, height: height)
    canvas.setFillColor(gray: 1, alpha: 1)
    canvas.fill(area)
    canvas.concatenate(page.getDrawingTransform(.mediaBox, rect: area, rotate: 0, preserveAspectRatio: true))
    canvas.drawPDFPage(page)
    guard let image = canvas.makeImage() else { return nil }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    let lines = (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    let result = lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
    return result.isEmpty ? nil : result
}

let bytes = FileHandle.standardInput.readDataToEndOfFile()
guard bytes.count <= 4_000_000,
      let source = CGDataProvider(data: bytes as CFData), let doc = CGPDFDocument(source),
      !doc.isEncrypted, (1...8).contains(doc.numberOfPages) else { exit(1) }

var results: [String] = []
for index in 1...doc.numberOfPages {
    guard let page = doc.page(at: index),
          let text = autoreleasepool(invoking: { try? extract(page) }) else { exit(1) }
    results.append(text)
}
print(results.joined(separator: "\n"))
