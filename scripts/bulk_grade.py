#!/usr/bin/env python3
"""Post the same grade to every active student for one assignment.

Uses Canvas's async bulk endpoint
(POST /assignments/:id/submissions/update_grades) which returns a
Progress URL; the script polls until completion.

Examples:
  python3 scripts/bulk_grade.py --assignment "Lab Late Days" --grade 4
  python3 scripts/bulk_grade.py --assignment-id 1473008 --grade 4 --yes
"""
import argparse
import sys
import time

from _common import load_env, api, active_student_ids, find_assignment, add_course_arg, set_course_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_course_arg(parser)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--assignment', help='Substring match on assignment name.')
    group.add_argument('--assignment-id', type=int, help='Numeric assignment id.')
    parser.add_argument('--grade', required=True,
                        help='Grade to post (points, percentage, letter, or complete/incomplete).')
    parser.add_argument('--yes', action='store_true',
                        help='Skip the confirmation prompt.')
    parser.add_argument('--dry-run', action='store_true',
                        help='Show what would happen without contacting Canvas for writes.')
    args = parser.parse_args()

    set_course_dir(args.course)
    _, course, _ = load_env()

    assn = find_assignment(course, args.assignment or args.assignment_id)
    user_ids = active_student_ids(course)

    print(f'Assignment: {assn["name"]!r} (id {assn["id"]}), '
          f'{assn["points_possible"]} pts, '
          f'{"PUB" if assn["published"] else "UNPUB"}, '
          f'grading_type={assn["grading_type"]}')
    print(f'Students:   {len(user_ids)} active enrollments')
    print(f'Grade:      {args.grade}')

    if args.dry_run:
        print('(dry-run — no writes.)')
        return

    if not args.yes:
        resp = input('Post this grade to every listed student? [y/N] ')
        if resp.strip().lower() not in ('y', 'yes'):
            sys.exit('Aborted.')

    grade_data = {str(uid): {'posted_grade': args.grade} for uid in user_ids}
    prog, _ = api('POST',
                  f'/courses/{course}/assignments/{assn["id"]}/submissions/update_grades',
                  body={'grade_data': grade_data})
    print(f'Job started: progress id={prog["id"]}')

    prog_url = prog['url']
    for i in range(120):
        time.sleep(3)
        p, _ = api('GET', prog_url)
        if p['workflow_state'] in ('completed', 'failed'):
            print(f'FINAL: {p["workflow_state"]} at {p["completion"]}%')
            if p.get('message'):
                print(f'  message: {p["message"]}')
            break
        print(f'  [{i*3+3}s] {p["workflow_state"]} {p.get("completion")}%')
    else:
        sys.exit('Timed out waiting for the bulk-grade job to finish.')


if __name__ == '__main__':
    main()
