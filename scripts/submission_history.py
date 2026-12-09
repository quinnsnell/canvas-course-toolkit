#!/usr/bin/env python3
"""Print submission timestamps for one Canvas assignment.

zyBooks (and other LTI tools) lock 'submitted_at' at the first partial
grade-passback and keep updating 'graded_at' every time the student
does more work. The Canvas gradebook and Canvas's own 'late' flag are
computed from submitted_at, so a student who started before the due
date but finished after it looks on-time in the gradebook.

This script shows both timestamps side by side and flags when the two
tell different stories.

Columns:
  first_submitted  first time the tool posted anything (locked)
  last_updated     last time the grade changed (effectively when the
                   student finished)
  score            current score
  days_late        calendar days between due date and last_updated,
                   excluding Sundays (so late work submitted only on
                   Sunday counts as 0 days late)

Flags:
  START-LATE       first_submitted is after the due date
  FINISH-LATE      last_updated is after the due date
                   (this is the one that catches the zyBooks case)

Examples:
  python3 scripts/submission_history.py --assignment "Chapter 1"
  python3 scripts/submission_history.py --assignment-id 1471587 --finish-late
  python3 scripts/submission_history.py --assignment "Chapter 1" --student "Smith"
"""
import argparse
from datetime import datetime, timedelta, timezone

from _common import load_env, paginate, find_assignment, add_course_arg, set_course_dir

UTAH = timezone(timedelta(hours=-6))  # America/Denver — close enough for a readout


def parse_iso(s):
    if not s:
        return None
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


def fmt(dt):
    if dt is None:
        return '-'
    return dt.astimezone(UTAH).strftime('%Y-%m-%d %H:%M')


def days_late(due, submitted):
    """Whole calendar days between due and submitted, with Sunday and
    Monday collapsed into a single late day.

    Each day past the due date adds 1, EXCEPT Monday adds 0 if the
    preceding Sunday was also past the due date (they collapse into
    one late day, since students can't submit on Sunday).

    Examples with due=Sat 2026-09-19 23:59 (Utah):
      submitted Sun 2026-09-20 anytime  -> 1
      submitted Mon 2026-09-21 anytime  -> 1  (Sun+Mon = same late day)
      submitted Tue 2026-09-22 anytime  -> 2
      submitted Wed 2026-09-23 anytime  -> 3
      submitted Sat 2026-09-26 anytime  -> 6
      submitted Mon 2026-09-28 anytime  -> 7  (following Sun+Mon = 1)
    """
    if not due or not submitted or submitted <= due:
        return 0
    due_date = due.astimezone(UTAH).date()
    sub_date = submitted.astimezone(UTAH).date()
    if sub_date <= due_date:
        return 0
    count = 0
    d = due_date + timedelta(days=1)
    while d <= sub_date:
        if d.weekday() == 0 and (d - timedelta(days=1)) > due_date:
            # Monday preceded by an already-late Sunday — same late day
            pass
        else:
            count += 1
        d += timedelta(days=1)
    return count


def student_matches(user, query):
    if not query:
        return True
    if query.isdigit() and int(query) == user.get('id'):
        return True
    q = query.lower()
    for field in ('name', 'sortable_name', 'short_name', 'login_id', 'email'):
        v = (user.get(field) or '').lower()
        if q in v:
            return True
    return False


def main():
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='\n'.join(__doc__.splitlines()[2:]),
    )
    add_course_arg(parser)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--assignment', help='Substring match on assignment name.')
    group.add_argument('--assignment-id', type=int, help='Numeric assignment id.')
    parser.add_argument('--student',
                        help='Filter to one student (name, login_id, email, or user_id).')
    parser.add_argument('--finish-late', action='store_true',
                        help='Only show students whose last_updated is after the due date '
                             '(the zyBooks-finished-late case).')
    parser.add_argument('--start-late', action='store_true',
                        help='Only show students whose first_submitted is after the due date.')
    parser.add_argument('--history', action='store_true',
                        help='Also print each entry from submission_history '
                             '(usually only differs for real re-submits, not LTI).')
    args = parser.parse_args()

    set_course_dir(args.course)
    _, course, _ = load_env()

    assn = find_assignment(course, args.assignment or args.assignment_id)
    due = parse_iso(assn.get('due_at'))
    print(f'Assignment: {assn["name"]!r} (id {assn["id"]}), {assn["points_possible"]} pts')
    print(f'Due:        {fmt(due) if due else "(no due date)"}  (Utah time)')
    print()

    subs = paginate(
        f'/courses/{course}/assignments/{assn["id"]}/submissions'
        f'?include[]=submission_history&include[]=user&per_page=100'
    )

    header = f'  {"first_submitted":<17}  {"last_updated":<17}  {"score":>7}  flags'
    print(header)
    print('  ' + '-' * (len(header) - 2))

    printed = 0
    for s in sorted(subs, key=lambda x: (x.get('user') or {}).get('sortable_name') or ''):
        user = s.get('user') or {}
        if not student_matches(user, args.student):
            continue
        submitted = parse_iso(s.get('submitted_at'))
        graded = parse_iso(s.get('graded_at'))
        score = s.get('score')
        if submitted is None and graded is None and score is None:
            continue  # never touched

        start_late = bool(due and submitted and submitted > due)
        finish_late = bool(due and graded and graded > due)

        if args.finish_late and not finish_late:
            continue
        if args.start_late and not start_late:
            continue

        flags = []
        if start_late:
            flags.append('START-LATE')
        if finish_late and not start_late:
            # started on time, finished late — the zyBooks-partial case
            flags.append('FINISH-LATE')
        elif finish_late and start_late:
            # started late, still updating after due (already flagged START-LATE)
            pass

        # Days late is computed off the latest activity (graded_at if we have it,
        # else submitted_at). Sundays are excluded from the count.
        latest = graded or submitted
        d_late = days_late(due, latest)

        display = user.get('sortable_name') or user.get('name') or f'user_id={s.get("user_id")}'
        score_str = f'{score:>7g}' if score is not None else '   -   '
        days_str = f'{d_late:>3}' if (finish_late or start_late) else '  0'
        flag_str = f'  [{", ".join(flags)}]' if flags else ''

        print(f'\n{display}  (user_id={s.get("user_id")})')
        print(f'  {fmt(submitted):<17}  {fmt(graded):<17}  {score_str}   days_late={days_str}{flag_str}')

        if args.history:
            hist = s.get('submission_history') or []
            if len(hist) > 1:
                for h in hist:
                    print(f'    attempt {h.get("attempt")}  '
                          f'submitted={fmt(parse_iso(h.get("submitted_at")))}  '
                          f'graded={fmt(parse_iso(h.get("graded_at")))}  '
                          f'score={h.get("score")}  state={h.get("workflow_state")}')

        printed += 1

    if printed == 0:
        print('\n(No submissions matched the filter.)')
    else:
        print(f'\n{printed} submission(s) shown.')


if __name__ == '__main__':
    main()
