#!/usr/bin/env python3
"""Canvas Course Toolkit — MCP server (stdio transport).

One FastMCP server drives every course under $CANVAS_COURSES_ROOT.
Course-scoped tools take a `course=` argument (see `_course_param`);
`list_courses` shows what can be passed. The full tool catalog is in
canvas_mcp/README.md.

Each destructive tool defaults to a dry-run and requires an explicit
`confirm=True` to actually commit. Each PII-bearing tool defaults to
aggregates and requires an explicit `include_names=True` to return
student-level detail.

Run:
    python3 canvas_mcp/server.py        # starts stdio transport

Claude Desktop and ChatGPT Desktop (Codex) configure this as an MCP server
by pointing at the above command. See README.md.
"""
from __future__ import annotations

import functools
import inspect
import io
import os
import subprocess
import sys
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, get_type_hints

import pydantic

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))

try:
    from mcp.server.mcpserver import MCPServer                  # mcp >= 2.0
except ModuleNotFoundError:  # pragma: no cover
    from mcp.server.fastmcp import FastMCP as MCPServer         # mcp 1.x

from _common import (  # noqa: E402
    load_env, api, paginate, active_student_ids, get_course_dir, set_course_dir,
    scan_yaml_placeholders, scan_page_placeholders, scan_text_placeholders,
    parse_class_time, resolve_class_time, CLASS_TIME_HELP, write_token,
    courses_root as _common_courses_root, shared_env_path, _token_in,
)

from ruamel.yaml import YAML  # noqa: E402

# ------------------------------------------------------------
# Paths — course directory is resolved per tool call from $COURSE_DIR
# (set at server startup via the Claude Desktop config) or falls back
# to the legacy course-info/ directory next to the toolkit.
# ------------------------------------------------------------
def _course_dir():
    return get_course_dir()


def _class_yaml():
    return _course_dir() / "class.yaml"


def _pages_out():
    return _course_dir() / "pages"


# Backward-compat aliases so existing references work transparently.
# These re-resolve on each call because they're class-attribute wrappers
# over Path objects that recompute via get_course_dir().
class _LazyPath:
    def __init__(self, resolver):
        self._resolver = resolver
    def __fspath__(self):
        return str(self._resolver())
    def __str__(self):
        return str(self._resolver())
    def __truediv__(self, other):
        return self._resolver() / other
    def exists(self):
        return self._resolver().exists()
    def read_text(self, **kw):
        return self._resolver().read_text(**kw)
    def write_text(self, text, **kw):
        return self._resolver().write_text(text, **kw)
    def relative_to(self, other):
        return self._resolver().relative_to(other)

COURSE_INFO = _LazyPath(_course_dir)
CLASS_YAML  = _LazyPath(_class_yaml)
PAGES_OUT   = _LazyPath(_pages_out)


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------
def _load_yaml() -> dict:
    yaml = YAML(typ="rt")
    return yaml.load(_class_yaml().read_text(encoding="utf-8"))


def _course_id() -> str:
    cfg = _load_yaml()
    return str(cfg["course"]["canvas"]["course_id"])


def _ensure_env():
    """Load CANVAS_HOST/TOKEN from .env (course id comes from class.yaml)."""
    load_env()


def _structural_pages(cfg) -> list[str]:
    """Output filenames of the structural pages (home, syllabus, …) that
    scripts/render.py renders for this course: `pages.structural` in
    class.yaml if set, else render.py's default (the CS 270 layout)."""
    import render  # scripts/ is on sys.path
    return list(render._effective_structural(cfg).values())


def _instructor_link_pages(cfg) -> list[str]:
    """Static pages holding the instructor's own links, limited to ones
    push_to_canvas.py knows how to push."""
    import push_to_canvas
    import render
    _, pages_map = push_to_canvas.files_to_push()
    return [f for f in render.instructor_link_pages(cfg) if f in pages_map]


def _parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _dump_yaml(doc) -> str:
    yaml = YAML(typ="rt")
    buf = io.StringIO()
    yaml.dump(doc, buf)
    return buf.getvalue()


def _yaml_write(mutator, confirm: bool, description: str) -> dict:
    """Shared diff-and-commit pattern for every class.yaml write tool.

    `mutator(doc)` modifies `doc` in place and returns a list of dicts
    describing the change: [{"path": "...", "old": ..., "new": ...}, ...].
    Empty list means no changes.

    When confirm=False, return the proposed diff without writing. When
    confirm=True, save class.yaml (preserving comments/formatting via
    ruamel.yaml round-trip).
    """
    yaml = YAML(typ="rt")
    doc = yaml.load(CLASS_YAML.read_text(encoding="utf-8"))
    changes = mutator(doc)
    if not changes:
        return {"mode": "no changes", "description": description, "changes": []}
    if not confirm:
        return {
            "mode":        "dry-run (set confirm=True to write class.yaml)",
            "description": description,
            "changes":     changes,
        }
    CLASS_YAML.write_text(_dump_yaml(doc), encoding="utf-8")
    return {
        "mode":        "written",
        "description": description,
        "changes":     changes,
        "message":     f"Wrote {len(changes)} change(s) to {CLASS_YAML}.",
    }


# ------------------------------------------------------------
# Course registry + per-call `course` parameter
#
# The live connector is launched with no COURSE_DIR, so every
# course-scoped tool must be called with `course=`. (If COURSE_DIR is
# set, calls without `course=` fall back to it — the old per-course
# connector mode.) The decorator below:
#   1. Looks the name up in the registry under $CANVAS_COURSES_ROOT
#      (defaults to the parent of the toolkit root — so with the
#      toolkit at ~/classes/canvas-course-toolkit, it scans ~/classes).
#   2. Snapshots os.environ, swaps COURSE_DIR, drops cached CANVAS_*
#      env vars so _common.load_env() re-reads the chosen course's
#      .env, calls the tool, and restores the snapshot in finally.
# This is how one MCP process can drive both CS 270 and CS 574.
# ------------------------------------------------------------
_COURSE_PARAM_DESC = (
    "Course to act on: a folder name under CANVAS_COURSES_ROOT (e.g. "
    "'cs574'), a loose spelling or course code ('CS 574'), a Canvas "
    "course id, or an absolute path to a course directory. Omit to use "
    "the server's own COURSE_DIR."
)

# These are re-read by _common.load_env() from <COURSE_DIR>/.env on each
# call. They have to be dropped before running a cross-course call,
# because load_env() uses os.environ.setdefault() for CANVAS_TOKEN —
# without the drop, the previous course's token would stick.
_COURSE_ENV_KEYS = ("CANVAS_TOKEN", "CANVAS_HOST", "CANVAS_COURSE")

# Every tool call (decorated with _course_param or _guarded) runs under
# this lock, because the env swap mutates process-wide os.environ and an
# undecorated tool running at the same time would otherwise see another
# course's COURSE_DIR / CANVAS_TOKEN. It's an RLock so a tool may call
# another wrapped tool from inside its own body without deadlocking.
# (onboard_after_canvas_import calls map_assignment_ids.fn and
# health_check.fn, the raw functions, which skip the wrapper entirely.)
_COURSE_LOCK = threading.RLock()


@dataclass(frozen=True)
class _CourseInfo:
    folder_name: str
    dir: Path
    canvas_host: str | None
    canvas_course_id: str | None
    course_code: str | None
    course_title: str | None
    has_token: bool


def _courses_root() -> Path:
    # $CANVAS_COURSES_ROOT, else the folder above a git checkout
    # (~/classes for ~/classes/canvas-course-toolkit), else ~/classes
    # for an installed copy. See _common.courses_root.
    return _common_courses_root()


def _course_info_from_dir(folder_name: str, course_dir: Path) -> _CourseInfo:
    host = course_id = code = title = None
    class_yaml = course_dir / "class.yaml"
    if class_yaml.is_file():
        try:
            yaml = YAML(typ="safe")
            doc = yaml.load(class_yaml.read_text(encoding="utf-8")) or {}
            course = doc.get("course") or {}
            canvas = course.get("canvas") or {}
            host = canvas.get("host")
            cid = canvas.get("course_id")
            course_id = str(cid) if cid is not None else None
            code = course.get("code")
            title = course.get("title")
        except Exception:
            pass
    return _CourseInfo(
        folder_name=folder_name,
        dir=course_dir,
        canvas_host=host,
        canvas_course_id=course_id,
        course_code=code,
        course_title=title,
        has_token=bool(_token_in(course_dir / ".env") or _token_in(shared_env_path())),
    )


def _scan_courses() -> dict[str, _CourseInfo]:
    """Return {folder_name: CourseInfo} for every course under
    CANVAS_COURSES_ROOT. A course is a subdir containing either
    canvas-data/class.yaml or class.yaml."""
    root = _courses_root()
    if not root.is_dir():
        return {}
    out: dict[str, _CourseInfo] = {}
    for sub in sorted(root.iterdir()):
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        for rel in (Path("canvas-data") / "class.yaml", Path("class.yaml")):
            candidate = sub / rel
            if candidate.is_file():
                out[sub.name] = _course_info_from_dir(sub.name, candidate.parent.resolve())
                break
    return out


def _norm(s: str) -> str:
    return "".join(c for c in s.lower() if not c.isspace())


def _resolve_course(course_arg: str) -> _CourseInfo:
    """Map a user-supplied course name/id/path to a CourseInfo.

    Raises RuntimeError with a helpful message when the name is
    unknown or ambiguous.
    """
    s = str(course_arg).strip()
    if not s:
        raise RuntimeError("Empty `course` argument.")

    # Absolute path → must contain a class.yaml.
    p = Path(s).expanduser()
    if p.is_absolute():
        if not p.is_dir():
            raise RuntimeError(f"Course path does not exist: {p}")
        resolved = p.resolve()
        # Prefer a known registry entry (so metadata is populated).
        for info in _scan_courses().values():
            if info.dir == resolved:
                return info
        if (resolved / "class.yaml").is_file():
            return _course_info_from_dir(resolved.name, resolved)
        raise RuntimeError(f"No class.yaml in {resolved}.")

    reg = _scan_courses()
    if not reg:
        raise RuntimeError(
            f"No courses found under {_courses_root()}. Expected one or more "
            f"<subdir>/canvas-data/class.yaml or <subdir>/class.yaml."
        )

    # Exact folder-name match wins.
    if s in reg:
        return reg[s]

    # Canvas course id match (string).
    cid_matches = [i for i in reg.values() if i.canvas_course_id == s]
    if len(cid_matches) == 1:
        return cid_matches[0]
    if len(cid_matches) > 1:
        names = sorted(i.folder_name for i in cid_matches)
        raise RuntimeError(f"Canvas course id {s!r} matches multiple courses: {names}.")

    # Loose spelling: compare whitespace-stripped lowercase against
    # folder_name and course_code.
    norm = _norm(s)
    loose = [
        i for i in reg.values()
        if _norm(i.folder_name) == norm
        or (i.course_code and _norm(i.course_code) == norm)
    ]
    if len(loose) == 1:
        return loose[0]
    if len(loose) > 1:
        names = sorted(i.folder_name for i in loose)
        raise RuntimeError(f"Course name {course_arg!r} is ambiguous: matches {names}.")

    raise RuntimeError(
        f"Unknown course {course_arg!r}. Available: {sorted(reg)}. "
        f"Pass a folder name, course code (e.g. 'CS 574'), Canvas course id, "
        f"or an absolute path."
    )


def _exit_message(e: SystemExit) -> str:
    return str(e.code) if e.code not in (None, 0) else "aborted (SystemExit)"


def _call_scoped(fn, args, kwargs, info: _CourseInfo | None):
    """Run `fn` under _COURSE_LOCK with os.environ snapshotted and
    restored. With `info`, swap COURSE_DIR to that course and drop the
    cached CANVAS_* vars first.

    _common.api() and load_env() report failures with sys.exit(), which
    is right for the CLI scripts but would end the server process (or at
    least skip every `except Exception`) here. Turn it into a
    RuntimeError so the agent gets an ordinary tool error back.
    """
    with _COURSE_LOCK:
        snapshot = dict(os.environ)
        try:
            if info is not None:
                os.environ["COURSE_DIR"] = str(info.dir)
                for k in _COURSE_ENV_KEYS:
                    os.environ.pop(k, None)
            return fn(*args, **kwargs)
        except SystemExit as e:
            raise RuntimeError(_exit_message(e)) from None
        finally:
            os.environ.clear()
            os.environ.update(snapshot)


def _select_course_by_id(course_id) -> None:
    """For the date tools, which take `course_id` instead of `course`:
    when the server has no COURSE_DIR, use the course directory with that
    Canvas id, so its token is found. _call_scoped restores the env."""
    if os.environ.get("COURSE_DIR"):
        return
    if course_id is None:
        raise RuntimeError("Pass course_id (the Canvas course id; list_courses shows it).")
    os.environ["COURSE_DIR"] = str(_resolve_course(str(course_id)).dir)
    for k in _COURSE_ENV_KEYS:
        os.environ.pop(k, None)


def _with_signature(wrapper, fn, extra_params=()):
    """Give `wrapper` the signature of `fn` (plus `extra_params`) with
    real types. server.py uses `from __future__ import annotations`, so
    raw annotations are strings, and FastMCP builds each tool's JSON
    schema from inspect.signature; resolve them via get_type_hints.
    """
    hints = get_type_hints(fn, include_extras=True)
    orig_sig = inspect.signature(fn)
    new_params = [p.replace(annotation=hints.get(p.name, p.annotation))
                  for p in orig_sig.parameters.values()]
    new_params.extend(extra_params)
    return_anno = hints.get("return", orig_sig.return_annotation)
    wrapper.__signature__ = orig_sig.replace(  # type: ignore[attr-defined]
        parameters=new_params, return_annotation=return_anno)
    wrapper.__annotations__ = {
        p.name: p.annotation for p in new_params
        if p.annotation is not inspect.Parameter.empty
    }
    if return_anno is not inspect.Parameter.empty:
        wrapper.__annotations__["return"] = return_anno
    # Convenience handle for in-process callers (e.g. onboard_after_canvas_import
    # calling map_assignment_ids from within its own body).
    wrapper.fn = fn  # type: ignore[attr-defined]
    return wrapper


def _course_param(fn):
    """Add a `course: str | None = None` kwarg to a tool.

    When `course` is given, resolve it, swap COURSE_DIR + drop cached
    CANVAS_* env vars for the body of the call, then restore. When
    omitted, fall back to the server's own COURSE_DIR (existing
    single-course connectors keep working); if COURSE_DIR is also
    unset, error with the list of known courses. Either way the call
    runs under _COURSE_LOCK and SystemExit becomes RuntimeError
    (see _call_scoped).
    """
    course_param = inspect.Parameter(
        "course",
        inspect.Parameter.KEYWORD_ONLY,
        default=None,
        annotation=Annotated[str | None, pydantic.Field(description=_COURSE_PARAM_DESC)],
    )

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        course_arg = kwargs.pop("course", None)
        if course_arg is None:
            if not os.environ.get("COURSE_DIR"):
                raise RuntimeError(
                    "No `course` argument and the server has no COURSE_DIR "
                    "set. Call `list_courses` to see available courses, then "
                    "pass course=<folder-name>."
                )
            return _call_scoped(fn, args, kwargs, None)
        return _call_scoped(fn, args, kwargs, _resolve_course(course_arg))

    return _with_signature(wrapper, fn, (course_param,))


