"""
YouTube transcript extraction.
Uses youtube-transcript-api first; falls back to yt-dlp + Whisper for videos without captions.
"""
import logging
import re

from youtube_transcript_api import YouTubeTranscriptApi, NoTranscriptFound, TranscriptsDisabled

logger = logging.getLogger(__name__)


def _extract_video_id(url: str) -> str | None:
    patterns = [
        r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([a-zA-Z0-9_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


async def extract_youtube_transcript(url: str) -> str:
    video_id = _extract_video_id(url)
    if not video_id:
        raise ValueError(f"Could not extract video ID from URL: {url}")

    try:
        transcript_list = YouTubeTranscriptApi.get_transcript(
            video_id, languages=["zh-Hant", "zh-Hans", "en", "en-US"]
        )
        text = " ".join(entry["text"] for entry in transcript_list)
        return _clean_transcript(text)

    except (NoTranscriptFound, TranscriptsDisabled):
        logger.info(f"No transcript available for {video_id}, falling back to Whisper")
        return await _whisper_fallback(url)

    except Exception as exc:
        logger.error(f"YouTube transcript failed for {video_id}: {exc}")
        raise


async def _whisper_fallback(url: str) -> str:
    from app.services.ingestion.podcast import transcribe_podcast
    return await transcribe_podcast(url)


def _clean_transcript(text: str) -> str:
    # Remove [Music], [Applause], etc.
    import re
    text = re.sub(r"\[.*?\]", "", text)
    # Collapse whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text
