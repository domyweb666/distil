"""
Podcast/audio transcription using yt-dlp (download) + OpenAI Whisper API.
Handles URLs, podcast RSS feeds, and YouTube audio.
"""
import logging
import os
import tempfile

from openai import AsyncOpenAI
from app.config import settings

logger = logging.getLogger(__name__)

CHUNK_DURATION_SECONDS = 600  # 10-minute chunks (Whisper 25MB limit)


async def transcribe_podcast(url: str) -> str:
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY not set — cannot transcribe audio")

    with tempfile.TemporaryDirectory() as tmpdir:
        audio_path = await _download_audio(url, tmpdir)
        transcript = await _transcribe_audio(audio_path)
        return transcript


async def _download_audio(url: str, tmpdir: str) -> str:
    import asyncio
    import yt_dlp

    output_template = os.path.join(tmpdir, "audio.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "64",
        }],
        "quiet": True,
        "no_warnings": True,
        "max_filesize": 200 * 1024 * 1024,  # 200MB limit
    }

    loop = asyncio.get_event_loop()
    def _download():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

    await loop.run_in_executor(None, _download)

    # Find the downloaded file
    for fname in os.listdir(tmpdir):
        if fname.startswith("audio."):
            return os.path.join(tmpdir, fname)

    raise FileNotFoundError(f"Audio download failed for URL: {url}")


async def _transcribe_audio(audio_path: str) -> str:
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    file_size = os.path.getsize(audio_path)

    # Whisper API limit is 25MB — chunk large files
    if file_size > 24 * 1024 * 1024:
        return await _transcribe_chunked(client, audio_path)

    with open(audio_path, "rb") as f:
        response = await client.audio.transcriptions.create(
            model="whisper-1",
            file=f,
            response_format="text",
        )
    return response if isinstance(response, str) else response.text


async def _transcribe_chunked(client: AsyncOpenAI, audio_path: str) -> str:
    """Split audio and transcribe in chunks using ffmpeg."""
    import asyncio
    import subprocess

    tmpdir = os.path.dirname(audio_path)
    chunk_dir = os.path.join(tmpdir, "chunks")
    os.makedirs(chunk_dir, exist_ok=True)

    # Split with ffmpeg
    chunk_pattern = os.path.join(chunk_dir, "chunk_%03d.mp3")
    cmd = [
        "ffmpeg", "-i", audio_path,
        "-f", "segment",
        "-segment_time", str(CHUNK_DURATION_SECONDS),
        "-c", "copy",
        chunk_pattern,
        "-y", "-loglevel", "quiet",
    ]
    proc = await asyncio.create_subprocess_exec(*cmd)
    await proc.wait()

    chunks = sorted(f for f in os.listdir(chunk_dir) if f.endswith(".mp3"))
    transcripts = []

    for chunk_name in chunks:
        chunk_path = os.path.join(chunk_dir, chunk_name)
        with open(chunk_path, "rb") as f:
            response = await client.audio.transcriptions.create(
                model="whisper-1",
                file=f,
                response_format="text",
            )
        transcripts.append(response if isinstance(response, str) else response.text)

    return "\n\n".join(transcripts)