def _guarded(fn):
    """For tools that are NOT course-scoped (no `course=`): same lock,
    env snapshot/restore and SystemExit → RuntimeError as _course_param,
    without the course swap. Put it directly under @mcp.tool(...)."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return _call_scoped(fn, args, kwargs, None)

    return _with_signature(wrapper, fn)


# ------------------------------------------------------------
# MCP server
# ------------------------------------------------------------
mcp = MCPServer(name="canvas-course-toolkit")


# ============================================================
# TOOL: list_courses
# ============================================================
@mcp.tool(description="List every course this server can drive. Scans "
                      "CANVAS_COURSES_ROOT (default: the parent of the "
                      "toolkit root) for directories containing "
                      "canvas-data/class.yaml or class.yaml. Each entry "
                      "names its folder, directory, course code, course "
                      "title, Canvas host and course id, whether a "
                      "CANVAS_TOKEN is on disk, and whether it is the "
                      "server's default (matches COURSE_DIR). Pass the "
                      "`folder` or `course_code` value as the `course` "
                      "argument on any other tool to act on that course.")
@_guarded
def list_courses() -> list:
    reg = _scan_courses()
    default = os.environ.get("COURSE_DIR")
    default_p = Path(default).expanduser().resolve() if default else None
    return [
        {
            "folder":           info.folder_name,
            "directory":        str(info.dir),
            "course_code":      info.course_code,
            "course_title":     info.course_title,
            "canvas_host":      info.canvas_host,
            "canvas_course_id": info.canvas_course_id,
            "has_token":        info.has_token,
            "is_default":       default_p is not None and info.dir == default_p,
        }
        for name, info in sorted(reg.items())
    ]


# ============================================================
# TOOL: read_class_yaml
# ============================================================
@mcp.tool(description="Return the full class.yaml of the current course as a nested dict. "
                      "This is the single source of truth for the course's static config: "
                      "title, instructor, grading, late policy, AI policy, labs, exams, "
                      "Discord invite, assignment-id mappings, and institutional "
                      "boilerplate. Read this first in any conversation that will "
                      "modify the course or render pages.")
@_course_param
def read_class_yaml() -> dict:
    cfg = _load_yaml()
    # Convert ruamel's CommentedMap to plain dict for JSON serialisation.
    import json
    return json.loads(json.dumps(cfg, default=str))


# ============================================================
# TOOL: render_pages
# ============================================================
@mcp.tool(description="Regenerate <course>/pages/ from class.yaml + templates + "
                      "pages-src. Returns the list of files produced and their sizes. "
                      "Does not touch Canvas. Safe to run anytime; idempotent.")
@_course_param
def render_pages(only: str | None = None) -> dict:
    cmd = [sys.executable, str(ROOT / "scripts" / "render.py")]
    if only:
        cmd += ["--only", only]
    # subprocess inherits os.environ, which the _course_param wrapper has
    # already pointed at the chosen course's COURSE_DIR.
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    return {
        "exit_code": result.returncode,
        "stdout":    result.stdout,
        "stderr":    result.stderr,
    }


# ============================================================
# TOOL: push_pages   (destructive — confirm required)
# ============================================================
@mcp.tool(description="Push the rendered pages in <course>/pages/ to Canvas. "
                      "DESTRUCTIVE — overwrites whatever is live on Canvas for each "
                      "page's slug. By default this is a DRY RUN that shows what "
                      "would change. Set confirm=True to actually push. "
                      "`publish=True` publishes each page after upload; otherwise "
                      "leaves each page's publish state as-is. `only` limits to one "
                      "filename (e.g. canvas-ml-homepage.html). REFUSES to push, "
                      "even with confirm=True, while any of those pages contains "
                      "REPLACE_ME or a link to course/assignment 0; there is no "
                      "override. Fill in class.yaml and render_pages first.")
@_course_param
def push_pages(
    confirm: bool = False,
    publish: bool = False,
    only: str | None = None,
) -> dict:
    import push_to_canvas  # scripts/ is on sys.path
    files, _ = push_to_canvas.files_to_push(only)
    hits = scan_page_placeholders(_pages_out(), files)
    if hits:
        return {
            "confirmed":    confirm,
            "mode":         "BLOCKED — nothing was pushed",
            "message":      "Students would see these placeholders. Ask the instructor "
                            "for the real values, set them in class.yaml, run "
                            "render_pages, then push again.",
            "placeholders": hits,
        }
    cmd = [sys.executable, str(ROOT / "scripts" / "push_to_canvas.py")]
    if not confirm:
        cmd.append("--dry-run")
    if publish:
        cmd.append("--publish")
    if only:
        cmd += ["--only", only]
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    return {
        "confirmed": confirm,
        "mode":      "live push" if confirm else "dry-run (set confirm=True to push)",
        "exit_code": result.returncode,
        "stdout":    result.stdout,
        "stderr":    result.stderr,
    }


# ============================================================
# TOOL: set_course_home
# ============================================================
@mcp.tool(description="Publish a rendered page, mark it as the Canvas Pages "
                      "Front Page, and set the course's default view to show "
                      "that front page as the home tab. Three-in-one end-of-"
                      "setup operation. Pass the filename as it appears in "
                      "the pages/ dir (e.g. 'canvas-nlp-homepage.html'); the "
                      "tool looks up its slug via class.yaml's "
                      "pages.canvas_slugs. Dry-run by default; confirm=True "
                      "applies.")
@_course_param
def set_course_home(filename: str, confirm: bool = False) -> dict:
    _ensure_env()
    cfg = _load_yaml()
    cid = str(cfg["course"]["canvas"]["course_id"])

    slugs = ((cfg.get("pages") or {}).get("canvas_slugs") or {})
    entry = slugs.get(filename)
    if not entry:
        return {
            "mode":    "error",
            "message": (
                f"{filename!r} has no entry in pages.canvas_slugs. "
                f"Add it with: canvas_slugs: {{ {filename}: ['Title', 'slug'] }}"
            ),
            "known":   list(slugs.keys()),
        }
    title, slug = entry[0], entry[1]

    # Read current state so the dry-run preview is honest.
    page_info, _ = api("GET", f"/courses/{cid}/pages/{slug}")
    hits = scan_text_placeholders(page_info.get("body"), filename)
    if hits:
        return {
            "mode":         "BLOCKED — nothing was changed",
            "message":      "The page on Canvas still has placeholders students would "
                            "see. Fix class.yaml, render_pages and push_pages first.",
            "placeholders": hits,
        }
    course_info, _ = api("GET", f"/courses/{cid}?include[]=default_view")
    before = {
        "page_published":  page_info.get("published"),
        "page_front_page": page_info.get("front_page"),
        "default_view":    course_info.get("default_view"),
    }
    after = {
        "page_published":  True,
        "page_front_page": True,
        "default_view":    "wiki",
    }
    changes = {k: {"old": before[k], "new": after[k]} for k in before if before[k] != after[k]}

    if not changes:
        return {
            "mode":     "no-op",
            "message":  f"{filename!r} is already published, the front page, and the course home.",
            "page_url": page_info.get("html_url"),
            "state":    before,
        }

    if not confirm:
        return {
            "mode":     "dry-run (set confirm=True to apply)",
            "page_url": page_info.get("html_url"),
            "filename": filename,
            "slug":     slug,
            "title":    title,
            "changes":  changes,
        }

    # Apply: single PUT on the page handles publish + front_page; a
    # second PUT on the course sets default_view=wiki.
    r1, _ = api("PUT", f"/courses/{cid}/pages/{slug}",
                body={"wiki_page": {"published": True, "front_page": True}})
    r2, _ = api("PUT", f"/courses/{cid}",
                body={"course": {"default_view": "wiki"}})
    return {
        "mode":     "applied",
        "page_url": r1.get("html_url"),
        "changes":  changes,
        "result": {
            "page_published":  r1.get("published"),
            "page_front_page": r1.get("front_page"),
            "default_view":    r2.get("default_view"),
        },
    }


# ============================================================
# TOOL: list_assignments
# ============================================================
@mcp.tool(description="List every assignment in the course, with Canvas id, "
                      "assignment-group name, points possible, due date, and "
                      "publish state. Use this to look up ids for other tools "
                      "or to verify what's on Canvas vs. class.yaml.")
@_course_param
def list_assignments(unpublished_only: bool = False) -> list:
    _ensure_env()
    cid = _course_id()
    groups = paginate(f"/courses/{cid}/assignment_groups?include[]=assignments&per_page=50")
    out = []
    for g in groups:
        for a in g.get("assignments", []):
            if unpublished_only and a.get("published"):
                continue
            out.append({
                "id":              a["id"],
                "name":            a["name"],
                "group":           g["name"],
                "points_possible": a.get("points_possible"),
                "due_at":          a.get("due_at"),
                "published":       a.get("published"),
            })
    return out


# ============================================================
# TOOL: list_assignment_groups
# ============================================================
@mcp.tool(description="List assignment groups with their group weight, "
                      "assignment count, and total points possible. Useful "
                      "for auditing that class.yaml's grading breakdown "
                      "matches what Canvas has.")
@_course_param
def list_assignment_groups() -> list:
    _ensure_env()
    cid = _course_id()
    groups = paginate(f"/courses/{cid}/assignment_groups?include[]=assignments&per_page=50")
    return [
        {
            "id":                g["id"],
            "name":              g["name"],
            "group_weight":      g.get("group_weight"),
            "assignment_count":  len(g.get("assignments", [])),
            "total_points":      sum((a.get("points_possible") or 0) for a in g.get("assignments", [])),
        }
        for g in groups
    ]


# ============================================================
# TOOL: fetch_page
# ============================================================
@mcp.tool(description="Fetch the current live body of a Canvas page or the "
                      "Syllabus. Pass the page's slug (e.g. 'course-home', "
                      "'exam-study-guides') or 'syllabus' for the syllabus tab. "
                      "Returns the HTML as stored on Canvas RIGHT NOW — which "
                      "may differ from what's in <course>/pages/ if someone "
                      "edited the page in Canvas's Rich Content Editor.")
@_course_param
def fetch_page(slug: str) -> dict:
    _ensure_env()
    cid = _course_id()
    if slug == "syllabus":
        body, _ = api("GET", f"/courses/{cid}?include[]=syllabus_body")
        return {"slug": "syllabus", "title": "Syllabus", "body": body.get("syllabus_body", "") or ""}
    body, _ = api("GET", f"/courses/{cid}/pages/{slug}")
    return {"slug": body.get("url"), "title": body.get("title"), "body": body.get("body", "") or ""}


# ============================================================
# TOOL: at_risk_report   (PII — names are opt-in)
# ============================================================
@mcp.tool(description="Flag students struggling on four dimensions: overall "
                      "course grade, labs group %, zybooks group %, and in-class "
                      "quiz attendance (fraction of past-due quizzes submitted). "
                      "By DEFAULT returns aggregate counts only — no student "
                      "names. Set include_names=True to also return per-student "
                      "detail (PII — keep local, do not paste into untrusted "
                      "chats). Thresholds are percentages below which a student "
                      "is flagged on that dimension.")
@_course_param
def at_risk_report(
    overall_threshold: float = 70.0,
    lab_threshold: float = 70.0,
    zybooks_threshold: float = 70.0,
    quiz_attendance_threshold: float = 50.0,
    labs_group: str = "Labs",
    zybooks_group: str = "Zybooks",
    quiz_group: str = "Quiz",
    include_names: bool = False,
) -> dict:
    _ensure_env()
    cid = _course_id()

    # 1. Active student enrollments + current grade.
    enrollments = paginate(
        f"/courses/{cid}/enrollments"
        f"?type[]=StudentEnrollment&state[]=active"
        f"&include[]=user&include[]=grades&per_page=100"
    )
    students = {}
    for e in enrollments:
        uid = e["user_id"]
        if uid in students:
            continue
        u = e.get("user") or {}
        students[uid] = {
            "user_id":       uid,
            "name":          u.get("sortable_name") or u.get("name") or f"user_id={uid}",
            "current_score": (e.get("grades") or {}).get("current_score"),
        }

    # 2. Groups.
    groups = paginate(f"/courses/{cid}/assignment_groups?include[]=assignments&per_page=50")
    def find_group(n):
        for g in groups:
            if g["name"].strip().lower() == n.strip().lower():
                return g
        return None
    labs_g = find_group(labs_group)
    zy_g   = find_group(zybooks_group)
    quiz_g = find_group(quiz_group)
    missing = []
    for label, g, n in [("labs", labs_g, labs_group),
                        ("zybooks", zy_g, zybooks_group),
                        ("quiz", quiz_g, quiz_group)]:
        if g is None:
            missing.append(f"{label} group {n!r}")
    if missing:
        return {
            "error": f"Assignment groups not found: {', '.join(missing)}. "
                     f"Groups present: {[gg['name'] for gg in groups]}"
        }

    now = datetime.now(timezone.utc)
    def past_due(group):
        return [
            a for a in group.get("assignments", [])
            if a.get("published") and (_parse_iso(a.get("due_at")) is None or _parse_iso(a.get("due_at")) <= now)
        ]
    labs_due = past_due(labs_g)
    zy_due   = past_due(zy_g)
    quiz_due = past_due(quiz_g)

    # 3. Aggregate per student.
    stats = {uid: {"labs_score": 0.0, "labs_poss": 0.0,
                   "zy_score":   0.0, "zy_poss":   0.0,
                   "quiz_taken": 0}
             for uid in students}
    def collect(assns, score_k, poss_k, taken_k=None):
        for a in assns:
            pp = a.get("points_possible") or 0
            if pp <= 0 and taken_k is None:
                continue
            subs = paginate(f"/courses/{cid}/assignments/{a['id']}/submissions?per_page=100")
            for s in subs:
                uid = s["user_id"]
                if uid not in stats:
                    continue
                score, submitted = s.get("score"), s.get("submitted_at")
                if score_k:
                    if score is not None:
                        stats[uid][score_k] += score
                        stats[uid][poss_k]  += pp
                    elif not submitted:
                        stats[uid][poss_k]  += pp
                if taken_k and _took_quiz(s):
                    stats[uid][taken_k] += 1
    collect(labs_due, "labs_score", "labs_poss")
    collect(zy_due,   "zy_score",   "zy_poss")
    collect(quiz_due, "", "", taken_k="quiz_taken")

    n_quiz_due = len(quiz_due)

    # 4. Classify.
    for uid, st in stats.items():
        s = students[uid]
        s["labs_pct"]   = (st["labs_score"] / st["labs_poss"] * 100) if st["labs_poss"] else None
        s["zy_pct"]     = (st["zy_score"]   / st["zy_poss"]   * 100) if st["zy_poss"]   else None
        s["quiz_taken"] = st["quiz_taken"]
        s["quiz_pct"]   = (st["quiz_taken"] / n_quiz_due * 100) if n_quiz_due else None
        flags = []
        if s["current_score"] is not None and s["current_score"] < overall_threshold:
            flags.append("OVERALL")
        if s["labs_pct"] is not None and s["labs_pct"] < lab_threshold:
            flags.append("LABS")
        if s["zy_pct"] is not None and s["zy_pct"] < zybooks_threshold:
            flags.append("ZYBOOKS")
        if s["quiz_pct"] is not None and s["quiz_pct"] < quiz_attendance_threshold:
            flags.append("QUIZZES")
        s["flags"] = flags

    counts = defaultdict(int)
    for s in students.values():
        for f in s["flags"]:
            counts[f] += 1
        if len(s["flags"]) >= 2:
            counts["MULTI"] += 1

    summary = {
        "active_students":     len(students),
        "past_due_labs":       len(labs_due),
        "past_due_zybooks":    len(zy_due),
        "past_due_quizzes":    len(quiz_due),
        "quiz_attempt_rule":   ATTEMPT_RULE,
        "thresholds": {
            "overall":          overall_threshold,
            "labs":             lab_threshold,
            "zybooks":          zybooks_threshold,
            "quiz_attendance":  quiz_attendance_threshold,
        },
        "flag_counts": {
            "OVERALL": counts["OVERALL"],
            "LABS":    counts["LABS"],
            "ZYBOOKS": counts["ZYBOOKS"],
            "QUIZZES": counts["QUIZZES"],
            "MULTI":   counts["MULTI"],
        },
    }
    if not include_names:
        return {"summary": summary, "names_included": False}

    # Opt-in detail.
    def details_for(flag):
        return [
            {"name": s["name"], "user_id": s["user_id"],
             "overall": round(s["current_score"], 1) if s["current_score"] is not None else None,
             "labs_pct": round(s["labs_pct"], 1) if s["labs_pct"] is not None else None,
             "zybooks_pct": round(s["zy_pct"], 1) if s["zy_pct"] is not None else None,
             "quiz_attended": s["quiz_taken"], "quiz_total": n_quiz_due}
            for s in students.values() if flag in s["flags"]
        ]
    return {
        "summary":        summary,
        "names_included": True,
        "overall":  details_for("OVERALL"),
        "labs":     details_for("LABS"),
        "zybooks":  details_for("ZYBOOKS"),
        "quizzes":  details_for("QUIZZES"),
        "multi":    [
            {"name": s["name"], "user_id": s["user_id"], "flags": s["flags"]}
            for s in students.values() if len(s["flags"]) >= 2
        ],
    }


# ============================================================
# TOOL: upload_testing_center_scores   (Canvas grades — confirm required; PII opt-in)
# ============================================================
def _tc_norm_id(s) -> str:
    return (s or "").strip().lower()


def _tc_digits(s) -> str:
    import re
    return re.sub(r"\D+", "", s or "")


def _tc_name_tokens(s) -> frozenset:
    import re
    return frozenset(t for t in re.split(r"[^a-z0-9']+", (s or "").lower().replace(".", "")) if t)


def _tc_names_fit(a: frozenset, b: frozenset) -> bool:
    """Loose name match: every word of the shorter name is in the longer
    one (a one-letter word may stand for a middle name), and at least two
    whole words agree. 'Hopper, Grace B' fits 'Grace Brewster Hopper'."""
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short & long_) < 2:
        return False
    return all(t in long_ or (len(t) == 1 and any(w.startswith(t) for w in long_))
               for t in short)


def _tc_number(raw: str) -> float | None:
    try:
        return float((raw or "").strip().rstrip("%").strip())
    except ValueError:
        return None


def _tc_resolve_path(csv_path: str) -> Path:
    """The exact file asked for, or an error naming it and suggesting
    look-alikes in the same folder. Never substitutes another file."""
    import difflib
    path = Path(csv_path).expanduser()
    if not path.is_absolute():
        path = _course_dir() / path
    if path.is_file():
        return path
    folder = path.parent
    if not folder.is_dir():
        raise RuntimeError(f"No file at {path}: the folder {folder} does not exist.")
    files = sorted(p.name for p in folder.iterdir()
                   if p.is_file() and p.suffix.lower() in (".csv", ".txt"))
    close = difflib.get_close_matches(path.name, files, n=5, cutoff=0.3)
    stem = path.stem.lower()
    close += [f for f in files if f not in close
              and any(w and w in f.lower() for w in stem.replace("-", " ").replace("_", " ").split()
                      if len(w) >= 4)][: max(0, 5 - len(close))]
    msg = f"No file at {path}."
    if close:
        msg += (" Similar files in that folder: " + ", ".join(close)
                + ". Ask the instructor which one they mean; none was used.")
    elif files:
        msg += f" That folder has {len(files)} CSV file(s), none with a similar name."
    else:
        msg += " That folder has no CSV files."
    raise RuntimeError(msg)


def _tc_read_csv(path: Path, score_column: str | None) -> dict:
    """Parse a BYU Testing Center score report:
    Name,BYU ID,Net ID,Section #,<Exam> - Score (<pts>),Percent,Elapsed Time (mins)
    """
    import csv
    import re
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        raise RuntimeError(f"{path} is empty.")
    headers = [h.strip() for h in rows[0]]
    low = [h.lower() for h in headers]

    def col(*names):
        for n in names:
            if n in low:
                return low.index(n)
        return None

    name_i = col("name", "student", "student name")
    byu_i = col("byu id", "byuid", "id")
    net_i = col("net id", "netid")
    pct_i = next((i for i, h in enumerate(low) if h in ("percent", "percentage", "%")
                  or h.startswith("percent")), None)
    detected = [headers[i] for i, h in enumerate(low) if re.search(r"\bscore\b", h)]
    if score_column:
        cands = [i for i, h in enumerate(low) if h == score_column.lower()] or \
                [i for i, h in enumerate(low) if score_column.lower() in h]
        if len(cands) != 1:
            raise RuntimeError(
                f"score_column={score_column!r} matches {len(cands)} columns. "
                f"Headers: {headers}")
    else:
        cands = [i for i, h in enumerate(low) if re.search(r"\bscore\b", h)]
        if len(cands) != 1:
            raise RuntimeError(
                f"Found {len(cands)} score columns ({detected or 'none'}). Ask the "
                f"instructor which to use and pass score_column=<header>. Headers: {headers}")
    score_i = cands[0]
    if net_i is None and byu_i is None and name_i is None:
        raise RuntimeError(f"No Name, BYU ID or Net ID column. Headers: {headers}")

    score_header = headers[score_i]
    m = re.search(r"\(\s*([\d.]+)\s*\)\s*$", score_header)
    header_points = float(m.group(1)) if m else None

    def cell(row, i):
        return row[i].strip() if i is not None and i < len(row) else ""

    students, blank, bad, data_rows = [], 0, [], 0
    for line_no, row in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in row):
            continue
        data_rows += 1
        raw = cell(row, score_i)
        rec = {"line": line_no, "name": cell(row, name_i),
               "byu_id": _tc_digits(cell(row, byu_i)), "net_id": _tc_norm_id(cell(row, net_i)),
               "percent": _tc_number(cell(row, pct_i)) if pct_i is not None else None}
        if not raw:
            blank += 1
            continue
        score = _tc_number(raw)
        if score is None or score < 0:
            bad.append({**rec, "raw_score": raw})
            continue
        rec["score"] = score
        students.append(rec)
    return {"headers": headers, "score_header": score_header,
            "score_columns_detected": detected,
            "percent_header": headers[pct_i] if pct_i is not None else None,
            "header_points": header_points, "students": students, "data_rows": data_rows,
            "blank_scores": blank, "bad_scores": bad}


def _tc_check_percent(tc: dict, pts) -> dict:
    """Compare the score column with Percent and say what the scores are."""
    pairs = [(s["score"], s["percent"]) for s in tc["students"] if s["percent"] is not None]
    hp = tc["header_points"]
    out = {"header_points": hp, "percent_column": tc["percent_header"],
           "rows_compared": len(pairs)}
    notes = []
    if hp is not None and hp <= 0:
        notes.append(f"The score header says the exam is out of {hp:g}, which is not "
                     "a real point value (the Testing Center often writes 0).")
    elif hp is not None and pts and hp != float(pts):
        notes.append(f"The score header says out of {hp:g}; the Canvas assignment "
                     f"is out of {float(pts):g}.")
    if not pairs:
        out["finding"] = "no Percent column to compare" if not tc["percent_header"] \
            else "no rows with both a score and a percent"
        out["notes"] = notes
        return out
    eq = sum(1 for s, p in pairs if abs(s - p) < 0.01)
    pts_f = float(pts) if pts else None
    as_pts = sum(1 for s, p in pairs if pts_f and abs(s / pts_f * 100 - p) < 0.01)
    as_hdr = sum(1 for s, p in pairs if hp and hp > 0 and abs(s / hp * 100 - p) < 0.01)
    n = len(pairs)
    out.update({"score_equals_percent": eq, "consistent_with_assignment_points": as_pts})
    if pts_f == 100 and eq == n:
        out["finding"] = "consistent"
        notes.append(f"Score equals Percent in all {n} rows, and the assignment is out "
                     "of 100, so percentages map directly to points.")
    elif eq == n and pts_f:
        out["finding"] = "scores are percentages"
        notes.append(f"Score equals Percent in all {n} rows, so the scores look like "
                     f"percentages, but the assignment is out of {pts_f:g}. Posting "
                     f"them as-is would give e.g. 90 out of {pts_f:g}. Check with the "
                     "instructor before posting.")
    elif as_pts == n:
        out["finding"] = "consistent"
        notes.append(f"In all {n} rows Score / {pts_f:g} matches Percent, so the scores "
                     f"are points out of the assignment's {pts_f:g}.")
    elif as_hdr == n:
        out["finding"] = "exam out of different points"
        notes.append(f"Scores are out of {hp:g} (they match Percent that way), not the "
                     f"assignment's {pts_f:g}. Check with the instructor before posting.")
    else:
        out["finding"] = "mismatch"
        notes.append(f"Score and Percent disagree in {n - max(eq, as_pts)} of {n} rows; "
                     "check that the right score column was picked.")
    out["notes"] = notes
    return out


def _tc_pick_assignment(cid: str, assignment: str) -> tuple[dict | None, dict]:
    """Resolve the instructor's assignment name or id. Returns
    (assignment, info); assignment is None when the instructor must choose."""
    import difflib
    assns = paginate(f"/courses/{cid}/assignments?per_page=100")

    def brief(a):
        return {"id": a["id"], "name": a["name"],
                "points_possible": a.get("points_possible"), "published": a.get("published")}

    want = str(assignment).strip()
    if want.isdigit():
        for a in assns:
            if a["id"] == int(want):
                return a, {"matched": "by id"}
        return None, {"reason": f"No assignment with id {want} in this course.",
                      "candidates": []}
    exact = [a for a in assns if a["name"].strip().lower() == want.lower()]
    sub = [a for a in assns if want.lower() in a["name"].lower()]
    if len(exact) == 1:
        others = [a["name"] for a in sub if a is not exact[0]]
        info = {"matched": "exact name"}
        if others:
            info["also_contains_the_name"] = others
        return exact[0], info
    if len(sub) == 1:
        return sub[0], {"matched": f"the only assignment whose name contains {want!r}"}
    if sub:
        return None, {"reason": f"{len(sub)} assignments match {want!r}.",
                      "candidates": [brief(a) for a in sub]}
    names = {a["name"]: a for a in assns}
    close = difflib.get_close_matches(want, list(names), n=8, cutoff=0.3)
    return None, {"reason": f"No assignment matches {want!r}.",
                  "candidates": [brief(names[n]) for n in close]}


def _tc_match(tc_students: list, roster: list) -> tuple[list, list]:
    """Match each Testing Center row to a roster student: Net ID, then
    BYU ID, then a name match that is unique on both sides."""
    by_net = {r["login_id"]: r for r in roster if r["login_id"]}
    by_byu = {r["sis_id"]: r for r in roster if r["sis_id"]}
    matched, unmatched = [], []
    pending = []
    for s in tc_students:
        r = by_net.get(s["net_id"]) if s["net_id"] else None
        how = "net_id"
        if r is None and s["byu_id"]:
            r, how = by_byu.get(s["byu_id"]), "byu_id"
        if r is None:
            pending.append(s)
        else:
            matched.append({**s, "student": r, "matched_by": how})

    taken = {m["student"]["user_id"] for m in matched}
    free = [r for r in roster if r["user_id"] not in taken]
    for s in pending:
        toks = _tc_name_tokens(s["name"])
        hits = []
        if len(toks) >= 2:
            hits = [r for r in free if toks in (r["tokens"], r["sort_tokens"])]
            if not hits:
                hits = [r for r in free if _tc_names_fit(toks, r["tokens"])]
        if len(hits) == 1:
            # The name must also not fit any other Testing Center row.
            rivals = [o for o in pending if o is not s and _tc_name_tokens(o["name"]) == toks]
            if not rivals:
                matched.append({**s, "student": hits[0], "matched_by": "name"})
                free.remove(hits[0])
                continue
        unmatched.append({**s, "reason": "no roster match" if not hits else "name is ambiguous"})
    return matched, unmatched


def _fmt_score(x: float) -> str:
    return f"{x:g}"


def _post_grade_data(cid: str, aid, grade_data: dict) -> tuple[str | None, dict]:
    """POST grade_data to one assignment's update_grades and wait (up to
    about two minutes) for Canvas's progress job. Returns (state, progress)."""
    import time
    prog, _ = api("POST", f"/courses/{cid}/assignments/{aid}/submissions/update_grades",
                  body={"grade_data": grade_data})
    state = (prog or {}).get("workflow_state")
    url = (prog or {}).get("url")
    for _ in range(60):
        if state in ("completed", "failed") or not url:
            break
        time.sleep(2)
        p, _ = api("GET", url)
        state = (p or {}).get("workflow_state")
        prog = p or prog
    return state, prog or {}


