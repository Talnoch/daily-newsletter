"""Load config.toml into simple dataclasses."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Source:
    name: str
    url: str
    game: str = "Any"
    optional: bool = False


@dataclass
class Config:
    name: str
    sign_off: str
    latest_video_url: str
    latest_video_title: str
    mode: str
    send_time_aest: str
    fallback_lookback_hours: int
    include_ptr: bool
    short_issue_threshold: int
    max_items: int
    model: str
    sources: list[Source] = field(default_factory=list)
    game_tags: dict[str, str] = field(default_factory=dict)  # empty = no filtering
    preferences_url: str = ""
    kit_template_name: str = ""


def load_config(path: Path | None = None) -> Config:
    path = path or ROOT / "config.toml"
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    nl, sch, con, wr = raw["newsletter"], raw["schedule"], raw["content"], raw["writer"]
    aud = raw.get("audience", {})
    game_tags = {}
    if aud.get("filter_by_tags", False):
        game_tags = {
            "Retail": aud.get("tag_retail", "Retail"),
            "Classic": aud.get("tag_classic", "Classic"),
            "WoW Forever": aud.get("tag_forever", "WoW Forever"),
        }
    mode = sch.get("mode", "draft")
    if mode not in ("draft", "auto"):
        raise ValueError(f"schedule.mode must be 'draft' or 'auto', not {mode!r}")
    return Config(
        name=nl["name"],
        sign_off=nl.get("sign_off", ""),
        latest_video_url=nl.get("latest_video_url", ""),
        latest_video_title=nl.get("latest_video_title", ""),
        mode=mode,
        send_time_aest=sch.get("send_time_aest", "06:30"),
        fallback_lookback_hours=int(sch.get("fallback_lookback_hours", 26)),
        include_ptr=bool(con.get("include_ptr", True)),
        short_issue_threshold=int(con.get("short_issue_threshold", 3)),
        max_items=int(con.get("max_items", 60)),
        model=wr.get("model", "sonnet"),
        sources=[Source(**s) for s in raw.get("sources", [])],
        game_tags=game_tags,
        preferences_url=aud.get("preferences_url", ""),
        kit_template_name=raw.get("kit", {}).get("email_template_name", ""),
    )
