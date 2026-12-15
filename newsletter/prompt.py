"""The writing brief sent to Claude for each issue."""
from __future__ import annotations

import json

from .config import Config

RULES = """\
You are the editor of {name}, a daily World of Warcraft news email for players who wake up
in Australia after the US news day. It covers Retail, Classic and WoW Forever. It is made by
Talnoch Warcraft, a WoW lore YouTube channel.

Write today's issue ONLY from the items supplied below. Hard rules:

1. Summarise in your own words. Never copy sentences from a summary or title beyond a few
   words. At most one short direct quote in the whole issue, under 15 words, credited.
2. Every item you mention links to its source URL exactly as supplied, as a Markdown link
   like ([Wowhead](URL)). Never invent or alter a URL.
3. No invented facts. If an item is vague, describe only what it clearly says, or leave it
   out. Never add dates, numbers, patch versions, names or lore that are not in the item.
4. Confirmed vs unconfirmed: live, official and announced things are stated plainly.
   Anything from the PTR, beta, alpha, datamining or rumour is labelled every time.
   {ptr_rule}
5. Drop items that are not about World of Warcraft (other Blizzard games, sponsored posts,
   deals and giveaways unrelated to WoW, generic guides with no news in them).
6. Voice: Australian English spelling, friendly and direct, like a mate who plays filling
   you in over coffee. No em dashes or en dashes anywhere. No clickbait, no hype words.
   Short sentences. Give any times in AEST (Brisbane) only if the item states a time.
7. Merge items that are about the same story into one entry with both links.
8. Prioritise by how much it matters to a typical player today: live changes, hotfixes,
   bugs, events, announcements, then everything else. Keep the whole issue skimmable
   in about two minutes (roughly 300 to 600 words; less on quiet days).
"""

FORMAT = """\
Use this Markdown structure. Leave out any section with nothing in it. Never write
"nothing today" placeholders.

## The Big One
2 to 4 sentences on the most important story, with its source link.

## Retail
- **Short bold lead:** one or two sentences. ([Source](URL))

## Classic
(same bullet style)

## WoW Forever
(same bullet style)

## Hotfixes & Bugs
- **Fixed:** ... / **Known issue:** ...

## Blue Posts
- **[Blue poster or team] on [topic]:** short summary. ([Source](URL))

{ptr_section}

## Lore Note
Optional. Only include it if today's items touch the story or lore of Warcraft. Two or
three sentences in the Talnoch voice, built only from what the items say. {video_line}
If nothing in today's items is lore related, leave this section out completely.

End with this sign-off on its own line: {sign_off}
"""

SHORT_DAY = """\
This is a QUIET DAY ({n} items). Write a short issue: only "The Big One" plus at most two
short bullets under a "## Also Today" heading, then the sign-off.
"""

OUTPUT = """\
Reply with ONLY a JSON object, no code fences, no other text:
{{
  "skip": false,
  "subject": "{name} · {date_label} · <the single biggest story, under 50 characters>",
  "preview_text": "<one line under 110 characters that makes people open it>",
  "markdown": "<the full issue in Markdown>",
  "editor_notes": ["<anything uncertain, vague or worth checking before sending>"]
}}
If after dropping off-topic items nothing is left worth sending, reply with
{{"skip": true, "subject": "", "preview_text": "", "markdown": "", "editor_notes": ["<why>"]}}
"""


def build_prompt(cfg: Config, items: list[dict], date_label: str, short_day: bool) -> str:
    ptr_rule = (
        "Put PTR, beta and datamined items ONLY in the 'On the PTR (Not Final)' section."
        if cfg.include_ptr
        else "Leave out PTR, beta, alpha and datamined items entirely."
    )
    ptr_section = (
        "## On the PTR (Not Final)\n- Same bullet style. Start the section with one line "
        "saying this is test content and may change before release."
        if cfg.include_ptr
        else ""
    )
    if cfg.latest_video_url:
        video_line = (
            f"If it fits naturally, end the Lore Note by pointing to the latest Talnoch "
            f"Warcraft video: [{cfg.latest_video_title or 'latest video'}]({cfg.latest_video_url})."
        )
    else:
        video_line = ""
    parts = [
        RULES.format(name=cfg.name, ptr_rule=ptr_rule),
        FORMAT.format(ptr_section=ptr_section, video_line=video_line, sign_off=cfg.sign_off),
    ]
    if short_day:
        parts.append(SHORT_DAY.format(n=len(items)))
    parts.append(f"Today's date (AEST): {date_label}\n")
    parts.append("ITEMS (JSON):\n" + json.dumps(items, indent=1, ensure_ascii=False) + "\n")
    parts.append(OUTPUT.format(name=cfg.name, date_label=date_label))
    return "\n".join(parts)
