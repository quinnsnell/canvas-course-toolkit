"""Tests for the cross-course `course=` parameter.

Every test stubs out the Canvas HTTP layer; nothing writes to Canvas.
"""
from __future__ import annotations

import os

import pytest


def test_list_courses_returns_both(server, courses_root):
    out = server.list_courses()
    folders = [c["folder"] for c in out]
    assert folders == ["cs270", "cs574"]

    cs270 = next(c for c in out if c["folder"] == "cs270")
    cs574 = next(c for c in out if c["folder"] == "cs574")

    assert cs270["course_code"] == "CS 270"
    assert cs270["course_title"] == "Introduction to Machine Learning"
    assert cs270["canvas_course_id"] == "38965"
    assert cs270["canvas_host"] == "byu.instructure.com"
    assert cs270["has_token"] is True
    # COURSE_DIR in conftest points at cs270.
    assert cs270["is_default"] is True

    assert cs574["course_code"] == "CS 574"
    assert cs574["canvas_course_id"] == "40584"
    assert cs574["is_default"] is False


def test_cross_course_call_uses_other_courses_id(server):
    # Default (COURSE_DIR) is cs270 (id 38965); ask for cs574.
    result = server.list_assignments(course="cs574")

    paginate_calls = [c for c in server._TEST_CALLS if c["fn"] == "paginate"]
    assert len(paginate_calls) == 1
    # The path must point at the cs574 course_id — proof that the
    # decorator switched COURSE_DIR, _ensure_env() re-read class.yaml,
    # and the body of the tool picked up the new course id.
    assert "/courses/40584/" in paginate_calls[0]["path"]
    # And the result (which encodes the course id we saw) reflects that.
    assert result[0]["name"] == "Assignment for course 40584"


def test_reverse_cross_course_call(server, monkeypatch, courses_root):
    # Flip the default to cs574, then call cs270.
    monkeypatch.setenv("COURSE_DIR", str(courses_root / "cs574" / "canvas-data"))

    # planner_read_schedule fetches two JSON files from Canvas Files, so
    # stub _planner_download_json and _planner_inbox rather than the raw
    # HTTP layer.
    def fake_download(cid, name):
        return None  # no published schedule

    def fake_inbox(cid):
        return {"version": 1, "notes": []}

    monkeypatch.setattr(server, "_planner_download_json", fake_download)
    monkeypatch.setattr(server, "_planner_inbox", fake_inbox)

    # Also swallow the _course_id() call: it reads class.yaml from
    # COURSE_DIR. Record what course id the tool actually saw.
    seen_cids = []
    original_course_id = server._course_id

    def tracking_cid():
        cid = original_course_id()
        seen_cids.append(cid)
        return cid

    monkeypatch.setattr(server, "_course_id", tracking_cid)

    result = server.planner_read_schedule(course="cs270")

    # The tool must have read cs270's class.yaml, not cs574's.
    assert seen_cids == ["38965"]
    assert result == {
        "published": False,
        "pending_notes": [],
        "note": ("No published planner schedule yet. Publish from the planner first."),
    }


def test_unknown_course_lists_choices(server):
    with pytest.raises(RuntimeError) as exc:
        server.list_assignments(course="cs999")
    msg = str(exc.value)
    assert "Unknown course 'cs999'" in msg
    # The error must enumerate what IS available.
    assert "cs270" in msg
    assert "cs574" in msg


def test_ambiguous_course_lists_matches(server, monkeypatch, courses_root):
    # Build a third course whose code collides (same loose spelling as
    # cs270), then re-import the registry.
    dup = courses_root / "cs270_dup" / "canvas-data"
    dup.mkdir(parents=True)
    (dup / "class.yaml").write_text(
        'course:\n'
        '  code: "CS 270"\n'
        '  canvas:\n'
        '    host: "byu.instructure.com"\n'
        '    course_id: 99999\n',
        encoding="utf-8",
    )
    (dup / ".env").write_text("CANVAS_TOKEN=DUP\n", encoding="utf-8")

    with pytest.raises(RuntimeError) as exc:
        server.list_assignments(course="CS 270")
    msg = str(exc.value)
    assert "ambiguous" in msg
    assert "cs270" in msg and "cs270_dup" in msg