@mcp.tool(description="Post scores from a BYU Testing Center score report "
                      "(CSV with Name, BYU ID, Net ID, Section #, '<Exam> - "
                      "Score (<pts>)', Percent, Elapsed Time) to a Canvas "
                      "assignment's gradebook. BEFORE CALLING, ask the "
                      "instructor which Canvas assignment the scores go into "
                      "and pass their answer as `assignment` (name or id). "
                      "Never guess it from the file name or the score "
                      "header: they often differ from the Canvas name. If "
                      "the name matches several assignments the tool returns "
                      "mode='choose assignment' with candidate names, ids and "
                      "points; show them and ask. `csv_path` is the exact "
                      "path the instructor gave (~ allowed; relative paths "
                      "are read from the course folder); a missing file "
                      "errors with similar names in that folder, never a "
                      "substitute. Students match by Net ID, then BYU ID, "
                      "then a unique name. DRY-RUN by default: shows the "
                      "file, assignment and score column chosen, a Score vs "
                      "Percent check, row and match counts, roster students "
                      "with no score, invalid, over-limit and duplicate "
                      "scores, existing-grade handling and a score summary. "
                      "Show it to the instructor. Existing different grades "
                      "are left alone unless overwrite=True. Post only with "
                      "confirm=True after the instructor approves. Names "
                      "and per-student rows are PII: only with "
                      "include_names=True.")
@_course_param
def upload_testing_center_scores(
    csv_path: str,
    assignment: str,
    score_column: str | None = None,
    overwrite: bool = False,
    include_names: bool = False,
    confirm: bool = False,
) -> dict:
    import statistics
    import time
    _ensure_env()
    cid = _course_id()

    if not str(assignment or "").strip():
        return {"mode": "choose assignment",
                "reason": "No assignment given. Ask the instructor which Canvas "
                          "assignment these scores go into.",
                "candidates": []}
    path = _tc_resolve_path(csv_path)
    tc = _tc_read_csv(path, score_column)
    assn, pick = _tc_pick_assignment(cid, assignment)
    if assn is None:
        return {"mode": "choose assignment", "file": str(path), **pick,
                "note": "Nothing was previewed or posted. Show the candidates and "
                        "ask the instructor to pick one; pass its id as assignment."}
    aid = assn["id"]
    pts = assn.get("points_possible")

    enrollments = paginate(
        f"/courses/{cid}/enrollments?type[]=StudentEnrollment&state[]=active"
        f"&include[]=user&per_page=100")
    roster, seen = [], set()
    for e in enrollments:
        uid = e["user_id"]
        if uid in seen:
            continue
        seen.add(uid)
        u = e.get("user") or {}
        roster.append({
            "user_id": uid,
            "name": u.get("name") or "",
            "sortable_name": u.get("sortable_name") or "",
            "login_id": _tc_norm_id(u.get("login_id")),
            "sis_id": _tc_digits(u.get("sis_user_id")),
            "tokens": _tc_name_tokens(u.get("name")),
            "sort_tokens": _tc_name_tokens(u.get("sortable_name")),
        })

    matched, unmatched = _tc_match(tc["students"], roster)

    # One Canvas student hit by several rows: post once if the scores
    # agree, otherwise post none of them.
    by_uid = defaultdict(list)
    for m in matched:
        by_uid[m["student"]["user_id"]].append(m)
    conflicts, same_dups = [], []
    for uid, ms in list(by_uid.items()):
        if len(ms) > 1:
            if len({m["score"] for m in ms}) > 1:
                conflicts.extend(ms)
                del by_uid[uid]
            else:
                same_dups.extend(ms[1:])
    final = {uid: ms[0] for uid, ms in by_uid.items()}

    subs = paginate(f"/courses/{cid}/assignments/{aid}/submissions?per_page=100")
    current = {s["user_id"]: s.get("score") for s in subs}

    to_post, unchanged, kept = [], [], []
    for uid, m in final.items():
        old = current.get(uid)
        if old is not None and float(old) == m["score"]:
            unchanged.append(m)
        elif old is not None and not overwrite:
            kept.append({**m, "current": old})
        else:
            to_post.append({**m, "current": old})
    replacing = [p for p in to_post if p["current"] is not None]

    over_max = [m for m in final.values() if pts and m["score"] > float(pts)]
    conflict_uids = {c["student"]["user_id"] for c in conflicts}
    roster_without = [r for r in roster
                      if r["user_id"] not in final and r["user_id"] not in conflict_uids]

    def who(m, extra=()):
        out = {"name": m["name"], "net_id": m["net_id"], "score": m.get("score")}
        if "student" in m:
            out["canvas_name"] = m["student"]["sortable_name"] or m["student"]["name"]
            out["matched_by"] = m["matched_by"]
        for k in extra:
            if k in m:
                out[k] = m[k]
        return out

    scores = sorted(m["score"] for m in final.values())
    pct_check = _tc_check_percent(tc, pts)
    summary = {
        "file":        str(path),
        "assignment":  {"id": aid, "name": assn["name"], "points_possible": pts,
                        "published": assn.get("published"), "you_asked_for": str(assignment),
                        **pick},
        "score_column": {"used": tc["score_header"],
                         "detected": tc["score_columns_detected"],
                         "chosen_by": "score_column argument" if score_column
                                      else "the only column named Score"},
        "score_check": pct_check,
        "rows": {
            "in_file":           tc["data_rows"],
            "with_score":        len(tc["students"]),
            "blank_score":       tc["blank_scores"],
            "invalid_score":     len(tc["bad_scores"]),
        },
        "matching": {
            "matched":           len(matched),
            "by":                {k: sum(1 for m in matched if m["matched_by"] == k)
                                  for k in ("net_id", "byu_id", "name")},
            "unmatched_rows":    len(unmatched),
            "duplicate_rows_same_score": len(same_dups),
            "duplicate_rows_conflicting": len(conflicts),
            "roster_students":   len(roster),
            "roster_students_without_score": len(roster_without),
        },
        "existing_grades": {
            "mode":              "overwrite" if overwrite else "keep different existing grades",
            "blank_now_will_post": len(to_post) - len(replacing),
            "will_replace":      len(replacing),
            "already_same":      len(unchanged),
            "kept_different":    len(kept),
        },
        "above_points_possible": len(over_max),
        "would_post":        len(to_post),
        "score_summary": ({
            "n": len(scores), "min": scores[0], "max": scores[-1],
            "mean": round(statistics.mean(scores), 2),
            "median": statistics.median(scores),
            "mean_percent": round(statistics.mean(scores) / float(pts) * 100, 1) if pts else None,
        } if scores else None),
    }
    warnings = list(pct_check.get("notes", [])) if pct_check.get("finding") != "consistent" \
        else []
    if pick.get("also_contains_the_name"):
        warnings.append(f"Used the exact name {assn['name']!r}; these also contain it: "
                        f"{pick['also_contains_the_name']}.")
    if over_max:
        warnings.append(f"{len(over_max)} score(s) exceed the assignment's "
                        f"{float(pts):g} points possible.")
    if kept:
        warnings.append(f"{len(kept)} student(s) already have a different grade and "
                        "will be left alone; pass overwrite=True to replace them.")
    if unmatched or tc["bad_scores"] or conflicts:
        warnings.append("Some rows will not be posted; "
                        + ("see details." if include_names
                           else "pass include_names=True to see who."))
    if not assn.get("published"):
        warnings.append("The assignment is unpublished; Canvas may refuse grades for it.")
    summary["warnings"] = warnings

    if include_names:
        summary["details"] = {
            "unmatched":           [who(u, ("reason", "byu_id", "line")) for u in unmatched],
            "invalid_scores":      [{"name": b["name"], "net_id": b["net_id"],
                                     "raw_score": b["raw_score"], "line": b["line"]}
                                    for b in tc["bad_scores"]],
            "duplicates_conflicting": [who(c, ("line",)) for c in conflicts],
            "duplicates_same_score": [who(c, ("line",)) for c in same_dups],
            "matched_by_name":     [who(m) for m in matched if m["matched_by"] == "name"],
            "kept_different":      [who(k, ("current",)) for k in kept],
            "above_points_possible": [who(m) for m in over_max],
            "roster_without_score": [r["sortable_name"] or r["name"] for r in roster_without],
            "would_post":          [who(p, ("current",)) for p in to_post],
        }

    skipped = {
        "already_same":       len(unchanged),
        "kept_different":     len(kept),
        "unmatched_rows":     len(unmatched),
        "invalid_score_rows": len(tc["bad_scores"]),
        "blank_score_rows":   tc["blank_scores"],
        "conflicting_duplicate_rows": len(conflicts),
        "same_score_duplicate_rows":  len(same_dups),
    }
    if not confirm or not to_post:
        summary["mode"] = "dry-run" if to_post else "nothing to post"
        summary["note"] = (
            f"Preview only. Show this to the instructor; with their OK call again "
            f"with confirm=True to post {len(to_post)} grade(s) to {assn['name']!r} "
            f"(id {aid})." if to_post else "No grades would change.")
        return summary

    grade_data = {str(p["student"]["user_id"]): {"posted_grade": _fmt_score(p["score"])}
                  for p in to_post}
    state, prog = _post_grade_data(cid, aid, grade_data)
    summary["mode"] = "posted" if state == "completed" else f"submitted ({state or 'unknown'})"
    summary["result"] = {
        "posted":   len(to_post) if state == "completed" else 0,
        "submitted": len(to_post),
        "replaced_existing": len(replacing),
        "skipped":  sum(skipped.values()),
        "skipped_by_reason": skipped,
        "canvas_job": {"id": (prog or {}).get("id"), "state": state,
                       "message": (prog or {}).get("message")},
    }
    if state != "completed":
        summary["warnings"].append(
            f"Canvas's grading job is {state or 'unknown'}; check the gradebook before "
            "running this again.")
    return summary


# ============================================================
# TOOL: full_credit_for_attempted_quizzes   (Canvas grades — confirm required; PII opt-in)
# ============================================================
def _quiz_kind(a: dict) -> str | None:
    """'classic quiz', 'new quiz', or None when the assignment is not a quiz."""
    st = a.get("submission_types") or []
    if "online_quiz" in st or a.get("quiz_id"):
        return "classic quiz"
    if a.get("is_quiz_assignment"):
        return "new quiz"
    url = ((a.get("external_tool_tag_attributes") or {}).get("url") or "").lower()
    if "external_tool" in st and "quiz" in url:
        return "new quiz"
    return None


def _fc_brief(a: dict, group: str | None = None) -> dict:
    out = {"id": a["id"], "name": a["name"], "points_possible": a.get("points_possible"),
           "published": a.get("published")}
    if group is not None:
        out["group"] = group
    return out


def _fc_pick_quizzes(groups: list, quizzes: list, assignment_group: str | None):
    """Resolve the instructor's quiz names/ids and/or one assignment group.
    Returns (chosen, problems). Each chosen entry is (assignment, group
    name, how it was matched). Any problem means nothing is chosen for sure."""
    import difflib
    every = [(a, g["name"]) for g in groups for a in (g.get("assignments") or [])]
    qs = [(a, g) for a, g in every if _quiz_kind(a)]
    chosen, problems = [], []

    for raw in quizzes:
        want = str(raw).strip()
        if not want:
            continue
        if want.isdigit():
            hit = [(a, g) for a, g in every if a["id"] == int(want)]
            if not hit:
                problems.append({"asked_for": want,
                                 "reason": f"No assignment with id {want} in this course.",
                                 "candidates": []})
            elif not _quiz_kind(hit[0][0]):
                problems.append({"asked_for": want,
                                 "reason": f"Assignment {want} ({hit[0][0]['name']!r}) is not "
                                           "a quiz.", "candidates": []})
            else:
                chosen.append((hit[0][0], hit[0][1], "by id"))
            continue
        exact = [(a, g) for a, g in qs if a["name"].strip().lower() == want.lower()]
        sub = [(a, g) for a, g in qs if want.lower() in a["name"].lower()]
        if len(exact) == 1:
            chosen.append((exact[0][0], exact[0][1], "exact name"))
        elif len(exact) > 1 or len(sub) > 1:
            many = exact if len(exact) > 1 else sub
            problems.append({"asked_for": want,
                             "reason": f"{len(many)} quizzes match {want!r}.",
                             "candidates": [_fc_brief(a, g) for a, g in many]})
        elif len(sub) == 1:
            chosen.append((sub[0][0], sub[0][1], f"the only quiz whose name contains {want!r}"))
        else:
            names = {a["name"]: (a, g) for a, g in qs}
            close = difflib.get_close_matches(want, list(names), n=8, cutoff=0.3)
            reason = f"No quiz matches {want!r}."
            if any(want.lower() in a["name"].lower() for a, _ in every):
                reason += " An assignment that is not a quiz has that name."
            problems.append({"asked_for": want, "reason": reason,
                             "candidates": [_fc_brief(*names[n]) for n in close]})

    if assignment_group is not None and str(assignment_group).strip():
        want = str(assignment_group).strip()
        exact = [g for g in groups if g["name"].strip().lower() == want.lower()]
        sub = [g for g in groups if want.lower() in g["name"].lower()]
        pick = exact if len(exact) == 1 else (sub if len(sub) == 1 else None)
        if pick is None:
            many = exact or sub
            problems.append({
                "asked_for_group": want,
                "reason": (f"{len(many)} assignment groups match {want!r}." if many
                           else f"No assignment group matches {want!r}."),
                "group_candidates": [
                    {"name": g["name"],
                     "quizzes": sum(1 for a in g.get("assignments") or [] if _quiz_kind(a))}
                    for g in (many or groups)]})
        else:
            g = pick[0]
            gq = [a for a in g.get("assignments") or [] if _quiz_kind(a)]
            if not gq:
                problems.append({"asked_for_group": want,
                                 "reason": f"The group {g['name']!r} has no quizzes.",
                                 "group_candidates": []})
            for a in gq:
                chosen.append((a, g["name"], f"in group {g['name']!r}"))

    seen, uniq = set(), []
    for a, g, how in chosen:
        if a["id"] not in seen:
            seen.add(a["id"])
            uniq.append((a, g, how))
    return uniq, problems


