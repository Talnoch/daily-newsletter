import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from newsletter import collect, feed, kit, render, writer
from newsletter.__main__ import date_label, next_send_time
from newsletter.config import Source, load_config
from newsletter.prompt import build_prompt
from newsletter.state import State, load_state, save_state

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 15, 19, 0, tzinfo=timezone.utc)  # 5:00am AEST Wed 16 Dec
SINCE = NOW - timedelta(hours=26)

SOURCES = [
    Source("Wowhead (Retail)", "retail", "Retail"),
    Source("Wowhead (Classic)", "classic", "Classic"),
    Source("Broken", "broken", "Any", optional=True),
]


def fake_fetch(src):
    if src.url == "broken":
        raise ConnectionError("boom")
    return (FIX / f"{src.url}.xml").read_bytes()


def run_collect(seen=()):
    return collect.collect(SOURCES, SINCE, lambda k: k in seen, fetcher=fake_fetch)


def test_collect_filters_merges_and_survives_failures():
    items, results = run_collect()
    titles = [i.title for i in items]
    assert "Old News From Last Week" not in titles
    # same story in two feeds (trailing slash differs) merges into one item, both games
    hotfix = [i for i in items if i.title.startswith("Raid Fixes")]
    assert len(hotfix) == 1 and set(hotfix[0].games) == {"Retail", "Classic"}
    assert len(items) == 3
    assert [r.ok for r in results] == [True, True, False]
    assert "boom" in results[2].error


def test_article_text_kept_as_source_only():
    items, _ = run_collect()
    hotfix = next(i for i in items if i.title.startswith("Raid Fixes"))
    assert "FULL ARTICLE TEXT" not in hotfix.summary  # teaser stays the description
    assert "FULL ARTICLE TEXT" in hotfix.body          # article text goes to the writer
    assert "<p>" not in hotfix.body and "<p>" not in hotfix.summary
    assert "&" in hotfix.summary and "&amp;" not in hotfix.summary
    ptr = next(i for i in items if "PTR" in i.title)
    assert ptr.body == ""  # no article text beyond the teaser


def test_body_budget():
    items, _ = run_collect()
    for i in items:
        i.body = "x" * 100
    collect.apply_body_budget(items, budget=250)
    assert [len(i.body) for i in items] == [100, 100, 0]


def test_ptr_flag():
    items, _ = run_collect()
    ptr = next(i for i in items if "PTR" in i.title)
    assert ptr.is_ptr
    assert not next(i for i in items if "Hardcore" in i.title).is_ptr


def test_seen_items_skipped():
    items, _ = run_collect()
    again, _ = run_collect(seen={i.key for i in items})
    assert again == []


def test_cutoff():
    assert collect.cutoff(None, 26, NOW) == NOW - timedelta(hours=26)
    last = NOW - timedelta(hours=24)
    assert collect.cutoff(last, 26, NOW) == last - timedelta(hours=1)


def test_state_roundtrip(tmp_path):
    s = State()
    s.mark_seen(["a", "b", "a"])
    s.last_run_utc = NOW
    save_state(s, tmp_path / "s.json")
    s2 = load_state(tmp_path / "s.json")
    assert s2.seen == ["a", "b"] and s2.is_seen("b") and s2.last_run_utc == NOW


def test_parse_reply_handles_fences_and_noise():
    raw = 'Sure!\n```json\n{"skip": false, "subject": "S", "preview_text": "P", "markdown": "M", "editor_notes": []}\n```'
    assert writer.parse_reply(raw)["subject"] == "S"
    with pytest.raises(writer.WriterError):
        writer.parse_reply("no json here")


def test_dashes_removed():
    assert writer.remove_dashes("Big news — read on") == "Big news, read on"
    assert writer.remove_dashes("levels 10–20") == "levels 10 to 20"
    assert "–" not in writer.remove_dashes("a – b")


def test_link_check_flags_invented_urls():
    data = {
        "skip": False, "subject": "S", "preview_text": "P",
        "big_one": "x ([Wowhead](https://ok.example/a))",
        "sections": {"Classic": "y ([Bad](https://made.up/b))"},
        "editor_notes": [],
    }
    issue = writer.to_issue(data, {"https://ok.example/a"})
    assert issue.editor_notes[0].startswith("LINK CHECK FAILED")
    assert "made.up" in issue.editor_notes[0]


