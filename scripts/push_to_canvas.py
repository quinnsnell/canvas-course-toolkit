#!/usr/bin/env python3
"""Push Canvas page HTML fragments to a Canvas course.

Uses PUT /api/v1/courses/:id/pages/:url, which is idempotent:
creates the page if the slug is new, updates it otherwise.
Stdlib only — no pip install.

Required environment variables:
  CANVAS_HOST     e.g. byu.instructure.com
  CANVAS_COURSE   numeric course id (from the course URL)
  CANVAS_TOKEN    personal access token (Account → Settings)

These can be exported in the shell or placed in a .env file next to
this script (see .env.example). Values already in the environment take
precedence over the .env file.

See README.md for full setup.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                      # Canvas/
COURSE_INFO = ROOT / "course-info"      # per-course data
PAGES_DIR = COURSE_INFO / "pages"       # canvas-*.html — the push destination
ENV_PATH = ROOT / ".env"                # .env lives at the repo root


def load_dotenv(path):
    """Populate os.environ from a KEY=value file. Does not overwrite existing vars."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        os.environ.setdefault(key, val)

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


def push_page(host, token, course_id, filename, title, slug, publish, dry_run):
    src = PAGES_DIR / filename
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

    load_dotenv(ENV_PATH)

    host = os.environ.get("CANVAS_HOST")
    course_id = os.environ.get("CANVAS_COURSE")
    token = os.environ.get("CANVAS_TOKEN")
    missing = [
        name for name, val in (
            ("CANVAS_HOST", host),
            ("CANVAS_COURSE", course_id),
            ("CANVAS_TOKEN", token),
        ) if not val
    ]
    if missing:
        sys.exit(
            f"Missing environment variables: {', '.join(missing)}\n"
            "Copy .env.example to .env and fill it in, or export them in the shell.\n"
            "See README.md for setup."
        )

    verify(host, token, course_id)

    if args.only:
        if args.only not in PAGES:
            sys.exit(
                f"Unknown file: {args.only}\n"
                f"Known files: {', '.join(PAGES)}"
            )
        files = [args.only]
    else:
        files = list(PAGES)

    for filename in files:
        title, slug = PAGES[filename]
        push_page(host, token, course_id, filename, title, slug, args.publish, args.dry_run)

    print("Done.")


if __name__ == "__main__":
    main()
