"""Build docs/feed.xml (RSS 2.0) from the issues live on Kit.

GitHub Pages serves this file; GoDaddy's "External blog feed" section reads it, so every
published issue shows up on talnoch.com.au automatically.
"""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

from .config import ROOT

FEED_PATH = ROOT / "docs" / "feed.xml"


def build_rss(posts: list[dict], title: str, site_url: str, description: str, now: datetime) -> str:
    items = []
    for p in posts:
        link = escape(p["public_url"])
        items.append(
            "  <item>\n"
            f"   <title>{escape(p.get('subject') or 'Issue')}</title>\n"
            f"   <link>{link}</link>\n"
            f"   <guid isPermaLink=\"true\">{link}</guid>\n"
            f"   <pubDate>{format_datetime(p['_published'].astimezone(timezone.utc), usegmt=True)}</pubDate>\n"
            f"   <description>{escape(p.get('preview_text') or p.get('description') or '')}</description>\n"
            "  </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n <channel>\n'
        f"  <title>{escape(title)}</title>\n"
        f"  <link>{escape(site_url)}</link>\n"
        f"  <description>{escape(description)}</description>\n"
        "  <language>en-au</language>\n"
        f"  <lastBuildDate>{format_datetime(now.astimezone(timezone.utc), usegmt=True)}</lastBuildDate>\n"
        + "\n".join(items)
        + ("\n" if items else "")
        + " </channel>\n</rss>\n"
    )


def write_feed(xml: str, path: Path = FEED_PATH) -> bool:
    """Write only when the items changed (ignores lastBuildDate), so the repo isn't churned."""
    def strip(s: str) -> str:
        return "\n".join(l for l in s.splitlines() if "<lastBuildDate>" not in l)

    if path.exists() and strip(path.read_text(encoding="utf-8")) == strip(xml):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(xml, encoding="utf-8")
    return True
