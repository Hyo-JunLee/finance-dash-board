// PDF → 텍스트 (macOS 기본 PDFKit, 추가 설치 없음). data/fomc_presconf.py가 .cache/bin/pdftext로 빌드해 씀.
import PDFKit
guard CommandLine.arguments.count > 1, let d = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[1])) else {
    FileHandle.standardError.write("PDF를 열 수 없음\n".data(using: .utf8)!)
    exit(1)
}
print(d.string ?? "")
