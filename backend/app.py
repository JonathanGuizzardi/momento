"""Momento backend API.

Phase 0 step 3: /health and /capture. /capture checks the API key,
checks the audio format, saves the WAV, transcribes it, classifies the text
with Claude (event / task / note / unknown) and routes it to saved or review.
Saving to Notion comes in step 4.

Run (from the backend/ folder):
    uvicorn app:app --reload
"""

import io
import os
import uuid
import wave
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request

# .env lives in the repo root (one folder up from backend/).
# Load it before importing our own modules, since they read settings too.
REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")

import classify  # noqa: E402
import transcribe  # noqa: E402

API_KEY = os.getenv("MOMENTO_API_KEY", "")
TIMEZONE = ZoneInfo(os.getenv("TIMEZONE", "America/Toronto"))

RECORDINGS_DIR = Path(__file__).resolve().parent / "recordings"
RECORDINGS_DIR.mkdir(exist_ok=True)

# Fixed audio format (see docs/api.md)
SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # bytes, i.e. 16-bit
MAX_SECONDS = 180
UNDO_WINDOW_SECONDS = 10

app = FastAPI(title="Momento")


@app.on_event("startup")
def warm_up():
    # Load the speech model now so the first capture isn't slow
    transcribe.load_model()


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/capture")
async def capture(
    request: Request,
    x_api_key: str = Header(default=""),
    x_device_id: str = Header(default="unknown"),
    x_mode: str = Header(default="ptt"),
    x_captured_at: str | None = Header(default=None),
):
    # 1. Check the shared secret
    if not API_KEY or x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Bad or missing X-Api-Key")

    # 2. Read the WAV body and check its format
    audio = await request.body()
    seconds = check_wav(audio)

    # 3. Work out when it was captured (server time if the client didn't say)
    if x_captured_at:
        try:
            captured_at = datetime.fromisoformat(x_captured_at)
        except ValueError:
            raise HTTPException(status_code=400, detail="X-Captured-At is not ISO 8601")
        if captured_at.tzinfo is None:
            captured_at = captured_at.replace(tzinfo=TIMEZONE)
    else:
        captured_at = datetime.now(TIMEZONE)

    # 4. Save the WAV so we can listen to it later
    capture_id = str(uuid.uuid4())
    filename = f"{captured_at.strftime('%Y%m%d-%H%M%S')}_{x_device_id}_{capture_id[:8]}.wav"
    (RECORDINGS_DIR / filename).write_bytes(audio)
    print(f"Saved {filename} ({seconds:.1f} s, mode={x_mode})")

    # 5. Speech -> text
    text = transcribe.transcribe(audio)
    print(f"Transcript: {text!r}")

    # 6. Text -> event / task / note, then decide saved vs review.
    #    (Saving to Notion comes in step 4; for now nothing is stored yet.)
    if not text:
        item_type, status = "unknown", "review"
        summary = "Heard nothing (try holding the key a bit longer)"
    else:
        try:
            item = classify.classify(text, captured_at)
            item_type, status = item["type"], classify.route(item)
            summary = classify.summarize(item)
            print(f"Classified: {item}")
        except classify.ClassifyError as e:
            item_type, status = "unknown", "review"
            summary = f"Couldn't sort this one, sent to review: {text}"
            print(f"Classify failed twice: {e}")

    undo_until = datetime.now(TIMEZONE) + timedelta(seconds=UNDO_WINDOW_SECONDS)
    return {
        "capture_id": capture_id,
        "status": status,
        "type": item_type,
        "summary": summary,
        "transcript": text,
        "undo_until": undo_until.isoformat(timespec="seconds"),
    }


def check_wav(audio: bytes) -> float:
    """Make sure the audio is 16 kHz mono 16-bit WAV and not too long.
    Returns the length in seconds."""
    try:
        with wave.open(io.BytesIO(audio), "rb") as wav:
            rate = wav.getframerate()
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            frames = wav.getnframes()
    except (wave.Error, EOFError):
        raise HTTPException(status_code=400, detail="Body is not a valid WAV file")

    if (rate, channels, width) != (SAMPLE_RATE, CHANNELS, SAMPLE_WIDTH):
        raise HTTPException(
            status_code=400,
            detail=f"Expected 16 kHz mono 16-bit WAV, got {rate} Hz, "
            f"{channels} channel(s), {width * 8}-bit",
        )

    seconds = frames / rate
    if seconds > MAX_SECONDS:
        raise HTTPException(status_code=400, detail=f"Clip is {seconds:.0f} s, max is {MAX_SECONDS} s")
    return seconds
