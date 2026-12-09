#!/usr/bin/env python3
"""Plot a histogram of scores for one or more Canvas assignments.

Pulls scores directly from the Canvas API — no gradebook export needed, no
student names printed. When more than one `--assignment` is given, scores are
summed per student (students missing any one of them are excluded).

Usage
-----
    # Single assignment
    python3.12 scripts/plot_exam_histogram.py \\
        --assignment "Midterm - Written" \\
        --out        /Users/snell/classes/cs270/Exams/results/midterm-written.png

    # Combined (summed) assignments
    python3.12 scripts/plot_exam_histogram.py \\
        --assignment "Midterm - Written" \\
        --assignment "Midterm - Testing Center" \\
        --out        /Users/snell/classes/cs270/Exams/results/midterm-combined.png
"""
import argparse
import statistics
import sys
from pathlib import Path

from _common import load_env, api, paginate, add_course_arg, set_course_dir


def find_assignment(course, name_sub):
    """Return the first assignment whose name contains `name_sub` (case-insensitive)."""
    all_a = paginate(f'/courses/{course}/assignments?per_page=100')
    needle = name_sub.lower()
    for a in all_a:
        if needle in a['name'].lower():
            return a
    sys.exit(f'No assignment matched {name_sub!r}.')


def print_stats(scores, points_possible):
    n = len(scores)
    if n == 0:
        print('\nNo scores to summarize.'); return
    pp = points_possible
    mean = statistics.mean(scores)
    median = statistics.median(scores)
    stdev = statistics.stdev(scores) if n > 1 else 0.0
    sorted_s = sorted(scores)

    def q(p):
        if n == 1: return sorted_s[0]
        k = (n - 1) * p
        f, c = int(k), min(int(k) + 1, n - 1)
        return sorted_s[f] + (sorted_s[c] - sorted_s[f]) * (k - f)

    def pct(x):
        return f'{(x / pp * 100):.1f}%' if pp else '—'

    print('\nScore statistics')
    print(f'  n         = {n}')
    if pp:
        print(f'  possible  = {pp:g}')
    print(f'  min       = {min(scores):>6.2f}   ({pct(min(scores))})')
    print(f'  10th %ile = {q(0.10):>6.2f}   ({pct(q(0.10))})')
    print(f'  25th %ile = {q(0.25):>6.2f}   ({pct(q(0.25))})')
    print(f'  median    = {median:>6.2f}   ({pct(median)})')
    print(f'  mean      = {mean:>6.2f}   ({pct(mean)})')
    print(f'  75th %ile = {q(0.75):>6.2f}   ({pct(q(0.75))})')
    print(f'  90th %ile = {q(0.90):>6.2f}   ({pct(q(0.90))})')
    print(f'  max       = {max(scores):>6.2f}   ({pct(max(scores))})')
    print(f'  std dev   = {stdev:.2f}')

    if pp:
        bucket = {'A': 0, 'B': 0, 'C': 0, 'D': 0, 'F': 0}
        for s in scores:
            p = s / pp * 100
            if   p >= 90: bucket['A'] += 1
            elif p >= 80: bucket['B'] += 1
            elif p >= 70: bucket['C'] += 1
            elif p >= 60: bucket['D'] += 1
            else:         bucket['F'] += 1
        print('\n  Letter grade distribution (90/80/70/60 scale):')
        for letter in 'ABCDF':
            cnt = bucket[letter]
            print(f'    {letter}:  {cnt:>3}   ({cnt/n*100:>5.1f}%)')


def save_histogram_png(scores, points_possible, out_path, title, bin_width=2.0):
    """Testing-Center style: right-open bins and a separate bar for perfect scores."""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
    except ImportError:
        sys.exit('matplotlib is required. Run this script with python3.12.')
    import numpy as np_mod

    hi = float(points_possible) if points_possible else max(scores)
    bins = np_mod.arange(0, hi + bin_width, bin_width)

    if points_possible:
        regular = [s for s in scores if s < hi]
        perfect_count = sum(1 for s in scores if s >= hi)
    else:
        regular = scores
        perfect_count = 0

    fig, ax = plt.subplots(figsize=(12, 5))
    ax.hist(regular, bins=bins, edgecolor='white', color='#002E5D')
    if perfect_count:
        ax.bar(hi + bin_width / 2, perfect_count, width=bin_width * 0.9,
               color='#2f6b3a', edgecolor='white',
               label=f'perfect = {hi:g} ({perfect_count})')

    mean = statistics.mean(scores)
    median = statistics.median(scores)
    mean_pct   = f'  ({mean/hi*100:.1f}%)'   if hi else ''
    median_pct = f'  ({median/hi*100:.1f}%)' if hi else ''
    ax.axvline(mean,   color='#c99700', linestyle='--', linewidth=2,
               label=f'mean = {mean:.1f}{mean_pct}')
    ax.axvline(median, color='#2f6b3a', linestyle=':',  linewidth=2,
               label=f'median = {median:.1f}{median_pct}')

    ax.set_xlabel(f'Score (out of {hi:g})')
    ax.set_ylabel('Students')
    ax.set_title(f'{title}  (n = {len(scores)}, {bin_width:g}-pt bins)')
    ax.legend()
    ax.grid(axis='y', alpha=0.3)
    xticks = list(np_mod.arange(0, hi + bin_width, bin_width))
    if perfect_count:
        xticks.append(hi + bin_width / 2)
    ax.set_xticks(xticks)
    ax.tick_params(axis='x', labelsize=8)
    plt.tight_layout()
    plt.savefig(out_path, dpi=120)
    plt.close(fig)
    print(f'\nSaved histogram: {out_path}')


def main():
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='\n'.join(__doc__.splitlines()[2:]),
    )
    add_course_arg(p)
    p.add_argument('--assignment', action='append', required=True,
                   help='Substring match on an assignment name. Repeat the flag '
                        'to combine multiple assignments into one total.')
    p.add_argument('--out', type=Path, required=True,
                   help='Path for the output PNG histogram.')
    p.add_argument('--title', default=None,
                   help='Plot title. Defaults to the assignment name(s).')
    p.add_argument('--bin-width', type=float, default=2.0,
                   help='Histogram bin width in raw score points (default: 2).')
    args = p.parse_args()

    set_course_dir(args.course)
    _, course, _ = load_env()

    # Resolve all requested assignments
    assns = [find_assignment(course, name) for name in args.assignment]
    for a in assns:
        print(f'Found: {a["name"]!r} (id {a["id"]}, {a["points_possible"]} pts, '
              f'published={a["published"]})')

    # Pull scores per student per assignment
    per_user = {}       # user_id -> {assn_id: score}
    for a in assns:
        subs = paginate(
            f'/courses/{course}/assignments/{a["id"]}/submissions?per_page=100'
        )
        for s in subs:
            if s.get('score') is None:
                continue
            per_user.setdefault(s['user_id'], {})[a['id']] = s['score']

    # For a combined view, require every assignment to have a score
    required_ids = {a['id'] for a in assns}
    scores = []
    for uid, got in per_user.items():
        if required_ids.issubset(got.keys()):
            scores.append(sum(got[aid] for aid in required_ids))

    pp_total = sum(a['points_possible'] or 0 for a in assns) or None
    title = args.title or ' + '.join(a['name'] for a in assns)

    print(f'\nStudents with scores for all {len(assns)} assignment(s): {len(scores)}')
    print_stats(scores, pp_total)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_histogram_png(scores, pp_total, args.out, title=title,
                       bin_width=args.bin_width)


if __name__ == '__main__':
    main()