ATTEMPT_RULE = ("A student took a quiz when Canvas records a submission: a submitted_at "
                "time, an attempt number, or a submitted / pending_review state. A score "
                "Canvas entered without one (e.g. the missing-submission policy's 0) is "
                "not an attempt.")


def _took_quiz(sub: dict | None) -> bool:
    """Shared attempt rule (see ATTEMPT_RULE), used by at_risk_report and
    full_credit_for_attempted_quizzes so their counts agree."""
    s = sub or {}
    return bool(s.get("submitted_at") or s.get("attempt")
                or s.get("workflow_state") in ("submitted", "pending_review"))


def _fc_due_key(a: dict):
    """Sort by due date (undated last), then name."""
    due = a.get("due_at")
    return (due is None, due or "", a.get("name", "").lower())


def _fc_future(ts: str | None) -> bool:
    if not ts:
        return False
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")) > datetime.now(timezone.utc)
    except ValueError:
        return False


@mcp.tool(description="Give full points on chosen quizzes to every student "
                      "who took the quiz and scored above 0 (the 'quizzes "
                      "you took can't hurt you' rule). A student took the "
                      "quiz only if Canvas has a submission (a 0 the "
                      "missing policy entered is NOT an attempt). Missing "
                      "quizzes, scores of 0, excused and not-yet-scored "
                      "submissions are left alone; the preview separates "
                      "'took it and scored 0' from 'never took it', and "
                      "raise_zero_attempts=True (only if the instructor "
                      "asks) also raises those who took it and scored 0. "
                      "published_only=True skips unpublished quizzes "
                      "(handy with assignment_group). Quizzes are listed "
                      "by due date. Each quiz gets ITS OWN points "
                      "possible. BEFORE CALLING, ask the instructor which "
                      "quizzes: pass `quizzes` (a list of names or ids) "
                      "and/or `assignment_group` (every quiz in that one "
                      "group). Never pick quizzes yourself. With neither, "
                      "or when a name matches several quizzes, the tool "
                      "returns mode='choose quizzes' with candidate names, "
                      "ids, groups and points; show them and ask. PREVIEW "
                      "by default: lists each quiz chosen with its points "
                      "and how many students would be raised, are already "
                      "full, scored 0, did not take it, etc. Show it to the "
                      "instructor. Post only with confirm=True after they "
                      "approve. Names and per-student rows are PII: only "
                      "with include_names=True.")
@_course_param
def full_credit_for_attempted_quizzes(
    quizzes: list[str] | None = None,
    assignment_group: str | None = None,
    published_only: bool = False,
    raise_zero_attempts: bool = False,
    include_names: bool = False,
    confirm: bool = False,
) -> dict:
    import statistics
    _ensure_env()
    cid = _course_id()
    quizzes = [str(q) for q in (quizzes or []) if str(q).strip()]
    groups = paginate(f"/courses/{cid}/assignment_groups?include[]=assignments&per_page=50")

    if not quizzes and not (assignment_group and str(assignment_group).strip()):
        return {"mode": "choose quizzes",
                "reason": "No quizzes given. Ask the instructor which quizzes (names, "
                          "ids, or one assignment group) this applies to.",
                "candidates": [_fc_brief(a, g["name"]) for a, g in sorted(
                    ((a, g) for g in groups for a in g.get("assignments") or []
                     if _quiz_kind(a) and (a.get("published") or not published_only)),
                    key=lambda ag: _fc_due_key(ag[0]))]}

    chosen, problems = _fc_pick_quizzes(groups, quizzes, assignment_group)
    if problems or not chosen:
        return {"mode": "choose quizzes",
                "resolved": [{**_fc_brief(a, g), "matched": how} for a, g, how in chosen],
                "problems": problems,
                "note": "Nothing was previewed or posted. Show the problems and "
                        "candidates and ask the instructor; pass ids to be exact."}

    chosen.sort(key=lambda c: _fc_due_key(c[0]))
    skipped_unpublished = []
    if published_only:
        skipped_unpublished = [_fc_brief(a, g) for a, g, _ in chosen if not a.get("published")]
        chosen = [c for c in chosen if c[0].get("published")]
        if not chosen:
            return {"mode": "nothing to change", "skipped_unpublished": skipped_unpublished,
                    "note": "Every quiz chosen is unpublished; published_only=True skipped "
                            "them all."}

    enrollments = paginate(
        f"/courses/{cid}/enrollments?type[]=StudentEnrollment&state[]=active"
        f"&include[]=user&per_page=100")
    roster = {}
    for e in enrollments:
        u = e.get("user") or {}
        roster.setdefault(e["user_id"], u.get("sortable_name") or u.get("name") or "")

    per_quiz, warnings, plan, details = [], [], [], {}
    for a, gname, how in chosen:
        aid = a["id"]
        pts = a.get("points_possible")
        row = {"id": aid, "name": a["name"], "group": gname, "kind": _quiz_kind(a),
               "matched": how, "points_possible": pts, "published": a.get("published"),
               "due_at": a.get("due_at"), "roster_students": len(roster)}
        if not pts or float(pts) <= 0:
            row["skipped"] = "points possible is 0 or not set"
            warnings.append(f"{a['name']!r} has no points possible; skipped.")
            per_quiz.append(row)
            continue
        pts = float(pts)
        subs = paginate(f"/courses/{cid}/assignments/{aid}/submissions?per_page=100")
        by_uid = {s["user_id"]: s for s in subs if s.get("user_id") in roster}
        buckets = {k: [] for k in ("raise", "already_full", "took_zero", "not_taken",
                                   "not_taken_zero_entered", "excused",
                                   "submitted_not_scored", "grade_without_attempt")}
        pending, late = 0, 0
        for uid, name in roster.items():
            s = by_uid.get(uid) or {}
            score = s.get("score")
            entered = s.get("entered_score", score)
            full = entered is not None and float(entered) >= pts
            took = _took_quiz(s)
            if s.get("excused"):
                key = "excused"
            elif not took:
                if score is None:
                    key = "not_taken"
                elif float(score) <= 0:
                    key = "not_taken_zero_entered"
                else:
                    key = "already_full" if full else "grade_without_attempt"
            elif score is None:
                key = "submitted_not_scored"
            elif full:
                key = "already_full"
            elif float(score) <= 0 and not raise_zero_attempts:
                key = "took_zero"
            else:
                key = "raise"
                if s.get("workflow_state") == "pending_review":
                    pending += 1
                if (s.get("points_deducted") or 0) > 0:
                    late += 1
            buckets[key].append({"user_id": uid, "name": name, "current": score})
        raise_ = buckets["raise"]
        row.update({
            "would_raise_to_full": len(raise_),
            "already_full":        len(buckets["already_full"]),
            "took_it_scored_zero": len(buckets["took_zero"]),
            "did_not_take":        len(buckets["not_taken"]) + len(buckets["not_taken_zero_entered"]),
            "did_not_take_but_0_entered": len(buckets["not_taken_zero_entered"]),
            "excused":             len(buckets["excused"]),
            "submitted_not_scored_yet": len(buckets["submitted_not_scored"]),
            "grade_without_attempt": len(buckets["grade_without_attempt"]),
            "current_scores_of_those_raised": ({
                "min": min(r["current"] for r in raise_),
                "mean": round(statistics.mean(r["current"] for r in raise_), 2),
                "max": max(r["current"] for r in raise_),
            } if raise_ else None),
        })
        if pending:
            row["raised_with_questions_still_to_grade"] = pending
            warnings.append(f"{a['name']!r}: {pending} raised student(s) have questions still "
                            "to grade by hand; grading them later may recompute the score.")
        if late:
            warnings.append(f"{a['name']!r}: {late} raised student(s) have a late "
                            "deduction; Canvas's late policy will still subtract it.")
        if buckets["grade_without_attempt"]:
            warnings.append(f"{a['name']!r}: {len(buckets['grade_without_attempt'])} "
                            "student(s) have a grade above 0 but no quiz attempt; left alone.")
        if buckets["submitted_not_scored"]:
            warnings.append(f"{a['name']!r}: {len(buckets['submitted_not_scored'])} "
                            "submission(s) have no score yet; left alone. Run again after "
                            "grading.")
        if _fc_future(a.get("due_at")) or _fc_future(a.get("lock_at")):
            warnings.append(f"{a['name']!r} is still open; students who take it after this "
                            "run will not be raised until you run it again.")
        if not a.get("published"):
            warnings.append(f"{a['name']!r} is unpublished.")
        per_quiz.append(row)
        if raise_:
            plan.append((a, pts, raise_))
        if include_names:
            details[a["name"]] = {
                "would_raise": [{"name": r["name"], "current": r["current"],
                                 "new": pts} for r in raise_],
                "took_it_scored_zero": [r["name"] for r in buckets["took_zero"]],
                "did_not_take": [r["name"] for r in buckets["not_taken"]
                                 + buckets["not_taken_zero_entered"]],
                "grade_without_attempt": [{"name": r["name"], "current": r["current"]}
                                          for r in buckets["grade_without_attempt"]],
            }

    total = sum(len(r) for _, _, r in plan)
    summary = {
        "attempt_rule": ATTEMPT_RULE,
        "zero_attempts": "raised to full" if raise_zero_attempts else "left alone",
        "quizzes": per_quiz,
        "totals": {"quizzes": len(chosen), "grades_to_raise": total,
                   "students_affected": len({x["user_id"] for _, _, r in plan for x in r})},
        "warnings": warnings,
    }
    if skipped_unpublished:
        summary["skipped_unpublished"] = skipped_unpublished
    if include_names:
        summary["details"] = details

    if not confirm or not plan:
        summary["mode"] = "preview" if plan else "nothing to change"
        summary["note"] = (
            f"Preview only; no grades changed. Show this to the instructor; with their OK "
            f"call again with the same quizzes and confirm=True to raise {total} grade(s) "
            f"across {len(plan)} quiz(zes), each to that quiz's own points possible."
            if plan else "No grades would change.")
        return summary

    results, all_ok = [], True
    for a, pts, raise_ in plan:
        grade_data = {str(r["user_id"]): {"posted_grade": _fmt_score(pts)} for r in raise_}
        state, prog = _post_grade_data(cid, a["id"], grade_data)
        ok = state == "completed"
        all_ok &= ok
        results.append({"id": a["id"], "name": a["name"], "points_possible": pts,
                        "submitted": len(raise_), "posted": len(raise_) if ok else 0,
                        "canvas_job": {"id": prog.get("id"), "state": state,
                                       "message": prog.get("message")}})
        if not ok:
            warnings.append(f"Canvas's grading job for {a['name']!r} is {state or 'unknown'}; "
                            "check the gradebook before running this again.")
    summary["mode"] = "posted" if all_ok else "submitted (check results)"
    summary["result"] = {"per_quiz": results,
                         "posted": sum(r["posted"] for r in results)}
    return summary


# ============================================================
# TOOL: map_assignment_ids   (writes class.yaml — confirm required)
# ============================================================
@mcp.tool(description="For each symbolic name in class.yaml's canvas_assignment_ids "
                      "section, find the matching Canvas assignment by title (fuzzy "
                      "substring match) and propose the current Canvas id. "
                      "Default is DRY-RUN — returns the proposed mapping without "
                      "writing. Set confirm=True to write the new mapping back "
                      "into class.yaml (preserving comments and formatting). "
                      "Run this after cloning the toolkit into a new course or "
                      "at the start of a new semester when assignment ids have "
                      "changed.")
@_course_param
def map_assignment_ids(confirm: bool = False) -> dict:
    _ensure_env()
    cfg = _load_yaml()
    cid = str(cfg["course"]["canvas"]["course_id"])
    current = dict(cfg.get("canvas_assignment_ids") or {})

    # Pretty names for the LLM to match against Canvas's titles.
    # Symbolic → likely substring in the assignment name.
    hints = {
        "ai_policy_exam":         ["ai policy"],
        "midterm_testing_center": ["midterm - testing center", "midterm - tc", "midterm testing"],
        "final":                  ["final"],
        "lab_late_days":          ["lab late day", "lab late days"],
        "zybook_late_days":       ["zybook late day", "zybook late days", "zybooks late day"],
    }

    all_assns = paginate(f"/courses/{cid}/assignments?per_page=100")
    def match(sym):
        tried = hints.get(sym, [sym.replace("_", " ")])
        for needle in tried:
            for a in all_assns:
                if needle.lower() in a["name"].lower():
                    return a
        return None

    proposed = {}
    unmatched = []
    for sym in current:
        m = match(sym)
        if m is None:
            unmatched.append(sym)
            proposed[sym] = {"old": current[sym], "new": None, "name": None}
        else:
            proposed[sym] = {"old": current[sym], "new": m["id"], "name": m["name"]}

    diff = [sym for sym, p in proposed.items() if p["new"] is not None and p["new"] != p["old"]]

    if not confirm:
        return {
            "mode": "dry-run (set confirm=True to write class.yaml)",
            "course_id": cid,
            "proposed": proposed,
            "would_change": diff,
            "unmatched":    unmatched,
        }

    # Commit: write new ids into class.yaml, preserve comments/format.
    yaml = YAML(typ="rt")
    doc = yaml.load(CLASS_YAML.read_text(encoding="utf-8"))
    for sym, p in proposed.items():
        if p["new"] is not None:
            doc["canvas_assignment_ids"][sym] = p["new"]
    buf = io.StringIO()
    yaml.dump(doc, buf)
    CLASS_YAML.write_text(buf.getvalue(), encoding="utf-8")

    return {
        "mode":      "written",
        "course_id": cid,
        "changed":   diff,
        "unmatched": unmatched,
        "message":   f"Wrote {len(diff)} id(s) into {CLASS_YAML}.",
    }


# ============================================================
# PHASE 2B — mid-level write tools
# All destructive tools default to confirm=False (dry-run).
# ============================================================


# ============================================================
# TOOL: set_instructor
# ============================================================
@mcp.tool(description="Update the course instructor's name, email, and/or "
                      "meeting note in class.yaml. Any argument left unset "
                      "is not changed. Returns a diff and writes only when "
                      "confirm=True.")
@_course_param
def set_instructor(
    name: str | None = None,
    email: str | None = None,
    meeting_note: str | None = None,
    confirm: bool = False,
) -> dict:
    def mutate(doc):
        changes = []
        inst = doc["instructor"]
        for k, v in [("name", name), ("email", email), ("meeting_note", meeting_note)]:
            if v is not None and inst.get(k) != v:
                changes.append({"path": f"instructor.{k}", "old": inst.get(k), "new": v})
                inst[k] = v
        return changes
    return _yaml_write(mutate, confirm, "update instructor fields")


def _class_time_error(class_time: str | None, class_tz: str | None) -> str | None:
    """Message if either value is malformed, else None. None/"" are fine."""
    from zoneinfo import ZoneInfo
    try:
        if class_time:
            parse_class_time(class_time)
    except ValueError as e:
        return f"Bad class_time: {e}"
    try:
        if class_tz:
            ZoneInfo(class_tz)
    except Exception:
        return f"Unknown class_tz {class_tz!r}; use a name like 'America/Denver'."
    return None


# ============================================================
# TOOL: set_course
# ============================================================
@mcp.tool(description="Update basic course metadata in class.yaml: code "
                      "(e.g. 'CS 270'), title, term (e.g. 'Winter 2027'), "
                      "tagline (the subtitle shown under the home-page "
                      "banner), class_time (when the class meets, 24-hour "
                      "'HH:MM-HH:MM'; used for in-class quiz windows) or "
                      "class_tz (e.g. 'America/Denver'). Ask the instructor "
                      "for the class time; never guess it. Any argument left "
                      "unset is not changed.")
@_course_param
def set_course(
    code: str | None = None,
    title: str | None = None,
    term: str | None = None,
    tagline: str | None = None,
    class_time: str | None = None,
    class_tz: str | None = None,
    confirm: bool = False,
) -> dict:
    error = _class_time_error(class_time, class_tz)
    if error:
        return {"error": error}

    def mutate(doc):
        changes = []
        c = doc["course"]
        for k, v in [("code", code), ("title", title), ("term", term), ("tagline", tagline),
                     ("class_time", class_time), ("class_tz", class_tz)]:
            if v is not None and c.get(k) != v:
                changes.append({"path": f"course.{k}", "old": c.get(k), "new": v})
                c[k] = v
        return changes
    return _yaml_write(mutate, confirm, "update course metadata")


# ============================================================
# TOOL: set_canvas
# ============================================================
@mcp.tool(description="Update the Canvas connection info in class.yaml: host "
                      "(e.g. 'byu.instructure.com') and/or course_id (the "
                      "numeric id in the URL). Use this when forking the "
                      "course for a new semester — the course_id changes each "
                      "term because Canvas creates a fresh shell.")
@_course_param
def set_canvas(
    host: str | None = None,
    course_id: int | None = None,
    confirm: bool = False,
) -> dict:
    def mutate(doc):
        changes = []
        cv = doc["course"]["canvas"]
        if host is not None and cv.get("host") != host:
            changes.append({"path": "course.canvas.host", "old": cv.get("host"), "new": host})
            cv["host"] = host
        if course_id is not None and cv.get("course_id") != course_id:
            changes.append({"path": "course.canvas.course_id", "old": cv.get("course_id"), "new": course_id})
            cv["course_id"] = course_id
        return changes
    return _yaml_write(mutate, confirm, "update Canvas connection info")


# ============================================================
# TOOL: set_grading_breakdown
# ============================================================
@mcp.tool(description="Rewrite the grading.categories section of class.yaml. "
                      "`categories` is a list of dicts: each needs "
                      "{name, weight}, optionally sub/sub_home/sub_syllabus "
                      "strings (shown beneath the category name in the "
                      "grading table) and canvas_group_name (Canvas-side "
                      "assignment-group name; defaults to the category "
                      "name). Weights MUST sum to 100 or the tool refuses. "
                      "Also mirrors each category's weight into "
                      "canvas_assignment_groups so the two sections stay "
                      "aligned; after this, run "
                      "set_canvas_assignment_group_weights to push the new "
                      "weights to Canvas, then render + push the pages.")
@_course_param
def set_grading_breakdown(categories: list[dict], confirm: bool = False) -> dict:
    total = sum((c.get("weight") or 0) for c in categories)
    if total != 100:
        return {"error": f"Weights must sum to 100 (got {total}). Nothing changed."}
    def mutate(doc):
        changes = []
        old_cats = list(doc["grading"]["categories"])
        if old_cats != categories:
            doc["grading"]["categories"] = categories
            changes.append({"path": "grading.categories", "old": old_cats, "new": categories})

        # Mirror weights into canvas_assignment_groups so audit stays clean.
        cag = doc.get("canvas_assignment_groups") or {}
        for c in categories:
            canvas_name = c.get("canvas_group_name", c["name"])
            if canvas_name in cag:
                old_w = cag[canvas_name]
                if float(old_w) != float(c["weight"]):
                    cag[canvas_name] = c["weight"]
                    changes.append({"path": f"canvas_assignment_groups[{canvas_name!r}]",
                                    "old": old_w, "new": c["weight"]})
        return changes
    return _yaml_write(mutate, confirm, "rewrite grading breakdown")