def test_no_leak_after_cross_course_call(server, monkeypatch, courses_root):
    # Prime the default (cs270) with a sentinel token in the shell. The
    # decorator must restore it after any cross-course call.
    monkeypatch.setenv("CANVAS_TOKEN", "ORIGINAL_CS270_TOKEN_IN_SHELL")

    before = {
        "COURSE_DIR": os.environ.get("COURSE_DIR"),
        "CANVAS_TOKEN": os.environ.get("CANVAS_TOKEN"),
        "CANVAS_HOST": os.environ.get("CANVAS_HOST"),
        "CANVAS_COURSE": os.environ.get("CANVAS_COURSE"),
    }

    # Cross-course call.
    server.list_assignments(course="cs574")
    paginate_calls = [c for c in server._TEST_CALLS if c["fn"] == "paginate"]
    # Inside the cs574 call, CANVAS_TOKEN was read from cs574's .env
    # (the decorator dropped the stale token so load_env could re-read).
    assert paginate_calls[-1]["env_token"] == "CS574_TOKEN_SECRET"
    assert paginate_calls[-1]["env_course"] == "40584"
    assert paginate_calls[-1]["env_course_dir"].endswith("cs574/canvas-data")

    # And afterwards, os.environ is restored exactly.
    after = {
        "COURSE_DIR": os.environ.get("COURSE_DIR"),
        "CANVAS_TOKEN": os.environ.get("CANVAS_TOKEN"),
        "CANVAS_HOST": os.environ.get("CANVAS_HOST"),
        "CANVAS_COURSE": os.environ.get("CANVAS_COURSE"),
    }
    assert after == before

    # A subsequent no-arg call runs against the shell default (cs270)
    # and must see cs270's token, not cs574's.
    server.list_assignments()
    last = [c for c in server._TEST_CALLS if c["fn"] == "paginate"][-1]
    assert last["env_course"] == "38965"
    # cs270's .env has CS270_TOKEN_SECRET; but os.environ already had a
    # non-matching CANVAS_TOKEN sentinel, and load_env() uses setdefault,
    # so the shell value wins. Either answer is fine — the invariant we
    # care about is that the cs574 token did NOT leak in.
    assert last["env_token"] != "CS574_TOKEN_SECRET"


def test_no_course_and_no_course_dir_errors(server, monkeypatch):
    monkeypatch.delenv("COURSE_DIR", raising=False)
    with pytest.raises(RuntimeError, match="No `course`"):
        server.list_assignments()


def test_resolve_by_canvas_id(server):
    info = server._resolve_course("40584")
    assert info.folder_name == "cs574"

    info = server._resolve_course("38965")
    assert info.folder_name == "cs270"


def test_resolve_by_absolute_path(server, courses_root):
    info = server._resolve_course(str(courses_root / "cs574" / "canvas-data"))
    assert info.folder_name == "cs574"


def test_resolve_loose_spelling(server):
    assert server._resolve_course("CS 574").folder_name == "cs574"
    assert server._resolve_course("cs 270").folder_name == "cs270"
    assert server._resolve_course("CS270").folder_name == "cs270"


def test_list_assignments_fallback_uses_default_course_dir(server):
    # No `course` arg → read from COURSE_DIR (cs270 in the fixture).
    result = server.list_assignments()
    assert result[0]["name"] == "Assignment for course 38965"


def test_shift_due_dates_has_no_course_param(server):
    # Explicit skip: shift_due_dates keeps its own `course_id` kwarg.
    import inspect
    sig = inspect.signature(server.shift_due_dates)
    assert "course" not in sig.parameters
    assert "course_id" in sig.parameters


def test_reschedule_to_semester_has_no_course_param(server):
    import inspect
    sig = inspect.signature(server.reschedule_to_semester)
    assert "course" not in sig.parameters
    assert "course_id" in sig.parameters


def test_config_tools_have_no_course_param(server):
    import inspect
    for name in ("create_course_dir", "set_canvas_token",
                 "claude_desktop_mcp_entry", "chatgpt_desktop_mcp_entry"):
        sig = inspect.signature(getattr(server, name))
        assert "course" not in sig.parameters, (
            f"{name} should not have a `course` param (config/bootstrap tool)"
        )


def test_tool_schema_exposes_course(server):
    import asyncio
    import json

    async def collect():
        return await server.mcp.list_tools()

    tools = asyncio.run(collect())
    by_name = {t.name: t for t in tools}

    # A sample tool that should have been decorated.
    schema = by_name["list_assignments"].inputSchema
    assert "course" in schema["properties"]
    desc = schema["properties"]["course"]["description"]
    assert "CANVAS_COURSES_ROOT" in desc

    # list_courses itself must not take a course arg.
    assert "course" not in by_name["list_courses"].inputSchema.get("properties", {})

    # shift_due_dates keeps its explicit course_id.
    sd = by_name["shift_due_dates"].inputSchema
    assert "course_id" in sd["properties"]
    assert "course" not in sd["properties"]
