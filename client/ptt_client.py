"""Momento laptop push-to-talk client (DJI Mic Mini receiver over USB-C).

Hold F9 to record, release to send. The clip is downsampled to
16 kHz mono 16-bit WAV, saved in client/recordings/, and POSTed to /capture.
The reply is printed and turned into beeps (see docs/api.md).
Press F10 within 10 s of the reply to undo the last capture.

Run (from the client/ folder):
    python ptt_client.py                 # start listening for the hotkey
    python ptt_client.py --list-devices  # show microphone names
"""

import io
import os
import sys
import threading
import time
import wave
import winsound
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import keyboard
import numpy as np
import requests
import sounddevice as sd
from dotenv import load_dotenv

# .env lives in the repo root (one folder up from client/)
REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")

BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
API_KEY = os.getenv("MOMENTO_API_KEY", "")
INPUT_DEVICE_NAME = os.getenv("INPUT_DEVICE_NAME", "DJI")
DEVICE_ID = os.getenv("DEVICE_ID", "laptop-dji")
PTT_HOTKEY = os.getenv("PTT_HOTKEY", "f9")
UNDO_HOTKEY = os.getenv("UNDO_HOTKEY", "f10")
TIMEZONE = ZoneInfo(os.getenv("TIMEZONE", "America/Toronto"))

RECORDINGS_DIR = Path(__file__).resolve().parent / "recordings"
RECORDINGS_DIR.mkdir(exist_ok=True)

TARGET_RATE = 16000  # fixed upload format: 16 kHz mono 16-bit
MAX_SECONDS = 180


# ---------- Feedback beeps ----------

def beep(status):
    if status == "saved":
        winsound.Beep(1000, 150)
    elif status == "review":
        winsound.Beep(1000, 150)
        time.sleep(0.1)
        winsound.Beep(1000, 150)
    elif status == "undone":
        for _ in range(3):
            winsound.Beep(1500, 80)
            time.sleep(0.05)
    else:  # error
        winsound.Beep(300, 800)


# ---------- Finding the DJI microphone ----------

def list_devices():
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0:
            api = sd.query_hostapis(dev["hostapi"])["name"]
            print(f"[{i}] {dev['name']}  ({api}, {int(dev['default_samplerate'])} Hz)")


def find_input_device(name_part):
    """Return (index, sample_rate) of the first input device whose name contains name_part."""
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0 and name_part.lower() in dev["name"].lower():
            return i, int(dev["default_samplerate"])
    print(f"No input device with '{name_part}' in its name. Available inputs:")
    list_devices()
    print("Set INPUT_DEVICE_NAME in .env to part of one of these names.")
    sys.exit(1)


# ---------- Audio conversion ----------

def downsample(samples, from_rate, to_rate=TARGET_RATE):
    """Resample float audio from from_rate to to_rate.
    First low-pass filter (so high frequencies don't fold back as noise),
    then pick the new sample points with linear interpolation."""
    if from_rate == to_rate:
        return samples

    # Windowed-sinc low-pass filter, cutoff just under the new Nyquist (8 kHz)
    cutoff = 0.45 * to_rate / from_rate  # as a fraction of from_rate
    taps = np.arange(-50, 51)
    kernel = 2 * cutoff * np.sinc(2 * cutoff * taps) * np.hamming(len(taps))
    kernel /= kernel.sum()
    filtered = np.convolve(samples, kernel, mode="same")

    # Pick samples at the new rate
    duration = len(samples) / from_rate
    old_times = np.arange(len(samples)) / from_rate
    new_times = np.arange(int(duration * to_rate)) / to_rate
    return np.interp(new_times, old_times, filtered)


def to_wav_bytes(samples, rate=TARGET_RATE):
    """Float samples (-1..1) -> 16-bit mono WAV file bytes."""
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())
    return buf.getvalue()


# ---------- Recording while the hotkey is held ----------

class Recorder:
    def __init__(self, device_index, rate):
        self.device_index = device_index
        self.rate = rate
        self.chunks = []
        self.stream = None
        self.started_at = None

    def start(self):
        self.chunks = []
        self.started_at = datetime.now(TIMEZONE)
        self.stream = sd.InputStream(
            device=self.device_index,
            samplerate=self.rate,
            channels=1,
            dtype="float32",
            callback=self._callback,
        )
        self.stream.start()

    def _callback(self, indata, frames, time_info, status):
        self.chunks.append(indata[:, 0].copy())

    def seconds(self):
        return sum(len(c) for c in self.chunks) / self.rate

    def stop(self):
        self.stream.stop()
        self.stream.close()
        self.stream = None
        if not self.chunks:
            return np.zeros(0, dtype="float32")
        return np.concatenate(self.chunks)

    @property
    def recording(self):
        return self.stream is not None


