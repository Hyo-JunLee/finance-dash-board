// PDF → 텍스트 (macOS 기본 PDFKit, 따로 설치할 것 없음). 사용: swift scripts/pdf_text.swift file.pdf
import PDFKit
guard CommandLine.arguments.count > 1, let d = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[1])) else { exit(1) }
print(d.string ?? "")