# ============================================================
# TOOL: set_canvas_assignment_group_weights
# ============================================================
@mcp.tool(description="Push weights from class.yaml's canvas_assignment_groups "
                      "map UP to Canvas (PUT group_weight on each matching "
                      "assignment group). Dry-run by default: returns the "
                      "planned diff (yaml weight vs. live Canvas weight) "
                      "without touching Canvas. Set confirm=True to apply. "
                      "Any yaml group with no matching Canvas group is "
                      "reported as 'missing_on_canvas' and skipped; Canvas "
                      "groups not in yaml are reported as 'extra_on_canvas' "
                      "but never deleted. Run after set_grading_breakdown.")
@_course_param
def set_canvas_assignment_group_weights(confirm: bool = False) -> dict:
    _ensure_env()
    cfg = _load_yaml()
    cid = str(cfg["course"]["canvas"]["course_id"])

    yaml_weights = dict(cfg.get("canvas_assignment_groups") or {})
    if not yaml_weights:
        return {"error": "class.yaml has no canvas_assignment_groups section; nothing to push."}

    live_groups = paginate(f"/courses/{cid}/assignment_groups?per_page=50")
    live_by_name = {g["name"]: g for g in live_groups}

    planned, missing, extra = [], [], []
    for name, yw in yaml_weights.items():
        live = live_by_name.get(name)
        if live is None:
            missing.append({"group": name, "yaml_weight": yw})
            continue
        lw = live.get("group_weight")
        if lw is None or float(lw) != float(yw):
            planned.append({"group_id": live["id"], "group": name,
                            "canvas": lw, "yaml": yw})
    for name in live_by_name:
        if name not in yaml_weights:
            extra.append({"group": name, "canvas_weight": live_by_name[name].get("group_weight")})

    if not planned:
        return {
            "mode":              "no-op",
            "course_id":         cid,
            "message":           "Canvas already matches canvas_assignment_groups.",
            "missing_on_canvas": missing,
            "extra_on_canvas":   extra,
        }

    if not confirm:
        return {
            "mode":              "dry-run",
            "course_id":         cid,
            "would_update":      planned,
            "missing_on_canvas": missing,
            "extra_on_canvas":   extra,
            "note":              "Set confirm=True to PUT these group_weight values.",
        }

    successes, failures = [], []
    for p in planned:
        body = {"assignment_group": {"group_weight": p["yaml"]}}
        try:
            api("PUT", f"/courses/{cid}/assignment_groups/{p['group_id']}", body=body)
            successes.append(p["group"])
        except SystemExit as e:
            failures.append({"group": p["group"], "error": str(e)[:200]})

    return {
        "mode":              "applied",
        "course_id":         cid,
        "updated":           successes,
        "failure_count":     len(failures),
        "failures":          failures[:10] if failures else [],
        "missing_on_canvas": missing,
        "extra_on_canvas":   extra,
    }


# ============================================================
# TOOL: import_from_canvas
# ============================================================
def _canvas_slug(title: str) -> str:
    """Turn a Canvas assignment title into a yaml-friendly symbolic key."""
    import re
    s = title.lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "untitled"


@mcp.tool(description="Pull existing state from Canvas into class.yaml. For "
                      "an instructor who has copied a course on Canvas and is "
                      "now connecting the toolkit: imports course name, "
                      "assignment-group weights, every assignment's id (keyed "
                      "by a slug of its Canvas title), and the list of Canvas "
                      "pages. ADDITIVE by default — existing yaml values are "
                      "preserved; set overwrite=True to replace values that "
                      "differ from Canvas. Dry-run by default; confirm=True "
                      "writes class.yaml. Typical first-run flow: "
                      "set_canvas → set_instructor → import_from_canvas → "
                      "render_pages → push_pages.")
@_course_param
def import_from_canvas(confirm: bool = False, overwrite: bool = False) -> dict:
    _ensure_env()
    cfg = _load_yaml()
    cid = str(cfg["course"]["canvas"]["course_id"])

    # Pull Canvas state.
    course_info, _ = api("GET", f"/courses/{cid}")
    groups = paginate(f"/courses/{cid}/assignment_groups?include[]=assignments&per_page=50")
    live_pages = paginate(f"/courses/{cid}/pages?per_page=100")

    # Compute the diff without touching the doc.
    canvas_title = course_info.get("name")
    yaml_title = (cfg.get("course") or {}).get("title")

    yaml_cag = dict(cfg.get("canvas_assignment_groups") or {})
    live_cag = {g["name"]: g.get("group_weight", 0) for g in groups}

    yaml_cids = dict(cfg.get("canvas_assignment_ids") or {})
    reverse_cids = {v: k for k, v in yaml_cids.items()}
    live_assignments = []
    for g in groups:
        for a in g.get("assignments", []):
            live_assignments.append((a["id"], a["name"]))

    yaml_pages = list(cfg.get("canvas_pages") or [])
    yaml_page_slugs = {p.get("slug") for p in yaml_pages}

    diff = {"title": None, "groups": [], "assignments": [], "pages": []}

    # course.title
    if canvas_title and canvas_title != yaml_title:
        if not yaml_title or overwrite:
            diff["title"] = {"old": yaml_title, "new": canvas_title}

    # canvas_assignment_groups
    for name, weight in live_cag.items():
        if name not in yaml_cag:
            diff["groups"].append({"group": name, "old": None, "new": weight})
        elif float(yaml_cag[name]) != float(weight) and overwrite:
            diff["groups"].append({"group": name, "old": yaml_cag[name], "new": weight})

    # canvas_assignment_ids (keyed by slug of title; skip assignments already mapped
    # under any symbolic name so instructor-chosen names are preserved).
    for canvas_id, title in live_assignments:
        if canvas_id in reverse_cids:
            continue
        slug = _canvas_slug(title)
        if slug not in yaml_cids:
            diff["assignments"].append({"slug": slug, "id": canvas_id, "title": title, "old": None})
        elif yaml_cids[slug] != canvas_id and overwrite:
            diff["assignments"].append({"slug": slug, "id": canvas_id, "title": title, "old": yaml_cids[slug]})

    # canvas_pages — add anything not already listed.
    for p in live_pages:
        if p["url"] not in yaml_page_slugs:
            diff["pages"].append({"slug": p["url"], "title": p["title"], "published": p.get("published", False)})

    changes_count = (1 if diff["title"] else 0) + len(diff["groups"]) + len(diff["assignments"]) + len(diff["pages"])
    if changes_count == 0:
        return {
            "mode":      "no-op",
            "course_id": cid,
            "message":   "class.yaml already reflects everything on Canvas (use overwrite=True to force-sync differing values).",
        }

    if not confirm:
        return {
            "mode":      "dry-run (set confirm=True to write)",
            "course_id": cid,
            "diff":      diff,
            "summary": {
                "title_change":      diff["title"] is not None,
                "groups_to_add":     len(diff["groups"]),
                "assignments_to_add": len(diff["assignments"]),
                "pages_to_add":      len(diff["pages"]),
            },
        }

    def mutate(doc):
        applied = []
        if diff["title"]:
            doc["course"]["title"] = diff["title"]["new"]
            applied.append({"path": "course.title", "old": diff["title"]["old"], "new": diff["title"]["new"]})
        if diff["groups"]:
            cag = doc.setdefault("canvas_assignment_groups", {})
            for g in diff["groups"]:
                cag[g["group"]] = g["new"]
                applied.append({"path": f"canvas_assignment_groups[{g['group']!r}]", "old": g["old"], "new": g["new"]})
        if diff["assignments"]:
            cids = doc.setdefault("canvas_assignment_ids", {})
            for a in diff["assignments"]:
                cids[a["slug"]] = a["id"]
                applied.append({"path": f"canvas_assignment_ids.{a['slug']}", "old": a["old"], "new": a["id"]})
        if diff["pages"]:
            pages_list = doc.setdefault("canvas_pages", [])
            for p in diff["pages"]:
                pages_list.append(p)
                applied.append({"path": f"canvas_pages[+{p['slug']}]", "old": None, "new": p})
        return applied

    return _yaml_write(mutate, confirm, "import state from Canvas")


# ============================================================
# TOOL: add_lab
# ============================================================
@mcp.tool(description="Append a lab to class.yaml's labs.items list, or "
                      "insert at a specific 0-based `position`. `github_url` "
                      "and `colab_url` are shown as the lab's primary and "
                      "secondary links on the home page.")
@_course_param
def add_lab(
    name: str,
    github_url: str,
    colab_url: str,
    position: int | None = None,
    confirm: bool = False,
) -> dict:
    def mutate(doc):
        items = doc["labs"]["items"]
        for existing in items:
            if existing.get("name") == name:
                return []  # duplicate — no-op
        new = {"name": name, "github": github_url, "colab": colab_url}
        if position is None:
            items.append(new)
            pos_desc = f"append (index {len(items)-1})"
        else:
            items.insert(position, new)
            pos_desc = f"insert at index {position}"
        return [{"path": f"labs.items[{pos_desc}]", "old": None, "new": new}]
    return _yaml_write(mutate, confirm, f"add lab {name!r}")


# ============================================================
# TOOL: remove_lab
# ============================================================
@mcp.tool(description="Remove a lab from class.yaml's labs.items by name "
                      "(exact match).")
@_course_param
def remove_lab(name: str, confirm: bool = False) -> dict:
    def mutate(doc):
        items = doc["labs"]["items"]
        for i, l in enumerate(items):
            if l.get("name") == name:
                old = dict(l)
                del items[i]
                return [{"path": f"labs.items[{i}]", "old": old, "new": None}]
        return []
    return _yaml_write(mutate, confirm, f"remove lab {name!r}")


# ============================================================
# TOOL: set_canvas_assignment_id
# ============================================================
@mcp.tool(description="Update one entry in class.yaml's canvas_assignment_ids "
                      "map. Pass `symbolic_name` (e.g. 'ai_policy_exam') and "
                      "the Canvas numeric id. For bulk mapping at the start "
                      "of a new semester, use map_assignment_ids instead.")
@_course_param
def set_canvas_assignment_id(
    symbolic_name: str,
    canvas_id: int,
    confirm: bool = False,
) -> dict:
    def mutate(doc):
        m = doc.setdefault("canvas_assignment_ids", {})
        old = m.get(symbolic_name)
        if old == canvas_id:
            return []
        m[symbolic_name] = canvas_id
        return [{"path": f"canvas_assignment_ids.{symbolic_name}", "old": old, "new": canvas_id}]
    return _yaml_write(mutate, confirm, f"set {symbolic_name} id")


# ============================================================
# TOOL: create_in_class_quiz   (Canvas-side — confirm required)
# ============================================================
@mcp.tool(description="Create a new Canvas quiz for an in-class attendance "
                      "quiz, with the same conventions used across the "
                      "course: unlimited attempts, keep highest, no shuffle, "
                      "show correct answers, published immediately, assigned "
                      "to the 'Quiz' assignment group. The unlock/lock window "
                      "is the class period on `date`: `class_time` ('HH:MM-"
                      "HH:MM', 24-hour) if given, else course.class_time from "
                      "class.yaml. If neither is set this returns an error: ask "
                      "the instructor for their class time, never guess. Does NOT "
                      "add questions — use Canvas's UI or call this plus the "
                      "Canvas Quizzes API separately. DESTRUCTIVE: creates a "
                      "Canvas assignment. Dry-run by default.")
@_course_param
def create_in_class_quiz(
    title: str,
    date: str,                           # YYYY-MM-DD, the class day
    password: str,
    class_time: str | None = None,       # HH:MM-HH:MM; default course.class_time
    class_tz: str | None = None,         # default course.class_tz, else America/Denver
    group_name: str = "Quiz",
    confirm: bool = False,
) -> dict:
    from zoneinfo import ZoneInfo
    _ensure_env()
    cfg = _load_yaml()
    cid = str(cfg["course"]["canvas"]["course_id"])

    class_time, class_tz = resolve_class_time(cfg, class_time, class_tz)
    if not class_time:
        return {"error": f"This course has no class time set. {CLASS_TIME_HELP}"}

    try:
        d = datetime.strptime(date, "%Y-%m-%d").date()
        start, end = parse_class_time(class_time)
        tz = ZoneInfo(class_tz)
        unlock = datetime.combine(d, start, tzinfo=tz).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lock   = datetime.combine(d, end,   tzinfo=tz).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception as e:
        return {"error": f"Bad date/time: {e}"}

    # Look up the Quiz group id.
    groups = paginate(f"/courses/{cid}/assignment_groups?per_page=50")
    qg = next((g for g in groups if g["name"].strip().lower() == group_name.strip().lower()), None)
    if qg is None:
        return {"error": f"Assignment group {group_name!r} not found. Groups: {[g['name'] for g in groups]}"}

    body = {
        "quiz": {
            "title": title,
            "quiz_type": "assignment",
            "assignment_group_id": qg["id"],
            "shuffle_answers": False,
            "scoring_policy": "keep_highest",
            "allowed_attempts": -1,
            "one_question_at_a_time": False,
            "show_correct_answers": True,
            "access_code": password,
            "published": True,
            "due_at": lock,
            "unlock_at": unlock,
            "lock_at": lock,
        }
    }

    proposed = {
        "course_id": cid,
        "group":     {"id": qg["id"], "name": qg["name"]},
        "class_period": f"{date} {class_time} {class_tz}",
        "quiz":      body["quiz"],
    }
    if not confirm:
        return {"mode": "dry-run (set confirm=True to create)", "proposed": proposed}

    created, _ = api("POST", f"/courses/{cid}/quizzes", body=body)
    return {
        "mode": "created",
        "quiz_id":   created["id"],
        "title":     created["title"],
        "url":       created.get("html_url"),
        "unlock_at": created.get("unlock_at"),
        "lock_at":   created.get("lock_at"),
    }


# ============================================================
# TOOL: audit_canvas_vs_yaml   (read-only)
# ============================================================
@mcp.tool(description="Compare live Canvas state against class.yaml and "
                      "report any drift: assignment groups whose weight "
                      "differs, symbolic assignment ids that no longer "
                      "resolve, or Canvas assignments not referenced. Pure "
                      "read; writes nothing. Run before and after any "
                      "change to catch surprises.")
@_course_param
def audit_canvas_vs_yaml() -> dict:
    _ensure_env()
    cfg = _load_yaml()
    cid = str(cfg["course"]["canvas"]["course_id"])

    live_groups = paginate(f"/courses/{cid}/assignment_groups?include[]=assignments&per_page=50")

    # 1. Group weights
    yaml_weights = dict(cfg.get("canvas_assignment_groups") or {})
    live_weights = {g["name"]: g.get("group_weight") for g in live_groups}
    weight_drift = []
    for name, yw in yaml_weights.items():
        lw = live_weights.get(name)
        if lw is None:
            weight_drift.append({"group": name, "yaml": yw, "canvas": None, "note": "group not found on Canvas"})
        elif float(lw) != float(yw):
            weight_drift.append({"group": name, "yaml": yw, "canvas": lw})
    for name, lw in live_weights.items():
        if name not in yaml_weights:
            weight_drift.append({"group": name, "yaml": None, "canvas": lw, "note": "Canvas has a group not in yaml"})

    # 2. Assignment id mapping
    yaml_ids = dict(cfg.get("canvas_assignment_ids") or {})
    live_ids = {a["id"] for g in live_groups for a in g.get("assignments", [])}
    id_drift = []
    for sym, canvas_id in yaml_ids.items():
        if canvas_id not in live_ids:
            id_drift.append({"symbol": sym, "yaml_id": canvas_id, "note": "id not present on Canvas"})

    # 3. Grading breakdown consistency. Each grading category maps to a
    # Canvas assignment group by canvas_group_name (or its display name
    # if canvas_group_name is unset).
    breakdown_drift = []
    for c in cfg["grading"]["categories"]:
        name = c["name"]
        canvas_name = c.get("canvas_group_name", name)
        yw = c["weight"]
        cag = yaml_weights.get(canvas_name)
        if cag is None:
            breakdown_drift.append({"category": name, "canvas_group": canvas_name,
                                    "grading": yw, "canvas_assignment_groups": None,
                                    "note": "no matching entry in canvas_assignment_groups"})
        elif float(cag) != float(yw):
            breakdown_drift.append({"category": name, "canvas_group": canvas_name,
                                    "grading": yw, "canvas_assignment_groups": cag})

    ok = not (weight_drift or id_drift or breakdown_drift)
    return {
        "course_id":                cid,
        "ok":                       ok,
        "group_weight_drift":       weight_drift,
        "assignment_id_drift":      id_drift,
        "grading_vs_yaml_drift":    breakdown_drift,
    }


# ============================================================
# PHASE 2C — course-building workflows
# ============================================================


# ============================================================
# TOOL: start_new_course   (destructive — overwrites class.yaml)
# ============================================================
@mcp.tool(description="Initialize <course>/class.yaml for a NEW course. "
                      "Overwrites the current class.yaml with a skeleton: the "
                      "identity fields (code, title, term, instructor, Canvas "
                      "connection, institution) are set from arguments; "
                      "everything else (grading breakdown, labs, exams, AI "
                      "policy, Discord, etc.) starts empty and is meant to be "
                      "filled in with subsequent set_*/add_* tool calls. "
                      "DESTRUCTIVE — refuses if class.yaml already exists and "
                      "contains a non-stub course unless force=True.")
