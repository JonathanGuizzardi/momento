# Momento

A wearable push-to-talk clip: press a button, say something, and it ends up in the
right place (calendar event, task, or note). See [docs/api.md](docs/api.md) for the API contract.

- `backend/`: FastAPI server that receives audio (transcribe, classify, save)
- `client/`: laptop push-to-talk client using the DJI Mic Mini
- `firmware/`: XIAO ESP32-S3 sketch (Phase 2)
- `docs/`: API contract

## Status: Phase 0 complete

- **Step 1:** `/health` and `/capture`; the client records, uploads and beeps.
- **Step 2:** speech-to-text with faster-whisper (`base.en`, runs locally), with a hint list of
  project names so "RTT" etc. are spelled right.
- **Step 3:** the transcript is sorted into event / task / note / unknown with dates, using a
  free local model through [Ollama](https://ollama.com) (`qwen3:4b`), then routed to saved
  (1 beep) or review (2 beeps). Set `CLASSIFY_PROVIDER=claude` plus `ANTHROPIC_API_KEY` in `.env`
  to use Claude instead (paid). Tests: `python tests/run_tests.py` from `backend/` (add `--audio`
  to go through speech-to-text too).
- **Step 4:** every capture becomes a row in the Notion **Momento Inbox** database with its
  transcript. `Status` (Saved / Review / Undone) is set by Momento; `Progress` (Not started /
  In progress / Done) is yours, and saying "in progress" or "mark it as done" sets it.
- **Step 5:** press **F10** within 10 s of the beep to undo: the row is marked **Undone**
  (3 quick beeps). After 10 s you get the error tone and change it in Notion instead.

## Setup (Windows, once)

1. Install Ollama: `winget install --id Ollama.Ollama -e`
2. In the repo folder, run:

```powershell
powershell -ExecutionPolicy Bypass -File setup_windows.ps1
```

   This makes the Python environment in `C:\Users\<you>\.momento-venv` (outside the repo, so
   OneDrive doesn't sync it), installs the packages, downloads the Ollama model and creates
   `.env` from `.env.example` if there isn't one.

   It uses **Anaconda's Python**: on this laptop faster-whisper crashes ("access violation")
   with the python.org Python 3.12/3.14 builds, but works with Anaconda's.
3. Fill in `.env`: `MOMENTO_API_KEY` (any long random string), `NOTION_TOKEN` (API token of a
   Notion connection made at notion.so/profile/integrations, connected to the Momento Inbox page
   via ••• → Connections) and `NOTION_INBOX_DB_ID`.

4. Optional: `powershell -ExecutionPolicy Bypass -File install_shortcuts.ps1` adds a
   **Start Momento** shortcut on the Desktop and makes Momento start by itself at login.
   Undo with `install_shortcuts.ps1 -Remove`.

## Run

It starts by itself at login (if you ran `install_shortcuts.ps1`). Otherwise double-click the
**Start Momento** shortcut, or run:

```powershell
powershell -ExecutionPolicy Bypass -File start_momento.ps1
```

It opens two minimized windows, **Momento backend** and **Momento client**. Close them to stop.

Hold **F9**, wait a second (a Bluetooth mic takes about 1 s to wake up), talk, release.
1 beep = saved, 2 beeps = review, long low tone = error. **F10** within 10 s = undo.
The first reply takes about 10 s while the models warm up.
A copy of each clip goes to `client/recordings/` and `backend/recordings/` (gitignored, private).

If the mic isn't found, run `python ptt_client.py --list-devices` in `client/` and set
`INPUT_DEVICE_NAME` in `.env` to part of the mic's name.

Keep the repo in a reasonably short path. Very long paths stop some audio DLLs from loading.
