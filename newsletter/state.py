"""Remembers which items were already used and when the last run happened.

Stored in state/state.json and committed back to the repo by the workflow.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT

STATE_PATH = ROOT / "state" / "state.json"
MAX_SEEN = 3000
RECENT_ISSUES = 3  # how many past issues' stories the writer is reminded of


@dataclass
class State:
    last_run_utc: datetime | None = None
    seen: list[str] = field(default_factory=list)
    recent: list[dict] = field(default_factory=list)  # [{"date", "subject", "stories": [...]}]

    def add_recent(self, date: str, subject: str, stories: list[str]) -> None:
        self.recent.append({"date": date, "subject": subject, "stories": stories[:40]})
        self.recent = self.recent[-RECENT_ISSUES:]

    def is_seen(self, key: str) -> bool:
        return key in self._seen_set

    def mark_seen(self, keys: list[str]) -> None:
        for k in keys:
            if k not in self._seen_set:
                self.seen.append(k)
                self._seen_set.add(k)
        if len(self.seen) > MAX_SEEN:
            self.seen = self.seen[-MAX_SEEN:]
            self._seen_set = set(self.seen)

    def __post_init__(self) -> None:
        self._seen_set = set(self.seen)


def load_state(path: Path = STATE_PATH) -> State:
    if not path.exists():
        return State()
    data = json.loads(path.read_text(encoding="utf-8") or "{}")
    last = data.get("last_run_utc")
    return State(
        last_run_utc=datetime.fromisoformat(last) if last else None,
        seen=list(data.get("seen", [])),
        recent=list(data.get("recent", [])),
    )


def save_state(state: State, path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "last_run_utc": state.last_run_utc.astimezone(timezone.utc).isoformat()
        if state.last_run_utc
        else None,
        "recent": state.recent,
        "seen": state.seen,
    }
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