# ---------- Sending to the backend ----------

def send_capture(wav_bytes, captured_at):
    headers = {
        "Content-Type": "audio/wav",
        "X-Api-Key": API_KEY,
        "X-Device-Id": DEVICE_ID,
        "X-Mode": "ptt",
        "X-Captured-At": captured_at.isoformat(timespec="seconds"),
    }
    try:
        resp = requests.post(f"{BACKEND_URL}/capture", data=wav_bytes, headers=headers, timeout=60)
    except requests.RequestException as e:
        print(f"ERROR: could not reach backend at {BACKEND_URL}: {e}")
        beep("error")
        return

    if resp.status_code != 200:
        print(f"ERROR {resp.status_code}: {resp.text}")
        beep("error")
        return

    reply = resp.json()
    print(f"[{reply['status']}] {reply['summary']}  (id {reply['capture_id'][:8]})")
    beep(reply["status"])
    if reply["status"] in ("saved", "review"):
        global last_capture_id
        last_capture_id = reply["capture_id"]
        print(f"  Press {UNDO_HOTKEY.upper()} within 10 s to undo.")


# ---------- Undo ----------

last_capture_id = None  # the most recent capture that can be undone


def send_undo():
    global last_capture_id
    if last_capture_id is None:
        print("Nothing to undo.")
        return
    capture_id, last_capture_id = last_capture_id, None  # only try once
    try:
        resp = requests.post(f"{BACKEND_URL}/undo/{capture_id}",
                             headers={"X-Api-Key": API_KEY}, timeout=30)
    except requests.RequestException as e:
        print(f"ERROR: could not reach backend for undo: {e}")
        beep("error")
        return

    if resp.status_code == 200 and resp.json()["status"] == "undone":
        print(f"[undone] Capture {capture_id[:8]} marked Undone in Notion.")
        beep("undone")
    elif resp.status_code == 200:
        print("Too late to undo (more than 10 s). Change it in Notion instead.")
        beep("error")
    else:
        print(f"ERROR {resp.status_code} on undo: {resp.text}")
        beep("error")


def finish_recording(recorder):
    samples = recorder.stop()
    seconds = len(samples) / recorder.rate
    if seconds < 0.3:
        print("Too short, ignored.")
        return

    wav_bytes = to_wav_bytes(downsample(samples, recorder.rate))

    # Local debug copy
    stamp = recorder.started_at.strftime("%Y%m%d-%H%M%S")
    path = RECORDINGS_DIR / f"{stamp}.wav"
    path.write_bytes(wav_bytes)
    print(f"Recorded {seconds:.1f} s -> {path.name}, sending...")

    send_capture(wav_bytes, recorder.started_at)


# ---------- Main loop ----------

def main():
    if "--list-devices" in sys.argv:
        list_devices()
        return

    if not API_KEY or API_KEY == "change-me":
        print("Set MOMENTO_API_KEY in the .env file in the repo root first.")
        sys.exit(1)

    device_index, rate = find_input_device(INPUT_DEVICE_NAME)
    print(f"Mic: {sd.query_devices(device_index)['name']} at {rate} Hz")
    print(f"Backend: {BACKEND_URL}")
    print(f"Hold {PTT_HOTKEY.upper()} to talk, {UNDO_HOTKEY.upper()} to undo. Ctrl+C to quit.")

    recorder = Recorder(device_index, rate)
    lock = threading.Lock()

    def on_press(event):
        with lock:
            if not recorder.recording:  # key repeat sends many presses; start once
                recorder.start()
                print("Recording...")

    def on_release(event):
        with lock:
            if recorder.recording:
                finish_recording(recorder)

    keyboard.on_press_key(PTT_HOTKEY, on_press)
    keyboard.on_release_key(PTT_HOTKEY, on_release)
    # Run undo in its own thread so it works even while a capture is being sent
    keyboard.add_hotkey(UNDO_HOTKEY, lambda: threading.Thread(target=send_undo).start())

    # Stop automatically at the 180 s limit
    try:
        while True:
            time.sleep(0.2)
            with lock:
                if recorder.recording and recorder.seconds() >= MAX_SECONDS:
                    print(f"Hit the {MAX_SECONDS} s limit, sending.")
                    finish_recording(recorder)
    except KeyboardInterrupt:
        print("Bye.")


if __name__ == "__main__":
    main()
