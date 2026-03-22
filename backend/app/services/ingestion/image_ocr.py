"""
Image text extraction using Tesseract OCR.
Falls back to Google Vision API for complex/low-quality images.
"""
import io
import logging
import pytesseract
from PIL import Image

from app.config import settings

logger = logging.getLogger(__name__)


async def extract_image_text(content: bytes) -> str:
    return extract_image_text_sync(content)


def extract_image_text_sync(content: bytes) -> str:
    try:
        img = Image.open(io.BytesIO(content))

        # Pre-process: convert to grayscale, resize if too small
        img = img.convert("L")
        if img.width < 800:
            scale = 800 / img.width
            img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)

        result = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT, lang="eng+chi_tra+chi_sim")
        confidence_scores = [int(c) for c in result["conf"] if str(c).isdigit() and int(c) > 0]
        avg_confidence = sum(confidence_scores) / len(confidence_scores) if confidence_scores else 0

        text = pytesseract.image_to_string(img, lang="eng+chi_tra+chi_sim").strip()

        # Fall back to Google Vision if confidence is low
        if avg_confidence < 75 and settings.google_vision_api_key:
            vision_text = _google_vision_ocr(content)
            if vision_text:
                return vision_text

        return text

    except Exception as exc:
        logger.error(f"OCR failed: {exc}")
        return ""


def _google_vision_ocr(content: bytes) -> str:
    try:
        import base64
        import httpx

        encoded = base64.b64encode(content).decode()
        payload = {
            "requests": [{
                "image": {"content": encoded},
                "features": [{"type": "TEXT_DETECTION"}],
            }]
        }
        response = httpx.post(
            f"https://vision.googleapis.com/v1/images:annotate?key={settings.google_vision_api_key}",
            json=payload,
            timeout=30,
        )
        data = response.json()
        annotations = data.get("responses", [{}])[0].get("textAnnotations", [])
        return annotations[0].get("description", "") if annotations else ""
    except Exception as exc:
        logger.warning(f"Google Vision OCR failed: {exc}")
        return ""
