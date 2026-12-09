#!/usr/bin/env python3
"""Copy a live course directory into course-info.examples/<slug>/ with
sensitive fields scrubbed, so a new instructor can clone the toolkit
and use the example as a starter.

What gets copied:
  - class.yaml, with scrub-list fields replaced by placeholders
  - pages-src/*.html, verbatim (already-public Canvas content)

What gets stripped:
  - discord.invite_url                  → REPLACE_ME placeholder
  - discord.ta_hours.spreadsheet_url    → REPLACE_ME placeholder
  - instructor.email                    → REPLACE_ME placeholder
  - canvas.course_id                    → REPLACE_ME placeholder
  - canvas_assignment_ids.*             → 0

Examples:
  python3 scripts/sync_example.py --course ~/classes/cs270
  python3 scripts/sync_example.py --course ~/classes/cs270 --dry-run
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

from _common import add_course_arg, set_course_dir, get_course_dir

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXAMPLES_ROOT = ROOT / "course-info.examples"


SCRUB_RULES = [
    # (regex,                                                replacement line)
    (re.compile(r'^(\s*invite_url:\s*).*$',           re.M), r'\1"https://discord.gg/REPLACE_ME"'),
    (re.compile(r'^(\s*spreadsheet_url:\s*).*$',      re.M), r'\1"https://docs.google.com/spreadsheets/d/REPLACE_ME"'),
    (re.compile(r'^(\s*email:\s*).*$',                re.M), r'\1"REPLACE_ME@example.edu"'),
    (re.compile(r'^(\s*course_id:\s*)\d+\s*$',        re.M), r'\g<1>0  # TODO: set to this course Canvas id'),
    # Any assignment id → 0
    (re.compile(r'^(\s+\w+:\s*)\d{5,}\s*$',           re.M), r'\g<1>0'),
]


def scrub_yaml_text(text):
    for pat, repl in SCRUB_RULES:
        text = pat.sub(repl, text)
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
            shutil.copy2(p_, dest_pages / p_.name)
            print(f"copy   {p_.name}")

    print("Done. Review the diff before committing:")
    print(f"  git diff -- {dest.relative_to(ROOT.parent)}")


if __name__ == "__main__":
    main()
