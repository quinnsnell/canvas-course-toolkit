#!/usr/bin/env python3
"""At-risk student report for CS 270 — pulls live data from Canvas.

Flags students on four dimensions:

  OVERALL          current course percentage is below --overall-threshold
  LABS             sum of lab scores / sum of lab points is below --lab-threshold
  ZYBOOKS          same math for the Zybooks assignment group
  QUIZ ATTENDANCE  fraction of past-due Quiz assignments the student has
                   submitted is below --quiz-attendance-threshold
                   (proxy for attending in-class days)

Missing scores on past-due assignments count as 0 for the group percentage.
A quiz is considered "attended" if the student has submitted it at all —
even a wrong answer counts as attendance.

The script prints names and ids to stdout (or to --out) because that is
what the report is for. Run it locally; do not paste the output into chat.
Use --dry-run to get aggregate counts only, with no names.

Thresholds and group names can be tuned via flags.

Usage
-----
    python3 scripts/at_risk_report.py
    python3 scripts/at_risk_report.py --overall-threshold 65 --out /tmp/at-risk.txt
    python3 scripts/at_risk_report.py --dry-run
"""
import argparse
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from _common import load_env, api, paginate, add_course_arg, set_course_dir


def parse_iso(s):
    if not s: return None
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


def fmt_name(student):
    name = student.get('sortable_name') or student.get('name') or '?'
    uid = student.get('id') or student.get('user_id')
    return f'  {name:35s}  user_id={uid:<8}'


