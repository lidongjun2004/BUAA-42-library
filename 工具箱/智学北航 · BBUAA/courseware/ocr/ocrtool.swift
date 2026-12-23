import Foundation
import Vision
import AppKit

// 用法: ocrtool < list.txt   每行 "id<TAB>图片路径"，输出 "id<TAB>识别文本(换行替换为 \u0001)"
let data = FileHandle.standardInput.readDataToEndOfFile()
guard let input = String(data: data, encoding: .utf8) else { exit(1) }
for line in input.split(separator: "\n", omittingEmptySubsequences: true) {
    let parts = line.split(separator: "\t", maxSplits: 1, omittingEmptySubsequences: false)
    guard parts.count == 2 else { continue }
    let id = String(parts[0])
    let path = String(parts[1])
    guard let img = NSImage(contentsOfFile: path),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        print("\(id)\t")
        continue
    }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.recognitionLanguages = ["zh-Hans", "en-US"]
    req.usesLanguageCorrection = false
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    var out: [String] = []
    do {
        try handler.perform([req])
        if let obs = req.results {
            for o in obs {
                if let c = o.topCandidates(1).first { out.append(c.string) }
            }
        }
    } catch {
        print("\(id)\t")
        continue
    }
    print("\(id)\t\(out.joined(separator: "\u{0001}"))")
}
