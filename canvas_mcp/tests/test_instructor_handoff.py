"""Tests for what a second instructor relies on: the placeholder guard,
the token staying out of chat, class time being asked for, and a starter
example with nothing private in it.

Every test stubs out the Canvas HTTP layer; nothing writes to Canvas.
"""
from __future__ import annotations

import io
import os
import re
import stat
import subprocess
import sys
import urllib.error

import pytest

import _common
import set_token
import sync_example

TOOLKIT = _common.ROOT
EXAMPLE = TOOLKIT / "course-info.examples" / "cs270"


@pytest.fixture
def cs270(courses_root):
    d = courses_root / "cs270" / "canvas-data"
    (d / "pages").mkdir()
    return d


def _append(course_dir, text):
    p = course_dir / "class.yaml"
    p.write_text(p.read_text() + text)


def _errors(result, area="placeholder"):
    return [f["message"] for f in result["findings"]
            if f["severity"] == "error" and f["area"] == area]


@pytest.fixture
def health(server, monkeypatch):
    monkeypatch.setattr(server, "api", lambda *a, **k: ({"workflow_state": "available"}, {}))
    return lambda: server.health_check(course="cs270")


# --------------------------------------------------------- placeholder guard

@pytest.mark.parametrize("html", [
    '<a href="https://discord.gg/REPLACE_ME">x</a>',
    '<a href="/courses/0/pages/y">x</a>',
    '<a href="/courses/38965/assignments/0">x</a>',
    '<a href="/courses/38965/assignments/0#top">x</a>',
    '<a href="/courses/38965/assignments/None">x</a>',
])
def test_page_scan_hits(html):
    assert _common.scan_text_placeholders(html, "p.html")


@pytest.mark.parametrize("html", [
    '<a href="/courses/38965/assignments/1473605">x</a>',
    '<a href="/courses/38965/assignments">x</a>',
    '<a href="/courses/0123/assignments/05">x</a>',
])
def test_page_scan_ignores_real_links(html):
    assert _common.scan_text_placeholders(html, "p.html") == []


def test_health_check_flags_replace_me_and_zero_ids(health, cs270):
    _append(cs270, 'discord:\n  invite_url: "https://discord.gg/REPLACE_ME"\n'
                   'canvas_assignment_ids:\n  final: 0\n  midterm: 101\n')
    (cs270 / "pages" / "canvas-ml-homepage.html").write_text('<a href="/courses/0/pages/x">')
    out = health()
    assert out["ok"] is False
    text = "\n".join(_errors(out))
    assert "discord.invite_url" in text
    assert "canvas_assignment_ids.final" in text
    assert "canvas-ml-homepage.html" in text
    assert "midterm" not in text


def test_health_check_reports_placeholders_when_canvas_unreachable(server, monkeypatch, cs270):
    p = cs270 / "class.yaml"
    p.write_text(p.read_text().replace("course_id: 38965", "course_id: 0"))

    def unreachable(*a, **k):
        sys.exit("404")
    monkeypatch.setattr(server, "api", unreachable)
    out = server.health_check(course="cs270")
    assert any("course.canvas.course_id" in m for m in _errors(out))


def test_health_check_has_no_placeholder_errors_on_filled_course(health, cs270):
    assert _errors(health()) == []


def test_push_pages_refuses_even_with_confirm(server, monkeypatch, cs270):
    (cs270 / "pages" / "canvas-ml-homepage.html").write_text("<p>REPLACE_ME</p>")
    monkeypatch.setattr(server.subprocess, "run",
                        lambda *a, **k: pytest.fail("push script must not run"))
    out = server.push_pages(course="cs270", confirm=True, publish=True)
    assert out["mode"].startswith("BLOCKED")
    assert out["placeholders"][0]["file"] == "canvas-ml-homepage.html"


