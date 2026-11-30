"""Momento backend API.

Phase 0 (complete): /health, /capture and /undo.
/capture checks the API key, checks the audio format, saves the WAV,
transcribes it, classifies the text (event / task / note / unknown), routes it
to saved or review, and saves it to the Notion Momento Inbox.
/undo/{capture_id} marks that row Undone if called within 10 s.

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
import storage_notion  # noqa: E402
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

# Recent captures that can still be undone: capture_id -> (notion page id, undo_until).
# Kept in memory only; that's fine because the undo window is just 10 seconds.
RECENT = {}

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

    # Nothing said: don't clutter the Inbox, just tell the client (2 beeps)
    if not text:
        return reply(capture_id, "review", "unknown",
                     "Heard nothing (try holding the key a bit longer)", text)

    # 6. Text -> event / task / note, then decide saved vs review
    try:
        item = classify.classify(text, captured_at)
        status = classify.route(item)
        summary = classify.summarize(item)
        print(f"Classified: {item}")
    except classify.ClassifyError as e:
        print(f"Classify failed twice: {e}")
        item = {"type": "unknown", "title": text, "confidence": 0.0}
        status, summary = "review", f"Couldn't sort this one, sent to review: {text}"

    # 7. Save to the Notion Momento Inbox (both saved and review items go there)
    try:
        page_id = storage_notion.save_capture(
            item, status, text, x_device_id, captured_at, capture_id,
            progress=classify.spoken_progress(text))
        print(f"Saved to Notion as {status}: page {page_id}")
    except storage_notion.NotionError as e:
        print(f"Notion save failed: {e}")
        return reply(capture_id, "error", item["type"],
                     f"Couldn't save to Notion: {summary}", text)

    if status == "review":
        summary = f"Check in Notion: {summary}"
    answer = reply(capture_id, status, item["type"], summary, text)
    RECENT[capture_id] = (page_id, datetime.fromisoformat(answer["undo_until"]))
    return answer


@app.post("/undo/{capture_id}")
def undo(capture_id: str, x_api_key: str = Header(default="")):
    """Mark a capture Undone in Notion, if asked within 10 s of the reply."""
    if not API_KEY or x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Bad or missing X-Api-Key")
    if capture_id not in RECENT:
        raise HTTPException(status_code=404, detail="Unknown capture_id")

    page_id, undo_until = RECENT[capture_id]
    if datetime.now(TIMEZONE) > undo_until:
        print(f"Undo {capture_id[:8]}: too late")
        return {"status": "too_late"}

    try:
        storage_notion.mark_undone(page_id)
    except storage_notion.NotionError as e:
        print(f"Undo failed: {e}")
        raise HTTPException(status_code=502, detail=f"Couldn't update Notion: {e}")
    del RECENT[capture_id]  # can only undo once
    print(f"Undo {capture_id[:8]}: marked Undone in Notion")
    return {"status": "undone"}


def reply(capture_id, status, item_type, summary, transcript):
    """The JSON reply from the API contract (plus the transcript for debugging)."""
    undo_until = datetime.now(TIMEZONE) + timedelta(seconds=UNDO_WINDOW_SECONDS)
    return {
        "capture_id": capture_id,
        "status": status,
        "type": item_type,
        "summary": summary,
        "transcript": transcript,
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
