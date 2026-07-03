"""
PDF text extraction using PyMuPDF.
Handles both text-based and scanned (image-only) PDFs.

extract_pdf_text() 維持舊簽章（回傳字串）；新增 extract_pdf_text_report() 另外回報
逐頁 OCR 成敗，讓匯入端能顯示「N/M 頁掃描頁無法辨識」，而不是靜默漏頁。
"""
import logging
import fitz  # PyMuPDF

logger = logging.getLogger(__name__)


def extract_pdf_text(content: bytes) -> str:
    text, _report = extract_pdf_text_report(content)
    return text


def extract_pdf_text_report(content: bytes) -> tuple[str, dict]:
    """回傳 (text, report)。report: {total_pages, text_pages, ocr_pages, ocr_failed_pages}。"""
    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except Exception as exc:
        logger.error(f"PDF extraction failed: {exc}")
        raise

    pages_text = []
    total = len(doc)
    text_pages = ocr_pages = ocr_failed = 0

    for page_num in range(total):
        page = doc[page_num]
        text = page.get_text("text")

        if text.strip():
            pages_text.append(text)
            text_pages += 1
            continue

        # Page appears to be image-only — use OCR
        try:
            pix = page.get_pixmap(dpi=200)
            img_bytes = pix.tobytes("png")
            from app.services.ingestion.image_ocr import extract_image_text_sync
            ocr_text = extract_image_text_sync(img_bytes)
        except Exception as exc:
            logger.warning(f"PDF page {page_num} OCR crashed: {exc}")
            ocr_text = ""

        if ocr_text and ocr_text.strip():
            pages_text.append(ocr_text)
            ocr_pages += 1
        else:
            ocr_failed += 1

    doc.close()
    report = {
        "total_pages": total,
        "text_pages": text_pages,
        "ocr_pages": ocr_pages,
        "ocr_failed_pages": ocr_failed,
    }
    return "\n\n".join(pages_text).strip(), report