def _run_push_script(course_dir, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CANVAS_")}
    return subprocess.run(
        [sys.executable, str(TOOLKIT / "scripts" / "push_to_canvas.py"),
         "--course", str(course_dir), *args],
        capture_output=True, text=True, env=env)


def _offline(course_dir):
    """Point the course at an unresolvable host, so a guard that fails to
    stop the script still can't reach real Canvas."""
    p = course_dir / "class.yaml"
    p.write_text(p.read_text().replace("byu.instructure.com", "canvas.invalid"))


def test_push_script_refuses_with_publish(cs270):
    _offline(cs270)
    (cs270 / "pages" / "canvas-ml-homepage.html").write_text('<a href="/courses/1/assignments/0">')
    r = _run_push_script(cs270, "--publish", "--only", "canvas-ml-homepage.html")
    assert r.returncode != 0
    assert "BLOCKED" in r.stderr and "/assignments/0" in r.stderr
    assert "canvas-ml-homepage.html:1" in r.stderr


def test_push_script_refuses_course_id_zero(cs270):
    _offline(cs270)
    p = cs270 / "class.yaml"
    p.write_text(p.read_text().replace("course_id: 38965", "course_id: 0"))
    r = _run_push_script(cs270, "--publish")
    assert r.returncode != 0 and "BLOCKED" in r.stderr


def test_set_course_home_refuses_placeholder_page(server, monkeypatch, cs270):
    _append(cs270, 'pages:\n  canvas_slugs:\n    canvas-ml-homepage.html: ["Course Home", "course-home"]\n')
    calls = []

    def fake_api(method, path, body=None, **k):
        calls.append(method)
        return {"body": "<p>REPLACE_ME</p>"}, {}
    monkeypatch.setattr(server, "api", fake_api)
    out = server.set_course_home("canvas-ml-homepage.html", course="cs270", confirm=True)
    assert out["mode"].startswith("BLOCKED")
    assert "PUT" not in calls


# ----------------------------------------------- onboarding from the example

ONBOARD = dict(course_id=99999, instructor_name="Jane Smith",
               instructor_email="jsmith@example.edu", term="Winter 2027")
LINKS = dict(discord_invite_url="https://discord.gg/janes",
             discord_ta_hours_url="https://docs.google.com/spreadsheets/d/janes")


@pytest.fixture
def newcourse(server, monkeypatch, courses_root):
    """A course dir made from the committed example. Rendering is real;
    the push script is recorded, not run."""
    dest = courses_root / "cs270-sec1"
    created = server.create_course_dir(dest=str(dest))
    _common.write_token(dest, "T")
    monkeypatch.setattr(server.health_check, "fn", lambda: {"ok": True})

    pushes = []
    real_run = subprocess.run

    def run(cmd, **kw):
        if cmd[1].endswith("push_to_canvas.py"):
            pushes.append(cmd[-1])
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return real_run(cmd, **kw)
    monkeypatch.setattr(server.subprocess, "run", run)

    def assignments(names):
        monkeypatch.setattr(server, "paginate", lambda *a, **k: [
            {"id": 500 + i, "name": n} for i, n in enumerate(names)])
    assignments(["AI Policy", "Midterm - Testing Center", "Final", "Lab Late Days", "Zybook Late Days"])
    return dict(dir=dest, pushes=pushes, created=created, assignments=assignments)


def test_onboard_dry_run_lists_what_to_fill_in(server, newcourse):
    out = server.onboard_after_canvas_import(course="cs270-sec1", **ONBOARD)
    step = next(s for s in out["steps"] if s["step"] == "placeholder_check")
    assert {h["path"] for h in step["must_fill_in"]} == {
        "discord.invite_url", "discord.ta_hours.spreadsheet_url"}
    assert "canvas_assignment_ids.final" in step["ids_step_2_must_find"]
    assert out["ask_instructor"]          # class time not set yet
    assert newcourse["pushes"] == []


def test_onboard_stops_before_push_on_missing_links(server, newcourse):
    out = server.onboard_after_canvas_import(course="cs270-sec1", confirm=True, **ONBOARD)
    assert out["mode"].startswith("STOPPED")
    assert "discord.invite_url" in {h.get("path") for h in out["must_fill_in"]}
    assert newcourse["pushes"] == []


def test_onboard_stops_before_push_on_unmatched_assignment(server, newcourse):
    newcourse["assignments"](["Final"])
    out = server.onboard_after_canvas_import(course="cs270-sec1", confirm=True, **ONBOARD, **LINKS)
    assert out["mode"].startswith("STOPPED")
    assert "canvas_assignment_ids.ai_policy_exam" in {h.get("path") for h in out["must_fill_in"]}
    assert newcourse["pushes"] == []


def test_onboard_completes_and_replaces_previous_links(server, newcourse):
    out = server.onboard_after_canvas_import(
        course="cs270-sec1", confirm=True, class_time="09:30-10:45", **ONBOARD, **LINKS)
    assert out["mode"] == "done", out
    assert out["ask_instructor"] == []
    assert newcourse["pushes"] == ["canvas-ml-homepage.html", "canvas-syllabus.html",
                                   "canvas-discord-tas.html"]
    page = (newcourse["dir"] / "pages" / "canvas-discord-tas.html").read_text()
    assert LINKS["discord_invite_url"] in page and LINKS["discord_ta_hours_url"] in page
    assert 'class_time: "09:30-10:45"' in (newcourse["dir"] / "class.yaml").read_text() \
        or "class_time: 09:30-10:45" in (newcourse["dir"] / "class.yaml").read_text()


# --------------------------------------------------------------------- token

def test_create_course_dir_points_at_terminal_script(newcourse):
    steps = "\n".join(newcourse["created"]["next_steps"])
    assert "set_token.py" in steps
    assert "set_canvas_token" not in steps


def test_set_token_writes_0600_and_keeps_other_lines(monkeypatch, cs270, capsys):
    env = cs270 / ".env"
    env.write_text("# note\nCANVAS_TOKEN=old\nOTHER=1\n")
    env.chmod(0o644)
    monkeypatch.setenv("COURSE_DIR", str(cs270))
    monkeypatch.setattr(set_token.getpass, "getpass", lambda prompt: "new-secret")
    monkeypatch.setattr(set_token, "whoami", lambda host, token: "Jane Smith")
    set_token.main(["--course", str(cs270)])
    assert env.read_text() == "# note\nOTHER=1\nCANVAS_TOKEN=new-secret\n"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    out = capsys.readouterr()
    assert "Jane Smith" in out.out
    assert "new-secret" not in out.out + out.err


def test_set_token_rejected_by_canvas_writes_nothing(monkeypatch, cs270):
    before = (cs270 / ".env").read_text()
    monkeypatch.setenv("COURSE_DIR", str(cs270))
    monkeypatch.setattr(set_token.getpass, "getpass", lambda prompt: "bad")

    def reject(host, token):
        raise urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO())
    monkeypatch.setattr(set_token, "whoami", reject)
    with pytest.raises(SystemExit, match="rejected"):
        set_token.main(["--course", str(cs270)])
    assert (cs270 / ".env").read_text() == before


