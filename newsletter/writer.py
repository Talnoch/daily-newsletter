"""Turn collected items into an issue with Claude.

Two ways to reach Claude, picked automatically:
  * CLAUDE_CODE_OAUTH_TOKEN set (default): runs the Claude Code CLI (`claude -p`), which
    uses your Claude subscription. No API credits needed.
  * ANTHROPIC_API_KEY set: calls the Claude API directly (pay per use). Backup option.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

LINK_RE = re.compile(r"\]\((https?://[^)\s]+)\)")


GAMES = ("Retail", "Classic", "WoW Forever")


@dataclass
class Issue:
    skip: bool
    subject: str
    preview_text: str
    big_one: str = ""
    big_one_games: list[str] = field(default_factory=list)
    sections: dict[str, str] = field(default_factory=dict)  # game -> Markdown
    lore_note: str = ""
    editor_notes: list[str] = field(default_factory=list)

    def parts(self) -> list[str]:
        return [self.big_one, *self.sections.values(), self.lore_note]

    def preview_markdown(self, sign_off: str = "") -> str:
        """Everything in one document: the web/archive version and the dry-run preview."""
        out = []
        if self.big_one:
            games = f" ({', '.join(self.big_one_games)})" if self.big_one_games else ""
            out += [f"## The Big One{games}", self.big_one, ""]
        for game in GAMES:
            if self.sections.get(game):
                out += [f"## {game}", self.sections[game], ""]
        if self.lore_note:
            out += ["## Lore Note", self.lore_note, ""]
        if sign_off:
            out.append(sign_off)
        return "\n".join(out).strip()


class WriterError(RuntimeError):
    pass


def _run_claude_cli(prompt: str, model: str, timeout: int = 900) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise WriterError(
            "Claude Code CLI not found. Install it with: npm install -g @anthropic-ai/claude-code"
        )
    env = cli_env(os.environ)
    if os.environ.get("GITHUB_ACTIONS") == "true" and "CLAUDE_CODE_OAUTH_TOKEN" not in env \
            and "ANTHROPIC_API_KEY" not in env:
        raise WriterError(
            "No Claude credentials. Add the CLAUDE_CODE_OAUTH_TOKEN secret in the repo's "
            "Settings > Secrets and variables > Actions (name must match exactly)."
        )
    proc = subprocess.run(
        [exe, "-p", "--model", model, "--output-format", "text"],
        input=prompt,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        env=env,
    )
    if proc.returncode != 0:
        detail = " | ".join(
            s.strip()[-600:] for s in (proc.stderr, proc.stdout) if s and s.strip()
        ) or "no output"
        raise WriterError(f"claude exited {proc.returncode}: {detail}")
    return proc.stdout


def cli_env(environ) -> dict:
    """Environment for the Claude Code CLI.

    GitHub passes unset secrets as empty strings. An empty ANTHROPIC_API_KEY can make the
    CLI try (and fail) API-key auth instead of the subscription token, so drop empty values,
    and prefer the subscription token when both are set.
    """
    env = {k: v for k, v in environ.items()}
    for key in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        if not env.get(key, "").strip():
            env.pop(key, None)
        else:
            # tokens never contain whitespace; a wrapped copy from PowerShell can add some
            env[key] = "".join(env[key].split())
    if "CLAUDE_CODE_OAUTH_TOKEN" in env:
        env.pop("ANTHROPIC_API_KEY", None)
    return env


def _run_api(prompt: str, model: str) -> str:
    try:
        import anthropic  # optional dependency, only for the API-key route
    except ImportError as exc:
        raise WriterError("pip install anthropic to use ANTHROPIC_API_KEY") from exc
    api_model = os.environ.get("ANTHROPIC_MODEL") or {
        "sonnet": "claude-sonnet-5-5",
        "haiku": "claude-haiku-5-5",
    }.get(model, model)
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=api_model,
        max_tokens=8000,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def call_claude(prompt: str, model: str) -> str:
    if os.environ.get("ANTHROPIC_API_KEY") and not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return _run_api(prompt, model)
    return _run_claude_cli(prompt, model)


def parse_reply(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise WriterError(f"no JSON object in reply: {text[:300]!r}")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise WriterError(f"reply JSON did not parse: {exc}") from exc


def remove_dashes(text: str) -> str:
    """House style: no em or en dashes."""
    text = re.sub(r"(\d)\s*[–—]\s*(\d)", r"\1 to \2", text)
    text = re.sub(r"\s*[—–]\s*", ", ", text)
    return text


def check_links(markdown: str, allowed_urls: set[str]) -> list[str]:
    """Return any linked URL that was not in the supplied items (other than the video)."""
    return [u for u in LINK_RE.findall(markdown) if u not in allowed_urls]


WORD_RE = re.compile(r"[a-z0-9']+")
MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _words(text: str) -> list[str]:
    return WORD_RE.findall(MD_LINK_RE.sub(r"\1", text).lower())


def copied_phrases(text: str, sources: list[str], n: int = 8, limit: int = 5) -> list[str]:
    """Runs of n+ words in `text` that also appear in the sources (possible copying)."""
    grams = set()
    for src in sources:
        w = _words(src)
        grams.update(tuple(w[i : i + n]) for i in range(len(w) - n + 1))
    w = _words(text)
    found, i = [], 0
    while i <= len(w) - n and len(found) < limit:
        if tuple(w[i : i + n]) in grams:
            j = i + n
            while j < len(w) and tuple(w[j - n + 1 : j + 1]) in grams:
                j += 1
            found.append(" ".join(w[i:j]))
            i = j
        else:
            i += 1
    return found


# Phrases that mean the writer is talking about its sources or process, not the news.
META_RE = re.compile(
    r"(cut short|cut off in the|truncated|article text|the (item|snippet|summary|source|post|article)s? "
    r"(doesn't|does not|don't|didn't|did not|only) (say|give|list|mention|include|confirm|show)|"
    r"\bsnippet\b|details (aren't|are not|weren't) (given|provided|included)|the writer\b|"
    r"\bthe items?\b (say|says|show)|no details in the item|not in the (item|source|snippet))",
    re.I,
)
SENTENCE_RE = re.compile(r"[^.!?\n]*[.!?]?")


def meta_sentences(text: str, limit: int = 5) -> list[str]:
    """Reader-facing sentences that talk about the sources instead of the news."""
    plain = MD_LINK_RE.sub(r"\1", text)
    found = []
    for sent in SENTENCE_RE.findall(plain):
        sent = sent.strip(" *_-")
        if sent and META_RE.search(sent) and sent not in found:
            found.append(sent)
        if len(found) >= limit:
            break
    return found


LABELS = ("also", "fixed", "known issue", "hotfixes & bugs", "on the ptr", "why it matters",
          "what it means for you", "blue post")


def story_lines(issue: "Issue", words: int = 14) -> list[str]:
    """Short reminders of what an issue covered, for tomorrow's writer."""
    out = []
    if issue.big_one:
        first = MD_LINK_RE.sub(r"\1", issue.big_one).split(". ")[0]
        out.append("Big One: " + " ".join(first.split()[:words + 6]))
    for game, text in issue.sections.items():
        for line in text.splitlines():
            line = MD_LINK_RE.sub(r"\1", line).strip()
            lead = re.match(r"^\*\*(.+?)\*\*", line)
            if lead and lead.group(1).strip(" :").lower() not in LABELS:
                out.append(f"{game}: {lead.group(1).strip(' :')}")
            elif line.startswith(("- ", "* ")):
                body = re.sub(r"^[-*]\s+(\*\*[^*]+\*\*\s*)?", "", line)
                out.append(f"{game}: " + " ".join(body.split()[:words]))
    return out


