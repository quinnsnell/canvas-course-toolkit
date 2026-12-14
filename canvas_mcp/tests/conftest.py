"""Shared pytest fixtures for the cross-course MCP tests.

Each test gets its own CANVAS_COURSES_ROOT with a fake cs270 and cs574
layout, so nothing hits real Canvas and the tests do not depend on the
user's home directory.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOLKIT_ROOT = HERE.parent.parent
sys.path.insert(0, str(TOOLKIT_ROOT))
sys.path.insert(0, str(TOOLKIT_ROOT / "scripts"))


_CS270_YAML = """\
course:
  code: "CS 270"
  title: "Introduction to Machine Learning"
  term: "Fall 2026"
  canvas:
    host: "byu.instructure.com"
    course_id: 38965

instructor:
  name: "Quinn Snell"
  email: "snell@cs.byu.edu"

grading:
  categories:
    - name: "Labs"
      weight: 50
    - name: "Exams"
      weight: 50

labs:
  items: []
"""

_CS574_YAML = """\
course:
  code: "CS 574"
  title: "Natural Language Processing"
  term: "Fall 2026"
  canvas:
    host: "byu.instructure.com"
    course_id: 40584

instructor:
  name: "Quinn Snell"
  email: "snell@cs.byu.edu"

grading:
  categories:
    - name: "Projects"
      weight: 100

labs:
  items: []
"""


def _write_course(courses_root: Path, folder: str, body: str, token: str) -> Path:
    course_dir = courses_root / folder / "canvas-data"
    course_dir.mkdir(parents=True)
    (course_dir / "class.yaml").write_text(body, encoding="utf-8")
    (course_dir / ".env").write_text(f"CANVAS_TOKEN={token}\n", encoding="utf-8")
    return course_dir


@pytest.fixture
def courses_root(tmp_path: Path) -> Path:
    """Build a fake ~/classes with cs270 and cs574, return its path."""
    root = tmp_path / "classes"
    root.mkdir()
    _write_course(root, "cs270", _CS270_YAML, "CS270_TOKEN_SECRET")
    _write_course(root, "cs574", _CS574_YAML, "CS574_TOKEN_SECRET")
    return root


@pytest.fixture
def server(monkeypatch, courses_root: Path):
    """Import canvas_mcp.server with CANVAS_COURSES_ROOT pointed at the
    fake classes dir and COURSE_DIR defaulting to cs270. Stub out the
    Canvas HTTP layer so no test can ever hit the network.
    """
    monkeypatch.setenv("CANVAS_COURSES_ROOT", str(courses_root))
    monkeypatch.setenv("COURSE_DIR", str(courses_root / "cs270" / "canvas-data"))
    # Make sure no leftover Canvas env sticks between tests.
    for k in ("CANVAS_TOKEN", "CANVAS_HOST", "CANVAS_COURSE"):
        monkeypatch.delenv(k, raising=False)

    import importlib
    # Force a fresh import so the server reads our environment.
    sys.modules.pop("canvas_mcp.server", None)
    srv = importlib.import_module("canvas_mcp.server")

    # Replace the Canvas HTTP functions wherever server.py bound them
    # (they were imported `from _common import ...`, so patching _common
    # alone would not reach the server-module references).
    calls: list[dict] = []

    def fake_paginate(path, host=None, token=None):
        calls.append({
            "fn": "paginate", "path": path,
            "env_token": os.environ.get("CANVAS_TOKEN"),
            "env_host": os.environ.get("CANVAS_HOST"),
            "env_course": os.environ.get("CANVAS_COURSE"),
            "env_course_dir": os.environ.get("COURSE_DIR"),
        })
        # Return a shape that list_assignments can walk: one group with
        # one assignment whose name encodes the course id we saw.
        return [{
            "id": 1,
            "name": f"Group for course {os.environ.get('CANVAS_COURSE')}",
            "assignments": [{
                "id": 101,
                "name": f"Assignment for course {os.environ.get('CANVAS_COURSE')}",
                "points_possible": 10,
                "due_at": None,
                "published": True,
            }],
        }]

    def fake_api(method, path, body=None, host=None, token=None):
        calls.append({
            "fn": "api", "method": method, "path": path,
            "env_token": os.environ.get("CANVAS_TOKEN"),
            "env_course": os.environ.get("CANVAS_COURSE"),
            "env_course_dir": os.environ.get("COURSE_DIR"),
        })
        return {}, {}

    monkeypatch.setattr(srv, "paginate", fake_paginate)
    monkeypatch.setattr(srv, "api", fake_api)

    srv._TEST_CALLS = calls  # expose for assertions
    return srv
