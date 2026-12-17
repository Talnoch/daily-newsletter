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
THUMB_PATH = ROOT / "docs" / "thumbnail.png"
DEFAULT_IMAGE_URL = "https://talnoch.github.io/daily-newsletter/thumbnail.png"


def build_rss(
    posts: list[dict], title: str, site_url: str, description: str, now: datetime,
    image_url: str = "", image_bytes: int = 0,
) -> str:
    """Every issue carries the same branded thumbnail, in the three ways feed readers look
    for one (enclosure, media:content, media:thumbnail)."""
    img = escape(image_url)
    media = (
        f'   <enclosure url="{img}" length="{image_bytes}" type="image/png"/>\n'
        f'   <media:content url="{img}" medium="image" type="image/png" width="1200" height="630"/>\n'
        f'   <media:thumbnail url="{img}" width="1200" height="630"/>\n'
        if image_url else ""
    )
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
            + media +
            "  </item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">\n <channel>\n'
        f"  <title>{escape(title)}</title>\n"
        f"  <link>{escape(site_url)}</link>\n"
        f"  <description>{escape(description)}</description>\n"
        + (f"  <image><url>{img}</url><title>{escape(title)}</title><link>{escape(site_url)}</link></image>\n"
           if image_url else "")
        +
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
