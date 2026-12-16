"""Issue -> email-safe HTML (Kit wraps it in your email template).

Each game section is wrapped in Kit Liquid so subscribers only see the versions they play:
  * tagged "Retail"                     -> sees the Retail section
  * tagged only with other versions     -> Retail section hidden
  * no version tags at all              -> sees every section (nobody gets an empty email)
The Big One, the lore note and the footer go to everyone.
"""
from __future__ import annotations

import html
import re

import markdown as md

from .writer import GAMES, Issue

H2_STYLE = "font-size:19px;margin:26px 0 8px;color:#B8860B;letter-spacing:0.3px;"
P_STYLE = "font-size:16px;line-height:1.55;margin:0 0 12px;"
LI_STYLE = "font-size:16px;line-height:1.5;margin:0 0 8px;"
A_STYLE = "color:#1a6fa8;"
SMALL_STYLE = "font-size:13px;color:#777;margin:0 0 4px;"


LIST_LINE = re.compile(r"^\s*([-*+]|\d+\.)\s+")


def fix_lists(markdown_text: str) -> str:
    """Markdown needs a blank line before a list; writers often put one straight under
    a label like **Also:**. Add the blank line so it renders as a real list."""
    out: list[str] = []
    for line in markdown_text.splitlines():
        if LIST_LINE.match(line) and out and out[-1].strip() and not LIST_LINE.match(out[-1]):
            out.append("")
        out.append(line)
    return "\n".join(out)


def md_to_html(markdown_text: str) -> str:
    body = md.markdown(fix_lists(markdown_text), extensions=["sane_lists"])
    return (
        body.replace("<h2>", f'<h2 style="{H2_STYLE}">')
        .replace("<p>", f'<p style="{P_STYLE}">')
        .replace("<li>", f'<li style="{LI_STYLE}">')
        .replace("<a href=", f'<a style="{A_STYLE}" href=')
    )


def heading(text: str) -> str:
    return f'<h2 style="{H2_STYLE}">{html.escape(text)}</h2>'


def liquid_wrap(block: str, game: str, tags: dict[str, str]) -> str:
    """Show `block` to readers tagged for `game`, or to readers with no version tags."""
    mine = tags[game]
    others = [tags[g] for g in GAMES if g != game]
    other_test = " or ".join(f'subscriber.tags contains "{t}"' for t in others)
    return (
        f'{{% if subscriber.tags contains "{mine}" %}}\n{block}\n'
        f"{{% else %}}{{% unless {other_test} %}}\n{block}\n{{% endunless %}}{{% endif %}}"
    )


def to_email_html(
    issue: Issue,
    name: str,
    date_label: str,
    sign_off: str,
    tags: dict[str, str] | None = None,
    preferences_url: str = "",
) -> str:
    out = [
        f'<p style="{SMALL_STYLE}text-transform:uppercase;letter-spacing:1px;">'
        f"{html.escape(name)} · {html.escape(date_label)}</p>"
    ]
    if issue.big_one:
        games = f" ({', '.join(issue.big_one_games)})" if issue.big_one_games else ""
        out += [heading(f"The Big One{games}"), md_to_html(issue.big_one)]
    for game in GAMES:
        text = issue.sections.get(game)
        if not text:
            if tags:  # readers who only play this version still get a line, not silence
                out.append(
                    f'{{% if subscriber.tags contains "{tags[game]}" %}}\n{heading(game)}\n'
                    f'<p style="{P_STYLE}">Quiet night for {html.escape(game)}: no news '
                    f"overnight. Back tomorrow.</p>\n{{% endif %}}"
                )
            continue
        block = heading(game) + "\n" + md_to_html(text)
        out.append(liquid_wrap(block, game, tags) if tags else block)
    if issue.lore_note:
        out += [heading("Lore Note"), md_to_html(issue.lore_note)]
    if sign_off:
        out.append(f'<p style="{P_STYLE}"><strong>{html.escape(sign_off)}</strong></p>')
    if tags:
        if preferences_url:
            how = f'<a style="{A_STYLE}" href="{html.escape(preferences_url)}">Choose them here</a>.'
        else:  # Kit's Topics of Interest, reached from the footer's "Update preferences" link
            how = "Tap <strong>Update preferences</strong> at the bottom of this email and tick them."
        out.append(
            f'<p style="{SMALL_STYLE}">Only want news for the versions you play? {how} '
            f"If you haven't picked any, you get everything.</p>"
        )
    return "\n".join(out)
