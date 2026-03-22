"""
PDF text extraction using PyMuPDF.
Handles both text-based and scanned (image-only) PDFs.
"""
import io
import logging
import fitz  # PyMuPDF

logger = logging.getLogger(__name__)


def extract_pdf_text(content: bytes) -> str:
    try:
        doc = fitz.open(stream=content, filetype="pdf")
        pages_text = []

        for page_num in range(len(doc)):
            page = doc[page_num]
            text = page.get_text("text")

            if text.strip():
                pages_text.append(text)
            else:
                # Page appears to be image-only — use OCR
                pix = page.get_pixmap(dpi=200)
                img_bytes = pix.tobytes("png")
                from app.services.ingestion.image_ocr import extract_image_text_sync
                ocr_text = extract_image_text_sync(img_bytes)
                if ocr_text:
                    pages_text.append(ocr_text)

        doc.close()
        return "\n\n".join(pages_text).strip()

    except Exception as exc:
        logger.error(f"PDF extraction failed: {exc}")
        raise