def _clean(value) -> str:
    return remove_dashes(str(value or "").strip())


def to_issue(data: dict, allowed_urls: set[str], sources: list[str] | None = None) -> Issue:
    notes = [str(n) for n in data.get("editor_notes") or [] if str(n).strip()]
    raw_sections = data.get("sections") or {}
    if not isinstance(raw_sections, dict):
        raise WriterError("reply 'sections' was not an object")
    sections = {g: _clean(raw_sections.get(g)) for g in GAMES if _clean(raw_sections.get(g))}
    issue = Issue(
        skip=bool(data.get("skip")),
        subject=_clean(data.get("subject")),
        preview_text=_clean(data.get("preview_text")),
        big_one=_clean(data.get("big_one")),
        big_one_games=[g for g in data.get("big_one_games") or [] if g in GAMES],
        sections=sections,
        lore_note=_clean(data.get("lore_note")),
        editor_notes=notes,
    )
    if issue.skip:
        return issue
    if not issue.subject or not (issue.big_one or issue.sections):
        raise WriterError("reply was missing a subject or body")
    everything = "\n".join(issue.parts())
    bad = check_links(everything, allowed_urls)
    if bad:
        issue.editor_notes.insert(
            0, "LINK CHECK FAILED, these links were not in the source items: " + ", ".join(bad)
        )
    meta = meta_sentences(everything)
    if meta:
        issue.editor_notes.insert(
            0, "META CHECK: these sentences talk about the sources, not the news. Delete or reword: "
            + " | ".join(f'"{m}"' for m in meta)
        )
    copied = copied_phrases(everything, sources or [])
    if copied:
        issue.editor_notes.insert(
            0, "COPY CHECK: these phrases match the source word for word, reword them: "
            + " | ".join(f'"{c}"' for c in copied)
        )
    return issue


