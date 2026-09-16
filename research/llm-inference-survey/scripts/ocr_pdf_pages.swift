#!/usr/bin/env swift

import AppKit
import Foundation
import PDFKit
import Vision

guard CommandLine.arguments.count == 4 else {
    fputs("usage: ocr_pdf_pages.swift PDF START_PAGE END_PAGE\n", stderr)
    exit(2)
}

let path = CommandLine.arguments[1]
guard
    let startPage = Int(CommandLine.arguments[2]),
    let endPage = Int(CommandLine.arguments[3]),
    startPage >= 1,
    endPage >= startPage,
    let document = PDFDocument(url: URL(fileURLWithPath: path))
else {
    fputs("invalid PDF or page range\n", stderr)
    exit(2)
}

let lastPage = min(endPage, document.pageCount)
for pageNumber in startPage...lastPage {
    autoreleasepool {
        guard let page = document.page(at: pageNumber - 1) else { return }
        let bounds = page.bounds(for: .mediaBox)
        let width: CGFloat = 1800
        let height = width * bounds.height / bounds.width
        let image = page.thumbnail(of: NSSize(width: width, height: height), for: .mediaBox)
        var proposed = NSRect(origin: .zero, size: image.size)
        guard let cgImage = image.cgImage(forProposedRect: &proposed, context: nil, hints: nil) else {
            return
        }

        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["ru-RU", "en-US"]
        request.usesLanguageCorrection = true
        let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])

        do {
            try handler.perform([request])
            print("--- PAGE \(pageNumber) ---")
            for observation in request.results ?? [] {
                if let text = observation.topCandidates(1).first?.string {
                    print(text)
                }
            }
        } catch {
            fputs("OCR failed on page \(pageNumber): \(error)\n", stderr)
        }
    }
}
