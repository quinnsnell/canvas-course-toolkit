#!/usr/bin/env python3
"""Render course pages from <course>/class.yaml + Jinja templates.

Produces the <course>/pages/ directory that push_to_canvas.py reads.
For each page:

  - Structural pages (home, syllabus) render from templates/pages/*.j2
    using the merged context of class.yaml + the institution's
    boilerplate bundle (templates/boilerplate/<slug>.yaml).

  - Static pages copy verbatim from <course>/pages-src/*.html.
    These are discipline- or course-specific pages whose content
    doesn't fit a template cleanly (exam study guide, lab help,
    debug-output examples, etc.).

Output:
  - <course>/pages/*.html — the complete set, ready for push.

Usage:
  python3 scripts/render.py                      # build in place
  python3 scripts/render.py --out /tmp/rendered  # build elsewhere, for diffing
  python3 scripts/render.py --only canvas-ml-homepage.html
  python3 scripts/render.py --check              # render and diff against existing, exit nonzero if any differ
"""
import argparse
import difflib
import filecmp
import shutil
import sys
from pathlib import Path

try:
    import jinja2
except ImportError:
    sys.exit("jinja2 is required. Run: python3 -m pip install --user jinja2")

try:
    from ruamel.yaml import YAML
except ImportError:
    sys.exit("ruamel.yaml is required. Run: python3 -m pip install --user ruamel.yaml")

from _common import add_course_arg, set_course_dir, get_course_dir

HERE          = Path(__file__).resolve().parent
ROOT          = HERE.parent
TEMPLATES_DIR = ROOT / "templates" / "pages"
BOILERPLATE   = ROOT / "templates" / "boilerplate"

# Reference pages committed to the repo but kept out of any one
# course's active pages-src/. render.py reads from these when the
# active pages-src/ doesn't contain a file — which lets a course
# inherit the canonical repo's example content without duplicating
# it, and lets new-course adopters start with an empty pages-src/.
# Example slug (e.g. "cs270") comes from course.code lowercased and
# space-stripped.
EXAMPLES_ROOT = ROOT / "course-info.examples"

# Maps each structural .j2 template filename to the Canvas page filename
# it produces. Hand-authored pages do not appear here.
STRUCTURAL = {
    "canvas-ml-homepage.html.j2": "canvas-ml-homepage.html",
    "canvas-syllabus.html.j2":    "canvas-syllabus.html",
}


def load_yaml(path):
    yaml = YAML(typ="rt")
    return yaml.load(path.read_text(encoding="utf-8"))


def build_context():
    """Load class.yaml and merge the referenced boilerplate bundle."""
    ctx = load_yaml(get_course_dir() / "class.yaml")

    # Merge institution boilerplate blocks.
    #   course.institution.boilerplate → slug
    #   Defaults blocks come from templates/boilerplate/<slug>.yaml
    #   Course-local overrides live in institution_policies (same `id` wins).
    boilerplate_slug = (ctx.get("course", {}) or {}).get("institution", {}).get("boilerplate")
    if boilerplate_slug:
        boilerplate_path = BOILERPLATE / f"{boilerplate_slug}.yaml"
        if not boilerplate_path.exists():
            sys.exit(f"Boilerplate bundle not found: {boilerplate_path}")
        base_blocks = load_yaml(boilerplate_path)["blocks"]
    else:
        base_blocks = []

    overrides = {b["id"]: b for b in (ctx.get("institution_policies") or [])}
    merged = []
    for b in base_blocks:
        if b["id"] in overrides:
            merged.append(overrides.pop(b["id"]))
        else:
            merged.append(b)
    # Any override whose id did not match a base block is appended at the end.
    merged.extend(overrides.values())
    ctx["institution_policies_merged"] = merged

    return ctx


def _effective_structural(context):
    """If class.yaml has `pages.structural: [template.j2, ...]`, use that;
    otherwise fall back to the default STRUCTURAL map. Each template name
    `canvas-X.html.j2` is paired with its output name `canvas-X.html`."""
    override = ((context.get("pages") or {}).get("structural")) or None
    if override is None:
        return STRUCTURAL
    return {t: t.removesuffix(".j2") for t in override}


