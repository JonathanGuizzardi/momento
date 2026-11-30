"""Speech-to-text.

The rest of the backend only calls transcribe(wav_bytes) -> text, so the
provider can be swapped later by changing TRANSCRIBE_PROVIDER in .env.

Providers:
    local  - faster-whisper running on this laptop (default)
"""

import io
import os
import wave

import numpy as np

PROVIDER = os.getenv("TRANSCRIBE_PROVIDER", "local")
# Model size: tiny.en, base.en, small.en, medium.en. Bigger = more accurate but slower.
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base.en")

# Words Whisper wouldn't guess on its own (project names, part numbers).
# Giving them as a hint makes it spell them right, e.g. "RTT" not "RTD".
VOCAB_HINT = (
    "Momento, Follow-Me Bot, Generator Build, Portfolio, RTT, "
    "XIAO ESP32-S3, INMP441, EEMB, DJI Mic Mini."
)

_model = None  # loaded once, on first use


def load_model():
    """Load the speech model (downloads it the first time, about 150 MB for base.en)."""
    global _model
    if PROVIDER != "local":
        raise ValueError(f"Unknown TRANSCRIBE_PROVIDER: {PROVIDER}")
    if _model is None:
        from faster_whisper import WhisperModel

        print(f"Loading Whisper model '{WHISPER_MODEL}'...")
        _model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        print("Whisper model ready.")
    return _model


def transcribe(wav_bytes: bytes) -> str:
    """16 kHz mono 16-bit WAV bytes -> transcript text ('' if nothing was said)."""
    model = load_model()
    audio = wav_to_float(wav_bytes)
    segments, _info = model.transcribe(
        audio,
        language="en",
        vad_filter=True,  # skip silence (e.g. while the Bluetooth mic wakes up)
        initial_prompt=VOCAB_HINT,
    )
    return " ".join(seg.text.strip() for seg in segments).strip()


def wav_to_float(wav_bytes: bytes) -> np.ndarray:
    """WAV bytes -> float32 samples between -1 and 1 (what Whisper expects)."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
        pcm = wav.readframes(wav.getnframes())
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
