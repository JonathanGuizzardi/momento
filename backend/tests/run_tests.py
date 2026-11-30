"""Check classification against the test phrases in phrases.json.

Run from the backend/ folder:
    python tests/run_tests.py           # classify the text of each phrase
    python tests/run_tests.py --audio   # also transcribe tests/audio/<id>.wav first

Each run calls the Claude API once per phrase (10 calls).
"""

import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # so we can import the backend modules

from dotenv import load_dotenv  # noqa: E402

load_dotenv(HERE.parent.parent / ".env")

import classify  # noqa: E402


def check(item, status, expect):
    """Return a list of problems (empty = pass)."""
    problems = []

    want_type = expect.get("type")
    if want_type:
        allowed = want_type if isinstance(want_type, list) else [want_type]
        if item["type"] not in allowed:
            problems.append(f"type {item['type']!r}, wanted {want_type!r}")

    # Times are compared to the minute, e.g. "2026-12-01T15:00"
    if "start" in expect and (item["start"] or "")[:16] != expect["start"]:
        problems.append(f"start {item['start']!r}, wanted {expect['start']}")
    if "due" in expect and item["due"] != expect["due"]:
        problems.append(f"due {item['due']!r}, wanted {expect['due']}")
    if "start_or_due" in expect:
        want = expect["start_or_due"]
        got_start = (item["start"] or "")[:16]
        got_due = item["due"] or ""
        if got_start != want and got_due != want[:10]:
            problems.append(f"start {item['start']!r} / due {item['due']!r}, wanted {want}")

    if "project" in expect and item["project"] != expect["project"]:
        problems.append(f"project {item['project']!r}, wanted {expect['project']!r}")
    for word in expect.get("title_has", []):
        if word.lower() not in item["title"].lower():
            problems.append(f"title {item['title']!r} is missing {word!r}")
    if "status" in expect and status != expect["status"]:
        problems.append(f"status {status!r}, wanted {expect['status']!r}")
    return problems


def main():
    data = json.loads((HERE / "phrases.json").read_text(encoding="utf-8"))
    captured_at = datetime.fromisoformat(data["captured_at"])
    use_audio = "--audio" in sys.argv
    if use_audio:
        import transcribe

    passed = 0
    for phrase in data["phrases"]:
        text = phrase["text"]
        if use_audio:
            wav = HERE / "audio" / f"{phrase['id']}.wav"
            text = transcribe.transcribe(wav.read_bytes())

        try:
            item = classify.classify(text, captured_at)
            status = classify.route(item)
            problems = check(item, status, phrase["expect"])
            summary = classify.summarize(item)
        except classify.ClassifyError as e:
            problems, summary = [f"classify failed: {e}"], "-"

        mark = "PASS" if not problems else "FAIL"
        passed += not problems
        print(f"[{mark}] {phrase['id']:>2}. {text}")
        print(f"        -> {summary}")
        for p in problems:
            print(f"        !! {p}")

    total = len(data["phrases"])
    print(f"\n{passed}/{total} passed")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
