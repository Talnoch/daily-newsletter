"""Minimal Kit (kit.com) API v4 client: create broadcasts, list published ones."""
from __future__ import annotations

from datetime import datetime, timezone

import requests

API = "https://api.kit.com/v4"


class KitError(RuntimeError):
    pass


def _headers(api_key: str) -> dict:
    return {
        "X-Kit-Api-Key": api_key,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def broadcast_payload(
    subject: str,
    preview_text: str,
    content_html: str,
    description: str,
    mode: str,
    send_at: datetime | None,
) -> dict:
    """Draft mode: unscheduled, not on the web until you publish it in Kit.
    Auto mode: scheduled for send_at and published to the web at the same time."""
    auto = mode == "auto"
    if auto and send_at is None:
        raise ValueError("auto mode needs a send time")
    return {
        "subject": subject,
        "preview_text": preview_text,
        "content": content_html,
        "description": description,
        "public": auto,
        # Kit's schema marks published_at as required; for drafts it only matters if you
        # later tick "publish to web" in Kit, which sets its own time.
        "published_at": iso(send_at if auto else datetime.now(timezone.utc)),
        "send_at": iso(send_at) if auto else None,  # null = draft
    }


# Kit's docs say an empty subscriber filter means "all subscribers", but the schema marks
# the field as required. Try leaving it out first, then the empty forms.
_FILTER_FALLBACKS = (None, [], [{"all": []}])


def create_broadcast(api_key: str, payload: dict, timeout: int = 30) -> dict:
    last = None
    for flt in _FILTER_FALLBACKS:
        body = dict(payload)
        if flt is not None:
            body["subscriber_filter"] = flt
        resp = requests.post(f"{API}/broadcasts", json=body, headers=_headers(api_key), timeout=timeout)
        if resp.status_code < 300:
            data = resp.json()
            return data.get("broadcast", data)
        last = resp
        if resp.status_code != 422 or "subscriber_filter" not in resp.text:
            break
    raise KitError(f"Kit returned {last.status_code}: {last.text[:500]}")


def list_broadcasts(api_key: str, max_pages: int = 5, timeout: int = 30) -> list[dict]:
    out: list[dict] = []
    params: dict = {"per_page": 50}
    for _ in range(max_pages):
        resp = requests.get(f"{API}/broadcasts", params=params, headers=_headers(api_key), timeout=timeout)
        if resp.status_code >= 300:
            raise KitError(f"Kit returned {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
        out.extend(data.get("broadcasts", []))
        page = data.get("pagination") or {}
        if not page.get("has_next_page") or not page.get("end_cursor"):
            break
        params["after"] = page["end_cursor"]
    return out


def published_posts(broadcasts: list[dict], now: datetime, limit: int = 30) -> list[dict]:
    """Broadcasts that are live on the web, newest first."""
    posts = []
    for b in broadcasts:
        if not b.get("public") or not b.get("public_url") or not b.get("published_at"):
            continue
        published = datetime.fromisoformat(str(b["published_at"]).replace("Z", "+00:00"))
        if published > now:
            continue  # scheduled, not live yet
        posts.append({**b, "_published": published})
    posts.sort(key=lambda b: b["_published"], reverse=True)
    return posts[:limit]
