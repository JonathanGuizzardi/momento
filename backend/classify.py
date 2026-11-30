"""Turn a transcript into a strict JSON item (event / task / note / unknown).

The reply is forced into the JSON schema below, then checked again in Python.
If anything goes wrong we retry once, and after that the caller sends the
capture to review.

Providers (CLASSIFY_PROVIDER in .env):
    ollama - free, runs on this laptop (default). Needs the Ollama app running.
    claude - Claude through the Anthropic API (paid). Needs ANTHROPIC_API_KEY.
"""

import json
import os
import re
from datetime import datetime, timedelta

import requests

PROVIDER = os.getenv("CLASSIFY_PROVIDER", "ollama")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
OLLAMA_THINK = os.getenv("OLLAMA_THINK", "false").lower() == "true"
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
TIMEZONE_NAME = os.getenv("TIMEZONE", "America/Toronto")
PROJECTS = ["Momento", "Follow-Me Bot", "Generator Build", "Portfolio/Website", "RTT"]
TYPES = ["event", "task", "note", "unknown"]
CONFIDENCE_TO_SAVE = 0.8

# The exact shape from the spec. null is allowed where the spec says "or null".
SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": TYPES},
        "title": {"type": "string"},
        "details": {"type": "string"},
        "start": {"type": ["string", "null"]},
        "end": {"type": ["string", "null"]},
        "due": {"type": ["string", "null"]},
        "project": {"type": ["string", "null"]},
        "confidence": {"type": "number"},
    },
    "required": ["type", "title", "details", "start", "end", "due", "project", "confidence"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = f"""You sort short voice notes from a push-to-talk clip into one item.

Pick the type:
- event: something that happens at a specific date AND time (meetings, appointments,
  "remind me to X at <time>"). Put the time in "start". "end" only if a length or end time is said.
- task: something to do, with or without a deadline. A deadline with no time goes in "due" (date only).
- note: a fact, measurement or idea to remember, with nothing to do.
- unknown: filler, cancelled thoughts ("never mind"), or speech that makes no sense.

Rules:
- "title": short and clear, starting with a verb for tasks/events (e.g. "Email RTT sponsor").
  Fix obvious speech-to-text slips. For unknown, use the transcript as the title.
- "details": anything extra that isn't in the title, or "".
- Never invent a time. If a day is said but no clock time ("later today", "by Friday"),
  it is a task with "due" set and "start" null.
- If the speaker corrects themselves ("tomorrow... no, today"), use the correction.
- Resolve relative dates ("Tuesday", "tomorrow", "Friday") with the "Next 7 days" list in the
  message ({TIMEZONE_NAME} time). A bare weekday means the next one coming (today counts only
  if the time hasn't passed yet). Times 1-7 with no am/pm mean pm. "noon" = 12:00, "tonight" = today.
- "start"/"end": full ISO 8601 with the {TIMEZONE_NAME} UTC offset, e.g. 2026-12-01T15:00:00-05:00.
  "due": ISO date, e.g. 2026-12-04. Use null when not said.
- "project": one of {", ".join(PROJECTS)} if the note clearly relates to it, else null.
  Parts like the XIAO, INMP441 mics, DJI mic or EEMB battery belong to Momento.
- "confidence": 0.0-1.0, how sure you are that the type, title and dates are right.
  Use below 0.5 for unknown."""


class ClassifyError(Exception):
    pass


def classify(transcript: str, captured_at: datetime) -> dict:
    """Return the classification dict. Raises ClassifyError after 2 failed tries."""
    ask = _ask_ollama if PROVIDER == "ollama" else _ask_claude
    message = build_message(transcript, captured_at)
    last_error = None
    for _attempt in range(2):  # spec: retry once
        try:
            item = validate(ask(message))
            item = fix_simple_days(item, transcript, captured_at)
            return fix_made_up_time(item, transcript)
        except Exception as e:  # bad JSON, network error, API error...
            last_error = e
            print(f"Classify attempt failed: {e}")
    raise ClassifyError(str(last_error))


def build_message(transcript: str, captured_at: datetime) -> str:
    """The user message: capture time, a little calendar, and the transcript.
    The calendar saves the model from doing date maths (small models get it wrong)."""
    today = captured_at.date()
    tomorrow = today + timedelta(days=1)
    lines = [
        f"Captured at: {captured_at.isoformat(timespec='minutes')}",
        f"Today / tonight / this evening = {captured_at.strftime('%A')} {today.isoformat()}",
        f"Tomorrow = {tomorrow.strftime('%A')} {tomorrow.isoformat()}",
        "Next 7 days:",
    ]
    for i in range(1, 8):
        day = today + timedelta(days=i)
        lines.append(f"  {day.strftime('%A')} = {day.isoformat()}")
    lines.append(f"UTC offset to use: {captured_at.strftime('%z')[:3]}:{captured_at.strftime('%z')[3:]}")
    lines.append(f"Transcript: {transcript}")
    return "\n".join(lines)


# ---------- Provider: Ollama (free, local) ----------

def _ask_ollama(message: str) -> dict:
    resp = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": OLLAMA_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": message},
            ],
            "format": SCHEMA,  # Ollama forces the reply to match this JSON schema
            "stream": False,
            "options": {"temperature": 0},  # same input -> same answer
            "think": OLLAMA_THINK,  # let the model reason first (slower, better with dates)
        },
        timeout=120,
    )
    resp.raise_for_status()
    return json.loads(resp.json()["message"]["content"])