@_course_param
def start_new_course(
    code: str,
    title: str,
    term: str,
    canvas_host: str,
    canvas_course_id: int,
    instructor_name: str,
    instructor_email: str,
    institution: str = "BYU",
    boilerplate: str = "byu",
    force: bool = False,
    confirm: bool = False,
) -> dict:
    import jinja2

    # Safety: if class.yaml exists with a filled-in course_id, require force.
    existing_course_id = None
    existing_code = None
    if CLASS_YAML.exists():
        try:
            doc = _load_yaml()
            existing_course_id = doc.get("course", {}).get("canvas", {}).get("course_id")
            existing_code = doc.get("course", {}).get("code")
        except Exception:
            pass

    if existing_course_id and existing_course_id != 0 and not force:
        return {
            "error": (
                f"class.yaml already exists for {existing_code!r} "
                f"(course_id={existing_course_id}). Pass force=True to "
                f"overwrite. For an existing course's new semester, "
                f"prefer fork_course_for_new_semester."
            ),
        }

    tmpl_path = ROOT / "templates" / "class.yaml.j2"
    env = jinja2.Environment(autoescape=False, keep_trailing_newline=True)
    rendered = env.from_string(tmpl_path.read_text(encoding="utf-8")).render(
        code=code,
        title=title,
        term=term,
        canvas_host=canvas_host,
        canvas_course_id=canvas_course_id,
        instructor_name=instructor_name,
        instructor_email=instructor_email,
        institution=institution,
        boilerplate=boilerplate,
    )

    proposed = {
        "path":   str(CLASS_YAML),
        "size":   len(rendered.encode("utf-8")),
        "course": {"code": code, "title": title, "term": term,
                   "canvas_host": canvas_host, "canvas_course_id": canvas_course_id},
        "instructor": {"name": instructor_name, "email": instructor_email},
        "institution": {"name": institution, "boilerplate": boilerplate},
        "replaces": {"code": existing_code, "course_id": existing_course_id} if existing_code else None,
    }
    if not confirm:
        return {
            "mode":     "dry-run (set confirm=True to overwrite class.yaml)",
            "proposed": proposed,
            "next_steps": [
                "set_course(class_time=...)          — ask the instructor when the class meets (in-class quizzes need it)",
                "set_grading_breakdown              — define category weights (also mirrors to canvas_assignment_groups)",
                "set_canvas_assignment_group_weights — push those weights to Canvas",
                "add_lab                             — add each lab",
                "set_ai_policy             — write the AI policy fine/not-fine lists",
                "set_late_policy           — set the late-day rules",
                "set_discord               — Discord invite + TA hours link",
                "map_assignment_ids        — after creating Canvas assignments, map their ids",
                "render_pages + push_pages — once populated, build and push",
            ],
        }

    CLASS_YAML.write_text(rendered, encoding="utf-8")
    return {"mode": "written", "proposed": proposed,
            "message": f"Initialized {CLASS_YAML}. Next: use set_*/add_* tools to fill in details."}


# ============================================================
# TOOL: fork_course_for_new_semester
# ============================================================
@mcp.tool(description="Update class.yaml for a new semester of the SAME "
                      "course. Swaps term, Canvas course_id, and optionally "
                      "instructor and Discord invite. Everything else "
                      "(grading, AI policy, labs, exams, boilerplate) stays. "
                      "After the swap, call map_assignment_ids(confirm=True) "
                      "to resolve Canvas's new per-semester assignment ids. "
                      "Dry-run by default.")
@_course_param
def fork_course_for_new_semester(
    term: str,
    canvas_course_id: int,
    instructor_name: str | None = None,
    instructor_email: str | None = None,
    discord_invite_url: str | None = None,
    discord_server_name: str | None = None,
    discord_ta_hours_url: str | None = None,
    confirm: bool = False,
) -> dict:
    def mutate(doc):
        changes = []
        c = doc["course"]
        if c.get("term") != term:
            changes.append({"path": "course.term", "old": c.get("term"), "new": term})
            c["term"] = term
        if c["canvas"].get("course_id") != canvas_course_id:
            changes.append({"path": "course.canvas.course_id",
                            "old": c["canvas"].get("course_id"),
                            "new": canvas_course_id})
            c["canvas"]["course_id"] = canvas_course_id
        if instructor_name is not None and doc["instructor"].get("name") != instructor_name:
            changes.append({"path": "instructor.name",
                            "old": doc["instructor"].get("name"), "new": instructor_name})
            doc["instructor"]["name"] = instructor_name
        if instructor_email is not None and doc["instructor"].get("email") != instructor_email:
            changes.append({"path": "instructor.email",
                            "old": doc["instructor"].get("email"), "new": instructor_email})
            doc["instructor"]["email"] = instructor_email
        d = doc.get("discord") or {}
        for k, v in [("invite_url", discord_invite_url),
                     ("server_name", discord_server_name),
                     ("ta_hours", discord_ta_hours_url and {"spreadsheet_url": discord_ta_hours_url})]:
            if v is None:
                continue
            if k == "ta_hours":
                if d.get("ta_hours", {}).get("spreadsheet_url") != discord_ta_hours_url:
                    changes.append({"path": "discord.ta_hours.spreadsheet_url",
                                    "old": d.get("ta_hours", {}).get("spreadsheet_url"),
                                    "new": discord_ta_hours_url})
                    d.setdefault("ta_hours", {})["spreadsheet_url"] = discord_ta_hours_url
            elif d.get(k) != v:
                changes.append({"path": f"discord.{k}", "old": d.get(k), "new": v})
                d[k] = v
        return changes

    result = _yaml_write(mutate, confirm, f"fork course to {term!r} (course_id={canvas_course_id})")
    if confirm and result.get("mode") == "written":
        result["next"] = (
            "Call map_assignment_ids(confirm=True) to refresh canvas_assignment_ids "
            "for the new Canvas shell, then render_pages + push_pages."
        )
    return result


# ============================================================
# TOOL: health_check   (read-only)
# ============================================================
@mcp.tool(description="Comprehensive readiness audit. Runs audit_canvas_vs_yaml "
                      "plus checks that render.py produces output matching "
                      "<course>/pages/, that the Canvas course is "
                      "accessible, and that referenced Canvas assignment ids "
                      "in class.yaml resolve to real assignments. Any unfilled "
                      "placeholder (REPLACE_ME, course id 0, assignment id 0) in "
                      "class.yaml or the rendered pages is an error. Returns a "
                      "list of findings — each with a severity "
                      "('info'/'warn'/'error') and what to do about it. "
                      "Pure read, no writes.")
@_course_param
def health_check() -> dict:
    _ensure_env()
    cfg = _load_yaml()
    cid = str(cfg["course"]["canvas"]["course_id"])
    findings = []

    # 0. Local checks first, so they are reported even if Canvas is unreachable.
    for h in scan_yaml_placeholders(cfg):
        findings.append({"severity": "error", "area": "placeholder",
                         "message": f"class.yaml {h['path']} is {h['text']!r}. {h['fix']}"})
    for h in scan_page_placeholders(_pages_out()):
        findings.append({"severity": "error", "area": "placeholder",
                         "message": f"pages/{h['file']} line {h['line']} contains {h['text']!r}. "
                                    f"Fix class.yaml, then render_pages."})
    if not resolve_class_time(cfg)[0]:
        findings.append({"severity": "warn", "area": "class_time",
                         "message": f"course.class_time is not set, so in-class quizzes can't "
                                    f"be scheduled. {CLASS_TIME_HELP}"})

    # 1. Can we reach the course?
    try:
        course, _ = api("GET", f"/courses/{cid}")
        if not course.get("workflow_state") in ("available", "completed"):
            findings.append({"severity": "warn",
                             "area":     "course_state",
                             "message":  f"Canvas course state is {course.get('workflow_state')!r} — "
                                         f"students may not see it until workflow_state is 'available'."})
    except SystemExit as e:
        findings.append({"severity": "error", "area": "canvas_connection",
                         "message": f"Could not reach Canvas: {e}"})
        return {"course_id": cid, "ok": False, "findings": findings}

    # 2. Full drift audit.
    live_groups = paginate(f"/courses/{cid}/assignment_groups?include[]=assignments&per_page=50")
    yaml_weights = dict(cfg.get("canvas_assignment_groups") or {})
    live_weights = {g["name"]: g.get("group_weight") for g in live_groups}
    for name, yw in yaml_weights.items():
        lw = live_weights.get(name)
        if lw is None:
            findings.append({"severity": "warn", "area": "group_missing",
                             "message": f"Canvas has no assignment group named {name!r} "
                                        f"(yaml says weight={yw}). Available: {list(live_weights)}"})
        elif float(lw) != float(yw):
            findings.append({"severity": "warn", "area": "group_weight_drift",
                             "message": f"Group {name!r}: yaml weight={yw}, Canvas weight={lw}."})

    # 3. Each symbolic assignment id must resolve on Canvas.
    live_assn_ids = {a["id"] for g in live_groups for a in g.get("assignments", [])}
    for sym, aid in (cfg.get("canvas_assignment_ids") or {}).items():
        if aid and aid not in live_assn_ids:      # 0 / blank already reported above
            findings.append({"severity": "error", "area": "stale_assignment_id",
                             "message": f"canvas_assignment_ids[{sym!r}] = {aid}, but Canvas has no "
                                        f"assignment with that id. Run map_assignment_ids."})

    # 4. Grading categories cover the right Canvas groups (via canvas_group_name).
    for c in cfg["grading"]["categories"]:
        name = c["name"]
        canvas_name = c.get("canvas_group_name", name)
        yw = c["weight"]
        cag = yaml_weights.get(canvas_name)
        if cag is None:
            findings.append({"severity": "warn", "area": "grading_group_unlinked",
                             "message": f"Grading category {name!r} points at Canvas group {canvas_name!r}, "
                                        f"but that is not in canvas_assignment_groups."})
        elif float(cag) != float(yw):
            findings.append({"severity": "warn", "area": "grading_weight_mismatch",
                             "message": f"Grading category {name!r} weight={yw} vs. "
                                        f"canvas_assignment_groups[{canvas_name!r}]={cag}."})

    # 5. Is <course>/pages/ in sync with class.yaml? (equivalent to render --check)
    try:
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "render.py"), "--check"],
            capture_output=True, text=True, cwd=ROOT,
        )
        if result.returncode != 0:
            findings.append({"severity": "warn", "area": "pages_out_of_sync",
                             "message": "<course>/pages/ no longer matches class.yaml. "
                                        "Run render_pages (and then push_pages when ready)."})
    except Exception as e:
        findings.append({"severity": "warn", "area": "render_check_failed",
                         "message": f"Could not run render --check: {e}"})

    # 6. Check that critical class.yaml fields are populated (not empty strings or empty lists).
    required = [
        ("course.title",        cfg["course"].get("title")),
        ("course.tagline",      cfg["course"].get("tagline")),
        ("instructor.name",     cfg["instructor"].get("name")),
        ("instructor.email",    cfg["instructor"].get("email")),
        ("grading.categories",  cfg["grading"].get("categories")),
        ("discord.invite_url",  (cfg.get("discord") or {}).get("invite_url")),
    ]
    for path, val in required:
        if not val:
            findings.append({"severity": "warn", "area": "missing_field",
                             "message": f"class.yaml {path} is empty; fill it in via a set_* tool."})

    ok = not any(f["severity"] == "error" for f in findings)
    return {
        "course_id": cid,
        "course_name": course.get("name"),
        "ok": ok,
        "finding_count": len(findings),
        "findings": findings,
    }


# ============================================================
# TOOL: shift_due_dates   (Canvas-side — confirm required)
# ============================================================
@mcp.tool(description="Shift every assignment's due_at, unlock_at, and "
                      "lock_at dates by N days (positive = forward, "
                      "negative = backward). Naive day arithmetic — it "
                      "does NOT preserve day-of-week unless N happens to "
                      "be a multiple of 7. For CROSS-SEMESTER moves use "
                      "reschedule_to_semester instead, which anchors by "
                      "(week_of_term, day_of_week) and is leap-year and "
                      "semester-length safe. Use shift_due_dates for "
                      "small within-semester adjustments (e.g. 'bump every "
                      "deadline back 3 days this week'). Pass "
                      "assignment_ids to limit scope. Pass course_id to "
                      "target a different course than the one in "
                      "class.yaml. Class Planner notes on the days that "
                      "held a shifted assignment move by the same N days "
                      "(queued in planner-inbox.json; the instructor "
                      "clicks Refresh from Canvas in the planner, then "
                      "Publish). Pass move_notes=False to leave notes "
                      "where they are. Dry-run by default.")