def test_missing_subject_is_an_error():
    with pytest.raises(writer.WriterError):
        writer.to_issue({"skip": False, "subject": "", "big_one": "x"}, set())


def test_prompt_respects_ptr_setting():
    cfg = load_config()
    items, _ = run_collect()
    dicts = [i.to_prompt_dict() for i in items]
    cfg.include_ptr = True
    assert "On the PTR (not final)" in build_prompt(cfg, dicts, "Wed 16 Dec", False)
    cfg.include_ptr = False
    p = build_prompt(cfg, dicts, "Wed 16 Dec", True)
    assert "On the PTR (not final)" not in p and "Leave out PTR" in p and "QUIET DAY" in p
    assert '"article_text"' in p and '"sections"' in p


def test_times_are_aest():
    assert date_label(NOW) == "Wed 16 Dec"
    send = next_send_time(NOW, "06:30")
    assert send.utcoffset() == timedelta(hours=10)
    assert (send.day, send.hour, send.minute) == (16, 6, 30)
    # run after send time rolls to tomorrow
    later = NOW + timedelta(hours=3)
    assert next_send_time(later, "06:30").day == 17


def test_kit_payloads():
    send = next_send_time(NOW, "06:30")
    d = kit.broadcast_payload("S", "P", "<p>x</p>", "desc", "draft", None)
    assert d["send_at"] is None and d["public"] is False
    a = kit.broadcast_payload("S", "P", "<p>x</p>", "desc", "auto", send)
    assert a["public"] is True and a["send_at"] == "2026-12-15T20:30:00Z" == a["published_at"]
    with pytest.raises(ValueError):
        kit.broadcast_payload("S", "P", "x", "d", "auto", None)


def test_published_posts_and_feed(tmp_path):
    bs = [
        {"id": 1, "subject": "Old", "public": True, "public_url": "https://k/1",
         "published_at": "2026-12-14T20:30:00Z", "preview_text": "p1"},
        {"id": 2, "subject": "Draft", "public": False, "public_url": None, "published_at": None},
        {"id": 3, "subject": "Future", "public": True, "public_url": "https://k/3",
         "published_at": "2026-12-16T20:30:00Z"},
        {"id": 4, "subject": "New & shiny", "public": True, "public_url": "https://k/4",
         "published_at": "2026-12-15T18:00:00Z", "preview_text": "p4"},
    ]
    posts = kit.published_posts(bs, NOW)
    assert [p["id"] for p in posts] == [4, 1]
    xml = feed.build_rss(posts, "The Daily Quest", "https://daily.talnoch.com.au", "d", NOW)
    assert "New &amp; shiny" in xml and xml.index("https://k/4") < xml.index("https://k/1")
    import xml.etree.ElementTree as ET
    ET.fromstring(xml)  # well formed
    path = tmp_path / "feed.xml"
    assert feed.write_feed(xml, path) is True
    later = feed.build_rss(posts, "The Daily Quest", "https://daily.talnoch.com.au", "d", NOW + timedelta(hours=1))
    assert feed.write_feed(later, path) is False  # only build date changed


TAGS = {"Retail": "Retail", "Classic": "Classic", "WoW Forever": "WoW Forever"}


def sample_issue():
    return writer.Issue(
        skip=False, subject="S", preview_text="P",
        big_one="Big story [x](https://a.b)", big_one_games=["Retail"],
        sections={"Retail": "RETAIL-NEWS\n\n- one", "Classic": "CLASSIC-NEWS",
                  "WoW Forever": "FOREVER-NEWS"},
        lore_note="LORE-NOTE",
    )


def test_render_html():
    out = render.to_email_html(sample_issue(), "The Daily Quest", "Wed 16 Dec", "Bye", TAGS, "https://pref")
    assert "<h2 style=" in out and "<li style=" in out and 'href="https://a.b"' in out
    assert "The Big One (Retail)" in out and "Choose them here" in out and "Bye" in out
    plain = render.to_email_html(sample_issue(), "N", "D", "Bye", None, "https://pref")
    assert "{%" not in plain and "Choose them here" not in plain
    kit_prefs = render.to_email_html(sample_issue(), "N", "D", "Bye", TAGS, "")
    assert "Update preferences" in kit_prefs


