"""Command line entry point.

  python -m newsletter run              collect, write, create the issue in Kit
  python -m newsletter run --dry-run    same, but only save files in output/ (nothing sent)
  python -m newsletter run --dry-run --fake-writer   offline pipeline test, no Claude call
  python -m newsletter feed             rebuild docs/feed.xml from issues live on Kit
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

from . import collect as collect_mod
from . import feed as feed_mod
from . import kit, render, writer
from .config import ROOT, load_config
from .prompt import build_prompt
from .state import load_state, save_state

AEST = timezone(timedelta(hours=10), "AEST")  # Brisbane: no daylight saving
OUTPUT = ROOT / "output"


def date_label(now: datetime) -> str:
    d = now.astimezone(AEST)
    return f"{d:%a} {d.day} {d:%b}"


def next_send_time(now: datetime, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    local = now.astimezone(AEST)
    target = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if target <= local + timedelta(minutes=10):
        target += timedelta(days=1)
    return target


def write_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


def cmd_run(args) -> int:
    cfg = load_config()
    state = load_state()
    now = datetime.now(timezone.utc)
    since = collect_mod.cutoff(state.last_run_utc, cfg.fallback_lookback_hours, now)
    items, results = collect_mod.collect(cfg.sources, since, state.is_seen)
    items = items[: cfg.max_items]
    collect_mod.apply_body_budget(items)
    label = date_label(now)
    stamp = now.astimezone(AEST).strftime("%Y-%m-%d")
    OUTPUT.mkdir(exist_ok=True)

    report = [f"# Run report {stamp} ({'dry run' if args.dry_run else cfg.mode} mode)", ""]
    report.append(f"Looked for items published after {since:%Y-%m-%d %H:%M} UTC.")
    report.append("")
    report.append("| Source | Status | New items |")
    report.append("|---|---|---|")
    for r in results:
        status = "ok" if r.ok else f"FAILED: {r.error}"
        if not r.ok and r.source.optional:
            status += " (optional)"
        report.append(f"| {r.source.name} | {status} | {r.count} |")
    report.append("")

    required_failed = [r for r in results if not r.ok and not r.source.optional]
    if required_failed and len(required_failed) == len([s for s in cfg.sources if not s.optional]):
        write_summary("\n".join(report + ["Every main source failed. Nothing written."]))
        return 2

    prompt_items = [i.to_prompt_dict() for i in items]
    allowed = {i.url for i in items}
    if cfg.latest_video_url:
        allowed.add(cfg.latest_video_url)

    if not items:
        issue = writer.Issue(skip=True, subject="", preview_text="",
                             editor_notes=["No new items from any source."])
    elif args.fake_writer:
        issue = writer.fake_issue(prompt_items, cfg.name, label, cfg.sign_off)
    else:
        short = len(items) < cfg.short_issue_threshold
        prompt = build_prompt(cfg, prompt_items, label, short_day=short, recent=state.recent)
        (OUTPUT / f"{stamp}-prompt.txt").write_text(prompt, encoding="utf-8")
        sources = [t for i in items for t in (i.title, i.summary, i.body) if t]
        issue = writer.write_issue(prompt, cfg.model, allowed, sources)

    with_text = sum(1 for i in items if i.body)
    report.append(f"Items sent to the writer: {len(items)} ({with_text} with article text)")
    if issue.editor_notes:
        report.append("")
        report.append("## Editor's notes")
        report += [f"- {n}" for n in issue.editor_notes]
    report.append("")

    if issue.skip:
        report.append("**Skipped today:** nothing worth sending.")
        if items:
            report.append("")
            report.append("Items that came in:")
            report += [f"- {i.title} ({i.source})" for i in items[:15]]
        if not args.dry_run:
            state.mark_seen([i.key for i in items])
            state.last_run_utc = now
            save_state(state)
            # Let Jacob know it ran, so a quiet day isn't mistaken for a broken one.
            (OUTPUT / "notify.md").write_text("\n".join(report), encoding="utf-8")
            (OUTPUT / "notify_title.txt").write_text(
                f"Skipped {label}: quiet night, no issue sent", encoding="utf-8"
            )
        write_summary("\n".join(report))
        return 0

    html_body = render.to_email_html(
        issue, cfg.name, label, cfg.sign_off, cfg.game_tags or None, cfg.preferences_url
    )
    preview = issue.preview_markdown(cfg.sign_off)
    (OUTPUT / f"{stamp}.md").write_text(
        f"Subject: {issue.subject}\nPreview: {issue.preview_text}\n\n{preview}\n", encoding="utf-8"
    )
    (OUTPUT / f"{stamp}.html").write_text(html_body, encoding="utf-8")
    report.append(f"**Subject:** {issue.subject}")
    report.append(f"**Preview:** {issue.preview_text}")

    template_id = None
    api_key = os.environ.get("KIT_API_KEY")
    if api_key:
        try:
            templates = kit.list_templates(api_key)
            report.append(f"Kit email templates: {kit.describe_templates(templates)}")
            if cfg.kit_template_name:
                template_id = kit.find_template_id(templates, cfg.kit_template_name)
                if template_id:
                    report.append(f"Using Kit template '{cfg.kit_template_name}' (id {template_id}).")
                else:
                    report.append(f"WARNING: no Kit template named '{cfg.kit_template_name}'; "
                                  "using the account default.")
        except Exception as exc:  # never block the issue over this
            report.append(f"Couldn't list Kit templates ({str(exc)[:150]}).")

    if args.dry_run:
        report.append("")
        report.append(f"Dry run: saved output/{stamp}.md and output/{stamp}.html. Nothing sent.")
        if cfg.game_tags:
            report.append("Each game section is only shown to readers tagged for that version "
                          "(or readers with no version tags). The preview below shows them all.")
        report += ["", "---", "", "# Preview", "", preview]
        write_summary("\n".join(report))
        return 0

    if not api_key:
        raise SystemExit("KIT_API_KEY is not set")

    mode = cfg.mode
    problem = any(n.startswith(("LINK CHECK FAILED", "COPY CHECK", "META CHECK"))
                  for n in issue.editor_notes)
    if mode == "auto" and problem:
        mode = "draft"
        report.append("Auto mode downgraded to DRAFT because the link or copy check flagged something.")
    send_at = next_send_time(now, cfg.send_time_aest) if mode == "auto" else None
    payload = kit.broadcast_payload(
        issue.subject, issue.preview_text, html_body,
        description=f"{cfg.name} {stamp} (automated)", mode=mode, send_at=send_at,
        email_template_id=template_id,
    )
    b = kit.create_broadcast(api_key, payload)
    if mode == "auto":
        when = send_at.astimezone(AEST).strftime("%a %d %b %H:%M AEST")
        report.append(f"Scheduled in Kit for {when} (broadcast id {b.get('id')}). Cancel in Kit if needed.")
    else:
        report.append(f"Draft created in Kit (broadcast id {b.get('id')}). Review it and press send.")

    state.mark_seen([i.key for i in items])
    state.last_run_utc = now
    state.add_recent(label, issue.subject, writer.story_lines(issue))
    save_state(state)
    text = "\n".join(report)
    (OUTPUT / "notify.md").write_text(text, encoding="utf-8")
    (OUTPUT / "notify_title.txt").write_text(
        f"{'Draft ready' if mode == 'draft' else 'Scheduled'}: {issue.subject}", encoding="utf-8"
    )
    write_summary(text)
    return 0


def cmd_feed(args) -> int:
    cfg = load_config()
    api_key = os.environ.get("KIT_API_KEY")
    if not api_key:
        raise SystemExit("KIT_API_KEY is not set")
    now = datetime.now(timezone.utc)
    posts = kit.published_posts(kit.list_broadcasts(api_key), now)
    site = os.environ.get("NEWSLETTER_SITE_URL", "https://daily.talnoch.com.au")
    image_url = os.environ.get("FEED_IMAGE_URL") or feed_mod.DEFAULT_IMAGE_URL
    image_bytes = feed_mod.THUMB_PATH.stat().st_size if feed_mod.THUMB_PATH.exists() else 0
    xml = feed_mod.build_rss(
        posts, cfg.name, site, "Daily World of Warcraft news for Aussie players, by Talnoch Warcraft.", now,
        image_url=image_url, image_bytes=image_bytes,
    )
    changed = feed_mod.write_feed(xml)
    print(f"{len(posts)} published issues in feed; {'updated' if changed else 'no change'}.")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="newsletter")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--fake-writer", action="store_true")
    sub.add_parser("feed")
    args = p.parse_args(argv)
    return cmd_run(args) if args.cmd == "run" else cmd_feed(args)


if __name__ == "__main__":
    sys.exit(main())