REWRITE_PROMPT = """\
You wrote the newsletter issue below as JSON. Some passages can't be published as they are:

{problems}

Fix only those passages. Reword copied phrases in your own words. Remove or rewrite any
sentence that talks about the sources or your process (what a post "doesn't say", text
being "cut short", and so on) so it only states the news. Keep every fact, number, date,
name and link exactly the same, keep the house style (Australian English, no em or en
dashes), and change nothing else. Reply with ONLY the full corrected JSON object, same
keys as before.

{issue_json}
"""


def _problems(issue: "Issue", sources: list[str]) -> list[str]:
    text = "\n".join(issue.parts())
    return [f"- Copied word for word: {c}" for c in copied_phrases(text, sources)] + [
        f"- Talks about the sources: {m}" for m in meta_sentences(text)
    ]


def write_issue(
    prompt: str, model: str, allowed_urls: set[str], sources: list[str] | None = None,
    max_rewrites: int = 2,
) -> Issue:
    sources = sources or []
    data = parse_reply(call_claude(prompt, model))
    issue = to_issue(data, allowed_urls, sources)
    notes = data.get("editor_notes") or []
    fixed_count = 0
    for _ in range(max_rewrites):
        problems = _problems(issue, sources)
        if issue.skip or not problems:
            break
        # Ask Claude to fix only the flagged passages, then check again.
        try:
            fixed = parse_reply(call_claude(REWRITE_PROMPT.format(
                problems="\n".join(problems),
                issue_json=json.dumps(data, ensure_ascii=False, indent=1),
            ), model))
            retry = to_issue({**data, **fixed, "editor_notes": notes}, allowed_urls, sources)
        except WriterError as exc:
            issue.editor_notes.append(f"Rewrite pass failed ({exc}); previous version kept.")
            break
        if retry.skip:
            break
        data = {**data, **fixed, "editor_notes": notes}
        issue = retry
        fixed_count += len(problems)
    if fixed_count:
        issue.editor_notes.append(f"Rewrite pass fixed {fixed_count} flagged passage(s).")
    return issue


def fake_issue(items: list[dict], name: str, date_label: str, sign_off: str) -> Issue:
    """Offline stand-in for testing the pipeline without calling Claude."""
    sections: dict[str, list[str]] = {}
    for it in items[:12]:
        game = next((g for g in it["games"] if g in GAMES), "Retail")
        sections.setdefault(game, ["**Also:**"]).append(
            f"- {it['title']} ([{it['source']}]({it['url']}))"
        )
    return Issue(
        skip=not items,
        subject=f"{name} · {date_label} · Test issue",
        preview_text="Offline test build",
        big_one="Offline test build, written without Claude." if items else "",
        sections={g: "\n".join(v) for g, v in sections.items()},
        editor_notes=["This is a fake issue from --fake-writer."],
    )