def render_structural(env, context, out_dir, only=None):
    """Render each structural template. Returns list of (path, bytes_written)."""
    out = []
    for tmpl_name, out_name in _effective_structural(context).items():
        if only and out_name != only:
            continue
        tmpl = env.get_template(tmpl_name)
        rendered = tmpl.render(**context)
        dest = out_dir / out_name
        dest.write_text(rendered, encoding="utf-8")
        out.append((dest, len(rendered.encode("utf-8"))))
    return out


def _static_sources(course_slug=None):
    """Yield (name, Path) for every hand-authored static page the
    renderer should copy, preferring active pages-src/ and falling
    back to course-info.examples/<slug>/pages-src/ when a file isn't
    in the active directory."""
    seen = set()
    pages_src = get_course_dir() / "pages-src"
    if pages_src.exists():
        for p in sorted(pages_src.glob("*.html")):
            seen.add(p.name)
            yield p.name, p
    if course_slug:
        fallback = ROOT / "course-info.examples" / course_slug / "pages-src"
        if fallback.exists():
            for p in sorted(fallback.glob("*.html")):
                if p.name not in seen:
                    yield p.name, p


def instructor_link_pages(cfg):
    """Static pages that carry the instructor's own links (Discord, TA
    hours). A Canvas import brings the PREVIOUS instructor's copy of
    these, so onboarding has to push them again."""
    slug = ((cfg.get("course") or {}).get("code") or "").lower().replace(" ", "") or None
    return [
        name for name, src in _static_sources(course_slug=slug)
        if any(t in src.read_text(encoding="utf-8")
               for t in ("{{DISCORD_INVITE_URL}}", "{{TA_HOURS_URL}}"))
    ]


def copy_static(out_dir, only=None, course_id=None, course_slug=None, discord=None):
    """Copy every hand-authored page into out_dir. Reads from the active
    <course>/pages-src/ first, then from
    course-info.examples/<course_slug>/pages-src/ for any file not in
    the active directory. Static pages stay portable across courses by
    using these tokens, filled in from class.yaml:
      {{COURSE_ID}}            course.canvas.course_id
      {{DISCORD_INVITE_URL}}   discord.invite_url
      {{TA_HOURS_URL}}         discord.ta_hours.spreadsheet_url
    An unset link becomes REPLACE_ME, which push_to_canvas.py refuses to
    push, so a dead button can't reach students.
    """
    discord = discord or {}
    tokens = {
        "{{DISCORD_INVITE_URL}}": discord.get("invite_url") or "REPLACE_ME",
        "{{TA_HOURS_URL}}": (discord.get("ta_hours") or {}).get("spreadsheet_url") or "REPLACE_ME",
    }
    if course_id is not None:
        tokens["{{COURSE_ID}}"] = str(course_id)
    out = []
    for name, src in _static_sources(course_slug=course_slug):
        if only and name != only:
            continue
        dest = out_dir / name
        text = src.read_text(encoding="utf-8")
        for token, value in tokens.items():
            text = text.replace(token, value)
        dest.write_text(text, encoding="utf-8")
        out.append((dest, dest.stat().st_size))
    return out