def main():
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='\n'.join(__doc__.splitlines()[2:]),
    )
    add_course_arg(p)
    p.add_argument('--overall-threshold',         type=float, default=70.0,
                   help='Overall course %% threshold (default: 70).')
    p.add_argument('--lab-threshold',             type=float, default=70.0,
                   help='Labs group %% threshold (default: 70).')
    p.add_argument('--zybooks-threshold',         type=float, default=70.0,
                   help='Zybooks group %% threshold (default: 70).')
    p.add_argument('--quiz-attendance-threshold', type=float, default=50.0,
                   help='Quiz attendance %% threshold (default: 50).')
    p.add_argument('--labs-group',    default='Labs',
                   help='Assignment group name for labs (default: "Labs").')
    p.add_argument('--zybooks-group', default='Zybooks',
                   help='Assignment group name for zyBooks (default: "Zybooks").')
    p.add_argument('--quiz-group',    default='Quiz',
                   help='Assignment group name for in-class quizzes (default: "Quiz").')
    p.add_argument('--dry-run', action='store_true',
                   help='Print aggregate counts only; no student names.')
    p.add_argument('--out', type=Path,
                   help='Write the report to this file instead of stdout.')
    args = p.parse_args()

    set_course_dir(args.course)
    _, course, _ = load_env()
    out = args.out.open('w') if args.out else sys.stdout

    def say(s=''):
        print(s, file=out)

    # 1) Active students + overall grade
    enrollments = paginate(
        f'/courses/{course}/enrollments'
        f'?type[]=StudentEnrollment&state[]=active'
        f'&include[]=user&include[]=grades&per_page=100'
    )
    students = {}   # user_id -> dict
    for e in enrollments:
        uid = e['user_id']
        if uid in students:
            continue
        u = e.get('user') or {}
        grades = e.get('grades') or {}
        students[uid] = {
            'user_id': uid,
            'name': u.get('sortable_name') or u.get('name') or f'user_id={uid}',
            'current_score': grades.get('current_score'),
        }

    # 2) Assignment groups + their assignments
    groups = paginate(
        f'/courses/{course}/assignment_groups?include[]=assignments&per_page=50'
    )
    def find_group(name):
        for g in groups:
            if g['name'].strip().lower() == name.strip().lower():
                return g
        return None
    labs_g = find_group(args.labs_group)
    zy_g   = find_group(args.zybooks_group)
    quiz_g = find_group(args.quiz_group)
    for label, g, name in [('Labs', labs_g, args.labs_group),
                           ('Zybooks', zy_g, args.zybooks_group),
                           ('Quiz', quiz_g, args.quiz_group)]:
        if g is None:
            sys.exit(f'Could not find {label} assignment group named {name!r}. '
                     f'Groups found: {[gg["name"] for gg in groups]}')

    now = datetime.now(timezone.utc)

    def past_due(group):
        out_a = []
        for a in group.get('assignments', []):
            if not a.get('published'):
                continue
            due = parse_iso(a.get('due_at'))
            if due is None or due <= now:
                out_a.append(a)
        return out_a

    labs_due = past_due(labs_g)
    zy_due   = past_due(zy_g)
    quiz_due = past_due(quiz_g)

    # 3) Per-student aggregates
    stats = {uid: {
        'labs_score': 0.0, 'labs_poss': 0.0,
        'zy_score':   0.0, 'zy_poss':   0.0,
        'quiz_taken': 0,
    } for uid in students}

    def collect(group_assns, score_key, poss_key, taken_key=None):
        for a in group_assns:
            pp = a.get('points_possible') or 0
            if pp <= 0 and taken_key is None:
                continue
            subs = paginate(
                f'/courses/{course}/assignments/{a["id"]}/submissions?per_page=100'
            )
            for s in subs:
                uid = s['user_id']
                if uid not in stats: continue
                score = s.get('score')
                submitted = s.get('submitted_at')
                if score_key:
                    if score is not None:
                        # Graded — count the score and the possible
                        stats[uid][score_key] += score
                        stats[uid][poss_key]  += pp
                    elif not submitted:
                        # Past due and no submission — count as 0 (student struggling)
                        stats[uid][poss_key]  += pp
                    # else: submitted but not yet graded — skip from pct
                if taken_key:
                    if submitted:
                        stats[uid][taken_key] += 1

    collect(labs_due, 'labs_score', 'labs_poss')
    collect(zy_due,   'zy_score',   'zy_poss')
    collect(quiz_due, '', '', taken_key='quiz_taken')

    n_quiz_due = len(quiz_due)

    # 4) Classify each student
    for uid, st in stats.items():
        s = students[uid]
        s['labs_pct']   = (st['labs_score'] / st['labs_poss'] * 100) if st['labs_poss'] else None
        s['zy_pct']     = (st['zy_score']   / st['zy_poss']   * 100) if st['zy_poss']   else None
        s['quiz_taken'] = st['quiz_taken']
        s['quiz_pct']   = (st['quiz_taken'] / n_quiz_due * 100) if n_quiz_due else None

        flags = []
        if s['current_score'] is not None and s['current_score'] < args.overall_threshold:
            flags.append('OVERALL')
        if s['labs_pct'] is not None and s['labs_pct'] < args.lab_threshold:
            flags.append('LABS')
        if s['zy_pct'] is not None and s['zy_pct'] < args.zybooks_threshold:
            flags.append('ZYBOOKS')
        if s['quiz_pct'] is not None and s['quiz_pct'] < args.quiz_attendance_threshold:
            flags.append('QUIZZES')
        s['flags'] = flags

    # 5) Print report
    bar = '=' * 72
    sub = '-' * 72
    today = datetime.now().strftime('%Y-%m-%d')

    say(bar)
    say(f'   At-risk report for CS 270  (as of {today})')
    say(bar)
    say()
    say('Thresholds:')
    say(f'  overall             < {args.overall_threshold:.1f}%')
    say(f'  labs                < {args.lab_threshold:.1f}%')
    say(f'  zybooks             < {args.zybooks_threshold:.1f}%')
    say(f'  quiz attendance     < {args.quiz_attendance_threshold:.1f}%  '
        f'(fraction of past-due quizzes submitted)')
    say()
    say(f'Based on {len(labs_due)} past-due labs, {len(zy_due)} past-due zyBooks, '
        f'and {len(quiz_due)} past-due quizzes.')
    say(f'Active students: {len(students)}')
    say()

    # Aggregate counts
    counts = defaultdict(int)
    for s in students.values():
        for f in s['flags']:
            counts[f] += 1
        if len(s['flags']) >= 2:
            counts['MULTI'] += 1
    say(f'Flag totals:  OVERALL={counts["OVERALL"]}  LABS={counts["LABS"]}  '
        f'ZYBOOKS={counts["ZYBOOKS"]}  QUIZZES={counts["QUIZZES"]}  '
        f'(2+ flags: {counts["MULTI"]})')
    say()

    if args.dry_run:
        say('(dry-run — no student names written)')
        if out is not sys.stdout: out.close()
        return

    def section(title, key, fmt_extra):
        people = sorted(
            (s for s in students.values() if key in s['flags']),
            key=lambda s: s['name'],
        )
        say(sub)
        say(f'{title} — {len(people)} student(s)')
        say(sub)
        for s in people:
            say(f'{fmt_name(s)}   {fmt_extra(s)}')
        say()

    section('OVERALL', 'OVERALL',
            lambda s: f'{s["current_score"]:.1f}%' if s["current_score"] is not None else '(no grade)')
    section('LABS', 'LABS',
            lambda s: f'{s["labs_pct"]:.1f}%  ({int(s["labs_pct"]*0+0)}/{len(labs_due)} past-due labs)' if s["labs_pct"] is not None else '(no labs)')
    section('ZYBOOKS', 'ZYBOOKS',
            lambda s: f'{s["zy_pct"]:.1f}%' if s["zy_pct"] is not None else '(no zybooks)')
    section('QUIZ ATTENDANCE', 'QUIZZES',
            lambda s: f'attended {s["quiz_taken"]:>2}/{n_quiz_due}  ({s["quiz_pct"]:.1f}%)')

    # Multi-flag section
    multi = sorted(
        (s for s in students.values() if len(s['flags']) >= 2),
        key=lambda s: (-len(s['flags']), s['name']),
    )
    say(bar)
    say(f'MULTIPLE FLAGS — {len(multi)} student(s) flagged on 2+ dimensions')
    say(bar)
    for s in multi:
        parts = []
        if 'OVERALL' in s['flags'] and s['current_score'] is not None:
            parts.append(f'overall={s["current_score"]:.1f}%')
        if 'LABS' in s['flags'] and s['labs_pct'] is not None:
            parts.append(f'labs={s["labs_pct"]:.1f}%')
        if 'ZYBOOKS' in s['flags'] and s['zy_pct'] is not None:
            parts.append(f'zybooks={s["zy_pct"]:.1f}%')
        if 'QUIZZES' in s['flags'] and s['quiz_pct'] is not None:
            parts.append(f'quiz={s["quiz_taken"]}/{n_quiz_due}')
        say(f'{fmt_name(s)}   [{", ".join(s["flags"])}]   {" | ".join(parts)}')

    if out is not sys.stdout:
        out.close()


if __name__ == '__main__':
    main()
