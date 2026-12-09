#!/usr/bin/env python3
"""Print all assignments grouped by assignment group, with due date,
points, and published state. Handy for finding an assignment id or
spot-checking that everything is where it should be.

Examples:
  python3 scripts/list_assignments.py
  python3 scripts/list_assignments.py --unpublished-only
"""
import argparse

from _common import load_env, api, add_course_arg, set_course_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_course_arg(parser)
    parser.add_argument('--unpublished-only', action='store_true',
                        help='Only show unpublished assignments.')
    args = parser.parse_args()

    set_course_dir(args.course)
    _, course, _ = load_env()

    groups, _ = api('GET',
                    f'/courses/{course}/assignment_groups?include[]=assignments&per_page=50')
    for g in groups:
        assns = g.get('assignments', [])
        if args.unpublished_only:
            assns = [a for a in assns if not a['published']]
        if not assns:
            continue
        print(f'\n=== {g["name"]} (weight={g.get("group_weight", 0)}%) ===')
        for a in sorted(assns, key=lambda x: (x.get('due_at') or 'zzz')):
            pub = 'PUB  ' if a['published'] else 'unpub'
            due = (a.get('due_at') or '')[:10] or '(no due)'
            pts = a['points_possible'] or 0
            print(f'  {pub}  {due}  {pts:>6} pts  id={a["id"]:<10}  {a["name"]}')


if __name__ == '__main__':
    main()