def diff_against(out_dir, baseline_dir):
    """Compare each file in out_dir against baseline_dir. Returns list of mismatches."""
    mismatches = []
    for f in sorted(out_dir.glob("*.html")):
        baseline = baseline_dir / f.name
        if not baseline.exists():
            mismatches.append((f.name, "new file (not in baseline)"))
            continue
        if not filecmp.cmp(f, baseline, shallow=False):
            a = baseline.read_text(encoding="utf-8").splitlines(keepends=True)
            b = f.read_text(encoding="utf-8").splitlines(keepends=True)
            diff = list(difflib.unified_diff(a, b, fromfile=str(baseline), tofile=str(f), n=2))
            mismatches.append((f.name, "".join(diff[:40])))
    return mismatches


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_course_arg(p)
    p.add_argument("--out", type=Path, default=None,
                   help="Output directory (default: <course_dir>/pages).")
    p.add_argument("--only", metavar="FILE",
                   help="Render/copy only this page (filename, not path).")
    p.add_argument("--check", action="store_true",
                   help="Render to a temp dir and diff against <course_dir>/pages/. Exit nonzero on any difference.")
    args = p.parse_args()

    set_course_dir(args.course)
    course_dir = get_course_dir()
    class_yaml = course_dir / "class.yaml"
    pages_out  = course_dir / "pages"
    if args.out is None:
        args.out = pages_out

    if not class_yaml.exists():
        sys.exit(f"Missing {class_yaml}. Create one from templates/NEW-COURSE.md.")

    if args.check:
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="canvas-render-"))
        args.out = tmp
        print(f"Rendering to {tmp} for check...")

    args.out.mkdir(parents=True, exist_ok=True)

    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=False,                 # all string fields in class.yaml are trusted HTML
        keep_trailing_newline=True,
        trim_blocks=False,
        lstrip_blocks=False,
    )
    # Filter: convert the common unicode typography characters a human
    # would type in yaml into the HTML entities Canvas already stores
    # for existing hand-authored pages. Keeps the rendered byte stream
    # consistent with the pre-renderer pages regardless of how the yaml
    # was keyed in.
    _PUNCT = {
        "—": "&mdash;",   # —
        "–": "&ndash;",   # –
        "·": "&middot;",  # ·
        "…": "&hellip;",  # …
    }
    def _canvas_entities(s):
        if not isinstance(s, str):
            return s
        for k, v in _PUNCT.items():
            s = s.replace(k, v)
        return s
    env.filters["canvas"] = _canvas_entities

    # Also apply the filter as a global post-pass on each rendered page.
    # This means a template author doesn't have to remember to
    # `| canvas` every variable — the post-pass guarantees it.
    _render_structural_orig = render_structural
    def render_structural_with_post(env, context, out_dir, only=None):
        results = []
        for tmpl_name, out_name in _effective_structural(context).items():
            if only and out_name != only:
                continue
            tmpl = env.get_template(tmpl_name)
            rendered = _canvas_entities(tmpl.render(**context))
            rendered = rendered.rstrip("\n") + "\n"      # exactly one trailing newline
            dest = out_dir / out_name
            dest.write_text(rendered, encoding="utf-8")
            results.append((dest, len(rendered.encode("utf-8"))))
        return results

    context = build_context()

    # Resolve Jinja expressions that live inside yaml string values
    # (e.g. ai_policy.exam_note contains "{{ course.canvas.course_id }}").
    # One pre-pass renders each string field against the full context,
    # so that the page templates see fully-resolved strings.
    def resolve_strings(node, ctx):
        if isinstance(node, str):
            if "{{" not in node and "{%" not in node:
                return node
            try:
                return env.from_string(node).render(**ctx)
            except jinja2.TemplateSyntaxError:
                return node
        if isinstance(node, list):
            return [resolve_strings(x, ctx) for x in node]
        if isinstance(node, dict):
            return {k: resolve_strings(v, ctx) for k, v in node.items()}
        return node
    context = resolve_strings(context, context)

    cid = (context.get("course", {}) or {}).get("canvas", {}).get("course_id")
    # Example-pages slug is derived from course.code — "CS 270" → "cs270".
    ccode = (context.get("course", {}) or {}).get("code", "") or ""
    course_slug = ccode.lower().replace(" ", "") or None

    produced = []
    produced += render_structural_with_post(env, context, args.out, only=args.only)
    produced += copy_static(args.out, only=args.only, course_id=cid, course_slug=course_slug,
                            discord=context.get("discord"))

    if not args.check:
        print(f"Rendered {len(produced)} page(s) to {args.out}:")
        for path, size in produced:
            tag = "render" if path.name.replace(".html", ".html.j2") in STRUCTURAL else "copy  "
            print(f"  {tag}  {path.name:50s}  {size:>7} bytes")
        return

    # --check: diff against the live tree
    mismatches = diff_against(args.out, pages_out)
    if not mismatches:
        print(f"OK — rendered output matches {pages_out} byte-for-byte.")
        shutil.rmtree(args.out)
        return
    print(f"MISMATCH — {len(mismatches)} file(s) differ:\n")
    for name, snippet in mismatches:
        print(f"=== {name} ===")
        print(snippet[:4000] if snippet else "(no diff shown)")
        print()
    print(f"Rendered copy kept at {args.out} for inspection.")
    sys.exit(1)


if __name__ == "__main__":
    main()