@_guarded
def shift_due_dates(
    days: int,
    assignment_ids: list | None = None,
    course_id: int | None = None,
    confirm: bool = False,
    move_notes: bool = True,
) -> dict:
    from datetime import timedelta
    _select_course_by_id(course_id)
    _ensure_env()
    cid = str(course_id) if course_id is not None else _course_id()
    delta = timedelta(days=days)

    all_assns = paginate(f"/courses/{cid}/assignments?per_page=100")
    if assignment_ids:
        wanted = {int(a) for a in assignment_ids}
        candidates = [a for a in all_assns if a["id"] in wanted]
    else:
        candidates = all_assns

    proposed = []
    for a in candidates:
        shifts = {}
        for field in ("due_at", "unlock_at", "lock_at"):
            old = a.get(field)
            if old:
                new = (_parse_iso(old) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")
                shifts[field] = {"old": old, "new": new}
        if shifts:
            proposed.append({"id": a["id"], "name": a["name"], "shifts": shifts})

    if not proposed:
        return {"mode": "no changes",
                "message": "No assignments with due/unlock/lock dates match."}

    if not confirm:
        out = {
            "mode":           f"dry-run (shift by {days:+d} days)",
            "candidate_count": len(proposed),
            "proposed":        proposed[:20],
            "truncated":       len(proposed) > 20,
            "note":            "Set confirm=True to apply shifts to all candidates.",
        }
        if move_notes:
            out["planner_notes"] = _planner_note_shift_preview(
                cid, days, {p["id"] for p in proposed})
        return out

    successes, failures = [], []
    for p in proposed:
        body = {"assignment": {k: v["new"] for k, v in p["shifts"].items()}}
        try:
            api("PUT", f"/courses/{cid}/assignments/{p['id']}", body=body)
            successes.append(p["id"])
        except SystemExit as e:
            failures.append({"id": p["id"], "name": p["name"], "error": str(e)[:200]})

    out = {
        "mode":            "applied",
        "shifted_by_days": days,
        "success_count":   len(successes),
        "failure_count":   len(failures),
        "failures":        failures[:10] if failures else [],
    }
    if move_notes and successes:
        out["planner_notes"] = _planner_note_shift_apply(cid, days, set(successes))
    return out


# ============================================================
# TOOL: reschedule_to_semester   (Canvas-side — confirm required)
# ============================================================
@mcp.tool(description="Reschedule every assignment's due/unlock/lock dates "
                      "from one semester to another, preserving (week_of_term, "
                      "day_of_week). Takes source_start and target_start — any "
                      "date in week 1 of each term works; internally both get "
                      "anchored to the Monday of that week, so the resulting "
                      "shift is always a multiple of 7 days. Weekday is "
                      "preserved by construction; the math is leap-year safe "
                      "and semester-length agnostic. Pass target_end to get a "
                      "warning when an assignment lands past the end of the "
                      "target term. Pass course_id to target a different "
                      "course than the one in class.yaml. "
                      "SAFETY: if any date lands past target_end, confirm=True "
                      "alone is refused — the tool returns with the warnings "
                      "and requires you (the agent) to surface them to the "
                      "user, get an explicit 'yes I accept these overruns', "
                      "and then call again with acknowledge_warnings=True. "
                      "Dry-run by default.")
@_guarded
def reschedule_to_semester(
    source_start: str,                     # "YYYY-MM-DD"
    target_start: str,                     # "YYYY-MM-DD"
    target_end:   str | None = None,       # "YYYY-MM-DD"
    course_id: int | None = None,
    assignment_ids: list | None = None,
    confirm: bool = False,
    acknowledge_warnings: bool = False,
) -> dict:
    from datetime import date, timedelta
    _select_course_by_id(course_id)
    _ensure_env()
    cid = str(course_id) if course_id is not None else _course_id()

    try:
        src = date.fromisoformat(source_start)
        tgt = date.fromisoformat(target_start)
        tgt_end = date.fromisoformat(target_end) if target_end else None
    except ValueError as e:
        return {"error": f"Bad date format (expected YYYY-MM-DD): {e}"}

    # Anchor both terms to the Monday of their start-week. The shift is
    # (target_monday − source_monday), always a multiple of 7, so every
    # assignment's day-of-week is preserved by construction.
    src_mon = src - timedelta(days=src.weekday())
    tgt_mon = tgt - timedelta(days=tgt.weekday())
    delta   = tgt_mon - src_mon

    all_assns = paginate(f"/courses/{cid}/assignments?per_page=100")
    if assignment_ids:
        wanted = {int(a) for a in assignment_ids}
        candidates = [a for a in all_assns if a["id"] in wanted]
    else:
        candidates = all_assns

    warnings = []
    proposed = []
    for a in candidates:
        shifts = {}
        for field in ("due_at", "unlock_at", "lock_at"):
            old = a.get(field)
            if not old:
                continue
            old_dt   = _parse_iso(old)
            new_dt   = old_dt + delta             # timedelta on datetime keeps time
            new      = new_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            week_src = (old_dt.date() - src_mon).days // 7 + 1   # 1-indexed
            dow      = old_dt.strftime("%a")
            entry = {"old": old, "new": new, "week": week_src, "dow": dow}
            if tgt_end and new_dt.date() > tgt_end:
                entry["past_target_end"] = True
                warnings.append(
                    f"{a['name'][:40]!r} {field} lands {new[:10]} ({dow}, "
                    f"week {week_src}) — past target_end {target_end}"
                )
            shifts[field] = entry
        if shifts:
            proposed.append({"id": a["id"], "name": a["name"], "shifts": shifts})

    if not proposed:
        return {"mode": "no changes",
                "message": "No assignments with due/unlock/lock dates match."}

    result = {
        "source_week0_monday": src_mon.isoformat(),
        "target_week0_monday": tgt_mon.isoformat(),
        "shift_days":          delta.days,
        "weekday_preserving":  delta.days % 7 == 0,
        "candidate_count":     len(proposed),
        "warning_count":       len(warnings),
        "warnings":            warnings[:10],
        "proposed":            proposed[:20],
        "truncated":           len(proposed) > 20,
    }

    if not confirm:
        result["mode"] = (f"dry-run (anchor Monday → Monday shift of "
                          f"{delta.days:+d} days; same weekday guaranteed)")
        return result

    # Safety gate: don't let confirm=True silently paper over warnings.
    if warnings and not acknowledge_warnings:
        result["mode"] = "BLOCKED — warnings present"
        result["message"] = (
            f"{len(warnings)} date(s) will land past target_end "
            f"({target_end}). Surface these warnings to the user, get "
            f"explicit confirmation they're OK, then call again with "
            f"acknowledge_warnings=True. If the user wants to exclude the "
            f"overrunning assignments, re-call with assignment_ids limited "
            f"to the safe ids and handle the overrunning ones separately."
        )
        return result

    successes, failures = [], []
    for p in proposed:
        body = {"assignment": {k: v["new"] for k, v in p["shifts"].items()}}
        try:
            api("PUT", f"/courses/{cid}/assignments/{p['id']}", body=body)
            successes.append(p["id"])
        except SystemExit as e:
            failures.append({"id": p["id"], "name": p["name"], "error": str(e)[:200]})

    result["mode"]          = "applied"
    result["success_count"] = len(successes)
    result["failure_count"] = len(failures)
    result["failures"]      = failures[:10]
    return result


# ============================================================
# TOOL: onboard_after_canvas_import  (one-call handoff)
# ============================================================
_NEW_COURSE_NAME_RE = __import__("re").compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _example_for(name: str) -> str:
    """The course-info.examples/ folder a new course folder starts from:
    the one whose name the folder name starts with (cs270-sec1 → cs270).
    No guess past that, so a mistyped course name isn't made a folder."""
    examples = sorted(p.name for p in (ROOT / "course-info.examples").iterdir()
                      if p.is_dir())
    key = "".join(c for c in name.lower() if c.isalnum())
    hits = [e for e in examples
            if key.startswith("".join(c for c in e.lower() if c.isalnum()))]
    if len(hits) == 1:
        return hits[0]
    raise RuntimeError(f"No course folder {name!r} under {_courses_root()}, and its "
                       f"name doesn't start with an example's ({examples}). Check "
                       f"list_courses for a typo, or call create_course_dir first.")


def _maybe_create_course(name: str) -> dict | None:
    """Create <courses_root>/<name> from an example when `name` is a plain
    folder name (with a letter in it, so not a Canvas id) that matches no
    course yet. Returns what was created, or None if nothing was."""
    if not _NEW_COURSE_NAME_RE.fullmatch(name) or not any(c.isalpha() for c in name):
        return None
    try:
        _resolve_course(name)
        return None
    except RuntimeError as e:
        if not str(e).startswith(("Unknown course", "No courses found")):
            return None          # ambiguous etc.: let the normal error surface
    example = _example_for(name)
    dest = _courses_root() / name
    res = globals()["create_course_dir"].fn(dest=str(dest), from_example=example)
    if res.get("mode") != "created":
        raise RuntimeError(res.get("message") or f"Could not create {dest}.")
    return {"path": str(dest), "from_example": example}


def _create_course_if_missing(wrapped):
    """Outside @_course_param: make the course folder first if needed, so
    a new instructor's first prompt can be "onboard me" with no setup."""
    @functools.wraps(wrapped)        # also copies __signature__ and .fn
    def wrapper(*args, **kwargs):
        created = None
        course = kwargs.get("course")
        if course:
            with _COURSE_LOCK:
                try:
                    created = _maybe_create_course(str(course).strip())
                except SystemExit as e:
                    raise RuntimeError(_exit_message(e)) from None
        res = wrapped(*args, **kwargs)
        if created and isinstance(res, dict):
            res = {"created_course_folder": created, **res}
        return res
    return wrapper


@mcp.tool(description="One-shot onboarding for a new instructor who has just "
                      "imported the course via Canvas's native Export / Import. "
                      "Chains: fork_course_for_new_semester → map_assignment_ids "
                      "(auto) → render_pages → placeholder check → push_pages "
                      "(yaml-rendered pages, plus static pages that carry the "
                      "previous instructor's Discord / TA-hours links; Canvas "
                      "already placed the rest via import) → health_check. STOPS before the "
                      "push if anything is still a placeholder, and returns what "
                      "to fill in; after filling it in, call this again. Before "
                      "calling, ask the instructor for their own Discord invite, "
                      "TA-hours sheet link, and class_time ('HH:MM-HH:MM', "
                      "24-hour); never guess these. Dry-run by default. Set "
                      "confirm=True to execute end-to-end. If `course` is a "
                      "plain folder name (such as 'cs270') with no course "
                      "folder yet, the folder is first created under "
                      "CANVAS_COURSES_ROOT from the matching example, so no "
                      "separate create_course_dir call is needed.")
@_create_course_if_missing
@_course_param
def onboard_after_canvas_import(
    course_id: int,
    instructor_name: str,
    instructor_email: str,
    term: str,
    discord_invite_url: str | None = None,
    discord_ta_hours_url: str | None = None,
    class_time: str | None = None,
    class_tz: str | None = None,
    confirm: bool = False,
) -> dict:
    error = _class_time_error(class_time, class_tz)
    if error:
        return {"mode": "error", "message": error}
    steps = []

    # Step 1: fork — term, course_id, instructor, optional Discord + class time.
    def mutate(doc):
        changes = []
        c = doc["course"]
        if c.get("term") != term:
            changes.append({"path": "course.term", "old": c.get("term"), "new": term})
            c["term"] = term
        if c["canvas"].get("course_id") != course_id:
            changes.append({"path": "course.canvas.course_id",
                            "old": c["canvas"].get("course_id"), "new": course_id})
            c["canvas"]["course_id"] = course_id
        for k, v in (("class_time", class_time), ("class_tz", class_tz)):
            if v is not None and c.get(k) != v:
                changes.append({"path": f"course.{k}", "old": c.get(k), "new": v})
                c[k] = v
        if doc["instructor"].get("name") != instructor_name:
            changes.append({"path": "instructor.name",
                            "old": doc["instructor"].get("name"), "new": instructor_name})
            doc["instructor"]["name"] = instructor_name
        if doc["instructor"].get("email") != instructor_email:
            changes.append({"path": "instructor.email",
                            "old": doc["instructor"].get("email"), "new": instructor_email})
            doc["instructor"]["email"] = instructor_email
        d = doc.setdefault("discord", {}) or {}
        if discord_invite_url is not None and d.get("invite_url") != discord_invite_url:
            changes.append({"path": "discord.invite_url",
                            "old": d.get("invite_url"), "new": discord_invite_url})
            d["invite_url"] = discord_invite_url
        if discord_ta_hours_url is not None:
            cur = d.get("ta_hours", {}).get("spreadsheet_url")
            if cur != discord_ta_hours_url:
                changes.append({"path": "discord.ta_hours.spreadsheet_url",
                                "old": cur, "new": discord_ta_hours_url})
                d.setdefault("ta_hours", {})["spreadsheet_url"] = discord_ta_hours_url
        return changes

    fork_result = _yaml_write(mutate, confirm, f"fork to course_id={course_id}, term={term!r}")
    steps.append({"step": "1_fork_class_yaml", **fork_result})

    # class.yaml as it stands after step 1 (in the dry-run, as it would stand).
    after_fork = _load_yaml()
    mutate(after_fork)
    ask = []
    if not resolve_class_time(after_fork)[0]:
        ask.append(f"Class time is not set; in-class quizzes need it. {CLASS_TIME_HELP}")

    if not confirm:
        # Preview the rest without executing.
        unfilled = scan_yaml_placeholders(after_fork)
        is_id = lambda h: h["path"].startswith("canvas_assignment_ids.")
        to_fill = [h for h in unfilled if not is_id(h)]
        steps.append({"step": "2_map_assignment_ids",
                      "mode":  "would run after fork"})
        steps.append({"step": "3_render_pages",
                      "mode":  "would run after map"})
        steps.append({"step": "placeholder_check",
                      "mode": ("would STOP here, before the push, until must_fill_in is fixed"
                               if to_fill else "would run on class.yaml and the rendered pages"),
                      "must_fill_in": to_fill,
                      "ids_step_2_must_find": [h["path"] for h in unfilled if is_id(h)]})
        steps.append({"step":  "4_push_structural_pages",
                      "mode":  "would push the structural pages render.py produces "
                               "for this course (other pages stay as Canvas imported "
                               "them and are not re-pushed)",
                      "files": _structural_pages(after_fork),
                      "also_pushed": _instructor_link_pages(after_fork),
                      "why_also": "these carry the previous instructor's Discord / "
                                  "TA-hours links in the imported copy"})
        steps.append({"step": "5_health_check",
                      "mode":  "would run at the end"})
        return {
            "mode": "dry-run (set confirm=True to execute all 5 steps)",
            "ask_instructor": ask,
            "steps": steps,
        }

    # confirm=True — execute the remaining steps.
    try:
        _ensure_env()

        # Step 2: map assignment ids.
        map_res = map_assignment_ids.fn(confirm=True) if hasattr(map_assignment_ids, "fn") else None
        if map_res is None:
            # fallback: call directly (map_assignment_ids is wrapped by the decorator)
            # use the module's function body by re-importing via globals().
            map_res = globals()["map_assignment_ids"].fn(confirm=True)
        steps.append({"step": "2_map_assignment_ids", **map_res})

        # Step 3: render pages.
        render_res = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "render.py")],
            capture_output=True, text=True, cwd=ROOT,
        )
        steps.append({"step":      "3_render_pages",
                      "exit_code": render_res.returncode,
                      "stdout":    render_res.stdout[-800:],
                      "stderr":    render_res.stderr[-400:]})
        if render_res.returncode != 0:
            return {"mode": "failed at render", "steps": steps}

        # Placeholder check: never push a page students would see broken.
        cfg = _load_yaml()
        to_push = _structural_pages(cfg) + _instructor_link_pages(cfg)
        hits = scan_yaml_placeholders(cfg) + scan_page_placeholders(_pages_out(), to_push)
        steps.append({"step": "placeholder_check", "must_fill_in": hits})
        if hits:
            return {
                "mode":    "STOPPED before the push — placeholders remain",
                "message": "Nothing was pushed to Canvas. Ask the instructor for the "
                           "values in must_fill_in (never invent them), then call this "
                           "tool again. discord_invite_url, discord_ta_hours_url and "
                           "class_time can be passed here directly.",
                "must_fill_in":   hits,
                "ask_instructor": ask,
                "steps":          steps,
            }

        # Step 4: push the structural pages (home, syllabus, …) render.py
        # produces for THIS course — CS 270 and CS 574 differ — plus static
        # pages whose imported copy has the previous instructor's links.
        push_results = []
        for fname in to_push:
            r = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "push_to_canvas.py"),
                 "--publish", "--only", fname],
                capture_output=True, text=True, cwd=ROOT,
            )
            push_results.append({"file": fname, "exit_code": r.returncode,
                                 "stdout": r.stdout[-400:], "stderr": r.stderr[-200:]})
        steps.append({"step": "4_push_structural_pages", "results": push_results})

        # Step 5: health check.
        hc = globals()["health_check"].fn()
        steps.append({"step": "5_health_check", **hc})
    except (Exception, SystemExit) as e:
        # map_assignment_ids.fn / health_check.fn skip the wrapper, so a
        # Canvas failure inside them still arrives here as SystemExit.
        msg = _exit_message(e) if isinstance(e, SystemExit) else str(e)
        steps.append({"step": "error", "message": msg})
        return {"mode": "errored", "steps": steps}

    return {
        "mode":    "done",
        "ask_instructor": ask,
        "steps":   steps,
        "summary": f"Onboarded {instructor_name} to course_id={course_id} ({term}). "
                   f"class.yaml forked, assignment ids mapped, pages rendered, "
                   f"structural pages pushed to Canvas, health check complete.",
    }


# ============================================================
# Bootstrap tools — create a course, set its token, print the
# Claude Desktop config snippet. These operate on paths outside
# the server's current COURSE_DIR, so they take explicit args
# rather than relying on get_course_dir().
# ============================================================
import os as _os
import shutil as _shutil
import stat as _stat
import json as _json
import shlex as _shlex


@mcp.tool(description="Create a new course directory from a scrubbed example in "
                      "course-info.examples/. Copies class.yaml (with REPLACE_ME "
                      "placeholders) and pages-src/, and returns the path. "
                      "The Canvas token is shared by all courses (saved once by "
                      "the installer); no per-course .env is needed. The copied class.yaml "
                      "still needs its REPLACE_ME values filled in — use "
                      "set_canvas, set_instructor, etc., after calling this. "
                      "Idempotent: refuses to overwrite an existing class.yaml "
                      "unless overwrite=True.")
@_guarded
def create_course_dir(
    dest: str,
    from_example: str = "cs270",
    overwrite: bool = False,
) -> dict:
    dest_p = Path(dest).expanduser().resolve()
    example_p = ROOT / "course-info.examples" / from_example
    if not example_p.exists():
        return {"mode": "error",
                "message": f"No example at {example_p}. Available: "
                           f"{sorted(p.name for p in (ROOT / 'course-info.examples').iterdir() if p.is_dir())}"}

    class_yaml_dest = dest_p / "class.yaml"
    if class_yaml_dest.exists() and not overwrite:
        return {"mode":    "exists",
                "path":    str(dest_p),
                "message": f"{class_yaml_dest} already exists. Pass overwrite=True "
                           f"to replace, or edit it in place with set_* tools."}

    dest_p.mkdir(parents=True, exist_ok=True)

    copied = []
    example_yaml = example_p / "class.yaml"
    if example_yaml.exists():
        _shutil.copy2(example_yaml, class_yaml_dest)
        copied.append("class.yaml")

    example_pages_src = example_p / "pages-src"
    if example_pages_src.exists():
        dest_pages_src = dest_p / "pages-src"
        dest_pages_src.mkdir(exist_ok=True)
        for p in sorted(example_pages_src.glob("*.html")):
            _shutil.copy2(p, dest_pages_src / p.name)
            copied.append(f"pages-src/{p.name}")

    (dest_p / "pages").mkdir(exist_ok=True)

    token_saved = bool(_token_in(dest_p / ".env") or _token_in(shared_env_path()))
    token_step = ([] if token_saved else [
        "No Canvas token is saved yet. Have the instructor run `canvas-toolkit token` "
        "in Terminal (from a git clone: python3 "
        f"{_shlex.quote(str(ROOT / 'scripts' / 'set_token.py'))}), or re-run the "
        "installer. Do NOT ask for the token in chat."])

    return {
        "mode":        "created",
        "path":        str(dest_p),
        "copied":      copied,
        "token_saved": token_saved,
        "next_steps": token_step + [
            "Ask the instructor for their class time, their own Discord invite and their TA-hours sheet link",
            f"Course imported from a previous instructor: onboard_after_canvas_import(course={str(dest_p)!r}, ...), dry-run first",
            f"Otherwise: set_canvas, set_instructor and set_course(class_time=...), each with course={str(dest_p)!r}",
            "health_check must show no errors before anything is pushed; it lists every REPLACE_ME left",
            "If this folder is under CANVAS_COURSES_ROOT the server already sees it (check list_courses). "
            "Otherwise get a config entry from claude_desktop_mcp_entry or chatgpt_desktop_mcp_entry",
        ],
    }


@mcp.tool(description="AVOID: a token passed here goes through the AI "
                      "provider's chat logs, and it carries all of the "
                      "instructor's Canvas access. Do not ask for a token in "
                      "chat. Preferred: have the instructor run `python3 "
                      "scripts/set_token.py --course <dir>` in Terminal. Use "
                      "this tool only if they insist after hearing that. "
                      "Writes (or updates) CANVAS_TOKEN in a course directory's "
                      ".env file. Creates the file at mode 600 if missing. "
                      "Preserves other variables already in the file. Pass "
                      "course_dir to target a specific course; omit to use "
                      "the server's current $COURSE_DIR.")
@_guarded
def set_canvas_token(
    token: str,
    course_dir: str | None = None,
) -> dict:
    if not token or token == "paste_your_token_here":
        return {"mode": "error", "message": "Refusing to write an empty or placeholder token."}

    cd = Path(course_dir).expanduser().resolve() if course_dir else get_course_dir()
    if not cd.exists():
        return {"mode": "error", "message": f"Course directory does not exist: {cd}"}

    env_path = write_token(cd, token)

    return {
        "mode":    "written",
        "path":    str(env_path),
        "chmod":   "0600",
        "message": f"Wrote CANVAS_TOKEN to {env_path} (token value redacted here).",
    }