def test_set_canvas_token_tool_still_works(server, cs270):
    out = server.set_canvas_token(token="abc", course_dir=str(cs270))
    assert out["mode"] == "written"
    assert (cs270 / ".env").read_text() == "CANVAS_TOKEN=abc\n"


# ---------------------------------------------------------------- class time

@pytest.fixture
def quiz(server, monkeypatch):
    monkeypatch.setattr(server, "paginate", lambda *a, **k: [{"id": 7, "name": "Quiz"}])
    return lambda **kw: server.create_in_class_quiz(
        title="Q", date="2027-01-11", password="p", course="cs270", **kw)


def test_quiz_without_class_time_asks(quiz):
    assert "Ask the instructor" in quiz()["error"]


def test_quiz_uses_stored_class_time(server, quiz, cs270):
    server.set_course(class_time="09:30-10:45", course="cs270", confirm=True)
    q = quiz()["proposed"]["quiz"]
    assert (q["unlock_at"], q["lock_at"]) == ("2027-01-11T16:30:00Z", "2027-01-11T17:45:00Z")


def test_quiz_argument_beats_stored_class_time(server, quiz, cs270):
    server.set_course(class_time="09:30-10:45", course="cs270", confirm=True)
    q = quiz(class_time="13:00-14:15", class_tz="America/New_York")["proposed"]["quiz"]
    assert q["unlock_at"] == "2027-01-11T18:00:00Z"


@pytest.mark.parametrize("bad", [dict(class_time="9:30am"), dict(class_time="12:30-1:45"),
                                 dict(class_tz="Utah")])
def test_set_course_rejects_bad_class_time(server, cs270, bad):
    before = (cs270 / "class.yaml").read_text()
    assert "error" in server.set_course(course="cs270", confirm=True, **bad)
    assert (cs270 / "class.yaml").read_text() == before


def test_health_check_warns_without_class_time(health, cs270):
    warn = [f for f in health()["findings"] if f["area"] == "class_time"]
    assert [f["severity"] for f in warn] == ["warn"]


# ------------------------------------------------------------ public example

def test_sync_scrubs_private_fields():
    text = ('course:\n  code: "CS 1"\n  term: "Fall"\n  class_time: "12:30-13:45"\n'
            '  canvas:\n    course_id: 38965  # live\n\n'
            'instructor:\n  email: "a@b.edu"\n  name: "Ann Real"\n'
            'labs:\n  items:\n    - name: "KNN"\n'
            'canvas_assignment_ids:\n  final: 1473026  # x\n')
    out = sync_example.scrub_yaml_text(text)
    for private in ("Ann Real", "a@b.edu", "38965", "1473026", "12:30"):
        assert private not in out
    assert '"KNN"' in out


def test_sync_scrubs_links_in_pages():
    out = sync_example.scrub_page_text(
        '<a href="https://discord.gg/abc"><a href="https://docs.google.com/spreadsheets/d/x/edit">'
        '<a href="/courses/38965/pages/y">', "38965")
    assert out == ('<a href="{{DISCORD_INVITE_URL}}"><a href="{{TA_HOURS_URL}}">'
                   '<a href="/courses/{{COURSE_ID}}/pages/y">')


def test_committed_example_has_no_private_links():
    for p in EXAMPLE.rglob("*"):
        if p.is_file():
            text = p.read_text(encoding="utf-8")
            assert not re.search(r"discord\.gg/(?!REPLACE_ME)", text), p
            assert not re.search(r"docs\.google\.com/spreadsheets/d/(?!REPLACE_ME)", text), p


# ------------------------------------- date tools in the one-server setup

def test_date_tools_find_token_by_course_id(server, monkeypatch):
    """With only CANVAS_COURSES_ROOT set (the recommended setup), a
    course_id is enough to find that course's token."""
    monkeypatch.delenv("COURSE_DIR")
    server.reschedule_to_semester("2026-09-02", "2027-01-06", course_id=40584)
    assert server._TEST_CALLS[-1]["env_token"] == "CS574_TOKEN_SECRET"
    server.shift_due_dates(days=1, course_id=38965)
    assert server._TEST_CALLS[-1]["env_token"] == "CS270_TOKEN_SECRET"


def test_date_tools_without_course_say_what_to_pass(server, monkeypatch):
    monkeypatch.delenv("COURSE_DIR")
    with pytest.raises(RuntimeError, match="course_id"):
        server.shift_due_dates(days=1)
