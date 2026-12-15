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


@dataclass
class Issue:
    skip: bool
    subject: str
    preview_text: str
    markdown: str
    editor_notes: list[str] = field(default_factory=list)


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
        max_tokens=4000,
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


def to_issue(data: dict, allowed_urls: set[str]) -> Issue:
    notes = [str(n) for n in data.get("editor_notes") or [] if str(n).strip()]
    issue = Issue(
        skip=bool(data.get("skip")),
        subject=remove_dashes(str(data.get("subject", "")).strip()),
        preview_text=remove_dashes(str(data.get("preview_text", "")).strip()),
        markdown=remove_dashes(str(data.get("markdown", "")).strip()),
        editor_notes=notes,
    )
    if not issue.skip:
        if not issue.subject or not issue.markdown:
            raise WriterError("reply was missing a subject or body")
        bad = check_links(issue.markdown, allowed_urls)
        if bad:
            issue.editor_notes.insert(
                0, "LINK CHECK FAILED, these links were not in the source items: " + ", ".join(bad)
            )
    return issue


def write_issue(prompt: str, model: str, allowed_urls: set[str]) -> Issue:
    return to_issue(parse_reply(call_claude(prompt, model)), allowed_urls)


def fake_issue(items: list[dict], name: str, date_label: str, sign_off: str) -> Issue:
    """Offline stand-in for testing the pipeline without calling Claude."""
    lines = ["## Test Issue", "Offline test build, written without Claude.", ""]
    for it in items[:10]:
        lines.append(f"- **{it['title']}** ([{it['source']}]({it['url']}))")
    lines += ["", sign_off]
    return Issue(
        skip=not items,
        subject=f"{name} · {date_label} · Test issue",
        preview_text="Offline test build",
        markdown="\n".join(lines),
        editor_notes=["This is a fake issue from --fake-writer."],
    )
