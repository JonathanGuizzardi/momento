# Momento

A wearable push-to-talk clip: press a button, say something, and it ends up in the
right place (calendar event, task, or note). See [docs/api.md](docs/api.md) for the API contract.

- `backend/`: FastAPI server that receives audio (transcribe, classify, save)
- `client/`: laptop push-to-talk client using the DJI Mic Mini receiver
- `firmware/`: XIAO ESP32-S3 sketch (Phase 2)
- `docs/`: API contract

## Status

- **Phase 0 step 1 (done):** `/health` and `/capture` work; the client records, uploads and beeps.
- **Phase 0 step 2 (done):** `/capture` transcribes the clip with faster-whisper (runs locally)
  and replies `Heard: <your words>`.
- **Phase 0 step 3 (done):** the transcript is sorted into event / task / note / unknown with
  dates, using a free local model through [Ollama](https://ollama.com) (`qwen3:4b`), then routed
  to saved (1 beep) or review (2 beeps). Set `CLASSIFY_PROVIDER=claude` plus `ANTHROPIC_API_KEY`
  in `.env` to use Claude instead (paid). Tests: `python tests/run_tests.py` (add `--audio` to
  go through speech-to-text too).
- **Phase 0 step 4 (done):** every capture (saved or review) becomes a row in the Notion
  **Momento Inbox** database with its transcript. `Status` (Saved / Review / Undone) is set by
  Momento; `Progress` (Not started / In progress / Done) is yours, and saying "in progress" or
  "mark it as done" in a capture sets it. Needs `NOTION_TOKEN` (a Notion connection's API token,
  connected to the Momento Inbox page) and `NOTION_INBOX_DB_ID` in `.env`.
- Not yet: undo (F10).

## Setup (Windows)

1. Plug the DJI Mic Mini receiver into the laptop over USB-C and power on the transmitter.
2. Copy `.env.example` to `.env` in the repo root and set `MOMENTO_API_KEY` to any long random string.
3. Install dependencies in a virtual environment. **Use Anaconda's Python**: on this laptop
   faster-whisper crashes ("access violation") with the python.org Python 3.12/3.14 builds,
   but works with Anaconda's.

```powershell
& "$env:USERPROFILE\anaconda3\python.exe" -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt -r client/requirements.txt
```

4. Install Ollama and the classifier model (free, runs locally, about 2.5 GB):

```powershell
winget install --id Ollama.Ollama -e
ollama pull qwen3:4b
```

Keep the repo in a short path (e.g. `C:\code\momento`). Very long paths stop some audio DLLs from loading.
The first backend start downloads the Whisper model (about 150 MB).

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

Hold **F9**, wait a second (a Bluetooth mic takes about 1 s to wake up), talk, release.
You should hear 1 short beep and see `[saved] Heard: <what you said>`.
2 beeps means it heard nothing.
A copy of each clip goes to `client/recordings/` and `backend/recordings/` (both gitignored).

If the mic isn't found, set `INPUT_DEVICE_NAME` in `.env` to part of a name from `--list-devices`.
