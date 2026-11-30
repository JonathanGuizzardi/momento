"""Save captures to the Notion "Momento Inbox" database.

Uses the Notion REST API directly (free). Needs in .env:
    NOTION_TOKEN        - the secret of a Notion integration (notion.so/my-integrations)
    NOTION_INBOX_DB_ID  - the Momento Inbox database ID
The integration must be connected to the Momento Inbox page in Notion
(... menu -> Connections), or Notion answers 404.
"""

import os
from datetime import datetime

import requests

NOTION_TOKEN = os.getenv("NOTION_TOKEN", "")
INBOX_DB_ID = os.getenv("NOTION_INBOX_DB_ID", "")
NOTION_VERSION = "2022-06-28"
MAX_TEXT = 2000  # Notion's limit for one piece of text


class NotionError(Exception):
    pass


def _headers():
    if not NOTION_TOKEN or not INBOX_DB_ID:
        raise NotionError("NOTION_TOKEN or NOTION_INBOX_DB_ID missing in .env")
    return {
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


def _text(value):
    return [{"type": "text", "text": {"content": (value or "")[:MAX_TEXT]}}]


def save_capture(item: dict, status: str, transcript: str, device: str,
                 captured_at: datetime, capture_id: str, progress: str = "Not started") -> str:
    """Create one Inbox row. status is 'saved' or 'review'. Returns the Notion page ID."""
    props = {
        "Title": {"title": _text(item.get("title") or transcript or "(empty)")},
        "Type": {"select": {"name": item.get("type", "unknown")}},
        "Status": {"select": {"name": "Saved" if status == "saved" else "Review"}},
        # Progress is yours to change in Notion (Not started / In progress / Done),
        # or by saying "in progress" / "mark it as done" in the capture
        "Progress": {"status": {"name": progress}},
        "Transcript": {"rich_text": _text(transcript)},
        "Device": {"rich_text": _text(device)},
        "Captured At": {"date": {"start": captured_at.isoformat(timespec="seconds")}},
        "Capture ID": {"rich_text": _text(capture_id)},
    }
    if item.get("start"):
        start = {"start": item["start"]}
        if item.get("end"):
            start["end"] = item["end"]
        props["Start"] = {"date": start}
    if item.get("due"):
        props["Due"] = {"date": {"start": item["due"]}}
    if item.get("project"):
        props["Project"] = {"rich_text": _text(item["project"])}
    if item.get("confidence") is not None:
        props["Confidence"] = {"number": item["confidence"]}

    body = {"parent": {"database_id": INBOX_DB_ID}, "properties": props}
    if item.get("details"):
        body["children"] = [{
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": _text(item["details"])},
        }]

    try:
        resp = requests.post("https://api.notion.com/v1/pages", json=body,
                             headers=_headers(), timeout=20)
    except requests.RequestException as e:
        raise NotionError(f"could not reach Notion: {e}")
    if resp.status_code != 200:
        raise NotionError(f"Notion said {resp.status_code}: {resp.text[:300]}")
    return resp.json()["id"]


def mark_undone(page_id: str):
    """Set an Inbox row's Status to Undone (the row is kept, so nothing is lost)."""
    body = {"properties": {"Status": {"select": {"name": "Undone"}}}}
    try:
        resp = requests.patch(f"https://api.notion.com/v1/pages/{page_id}", json=body,
                              headers=_headers(), timeout=20)
    except requests.RequestException as e:
        raise NotionError(f"could not reach Notion: {e}")
    if resp.status_code != 200:
        raise NotionError(f"Notion said {resp.status_code}: {resp.text[:300]}")
