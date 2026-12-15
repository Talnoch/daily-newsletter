"""Collect news items from RSS feeds.

Keeps titles, links, dates, categories, a short teaser and (when the feed includes it)
the article text as plain text. The article text is source material for the writer only:
the newsletter summarises it in its own words and links back. It is never published.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

import feedparser
import requests

from .config import Source

USER_AGENT = (
    "TalnochDailyNewsletterBot/1.0 (+https://talnoch.com.au; one request per feed per day)"
)
SUMMARY_CHARS = 400
BODY_CHARS = 2500        # per article sent to the writer
BODY_BUDGET = 70_000     # total article text per issue, newest first
PTR_PATTERN = re.compile(r"\b(ptr|datamin\w*|alpha|beta build|public test realm)\b", re.I)


@dataclass
class Item:
    key: str
    source: str
    games: list[str]
    title: str
    url: str
    published: datetime
    summary: str
    categories: list[str] = field(default_factory=list)
    is_ptr: bool = False
    body: str = ""

    def to_prompt_dict(self) -> dict:
        return {
            "title": self.title,
            "url": self.url,
            "source": self.source,
            "games": self.games,
            "published_utc": self.published.strftime("%Y-%m-%d %H:%M"),
            "categories": self.categories,
            "possibly_ptr_or_datamined": self.is_ptr,
            "summary": self.summary,
            "article_text": self.body,
        }


@dataclass
class SourceResult:
    source: Source
    ok: bool
    count: int = 0
    error: str = ""


def normalise_url(url: str) -> str:
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


def clean_text(raw: str, limit: int = SUMMARY_CHARS) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "..."
    return text


def _entry_time(entry) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        t = entry.get(attr)
        if t:  # feedparser normalises these to UTC
            return datetime(*t[:6], tzinfo=timezone.utc)
    return None


def parse_feed(content: bytes, source: Source) -> list[Item]:
    parsed = feedparser.parse(content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"not a readable feed ({parsed.bozo_exception})")
    items: list[Item] = []
    for e in parsed.entries:
        link = e.get("link") or ""
        title = clean_text(e.get("title", ""), 200)
        published = _entry_time(e)
        if not link or not title or not published:
            continue
        cats = [t.get("term", "") for t in e.get("tags", []) if t.get("term")]
        summary = clean_text(e.get("summary", ""))
        full = ""
        if e.get("content"):
            full = " ".join(c.get("value", "") for c in e["content"])
        body = clean_text(full or e.get("summary", ""), BODY_CHARS)
        if body == summary:
            body = ""  # nothing beyond the teaser
        blob = " ".join([title, summary, " ".join(cats)])
        items.append(
            Item(
                key=normalise_url(link),
                source=source.name,
                games=[source.game],
                title=title,
                url=link.strip(),
                published=published,
                summary=summary,
                categories=cats,
                is_ptr=bool(PTR_PATTERN.search(blob)),
                body=body,
            )
        )
    return items


def fetch(source: Source, session: requests.Session, timeout: int = 30) -> bytes:
    resp = session.get(source.url, timeout=timeout, headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    return resp.content


def merge_items(items: list[Item]) -> list[Item]:
    """Merge the same article seen in several feeds (e.g. Retail and Classic)."""
    merged: dict[str, Item] = {}
    for it in items:
        if it.key in merged:
            m = merged[it.key]
            for g in it.games:
                if g not in m.games:
                    m.games.append(g)
            m.is_ptr = m.is_ptr or it.is_ptr
            if len(it.body) > len(m.body):
                m.body = it.body
            for c in it.categories:
                if c not in m.categories:
                    m.categories.append(c)
        else:
            merged[it.key] = it
    for m in merged.values():
        if len(m.games) > 1 and "Any" in m.games:
            m.games.remove("Any")
    return sorted(merged.values(), key=lambda i: i.published, reverse=True)


def apply_body_budget(items: list[Item], budget: int = BODY_BUDGET) -> None:
    """Keep article text for the newest items until the budget runs out."""
    used = 0
    for it in items:
        if used + len(it.body) > budget:
            it.body = ""
        used += len(it.body)


def collect(
    sources: list[Source],
    since: datetime,
    is_seen,
    fetcher=None,
) -> tuple[list[Item], list[SourceResult]]:
    """Fetch every source, keep new items published after `since`.

    `fetcher(source) -> bytes` can be swapped out in tests.
    """
    session = requests.Session()
    fetcher = fetcher or (lambda s: fetch(s, session))
    all_items: list[Item] = []
    results: list[SourceResult] = []
    for src in sources:
        try:
            items = parse_feed(fetcher(src), src)
        except Exception as exc:  # one bad source never stops the issue
            results.append(SourceResult(src, ok=False, error=str(exc)[:200]))
            continue
        fresh = [i for i in items if i.published > since and not is_seen(i.key)]
        all_items.extend(fresh)
        results.append(SourceResult(src, ok=True, count=len(fresh)))
    return merge_items(all_items), results


def cutoff(last_run_utc: datetime | None, fallback_hours: int, now: datetime) -> datetime:
    if last_run_utc is None:
        return now - timedelta(hours=fallback_hours)
    # Small overlap so nothing published during the last run is missed; seen-list stops repeats.
    return min(last_run_utc - timedelta(hours=1), now - timedelta(hours=1))
