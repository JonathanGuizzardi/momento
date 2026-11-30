# Momento API contract

This contract is fixed: every client (laptop, iPhone, XIAO) uses it.

## POST /capture

- Body: raw WAV bytes (`Content-Type: audio/wav`)
- Headers:
  - `X-Device-Id`: e.g. `laptop-dji`, `iphone`, `xiao-01`
  - `X-Mode`: `ptt` (push-to-talk, default) or `record` (Phase 3)
  - `X-Api-Key`: shared secret from `.env`
  - `X-Captured-At`: ISO 8601 timestamp with timezone (optional; server time if missing)
- Response 200 JSON:

```json
{
  "capture_id": "uuid",
  "status": "saved | review | error",
  "type": "event | task | note | unknown",
  "summary": "Event Tue Dec 1, 3:00 PM: email RTT sponsor",
  "undo_until": "ISO 8601 timestamp (10 s after response)"
}
```

## POST /undo/{capture_id}

Deletes or archives the saved item if called before `undo_until`.
Returns `{"status": "undone"}` or `{"status": "too_late"}`.

## GET /health

Returns `{"ok": true}`.

## Audio format

- WAV, PCM, **16 kHz, mono, 16-bit** little-endian
- Push-to-talk clips: max **180 s**
- Clients that record at higher quality must downsample to this format before upload.

## Feedback codes

| status | Laptop / phone | XIAO (buzzer) |
| --- | --- | --- |
| saved | 1 short beep + print summary | 1 short beep |
| review | 2 short beeps + print summary | 2 short beeps |
| error | 1 long low tone + print error | 1 long tone |
| undone | 3 quick beeps | 3 quick beeps |