@pytest.mark.parametrize("tags, shown", [
    ([], {"RETAIL", "CLASSIC", "FOREVER"}),                  # untagged: everything
    (["Classic"], {"CLASSIC"}),
    (["Retail", "WoW Forever"], {"RETAIL", "FOREVER"}),
    (["Retail", "Classic", "WoW Forever"], {"RETAIL", "CLASSIC", "FOREVER"}),
    (["Some other tag"], {"RETAIL", "CLASSIC", "FOREVER"}),  # unrelated tags only
])
def test_liquid_shows_the_right_sections(tags, shown):
    liquid = pytest.importorskip("liquid")
    out = render.to_email_html(sample_issue(), "N", "D", "Bye", TAGS)
    rendered = liquid.parse(out).render({"subscriber": {"tags": tags}})
    for word in ("RETAIL", "CLASSIC", "FOREVER"):
        count = rendered.count(f"{word}-NEWS")
        assert count == (1 if word in shown else 0), (tags, word, count)
    assert "Big story" in rendered and "LORE-NOTE" in rendered


def test_liquid_web_version_shows_everything():
    liquid = pytest.importorskip("liquid")
    out = render.to_email_html(sample_issue(), "N", "D", "Bye", TAGS)
    rendered = liquid.parse(out).render()  # no subscriber, like a public web page
    assert all(f"{w}-NEWS" in rendered for w in ("RETAIL", "CLASSIC", "FOREVER"))


def test_copy_check():
    src = ["Blizzard has delayed patch twelve point two by two weeks to make sure the release is polished"]
    hits = writer.copied_phrases(
        "Big news. Blizzard has delayed patch twelve point two by two weeks to make sure it lands well.", src)
    assert hits and hits[0].startswith("blizzard has delayed patch twelve")
    assert writer.copied_phrases("Patch 12.2 slips a fortnight so it ships in better shape.", src) == []
    issue = writer.to_issue({"subject": "S", "big_one": "Blizzard has delayed patch twelve point two "
                             "by two weeks to make sure"}, set(), src)
    assert issue.editor_notes[0].startswith("COPY CHECK")


def test_preview_markdown_has_all_sections():
    md = sample_issue().preview_markdown("Bye")
    assert md.index("## The Big One (Retail)") < md.index("## Retail") < md.index("## Classic") \
        < md.index("## WoW Forever") < md.index("## Lore Note") < md.index("Bye")


def test_fake_writer():
    items, _ = run_collect()
    issue = writer.fake_issue([i.to_prompt_dict() for i in items], "N", "Wed 16 Dec", "Bye")
    assert not issue.skip and "Raid Fixes" in issue.preview_markdown()
    assert set(issue.sections) <= set(writer.GAMES)


class _Resp:
    def __init__(self, code, data=None, text=""):
        self.status_code, self._data, self.text = code, data or {}, text

    def json(self):
        return self._data


def test_create_broadcast_retries_subscriber_filter(monkeypatch):
    calls = []

    def fake_post(url, json, headers, timeout):
        calls.append(json)
        assert headers["X-Kit-Api-Key"] == "k"
        if "subscriber_filter" not in json:
            return _Resp(422, text='{"errors":["subscriber_filter is required"]}')
        return _Resp(201, {"broadcast": {"id": 7, "status": "draft"}})

    monkeypatch.setattr(kit.requests, "post", fake_post)
    b = kit.create_broadcast("k", {"subject": "S"})
    assert b["id"] == 7 and len(calls) == 2 and calls[1]["subscriber_filter"] == []


def test_create_broadcast_other_errors_raise(monkeypatch):
    monkeypatch.setattr(kit.requests, "post", lambda *a, **k: _Resp(401, text="bad key"))
    with pytest.raises(kit.KitError, match="401"):
        kit.create_broadcast("k", {"subject": "S"})


