"""Tests for onboarding page selection, SystemExit handling, the env
lock on undecorated tools, and _common's class.yaml parsing.

Every test stubs out the Canvas HTTP layer; nothing writes to Canvas.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys

import pytest


_CS574_PAGES = """
pages:
  structural:
    - canvas-nlp-homepage.html.j2
  canvas_slugs:
    canvas-nlp-homepage.html: ["Course Home", "course-home"]
"""


@pytest.fixture
def cs574_with_pages(courses_root):
    yaml_path = courses_root / "cs574" / "canvas-data" / "class.yaml"
    yaml_path.write_text(yaml_path.read_text() + _CS574_PAGES)
    return yaml_path


def _onboard_args(**extra):
    args = dict(course_id=99999, instructor_name="Quinn Snell",
                instructor_email="snell@cs.byu.edu", term="Winter 2027")
    args.update(extra)
    return args


# ---------------------------------------------------------------- onboarding

def test_onboard_dry_run_lists_cs574_pages(server, cs574_with_pages):
    out = server.onboard_after_canvas_import(course="cs574", **_onboard_args())
    step4 = next(s for s in out["steps"] if s["step"] == "4_push_structural_pages")
    assert step4["files"] == ["canvas-nlp-homepage.html"]


def test_onboard_dry_run_defaults_for_cs270(server):
    out = server.onboard_after_canvas_import(course="cs270", **_onboard_args())
    step4 = next(s for s in out["steps"] if s["step"] == "4_push_structural_pages")
    assert step4["files"] == ["canvas-ml-homepage.html", "canvas-syllabus.html"]


def _stub_onboard_steps(server, monkeypatch, runs):
    monkeypatch.setattr(server.map_assignment_ids, "fn",
                        lambda **kw: {"mode": "stubbed"})
    monkeypatch.setattr(server.health_check, "fn", lambda: {"ok": True})

    def fake_run(cmd, **kw):
        runs.append({"cmd": cmd, "course_dir": os.environ.get("COURSE_DIR")})
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(server.subprocess, "run", fake_run)


def test_onboard_confirm_pushes_cs574_homepage(server, monkeypatch,
                                               courses_root, cs574_with_pages):
    runs: list[dict] = []
    _stub_onboard_steps(server, monkeypatch, runs)

    out = server.onboard_after_canvas_import(course="cs574", confirm=True,
                                             **_onboard_args())
    assert out["mode"] == "done", out

    pushes = [r for r in runs if r["cmd"][1].endswith("push_to_canvas.py")]
    assert [r["cmd"][-1] for r in pushes] == ["canvas-nlp-homepage.html"]
    cs574_dir = str(courses_root / "cs574" / "canvas-data")
    assert all(r["course_dir"] == cs574_dir for r in runs)


def test_onboard_keeps_steps_when_inner_step_exits(server, monkeypatch,
                                                   cs574_with_pages):
    runs: list[dict] = []
    _stub_onboard_steps(server, monkeypatch, runs)

    def exits(**kw):
        sys.exit("Canvas API GET /courses/99999/assignments failed: 401")

    monkeypatch.setattr(server.map_assignment_ids, "fn", exits)
    out = server.onboard_after_canvas_import(course="cs574", confirm=True,
                                             **_onboard_args())
    assert out["mode"] == "errored"
    assert out["steps"][0]["step"] == "1_fork_class_yaml"
    assert "401" in out["steps"][-1]["message"]


# ------------------------------------------------------ SystemExit handling

def _exiting_paginate(path, host=None, token=None):
    sys.exit(f"Canvas API GET {path} failed: 401 Unauthorized")


def test_course_tool_turns_exit_into_runtime_error(server, monkeypatch):
    monkeypatch.setattr(server, "paginate", _exiting_paginate)
    before = dict(os.environ)
    with pytest.raises(RuntimeError, match="401 Unauthorized"):
        server.list_assignments(course="cs574")
    assert dict(os.environ) == before


def test_undecorated_tool_turns_exit_into_runtime_error(server, monkeypatch):
    monkeypatch.setattr(server, "paginate", _exiting_paginate)
    with pytest.raises(RuntimeError, match="401 Unauthorized"):
        server.shift_due_dates(days=3, course_id=38965)


def test_missing_token_is_a_tool_error_over_mcp(server, courses_root):
    (courses_root / "cs574" / "canvas-data" / ".env").write_text("")

    async def call():
        return await server.mcp.call_tool("list_assignments", {"course": "cs574"})

    with pytest.raises(Exception) as info:
        asyncio.run(call())
    assert not isinstance(info.value, SystemExit)
    assert "CANVAS_TOKEN" in str(info.value)


# ------------------------------------------------ lock + env on undecorated

def test_undecorated_tool_holds_lock_and_restores_env(server, monkeypatch):
    seen = {}

    def fake_paginate(path, host=None, token=None):
        seen["owned"] = server._COURSE_LOCK._is_owned()
        return []

    monkeypatch.setattr(server, "paginate", fake_paginate)
    assert "CANVAS_TOKEN" not in os.environ
    server.shift_due_dates(days=1, course_id=38965)
    assert seen["owned"] is True
    # load_env() ran inside the call; its CANVAS_* must not leak out.
    assert "CANVAS_TOKEN" not in os.environ


def test_guarded_tool_schema_is_intact(server):
    async def collect():
        return await server.mcp.list_tools()

    by_name = {t.name: t for t in asyncio.run(collect())}
    props = by_name["shift_due_dates"].inputSchema["properties"]
    assert props["days"]["type"] == "integer"
    assert {"assignment_ids", "course_id", "confirm"} <= set(props)


# ------------------------------------------------- _common class.yaml parse

_DECOY_YAML = """\
proxy:
  host: "wrong.example.com"
  course_id: 1
course:
  code: "CS 999"
  # the real values
  canvas:
    host: "byu.instructure.com"
    course_id: 12345
  term: "Fall 2026"
"""


@pytest.mark.parametrize("without_ruamel", [False, True])
def test_course_from_yaml_ignores_other_sections(tmp_path, monkeypatch,
                                                 without_ruamel):
    import _common
    (tmp_path / "class.yaml").write_text(_DECOY_YAML)
    monkeypatch.setenv("COURSE_DIR", str(tmp_path))
    if without_ruamel:
        monkeypatch.setitem(sys.modules, "ruamel.yaml", None)
    assert _common._course_from_yaml() == ("byu.instructure.com", "12345")
