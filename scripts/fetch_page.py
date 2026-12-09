#!/usr/bin/env python3
"""Pull the current live body of a Canvas page (or the syllabus body)
to stdout. Useful for reviewing what students actually see and for
diffing against the local canvas-*.html files after any WYSIWYG edits.

Examples:
  python3 scripts/fetch_page.py syllabus
  python3 scripts/fetch_page.py course-home > /tmp/current-home.html
  python3 scripts/fetch_page.py schedule | diff - canvas-schedule.html
"""
import argparse
import sys

from _common import load_env, api, add_course_arg, set_course_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_course_arg(parser)
    parser.add_argument('slug',
                        help='Canvas page slug, or "syllabus" for the syllabus body.')
    args = parser.parse_args()

    set_course_dir(args.course)
    _, course, _ = load_env()

    if args.slug == 'syllabus':
        data, _ = api('GET', f'/courses/{course}?include[]=syllabus_body')
        body = data.get('syllabus_body') or ''
    else:
        data, _ = api('GET', f'/courses/{course}/pages/{args.slug}')
        body = data.get('body') or ''

    sys.stdout.write(body)


if __name__ == '__main__':
    main()