def _server_command() -> tuple[str, list[str]]:
    """How an app should launch this server: the installed `canvas-mcp`
    if there is one, else this Python running server.py."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_cct_cli", HERE / "cli.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    return cli.server_command()


@mcp.tool(description="Return the JSON snippet to paste into Claude Desktop's "
                      "claude_desktop_config.json so that this MCP server "
                      "drives a specific course directory. Also returns the "
                      "platform-specific config file path. This tool cannot "
                      "edit the config file itself (Claude reads it at startup "
                      "and it may contain other servers we shouldn't touch). "
                      "For ChatGPT Desktop (macOS), use chatgpt_desktop_mcp_entry.")
@_guarded
def claude_desktop_mcp_entry(
    server_name: str,
    course_dir: str | None = None,
) -> dict:
    import platform as _platform
    cd = Path(course_dir).expanduser().resolve() if course_dir else get_course_dir()
    command, args = _server_command()

    entry = {
        server_name: {
            "command": command,
            "args":    args,
            "env":     {"COURSE_DIR": str(cd)},
        }
    }
    snippet = _json.dumps(entry, indent=2)

    system = _platform.system()
    if system == "Darwin":
        config_path = "~/Library/Application Support/Claude/claude_desktop_config.json"
    elif system == "Windows":
        config_path = "%APPDATA%\\Claude\\claude_desktop_config.json"
    else:
        config_path = "~/.config/Claude/claude_desktop_config.json"

    return {
        "mode":        "ok",
        "config_path": config_path,
        "server_name": server_name,
        "course_dir":  str(cd),
        "snippet":     snippet,
        "instructions": [
            f"Open {config_path}.",
            "Find (or add) the top-level \"mcpServers\" object.",
            "Merge the snippet below into it. For multiple courses, add one "
            "entry per course, each with its own COURSE_DIR.",
            "Save, then restart Claude Desktop.",
        ],
    }


@mcp.tool(description="Return the TOML snippet to paste into ChatGPT Desktop's "
                      "Codex config (~/.codex/config.toml) so that this MCP "
                      "server drives a specific course directory. ChatGPT "
                      "Desktop, the Codex CLI, and the Codex IDE extension "
                      "share one config file. This tool cannot edit the file "
                      "itself (it may contain other servers we shouldn't touch) "
                      "— paste the snippet by hand. For Claude Desktop, use "
                      "claude_desktop_mcp_entry.")
@_guarded
def chatgpt_desktop_mcp_entry(
    server_name: str,
    course_dir: str | None = None,
) -> dict:
    cd = Path(course_dir).expanduser().resolve() if course_dir else get_course_dir()
    command, args = _server_command()

    # TOML by hand: a JSON string is a valid TOML basic string.
    lines = [
        f"[mcp_servers.{server_name}]",
        f"command = {_json.dumps(command)}",
        f"args = [{', '.join(_json.dumps(a) for a in args)}]",
        f"",
        f"[mcp_servers.{server_name}.env]",
        f"COURSE_DIR = {_json.dumps(str(cd))}",
    ]
    snippet = "\n".join(lines)
    config_path = "~/.codex/config.toml"

    return {
        "mode":        "ok",
        "config_path": config_path,
        "server_name": server_name,
        "course_dir":  str(cd),
        "snippet":     snippet,
        "instructions": [
            f"Open {config_path} (create it if it doesn't exist).",
            "Append the snippet below. If there's already an [mcp_servers.*] "
            "table with this name, replace that block.",
            "Save, then fully quit and reopen ChatGPT Desktop.",
            "Verify from ChatGPT by asking what MCP tools are available.",
        ],
    }


# ============================================================
# Class Planner (CanvasSchedulePlugin) integration
#
# The planner keeps its working copy in the instructor's browser, so
# tools can't edit it directly. Two files in the course's Canvas Files
# are the shared ground:
#   schedule-planner.json  written by the planner's Publish (read here)
#   planner-inbox.json     notes (and note-delete requests) queued here; the planner's toolbar
#                          Refresh places them on their days, then removes
#                          them (deleting the file when it's empty)
# Notes are markdown-lite text, not HTML (the planner renders and
# escapes them): blank-line paragraphs, "- " bullets, "1. " lists,
# **bold**, *italic*, `code`, [label](https://...) or
# [label](/courses/...) links.
# ============================================================
PLANNER_SCHEDULE_FILE = "schedule-planner.json"
PLANNER_INBOX_FILE = "planner-inbox.json"


def _planner_find_file(cid: str, name: str):
    files = paginate(f"/courses/{cid}/files?search_term={name}&per_page=50")
    matches = [f for f in files
               if name in ((f.get("display_name") or "").lower(), (f.get("filename") or "").lower())]
    matches.sort(key=lambda f: f.get("created_at") or "", reverse=True)
    return matches[0] if matches else None


def _planner_download_json(cid: str, name: str):
    import json as _json
    import urllib.request
    f = _planner_find_file(cid, name)
    if not f:
        return None
    with urllib.request.urlopen(f["url"]) as r:   # pre-signed download URL
        return _json.loads(r.read().decode("utf-8"))


def _planner_upload_json(cid: str, name: str, data) -> dict:
    import json as _json
    import urllib.error
    import urllib.request
    from upload_file import multipart_body
    payload_bytes = _json.dumps(data, indent=1).encode("utf-8")
    init, _ = api("POST", f"/courses/{cid}/files", body={
        "name": name, "size": len(payload_bytes), "content_type": "application/json",
        "parent_folder_path": "", "on_duplicate": "overwrite",
    })
    boundary, payload = multipart_body(init["upload_params"], name, "application/json", payload_bytes)
    req = urllib.request.Request(init["upload_url"], data=payload, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Upload failed: {e.code} {e.reason}: {e.read().decode('utf-8', 'replace')[:300]}")
    try:
        return _json.loads(raw.decode("utf-8")) if raw else {}
    except Exception:
        return {}


def _planner_html_to_text(html: str) -> str:
    from html.parser import HTMLParser

    class _T(HTMLParser):
        def __init__(self):
            super().__init__()
            self.out = []
        def handle_starttag(self, tag, attrs):
            if tag in ("p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4"):
                self.out.append("\n")
            if tag == "li":
                self.out.append("- ")
        def handle_data(self, d):
            self.out.append(d)

    t = _T()
    t.feed(html or "")
    lines = [ln.strip() for ln in "".join(t.out).splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _planner_inbox(cid: str) -> dict:
    inbox = _planner_download_json(cid, PLANNER_INBOX_FILE) or {}
    notes = inbox.get("notes") if isinstance(inbox, dict) else None
    return {"version": 1, "notes": notes if isinstance(notes, list) else []}


def _planner_html_to_markdown(html: str) -> str:
    """Turn a planner note's HTML back into the markdown-lite that
    planner_add_notes takes, so a moved note keeps its formatting."""
    import re
    from html.parser import HTMLParser

    class _M(HTMLParser):
        def __init__(self):
            super().__init__()
            self.out = []
            self.lists = []          # stack of [kind, counter]
            self.hrefs = []          # stack of href or None per <a>

        def _block(self):
            self.out.append("\n\n")

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag in ("p", "div", "h1", "h2", "h3", "h4", "h5", "h6"):
                self._block()
                if tag.startswith("h"):
                    self.out.append("**")
            elif tag == "br":
                self.out.append("\n")
            elif tag in ("ul", "ol"):
                self._block()
                self.lists.append([tag, 0])
            elif tag == "li":
                self.out.append("\n")
                if self.lists and self.lists[-1][0] == "ol":
                    self.lists[-1][1] += 1
                    self.out.append(f"{self.lists[-1][1]}. ")
                else:
                    self.out.append("- ")
            elif tag in ("strong", "b"):
                self.out.append("**")
            elif tag in ("em", "i"):
                self.out.append("*")
            elif tag == "code":
                self.out.append("`")
            elif tag == "a":
                href = (a.get("href") or "").strip()
                ok = href.startswith(("http://", "https://", "/courses/"))
                self.hrefs.append(href if ok else None)
                if ok:
                    self.out.append("[")

        def handle_endtag(self, tag):
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self.out.append("**")
                self._block()
            elif tag in ("p", "div"):
                self._block()
            elif tag in ("ul", "ol"):
                if self.lists:
                    self.lists.pop()
                self._block()
            elif tag in ("strong", "b"):
                self.out.append("**")
            elif tag in ("em", "i"):
                self.out.append("*")
            elif tag == "code":
                self.out.append("`")
            elif tag == "a":
                href = self.hrefs.pop() if self.hrefs else None
                if href:
                    self.out.append(f"]({href})")

        def handle_data(self, d):
            self.out.append(re.sub(r"\s+", " ", d))

    m = _M()
    m.feed(html or "")
    m.close()
    text = "".join(m.out)
    lines = [ln.strip() for ln in text.split("\n")]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _planner_note_shift_plan(cid: str, days: int, shifted_ids: set) -> dict:
    """Work out which planner notes move with a due-date shift: every note
    on a day that held one of the shifted assignments (as last published
    from the planner), plus queued notes for those days."""
    import uuid
    from datetime import date as _d, timedelta as _td

    sched = _planner_download_json(cid, PLANNER_SCHEDULE_FILE)
    inbox = _planner_inbox(cid)
    if not sched:
        return {"sched": None, "inbox": inbox, "moves": [], "pending": [],
                "skipped": "No published Class Planner schedule, so no notes to move."}
    items = sched.get("items") or {}
    schedule = sched.get("schedule") or {}
    applied = set(sched.get("inboxApplied") or [])
    wanted = {str(i) for i in shifted_ids}

    source_days = sorted(
        d for d, ids in schedule.items()
        if any((items.get(i) or {}).get("type") == "assign"
               and str((items.get(i) or {}).get("canvasId")) in wanted for i in ids))

    def _later(d):
        return (_d.fromisoformat(d) + _td(days=days)).isoformat()

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    moves = []
    for d in source_days:
        ids = schedule.get(d) or []
        first_assign = next((k for k, i in enumerate(ids)
                             if (items.get(i) or {}).get("type") == "assign"), len(ids))
        for k, iid in enumerate(ids):
            it = items.get(iid) or {}
            if it.get("type") != "rich":
                continue
            html = it.get("html") or ""
            text = _planner_html_to_markdown(html)
            if not text:
                continue
            moves.append({
                "note_id": iid, "from": d, "to": _later(d),
                "text": text, "position": "start" if k < first_assign else "end",
                "delete": {"id": uuid.uuid4().hex[:12], "op": "delete", "item_id": iid,
                           "date": d, "expect_html": html, "created_at": now},
                "add": {"id": uuid.uuid4().hex[:12], "date": _later(d), "text": text,
                        "position": "start" if k < first_assign else "end",
                        "created_at": now},
            })

    days_set = set(source_days)
    pending = [n for n in inbox["notes"]
               if n.get("id") not in applied and n.get("op", "add") == "add"
               and n.get("date") in days_set]
    pending = [{"id": n["id"], "from": n["date"], "to": _later(n["date"]),
                "text": n.get("text")} for n in pending]
    return {"sched": sched, "inbox": inbox, "moves": moves, "pending": pending,
            "source_days": source_days}


def _planner_note_shift_preview(cid: str, days: int, shifted_ids: set) -> dict:
    try:
        plan = _planner_note_shift_plan(cid, days, shifted_ids)
    except Exception as e:      # the planner is optional; never block the shift
        return {"skipped": f"Could not read the Class Planner files: {str(e)[:200]}"}
    if plan.get("skipped"):
        return {"skipped": plan["skipped"]}
    return {
        "would_move": [{k: m[k] for k in ("note_id", "from", "to", "text")} for m in plan["moves"]]
                      + [{"queued_id": p["id"], "from": p["from"], "to": p["to"], "text": p["text"]}
                         for p in plan["pending"]],
        "how": ("With confirm=True the notes are queued in planner-inbox.json: each "
                "placed note gets a delete request for its old day and a copy on its "
                "new day. Click Refresh from Canvas in the planner, then Publish."),
    }


def _planner_note_shift_apply(cid: str, days: int, shifted_ids: set) -> dict:
    try:
        plan = _planner_note_shift_plan(cid, days, shifted_ids)
    except Exception as e:
        return {"skipped": f"Could not read the Class Planner files: {str(e)[:200]}"}
    if plan.get("skipped"):
        return {"skipped": plan["skipped"]}
    if not plan["moves"] and not plan["pending"]:
        return {"moved": [], "note": "No planner notes were on the shifted days."}

    applied = set((plan["sched"] or {}).get("inboxApplied") or [])
    retarget = {p["id"]: p["to"] for p in plan["pending"]}
    kept = []
    for n in plan["inbox"]["notes"]:
        if n.get("id") in applied:
            continue
        if n.get("id") in retarget:
            n = {**n, "date": retarget[n["id"]]}
        kept.append(n)
    new = []
    for m in plan["moves"]:
        new += [m["delete"], m["add"]]
    inbox = {"version": 1, "notes": kept + new}
    try:
        _planner_upload_json(cid, PLANNER_INBOX_FILE, inbox)
    except Exception as e:
        return {"error": ("Assignments moved, but the planner notes could not be "
                          f"queued: {str(e)[:200]}. Move them with "
                          "planner_add_notes and planner_delete_notes, or "
                          "in the planner itself.")}
    return {
        "moved": [{k: m[k] for k in ("note_id", "from", "to", "text")} for m in plan["moves"]]
                 + [{"queued_id": p["id"], "from": p["from"], "to": p["to"], "text": p["text"]}
                    for p in plan["pending"]],
        "next_step": ("In the planner, click Refresh from Canvas (toolbar) to move the "
                      "notes, then Publish. A note edited in the planner since the last "
                      "Publish keeps its old copy; delete that one by hand."),
    }


@mcp.tool(description="Read the Class Planner schedule as last PUBLISHED from "
                      "the planner (schedule-planner.json in Canvas Files): one "
                      "entry per class day with holiday, module header, "
                      "assignments and notes (as text, with note_id for "
                      "planner_delete_notes), plus inbox requests (notes to add, "
                      "notes to delete) the planner hasn't picked up yet. "
                      "Unpublished edits in the planner are not visible here. "
                      "Optional start_date/end_date (YYYY-MM-DD) filter. Read-only.")
@_course_param
def planner_read_schedule(start_date: str | None = None, end_date: str | None = None) -> dict:
    _ensure_env()
    cid = _course_id()
    sched = _planner_download_json(cid, PLANNER_SCHEDULE_FILE)
    inbox = _planner_inbox(cid)
    applied = set((sched or {}).get("inboxApplied") or [])
    pending = [
        ({"id": n.get("id"), "op": "delete", "note_id": n.get("item_id"), "date": n.get("date")}
         if n.get("op") == "delete" else n)
        for n in inbox["notes"] if n.get("id") not in applied
    ]
    if not sched:
        return {"published": False, "pending_notes": pending,
                "note": "No published planner schedule yet. Publish from the planner first."}

    setup = sched.get("setup") or {}
    items = sched.get("items") or {}
    schedule = sched.get("schedule") or {}
    holidays = sched.get("holidays") or {}
    modules = sched.get("modules") or {}
    dates = set(schedule) | set(holidays) | set(modules) | set(sched.get("extraDays") or [])
    # include empty teaching days too
    try:
        from datetime import date as _d, timedelta as _td
        codes = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
        days = set(setup.get("classDays") or [])
        d0 = _d.fromisoformat(setup["startDate"]); d1 = _d.fromisoformat(setup["endDate"])
        while d0 <= d1:
            if codes[d0.weekday()] in days:
                dates.add(d0.isoformat())
            d0 += _td(days=1)
    except Exception:
        pass

    out = []
    for d in sorted(dates):
        if (start_date and d < start_date) or (end_date and d > end_date):
            continue
        entries = []
        for iid in schedule.get(d, []):
            it = items.get(iid) or {}
            if it.get("type") == "assign":
                entries.append({"kind": "quiz" if it.get("isQuiz") else "assignment",
                                "title": it.get("title"), "canvas_id": it.get("canvasId")})
            elif it.get("type") == "rich":
                entries.append({"kind": "note", "note_id": iid, "text": _planner_html_to_text(it.get("html"))})
        mod = modules.get(d)
        out.append({
            "date": d,
            "weekday": datetime.fromisoformat(d).strftime("%a"),
            **({"holiday": holidays[d]} if d in holidays else {}),
            **({"module_header": mod.get("title") if isinstance(mod, dict) else mod} if mod else {}),
            "items": entries,
        })
    return {
        "published": True,
        "published_at": sched.get("publishedAt"),
        "course_title": setup.get("courseTitle"),
        "days": out,
        "pending_notes": pending,
    }


@mcp.tool(description="Queue notes for days in the Class Planner. `notes` is a "
                      "list of {date: 'YYYY-MM-DD', text: str, position: 'end'|"
                      "'start' (optional)}. Text is markdown-lite: blank-line "
                      "paragraphs, '- ' bullets, '1. ' lists, **bold**, *italic*, "
                      "`code`, [label](https://...) or [label](/courses/...) links "
                      "(no HTML). Notes land on their days when the instructor "
                      "clicks Refresh from Canvas in the planner toolbar; a date "
                      "that isn't a class day is added as an extra day. Writes "
                      "planner-inbox.json to Canvas Files; the planner removes "
                      "each note from it once placed (and deletes the file when "
                      "empty). Dry-run by default.")
@_course_param
def planner_add_notes(notes: list[dict], confirm: bool = False) -> dict:
    import re
    import uuid
    _ensure_env()
    cid = _course_id()
    clean, errors = [], []
    for i, n in enumerate(notes or []):
        date = str((n or {}).get("date") or "").strip()
        text = str((n or {}).get("text") or "").strip()
        pos = (n or {}).get("position") or "end"
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            errors.append(f"notes[{i}]: date must be YYYY-MM-DD, got {date!r}")
            continue
        try:
            datetime.fromisoformat(date)
        except ValueError:
            errors.append(f"notes[{i}]: {date!r} is not a real date")
            continue
        if not text:
            errors.append(f"notes[{i}]: text is empty")
            continue
        if pos not in ("end", "start"):
            errors.append(f"notes[{i}]: position must be 'end' or 'start'")
            continue
        clean.append({"id": uuid.uuid4().hex[:12], "date": date, "text": text, "position": pos,
                      "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    if errors:
        return {"error": "Fix these and retry; nothing was written.", "problems": errors}
    if not clean:
        return {"error": "No notes given."}

    sched = _planner_download_json(cid, PLANNER_SCHEDULE_FILE) or {}
    setup = sched.get("setup") or {}
    warnings = []
    if setup.get("startDate") and setup.get("endDate"):
        for n in clean:
            if not (setup["startDate"] <= n["date"] <= setup["endDate"]):
                warnings.append(f"{n['date']} is outside the semester ({setup['startDate']} to {setup['endDate']}).")

    if not confirm:
        return {"mode": "dry-run (set confirm=True to queue)", "course_id": cid,
                "would_queue": [{k: n[k] for k in ("date", "position", "text")} for n in clean],
                "warnings": warnings}

    # Drop notes the published planner says it already placed, then append.
    applied = set(sched.get("inboxApplied") or [])
    inbox = _planner_inbox(cid)
    kept = [n for n in inbox["notes"] if n.get("id") not in applied]
    inbox["notes"] = kept + clean
    _planner_upload_json(cid, PLANNER_INBOX_FILE, inbox)
    return {
        "mode": "queued",
        "queued": [{"id": n["id"], "date": n["date"]} for n in clean],
        "pending_total": len(inbox["notes"]),
        "warnings": warnings,
        "next_step": "In the planner, click Refresh from Canvas (toolbar) to place the notes, then Publish.",
    }


@mcp.tool(description="Delete notes from the Class Planner by note_id (from "
                      "planner_read_schedule). A note still waiting in the inbox "
                      "is simply withdrawn; a note already on the planner gets a "
                      "delete request that the planner carries out on its next "
                      "toolbar Refresh from Canvas, as one undoable step. Only "
                      "notes can be deleted, never assignments. The planner skips "
                      "a note the instructor edited after the last Publish. "
                      "Dry-run by default.")
@_course_param
def planner_delete_notes(note_ids: list[str], confirm: bool = False) -> dict:
    import uuid
    _ensure_env()
    cid = _course_id()
    sched = _planner_download_json(cid, PLANNER_SCHEDULE_FILE) or {}
    items = sched.get("items") or {}
    where = {iid: d for d, ids in (sched.get("schedule") or {}).items() for iid in ids}
    applied = set(sched.get("inboxApplied") or [])
    inbox = _planner_inbox(cid)
    pending_adds = {n.get("id"): n for n in inbox["notes"] if n.get("op", "add") == "add"}

    withdraw, requests, problems = [], [], []
    for nid in note_ids or []:
        nid = str(nid).strip()
        raw = nid[len("inbox-"):] if nid.startswith("inbox-") else nid
        if raw in pending_adds and raw not in applied:
            withdraw.append(raw)
            continue
        it = items.get(nid)
        if not it:
            problems.append(f"{nid}: not in the published schedule (publish from the planner first if it's new)")
            continue
        if it.get("type") != "rich":
            problems.append(f"{nid}: is an assignment, not a note; delete assignments in Canvas")
            continue
        requests.append({
            "id": uuid.uuid4().hex[:12], "op": "delete", "item_id": nid,
            "date": where.get(nid), "expect_html": it.get("html") or "",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
    if problems:
        return {"error": "Fix these and retry; nothing was written.", "problems": problems}
    if not withdraw and not requests:
        return {"error": "No note ids given."}

    preview = {
        "withdraw_pending": [{"id": w, "date": pending_adds[w].get("date"), "text": pending_adds[w].get("text")} for w in withdraw],
        "delete_from_planner": [{"note_id": r["item_id"], "date": r["date"],
                                 "text": _planner_html_to_text(r["expect_html"])} for r in requests],
    }
    if not confirm:
        return {"mode": "dry-run (set confirm=True to queue)", "course_id": cid, **preview}

    kept = [n for n in inbox["notes"] if n.get("id") not in applied and n.get("id") not in set(withdraw)]
    inbox["notes"] = kept + requests
    _planner_upload_json(cid, PLANNER_INBOX_FILE, inbox)
    return {
        "mode": "queued", **preview,
        "pending_total": len(inbox["notes"]),
        "next_step": ("In the planner, click Refresh from Canvas (toolbar); the deletions are one "
                      "Undo step there. Then Publish.") if requests else "Withdrawn; nothing to do in the planner.",
    }


@mcp.tool(description="Withdraw queued planner notes (by id, from "
                      "planner_read_schedule's pending_notes or planner_add_notes) "
                      "before the planner picks them up. Notes already placed "
                      "must be deleted in the planner itself. Dry-run by default.")
@_course_param
def planner_remove_pending_notes(ids: list[str], confirm: bool = False) -> dict:
    _ensure_env()
    cid = _course_id()
    inbox = _planner_inbox(cid)
    want = set(ids or [])
    removing = [n for n in inbox["notes"] if n.get("id") in want]
    missing = sorted(want - {n.get("id") for n in removing})
    if not confirm:
        return {"mode": "dry-run (set confirm=True to remove)", "would_remove": removing, "not_found": missing}
    inbox["notes"] = [n for n in inbox["notes"] if n.get("id") not in want]
    _planner_upload_json(cid, PLANNER_INBOX_FILE, inbox)
    return {"mode": "removed", "removed": [n["id"] for n in removing], "not_found": missing,
            "pending_total": len(inbox["notes"])}


# ------------------------------------------------------------
# Entry point
# ------------------------------------------------------------
def main() -> None:
    """Run the server over stdio (the `canvas-mcp` command)."""
    mcp.run("stdio")


if __name__ == "__main__":
    main()