def test_cli_env_drops_empty_secrets():
    env = writer.cli_env({"PATH": "/bin", "ANTHROPIC_API_KEY": "", "CLAUDE_CODE_OAUTH_TOKEN": " tok\n"})
    assert "ANTHROPIC_API_KEY" not in env and env["CLAUDE_CODE_OAUTH_TOKEN"] == "tok"
    wrapped = writer.cli_env({"CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-abc\r\n  def\n"})
    assert wrapped["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-abcdef"
    both = writer.cli_env({"ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_OAUTH_TOKEN": "t"})
    assert "ANTHROPIC_API_KEY" not in both
    api_only = writer.cli_env({"ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_OAUTH_TOKEN": ""})
    assert api_only["ANTHROPIC_API_KEY"] == "k" and "CLAUDE_CODE_OAUTH_TOKEN" not in api_only


def test_missing_credentials_in_actions_gives_clear_error(monkeypatch):
    monkeypatch.setattr(writer.shutil, "which", lambda n: "/usr/bin/claude")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    with pytest.raises(writer.WriterError, match="CLAUDE_CODE_OAUTH_TOKEN secret"):
        writer._run_claude_cli("hi", "sonnet")


def test_list_under_label_renders_as_list():
    out = render.md_to_html("**Also:**\n- one\n- two\n\nText after")
    assert out.count("<li") == 2 and "<ul>" in out and "Text after" in out


def test_quiet_line_only_for_tagged_readers():
    liquid = pytest.importorskip("liquid")
    issue = sample_issue()
    del issue.sections["Classic"]
    out = render.to_email_html(issue, "N", "D", "Bye", TAGS)
    classic = liquid.parse(out).render({"subscriber": {"tags": ["Classic"]}})
    assert "Quiet night for Classic" in classic and "RETAIL-NEWS" not in classic
    untagged = liquid.parse(out).render({"subscriber": {"tags": []}})
    assert "Quiet night" not in untagged and "RETAIL-NEWS" in untagged


def test_rewrite_pass_fixes_copied_phrases(monkeypatch):
    src = ["the feast of winter veil runs from december fifteenth to january second this year"]
    first = {"subject": "S", "big_one": "The Feast of Winter Veil runs from December fifteenth to "
             "January second this year.", "sections": {}, "editor_notes": ["n1"]}
    second = {"subject": "S", "big_one": "Winter Veil is on from 15 December until 2 January.",
              "sections": {}}
    replies = iter([json.dumps(first), json.dumps(second)])
    prompts = []
    monkeypatch.setattr(writer, "call_claude", lambda p, m: (prompts.append(p), next(replies))[1])
    issue = writer.write_issue("P", "sonnet", set(), src)
    assert "Winter Veil is on" in issue.big_one
    assert not any(n.startswith("COPY CHECK") for n in issue.editor_notes)
    assert "n1" in issue.editor_notes and "fixed 1 flagged" in issue.editor_notes[-1]
    assert "winter veil runs from" in prompts[1]


def test_rewrite_pass_failure_keeps_original(monkeypatch):
    src = ["one two three four five six seven eight nine"]
    first = {"subject": "S", "big_one": "one two three four five six seven eight nine", "sections": {}}
    replies = iter([json.dumps(first), "not json"])
    monkeypatch.setattr(writer, "call_claude", lambda p, m: next(replies))
    issue = writer.write_issue("P", "sonnet", set(), src)
    assert issue.editor_notes[0].startswith("COPY CHECK") and "Rewrite pass failed" in issue.editor_notes[-1]


def test_rewrite_pass_tries_twice(monkeypatch):
    src = ["alpha bravo charlie delta echo foxtrot golf hotel india juliet"]
    copy = {"subject": "S", "big_one": "alpha bravo charlie delta echo foxtrot golf hotel", "sections": {}}
    clean = {"subject": "S", "big_one": "All reworded now.", "sections": {}}
    replies = iter([json.dumps(copy), json.dumps(copy), json.dumps(clean)])
    calls = []
    monkeypatch.setattr(writer, "call_claude", lambda p, m: (calls.append(p), next(replies))[1])
    issue = writer.write_issue("P", "sonnet", set(), src)
    assert len(calls) == 3 and issue.big_one == "All reworded now."
    assert not any(n.startswith("COPY CHECK") for n in issue.editor_notes)


def test_kit_templates():
    ts = [{"id": 1, "name": "Starting Point", "is_default": True}, {"id": 7, "name": "Text only", "category": "Classic"}]
    assert kit.find_template_id(ts, " text ONLY ") == 7
    assert kit.find_template_id(ts, "nope") is None
    d = kit.describe_templates(ts)
    assert "Text only (id 7, Classic)" in d and "default" in d
    p = kit.broadcast_payload("S", "P", "x", "d", "draft", None, email_template_id=7)
    assert p["email_template_id"] == 7
    assert "email_template_id" not in kit.broadcast_payload("S", "P", "x", "d", "draft", None)


def test_feed_has_thumbnail():
    import xml.etree.ElementTree as ET
    posts = [{"subject": "S", "public_url": "https://k/1", "preview_text": "p",
              "_published": NOW}]
    xml = feed.build_rss(posts, "T", "https://site", "d", NOW, image_url="https://img/t.png", image_bytes=123)
    root = ET.fromstring(xml)
    item = root.find("channel/item")
    assert item.find("enclosure").get("url") == "https://img/t.png"
    assert item.find("enclosure").get("length") == "123"
    m = "{http://search.yahoo.com/mrss/}"
    assert item.find(m + "content").get("url") == "https://img/t.png"
    assert item.find(m + "thumbnail") is not None
    assert root.find("channel/image/url").text == "https://img/t.png"
    plain = feed.build_rss(posts, "T", "https://site", "d", NOW)
    assert "enclosure" not in plain


def test_meta_check_flags_source_talk():
    text = ("Reaching 3000 earns a mount. The 2500 and higher tiers are listed too, but the details "
            "on those are cut short in the post. The post doesn't say when. Blizzard's post doesn't "
            "say when Season 3 starts, so watch this space. ([Wowhead](https://x))")
    hits = writer.meta_sentences(text)
    assert any("cut short" in h for h in hits)
    assert any(h.startswith("The post doesn't say") for h in hits)
    assert not any(h.startswith("Reaching 3000") for h in hits)
    issue = writer.to_issue({"subject": "S", "big_one": text}, {"https://x"})
    assert issue.editor_notes[0].startswith("META CHECK")
    assert writer.meta_sentences("Ice Bear cleared the raid. Wowhead has the full list.") == []


def test_rewrite_pass_fixes_meta_sentences(monkeypatch):
    bad = {"subject": "S", "big_one": "A mount at 3000. The rest is cut short in the post.", "sections": {}}
    good = {"subject": "S", "big_one": "A mount at 3000.", "sections": {}}
    replies = iter([json.dumps(bad), json.dumps(good)])
    prompts = []
    monkeypatch.setattr(writer, "call_claude", lambda p, m: (prompts.append(p), next(replies))[1])
    issue = writer.write_issue("P", "sonnet", set(), [])
    assert issue.big_one == "A mount at 3000." and "Talks about the sources" in prompts[1]
    assert not any(n.startswith("META CHECK") for n in issue.editor_notes)


def test_story_lines_and_recent_memory(tmp_path):
    issue = writer.Issue(
        skip=False, subject="S", preview_text="P",
        big_one="Blizzard posted a last call for Season 2 rewards. More text.",
        sections={"Retail": "**Holiday sale on the Battle.net Shop**\nText.\n\n**Also:**\n- Winter Veil is back "
                            "with new 2026 rewards for modern players and more words here ([BW](https://b))\n"
                            "\n**Hotfixes & bugs:**\n- **Fixed:** Enrage now works.",
                  "Classic": ""},
    )
    lines = writer.story_lines(issue)
    assert lines[0].startswith("Big One: Blizzard posted a last call")
    assert "Retail: Holiday sale on the Battle.net Shop" in lines
    assert any(l.startswith("Retail: Winter Veil is back") for l in lines)
    assert "Retail: Enrage now works." in lines
    assert not any("Also" in l or "Hotfixes" in l for l in lines)
    s = State()
    for d in ("Tue", "Wed", "Thu", "Fri"):
        s.add_recent(d, "S", lines)
    assert [r["date"] for r in s.recent] == ["Wed", "Thu", "Fri"]
    save_state(s, tmp_path / "s.json")
    assert load_state(tmp_path / "s.json").recent[-1]["date"] == "Fri"


def test_prompt_includes_recent_stories():
    cfg = load_config()
    p = build_prompt(cfg, [], "Fri 18 Dec", False, recent=[{"date": "Thu 17 Dec", "stories": ["Retail: Winter Veil is back"]}])
    assert "RECENTLY COVERED" in p and "- Thu 17 Dec: Retail: Winter Veil is back" in p
    assert "RECENTLY COVERED" not in build_prompt(cfg, [], "Fri 18 Dec", False)
