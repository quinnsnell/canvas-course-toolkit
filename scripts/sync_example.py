#!/usr/bin/env python3
"""Copy a live course directory into course-info.examples/<slug>/ with
sensitive fields scrubbed, so a new instructor can clone the toolkit
and use the example as a starter.

What gets copied:
  - class.yaml, with scrub-list fields replaced by placeholders
  - pages-src/*.html, with Discord / Google Sheets links and this
    course's Canvas id swapped for the tokens render.py fills in

What gets stripped:
  - discord.invite_url                  → REPLACE_ME placeholder
  - discord.ta_hours.spreadsheet_url    → REPLACE_ME placeholder
  - instructor.name, instructor.email   → REPLACE_ME placeholder
  - course.class_time                   → "" (each instructor sets their own)
  - canvas.course_id                    → 0
  - canvas_assignment_ids.*             → 0

Examples:
  python3 scripts/sync_example.py --course ~/classes/cs270
  python3 scripts/sync_example.py --course ~/classes/cs270 --dry-run
"""
import argparse
import re
import sys
from pathlib import Path

from _common import add_course_arg, set_course_dir, get_course_dir, _course_from_yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXAMPLES_ROOT = ROOT / "course-info.examples"


SCRUB_RULES = [
    # (regex,                                                replacement line)
    (re.compile(r'^(\s*invite_url:\s*).*$',           re.M), r'\1"https://discord.gg/REPLACE_ME"'),
    (re.compile(r'^(\s*spreadsheet_url:\s*).*$',      re.M), r'\1"https://docs.google.com/spreadsheets/d/REPLACE_ME"'),
    (re.compile(r'^(\s*email:\s*).*$',                re.M), r'\1"REPLACE_ME@example.edu"'),
    # name: only inside the top-level instructor: block
    (re.compile(r'^(instructor:[^\n]*\n(?:[ \t]+[^\n]*\n)*?[ \t]+name:[ \t]*)[^\n]*$', re.M), r'\1"REPLACE_ME"'),
    (re.compile(r'^([ \t]*course_id:[ \t]*)\d+.*$',   re.M), r'\g<1>0  # TODO: set to this course Canvas id'),
    (re.compile(r'^([ \t]+class_time:[ \t]*).*$',     re.M), r'\1""'),
    # Any assignment id → 0
    (re.compile(r'^([ \t]+[\w"\'-]+:[ \t]*)\d{5,}[ \t]*(#.*)?$', re.M), r'\g<1>0'),
]

CLASS_TIME_BLOCK = """\
  # When the class meets, 24-hour "HH:MM-HH:MM" (e.g. "09:30-10:45").
  # Sets the open/close window for in-class quizzes. Ask; don't guess.
  class_time: ""
  class_tz: "America/Denver"
"""

# Links that belong to one instructor → tokens render.py fills in from class.yaml.
PAGE_RULES = [
    (re.compile(r'https?://(?:www\.)?discord\.(?:gg|com/invite)/[^\s"\'<>]+'), "{{DISCORD_INVITE_URL}}"),
    (re.compile(r'https?://docs\.google\.com/spreadsheets/[^\s"\'<>]+'),      "{{TA_HOURS_URL}}"),
]


def scrub_yaml_text(text):
    for pat, repl in SCRUB_RULES:
        text = pat.sub(repl, text)
    if not re.search(r'^[ \t]+class_time:', text, re.M):
        text = re.sub(r'^([ \t]+term:[^\n]*\n)', lambda m: m.group(1) + CLASS_TIME_BLOCK,
                      text, count=1, flags=re.M)
    return text


def scrub_page_text(text, course_id=None):
    for pat, token in PAGE_RULES:
        text = pat.sub(token, text)
    if course_id:
        text = re.sub(rf'/courses/{course_id}\b', '/courses/{{COURSE_ID}}', text)
    return text


def course_slug_from_yaml(text):
    m = re.search(r'^\s*code:\s*["\']?([^"\'\n#]+)', text, re.M)
    if not m:
        return None
    return m.group(1).strip().lower().replace(" ", "")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_course_arg(p, help="Live course directory to copy from.")
    p.add_argument("--slug", help="Target slug under course-info.examples/ (default: derived from course.code).")
    p.add_argument("--dry-run", action="store_true", help="Show what would be written without writing.")
    args = p.parse_args()

    set_course_dir(args.course)
    src = get_course_dir()
    src_yaml = src / "class.yaml"
    if not src_yaml.exists():
        sys.exit(f"No class.yaml in {src}")

    text = src_yaml.read_text(encoding="utf-8")
    slug = args.slug or course_slug_from_yaml(text)
    if not slug:
        sys.exit("Could not derive course slug from class.yaml; pass --slug.")

    dest = EXAMPLES_ROOT / slug
    dest_yaml = dest / "class.yaml"
    dest_pages = dest / "pages-src"

    scrubbed = scrub_yaml_text(text)
    _, course_id = _course_from_yaml()

    if args.dry_run:
        print(f"Would write {dest_yaml} ({len(scrubbed)} bytes)")
        if (src / "pages-src").exists():
            for p_ in sorted((src / "pages-src").glob("*.html")):
                print(f"Would copy  {p_.name} -> {dest_pages / p_.name}")
        return

    dest.mkdir(parents=True, exist_ok=True)
    dest_yaml.write_text(scrubbed, encoding="utf-8")
    print(f"wrote  {dest_yaml}")

    if (src / "pages-src").exists():
        dest_pages.mkdir(exist_ok=True)
        for p_ in sorted((src / "pages-src").glob("*.html")):
            (dest_pages / p_.name).write_text(
                scrub_page_text(p_.read_text(encoding="utf-8"), course_id), encoding="utf-8")
            print(f"copy   {p_.name}")

    print("Done. Review the diff before committing:")
    print(f"  git diff -- {dest.relative_to(ROOT.parent)}")


if __name__ == "__main__":
    main()