# ---------- Provider: Claude (paid API) ----------

_claude = None


def _ask_claude(message: str) -> dict:
    global _claude
    import anthropic  # only needed for this provider

    if _claude is None:
        _claude = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
    response = _claude.beta.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=2048,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": message}],
        output_config={
            "effort": "low",  # short classification job; low effort is fast and cheap
            "format": {"type": "json_schema", "schema": SCHEMA},
        },
        # If Claude declines for safety reasons, the API retries on another model by itself.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )

    if response.stop_reason == "refusal":
        raise ValueError("model declined to classify")
    if response.stop_reason == "max_tokens":
        raise ValueError("reply was cut off")

    text = next((b.text for b in response.content if b.type == "text"), None)
    if text is None:
        raise ValueError("no text in reply")
    return json.loads(text)


# ---------- Checking and using the result ----------


def validate(item: dict) -> dict:
    """Double-check the JSON in Python (types, dates). Raises ValueError if it's wrong."""
    if item.get("type") not in TYPES:
        raise ValueError(f"bad type: {item.get('type')!r}")
    if not isinstance(item.get("title"), str) or not item["title"].strip():
        raise ValueError("missing title")
    for key in ("start", "end"):
        if item.get(key) is not None:
            parsed = datetime.fromisoformat(item[key])  # raises ValueError if not ISO
            if parsed.tzinfo is None:
                raise ValueError(f"{key} has no timezone")
    if item.get("due") is not None:
        datetime.strptime(item["due"], "%Y-%m-%d")
    if item.get("project") is not None and item["project"] not in PROJECTS:
        item["project"] = None  # unknown project name: drop it rather than fail
    conf = item.get("confidence")
    if not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        raise ValueError(f"bad confidence: {conf!r}")
    return item


def fix_simple_days(item: dict, transcript: str, captured_at: datetime) -> dict:
    """Small local models sometimes put 'tonight' on the wrong day.
    For the easy words, set the date ourselves and keep the model's time."""
    words = transcript.lower()
    today_words = ("today", "tonight", "this evening", "this afternoon")
    # Where each kind of word was LAST said (-1 = not said), so a correction
    # like "tomorrow... no, actually today" uses the last one.
    last_tomorrow = words.rfind("tomorrow")
    last_today = max(words.rfind(w) for w in today_words)
    if last_tomorrow == -1 and last_today == -1:
        return item
    if last_tomorrow > last_today:
        day = captured_at.date() + timedelta(days=1)
    else:
        day = captured_at.date()

    if item.get("start"):
        start = datetime.fromisoformat(item["start"])
        moved = start.replace(year=day.year, month=day.month, day=day.day)
        if item.get("end"):
            end = datetime.fromisoformat(item["end"])
            item["end"] = (end + (moved - start)).isoformat()
        item["start"] = moved.isoformat()
    elif item.get("due"):
        item["due"] = day.isoformat()
    return item


TIME_WORDS = re.compile(
    r"\d|noon|midnight|o'clock|\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b"
)


def fix_made_up_time(item: dict, transcript: str) -> dict:
    """If no time was said but the model gave an event a start time, it made the
    time up. Turn it into a task due that day instead."""
    if item["type"] == "event" and item.get("start") and not TIME_WORDS.search(transcript.lower()):
        item["due"] = item["start"][:10]
        item["type"], item["start"], item["end"] = "task", None, None
    return item


def spoken_progress(transcript: str) -> str:
    """Let the speaker set Notion's Progress column by voice:
    '... set it to in progress' -> 'In progress', '... mark it as done' -> 'Done'."""
    words = transcript.lower()
    if re.search(r"in[\s-]?progress", words):
        return "In progress"
    if re.search(r"\b(mark|set|status)\b.{0,20}\b(done|complete|completed|finished)\b", words):
        return "Done"
    return "Not started"


def route(item: dict) -> str:
    """Spec routing rule: confident + complete -> 'saved', otherwise 'review'."""
    if item["type"] == "unknown" or item["confidence"] < CONFIDENCE_TO_SAVE:
        return "review"
    if item["type"] == "event" and not item.get("start"):
        return "review"
    return "saved"


def summarize(item: dict) -> str:
    """One line for the client to print, e.g. 'Event Tue Dec 1, 3:00 PM: Email RTT sponsor'."""
    title = item["title"]
    if item["type"] == "event" and item.get("start"):
        start = datetime.fromisoformat(item["start"])
        when = start.strftime("%a %b %d, %I:%M %p").replace(" 0", " ")
        return f"Event {when}: {title}"
    if item["type"] == "task":
        if item.get("due"):
            due = datetime.strptime(item["due"], "%Y-%m-%d").strftime("%a %b %d").replace(" 0", " ")
            return f"Task (due {due}): {title}"
        return f"Task: {title}"
    if item["type"] == "note":
        return f"Note: {title}"
    return f"Unclear: {title}"
