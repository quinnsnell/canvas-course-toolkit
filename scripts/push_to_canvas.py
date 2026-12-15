#!/usr/bin/env python3
"""Push Canvas page HTML fragments to a Canvas course.

Uses PUT /api/v1/courses/:id/pages/:url, which is idempotent:
creates the page if the slug is new, updates it otherwise.
Stdlib only — no pip install.

Required environment variables:
  CANVAS_HOST     e.g. byu.instructure.com
  CANVAS_COURSE   numeric course id (from the course URL)
  CANVAS_TOKEN    personal access token (Account → Settings)

The token lives in <course>/.env (see set_token.py); the host and course
id come from <course>/class.yaml.

Refuses to push a page that still has a placeholder in it (REPLACE_ME,
or a link to course/assignment 0). Fix class.yaml and re-render.

See README.md for full setup.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from _common import (load_env, add_course_arg, set_course_dir, get_course_dir,
                     scan_page_placeholders, format_placeholders)

# filename -> (Canvas page title, Canvas page URL slug)
# Slugs must match what Canvas generates from the title (lowercase, dashes).
SYLLABUS_SLUG = "__syllabus_body__"

PAGES = {
    "canvas-ml-homepage.html":       ("Course Home",       "course-home"),
    "canvas-exam-study-guides.html": ("Exam Study Guides", "exam-study-guides"),
    "canvas-discord-tas.html":       ("Discord and TAs",   "discord-and-tas"),
    "canvas-lab-help.html":          ("Lab Help",          "lab-help"),
    "canvas-old-homework.html":      ("Old Homework Problems and Solutions", "old-homework-problems-and-solutions"),
    # Lab help sub-pages (linked from canvas-lab-help.html)
    "canvas-arff-details.html":                    ("ARFF Details",                                       "arff-details"),
    "canvas-example-graphs.html":                  ("Example Graphs",                                     "example-graphs"),
    "canvas-perceptron-examples.html":             ("Perceptron Examples",                                "perceptron-examples"),
    "canvas-simple-backprop-mlp-example.html":     ("Simple Backprop MLP Example",                        "simple-backprop-mlp-example"),
    "canvas-another-backprop-mlp-example.html":    ("Another Backprop MLP Example",                       "another-backprop-mlp-example"),
    "canvas-c45-decision-tree-example.html":       ("C4.5 Decision Tree Example",                         "c4-dot-5-decision-tree-example"),
    "canvas-another-c45-decision-tree-example.html": ("Another C4.5 Decision Tree Example",               "another-c4-dot-5-decision-tree-example"),
    "canvas-labor-dataset.html":                   ("Labor Dataset",                                      "labor-dataset"),
    "canvas-kmeans-debug-labor.html":              ("K-means debug output for Labor dataset",             "k-means-debug-output-for-labor-dataset"),
    "canvas-single-link-debug-labor.html":         ("Single-link HAC debug output for Labor dataset",     "single-link-hac-debug-output-for-labor-dataset"),
    "canvas-complete-link-debug-labor.html":       ("Complete-link HAC debug output for Labor dataset",   "complete-link-hac-debug-output-for-labor-dataset"),
    "canvas-syllabus.html":          ("Syllabus",          SYLLABUS_SLUG),
}


def _pages_from_yaml():
    """Read class.yaml's `pages.canvas_slugs` section and return a dict
    of {filename: (title, slug)}. Returns {} if the section is absent.

    Format in class.yaml:
      pages:
        canvas_slugs:
          canvas-nlp-homepage.html: ["Course Home", "canvas-nlp-homepage"]
          ...
    """
    from _common import class_yaml_path
    path = class_yaml_path()
    if not path.exists():
        return {}
    import re
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^pages:\s*\n((?:[ \t]+.*\n)+)", text, re.M)
    if not m:
        return {}
    body = m.group(1)
    cs_m = re.search(r"^\s+canvas_slugs:\s*\n((?:\s+.*\n)+)", body, re.M)
    if not cs_m:
        return {}
    out = {}
    for line in cs_m.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        entry_m = re.match(
            r"([\w\-./]+):\s*\[\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\]",
            stripped,
        )
        if entry_m:
            filename, title, slug = entry_m.group(1), entry_m.group(2), entry_m.group(3)
            out[filename] = (title, slug)
    return out


def files_to_push(only=None):
    """(filenames, pages_map) for a push. class.yaml's pages.canvas_slugs
    (if any) is merged over the built-in PAGES dict, so a course can
    declare its own filename -> (title, slug) entries."""
    pages_map = dict(PAGES)
    pages_map.update(_pages_from_yaml())
    return ([only] if only else list(pages_map)), pages_map


def canvas_request(method, host, token, path, body=None):
    url = f"https://{host}/api/v1{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        sys.exit(f"Canvas API {method} {path} failed: {e.code} {e.reason}\n{detail}")
    except urllib.error.URLError as e:
        sys.exit(f"Network error talking to Canvas ({host}): {e.reason}")


def verify(host, token, course_id):
    course = canvas_request("GET", host, token, f"/courses/{course_id}")
    print(f"Connected to Canvas: '{course['name']}' (course id {course['id']})")


def push_page(host, token, course_id, filename, title, slug, publish, dry_run, pages_dir):
    src = pages_dir / filename
    if not src.exists():
        sys.exit(f"File not found: {src}")
    body_html = src.read_text(encoding="utf-8")
    is_syllabus = slug == SYLLABUS_SLUG
    dest = "Syllabus tab (course.syllabus_body)" if is_syllabus else f"slug={slug}"
    state = "publish" if publish else "leave publish state as-is"
    if dry_run:
        note = "" if is_syllabus else f", {state}"
        print(f"  would push: {filename} -> '{title}' ({dest}{note}, {len(body_html)} bytes)")
        return
    if is_syllabus:
        print(f"  pushing:    {filename} -> {dest}")
        canvas_request(
            "PUT", host, token, f"/courses/{course_id}",
            body={"course": {"syllabus_body": body_html}},
        )
        print(f"              https://{host}/courses/{course_id}/assignments/syllabus")
        return
    print(f"  pushing:    {filename} -> '{title}' (slug={slug}, {state})")
    wiki_page = {"title": title, "body": body_html}
    if publish:
        wiki_page["published"] = True
    payload = {"wiki_page": wiki_page}
    result = canvas_request(
        "PUT", host, token, f"/courses/{course_id}/pages/{slug}", body=payload
    )
    print(f"              {result.get('html_url', '(no url returned)')}")


def main():
    parser = argparse.ArgumentParser(
        description="Push Canvas HTML pages to a course. See README.md."
    )
    add_course_arg(parser)
    parser.add_argument(
        "--only", metavar="FILE",
        help="Push only this file (default: all pages listed in PAGES)."
    )
    parser.add_argument(
        "--publish", action="store_true",
        help="Publish pages after push. Default leaves the current publish state alone."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would happen without contacting Canvas for writes."
    )
    args = parser.parse_args()

    set_course_dir(args.course)
    host, course_id, token = load_env()
    pages_dir = get_course_dir() / "pages"

    files, pages_map = files_to_push(args.only)
    if args.only and args.only not in pages_map:
        sys.exit(
            f"Unknown file: {args.only}\n"
            f"Known files: {', '.join(pages_map)}\n"
            f"(Add new entries under pages.canvas_slugs in class.yaml.)"
        )

    # Checked before anything is sent, so a bad page never leaves a
    # half-finished push behind.
    if course_id == "0":
        sys.exit("BLOCKED: course.canvas.course_id in class.yaml is 0. "
                 "Set it to the number in your Canvas course URL.")
    hits = scan_page_placeholders(pages_dir, files)
    if hits:
        sys.exit(
            "BLOCKED: nothing was pushed. Students would see these placeholders:\n"
            f"{format_placeholders(hits)}\n"
            "Fill in the matching values in class.yaml, run render.py, and try again."
        )

    verify(host, token, course_id)

    for filename in files:
        title, slug = pages_map[filename]
        push_page(host, token, course_id, filename, title, slug, args.publish, args.dry_run, pages_dir)

    print("Done.")


if __name__ == "__main__":
    main()
