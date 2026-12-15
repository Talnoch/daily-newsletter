"""Markdown issue -> email-safe HTML (Kit wraps it in your email template)."""
from __future__ import annotations

import html

import markdown as md

H2_STYLE = "font-size:18px;margin:22px 0 8px;color:#B8860B;letter-spacing:0.3px;"
P_STYLE = "font-size:16px;line-height:1.55;margin:0 0 12px;"
LI_STYLE = "font-size:16px;line-height:1.5;margin:0 0 8px;"
A_STYLE = "color:#1a6fa8;"


def to_html(markdown_text: str, name: str, date_label: str) -> str:
    body = md.markdown(markdown_text, extensions=["sane_lists"])
    body = (
        body.replace("<h2>", f'<h2 style="{H2_STYLE}">')
        .replace("<p>", f'<p style="{P_STYLE}">')
        .replace("<li>", f'<li style="{LI_STYLE}">')
        .replace("<a href=", f'<a style="{A_STYLE}" href=')
    )
    header = (
        f'<p style="font-size:13px;color:#777;margin:0 0 4px;text-transform:uppercase;'
        f'letter-spacing:1px;">{html.escape(name)} · {html.escape(date_label)}</p>'
    )
    return f"{header}\n{body}"
