# Momento

A wearable push-to-talk clip: press a button, say something, and it ends up in the
right place (calendar event, task, or note). See [docs/api.md](docs/api.md) for the API contract.

- `backend/`: FastAPI server that receives audio (transcribe, classify, save)
- `client/`: laptop push-to-talk client using the DJI Mic Mini receiver
- `firmware/`: XIAO ESP32-S3 sketch (Phase 2)
- `docs/`: API contract

## Status

**Phase 0 step 1:** `/health` and `/capture` work; `/capture` saves the WAV and returns a
dummy response. No transcription, classification, Notion or undo yet.

## Setup (Windows)

1. Plug the DJI Mic Mini receiver into the laptop over USB-C and power on the transmitter.
2. Copy `.env.example` to `.env` in the repo root and set `MOMENTO_API_KEY` to any long random string.
3. Install dependencies (a virtual environment is recommended):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt -r client/requirements.txt
```

## Run

Terminal 1, the backend:

```powershell
cd backend
uvicorn app:app --reload
```

Check it at http://127.0.0.1:8000/health, which should show `{"ok":true}`.

Terminal 2, the client:

```powershell
cd client
python ptt_client.py --list-devices
python ptt_client.py
```

Hold **F9**, talk, release. You should hear 1 short beep and see
`[saved] Dummy: received N s of audio from laptop-dji`.
A copy of each clip goes to `client/recordings/` and `backend/recordings/` (both gitignored).

If the mic isn't found, set `INPUT_DEVICE_NAME` in `.env` to part of a name from `--list-devices`.
