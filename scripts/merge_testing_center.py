#!/usr/bin/env python3
"""Merge a Testing Center score report into a Canvas gradebook CSV.

The BYU Testing Center does not post grades back to Canvas, so after every
Testing Center exam we need to splice the scores into the gradebook ourselves
and upload the modified CSV.

Matching strategy
-----------------
Each testing-center row is matched to a gradebook row by:
  1. SIS User ID  (gradebook)  ==  BYU ID (testing center)  — primary
  2. SIS Login ID (gradebook)  ==  Net ID (testing center)  — fallback

IDs are normalized before compare: BYU IDs strip to digits only; Net IDs are
trimmed and lowercased. A row that matches on neither key is reported as
unmatched; nothing is dropped silently.

Gradebook format
----------------
Canvas gradebook exports start with:
  row 1: column headers (`Student, ID, SIS User ID, SIS Login ID, Section, ...`)
  row 2: `    Points Possible, , , , , 100, 100, ...` (keep this row as-is)
  row 3+: one row per student (also "    Test Student" at the end — kept as-is)

Output format
-------------
The merged CSV contains ONLY the five identity columns (Student, ID, SIS User
ID, SIS Login ID, Section) plus the target assignment column. Canvas's
gradebook import only touches columns that are present, so this guarantees we
cannot accidentally overwrite grades for any other assignment. Only students
who got a new score are included.

Usage
-----
    python3 scripts/merge_testing_center.py \\
        --gradebook ~/classes/cs270/<Grades-export>.csv \\
        --results   ~/classes/cs270/<Testing-Center-report>.csv \\
        --source-col "Midterm Exam - Score (0)" \\
        --target-col "Midterm - Testing Center" \\
        --out        ~/classes/cs270/midterm-upload.csv

`--target-col` is a substring match against the gradebook's assignment column
headers; the first match wins. Both --source-col and --target-col accept
substrings so you don't have to retype the exact header.

Use --dry-run to see match counts without writing a file. Student PII is never
printed in any mode (only ID digests or counts).
"""
import argparse
import csv
import re
import statistics
import sys
from pathlib import Path


def normalize_byu_id(s: str) -> str:
    """Keep digits only. BYU IDs are 9-digit numbers, sometimes with dashes."""
    return re.sub(r'\D+', '', s or '')


def normalize_net_id(s: str) -> str:
    return (s or '').strip().lower()


def print_stats(scores, points_possible):
    """Print count/mean/median/std/percentile table for a list of raw scores."""
    n = len(scores)
    if n == 0:
        print('\nNo scores to summarize.')
        return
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
        # Letter-grade buckets using the standard 90/80/70/60 scale (no +/-)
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


def ascii_histogram(scores, points_possible, bin_width=2.0, max_bar_width=40):
    """Print a text histogram of scores in bins of `bin_width` points,
    spanning 0..points_possible (or 0..max(scores) if unknown).

    Bins are right-open [lo, hi), and a perfect score (== points_possible)
    gets its own separate bar — same convention the BYU Testing Center uses.
    """
    if not scores: return
    lo = 0.0
    hi = float(points_possible) if points_possible else max(scores)
    if hi <= lo:
        hi = max(scores) if scores else 1.0
    import math
    bins = max(1, int(math.ceil((hi - lo) / bin_width)))

    # Separate perfect scores so [a, b) bins never include the max value
    if points_possible:
        perfect_count = sum(1 for s in scores if s >= hi)
        regular = (s for s in scores if s < hi)
    else:
        perfect_count = 0
        regular = scores

    counts = [0] * bins
    for s in regular:
        idx = int((s - lo) / bin_width)
        idx = min(bins - 1, max(0, idx))
        counts[idx] += 1

    all_counts = counts + ([perfect_count] if points_possible else [])
    max_c = max(all_counts) if all_counts else 0
    scale = (max_bar_width / max_c) if max_c else 0

    print(f'\nScore distribution  ({bins} bins of {bin_width:g} pts, '
          f'[a, b) convention, perfect score shown separately)')
    for i, c in enumerate(counts):
        bar_lo = lo + i * bin_width
        bar_hi = bar_lo + bin_width
        bar = '█' * int(round(c * scale)) if c else ''
        print(f'  [{bar_lo:>5.1f}, {bar_hi:>5.1f})  {bar} {c}')
    if points_possible:
        bar = '█' * int(round(perfect_count * scale)) if perfect_count else ''
        print(f'  = {hi:>5.1f} (perfect)  {bar} {perfect_count}')


def save_histogram_png(scores, points_possible, out_path, title, bin_width=2.0):
    """Save a matplotlib histogram to disk, binned by `bin_width` points.
    Skip gracefully if matplotlib isn't installed."""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
    except ImportError:
        print(f'\n(matplotlib not available — skipping PNG histogram; '
              f'install it with `pip install matplotlib` to enable)')
        return

    import numpy as np_mod  # local import so numpy is only needed if matplotlib is
    hi = float(points_possible) if points_possible else max(scores)
    bins = np_mod.arange(0, hi + bin_width, bin_width)

    # Testing-Center style: right-open bins and a separate bar for perfect
    # scores so an exam ceiling like 60 doesn't get lumped into the 58-60 bin.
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
    mean_pct_str   = f'  ({mean/hi*100:.1f}%)'   if hi else ''
    median_pct_str = f'  ({median/hi*100:.1f}%)' if hi else ''
    ax.axvline(mean,   color='#c99700', linestyle='--', linewidth=2,
               label=f'mean = {mean:.1f}{mean_pct_str}')
    ax.axvline(median, color='#2f6b3a', linestyle=':',  linewidth=2,
               label=f'median = {median:.1f}{median_pct_str}')

    ax.set_xlabel(f'Score (out of {hi:g})')
    ax.set_ylabel('Students')
    ax.set_title(f'{title}  (n = {len(scores)}, {bin_width:g}-pt bins)')
    ax.legend()
    ax.grid(axis='y', alpha=0.3)
    # Tick every `bin_width` and include a tick for the perfect-score bar
    xticks = list(np_mod.arange(0, hi + bin_width, bin_width))
    if perfect_count:
        xticks.append(hi + bin_width / 2)
    ax.set_xticks(xticks)
    ax.tick_params(axis='x', labelsize=8)
    plt.tight_layout()
    plt.savefig(out_path, dpi=120)
    plt.close(fig)
    print(f'\nSaved histogram: {out_path}')


def find_column(headers: list[str], needle: str) -> int | None:
    """Return the index of the first header that contains `needle` (case-
    insensitive). Prefer an exact match if one exists; otherwise substring."""
    needle_l = needle.lower()
    for i, h in enumerate(headers):
        if h.strip().lower() == needle_l:
            return i
    for i, h in enumerate(headers):
        if needle_l in h.lower():
            return i
    return None


def main():
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='\n'.join(__doc__.splitlines()[2:]),
    )
    p.add_argument('--gradebook',  required=True, type=Path,
                   help='Canvas gradebook CSV (full export).')
    p.add_argument('--results',    required=True, type=Path,
                   help='Testing Center results CSV.')
    p.add_argument('--source-col', required=True,
                   help='Column name in the Testing Center CSV to pull the '
                        'score from. Substring match is OK, e.g. "Score".')
    p.add_argument('--target-col', required=True,
                   help='Assignment column in the gradebook to write into. '
                        'Substring match is OK, e.g. "Midterm - Testing Center".')
    p.add_argument('--out', type=Path,
                   help='Output CSV path. Defaults to gradebook basename with '
                        '"-merged.csv" suffix next to the gradebook file.')
    p.add_argument('--dry-run', action='store_true',
                   help='Report match counts and exit; write nothing.')
    p.add_argument('--no-stats', action='store_true',
                   help='Skip the score summary and histograms.')
    p.add_argument('--no-plot', action='store_true',
                   help='Skip the PNG histogram (still prints the ASCII one).')
    p.add_argument('--bin-width', type=float, default=2.0,
                   help='Histogram bin width in raw score points (default: 2).')
    args = p.parse_args()

    # ---------- Load testing center results ----------
    with args.results.open(newline='', encoding='utf-8-sig') as f:
        tc_reader = csv.reader(f)
        tc_headers = next(tc_reader)
        tc_rows = list(tc_reader)

    byu_idx   = find_column(tc_headers, 'BYU ID')
    net_idx   = find_column(tc_headers, 'Net ID')
    score_idx = find_column(tc_headers, args.source_col)
    if byu_idx is None or net_idx is None:
        sys.exit(f'Testing-center file is missing BYU ID or Net ID column. '
                 f'Headers found: {tc_headers}')
    if score_idx is None:
        sys.exit(f'Testing-center file has no column matching '
                 f'{args.source_col!r}. Headers: {tc_headers}')

    # Build lookup: id -> score. Index by both BYU ID and Net ID.
    by_byu, by_net = {}, {}
    tc_total = 0
    for row in tc_rows:
        if not any(row):      # blank line
            continue
        if len(row) <= score_idx:
            continue           # malformed, skip
        score = (row[score_idx] or '').strip()
        if not score:
            continue           # no score for this row
        byu = normalize_byu_id(row[byu_idx] if byu_idx < len(row) else '')
        net = normalize_net_id(row[net_idx] if net_idx < len(row) else '')
        if byu:
            by_byu[byu] = score
        if net:
            by_net[net] = score
        tc_total += 1

    # ---------- Load the gradebook ----------
    with args.gradebook.open(newline='', encoding='utf-8-sig') as f:
        gb_reader = csv.reader(f)
        gb_rows = list(gb_reader)

    if len(gb_rows) < 2:
        sys.exit('Gradebook has fewer than 2 rows; expected header + Points Possible.')
    gb_headers = gb_rows[0]
    sis_user_idx  = find_column(gb_headers, 'SIS User ID')
    sis_login_idx = find_column(gb_headers, 'SIS Login ID')
    target_idx    = find_column(gb_headers, args.target_col)
    if sis_user_idx is None or sis_login_idx is None:
        sys.exit('Gradebook is missing SIS User ID or SIS Login ID. '
                 'Did you export with "SIS fields" checked?')
    if target_idx is None:
        sys.exit(f'No gradebook column matched {args.target_col!r}. '
                 f'Available assignment-ish columns:\n  ' +
                 '\n  '.join(h for h in gb_headers if '(' in h))

    # ---------- Walk student rows, build slim output ----------
    # Slim schema: Student, ID, SIS User ID, SIS Login ID, Section, <target>
    # Canvas only updates columns that are present in the import, so this
    # cannot accidentally change any other assignment.
    name_idx    = find_column(gb_headers, 'Student')
    id_idx      = find_column(gb_headers, 'ID')  # first exact match "ID"
    section_idx = find_column(gb_headers, 'Section')
    for label, idx in [('Student', name_idx), ('ID', id_idx),
                       ('Section', section_idx)]:
        if idx is None:
            sys.exit(f'Gradebook is missing column {label!r}.')

    slim_cols = [name_idx, id_idx, sis_user_idx, sis_login_idx,
                 section_idx, target_idx]

    def slim(row):
        """Return a 6-column slice of a gradebook row, padding short rows."""
        return [row[i] if i < len(row) else '' for i in slim_cols]

    matched_rows   = []  # list of (row_idx, matched_by) — just for counting
    unmatched_rows = []  # list of row_idx — only counts reported
    out_rows = [slim(gb_rows[0])]       # header row (sliced)
    out_rows.append(slim(gb_rows[1]))   # Points Possible row (sliced)

    tc_hits = set()  # which TC lookups actually matched a gradebook row

    for row_idx, row in enumerate(gb_rows[2:], start=2):
        if not row:
            continue
        name = row[0] if row else ''
        # Skip Canvas's built-in "Test Student" row and other synthetic rows
        if name.strip() in ('    Test Student', 'Test Student'):
            continue

        sis_user  = normalize_byu_id(row[sis_user_idx]  if sis_user_idx  < len(row) else '')
        sis_login = normalize_net_id(row[sis_login_idx] if sis_login_idx < len(row) else '')

        score = None
        matched_by = None
        if sis_user and sis_user in by_byu:
            score = by_byu[sis_user]
            matched_by = 'BYU ID'
            tc_hits.add(('byu', sis_user))
        elif sis_login and sis_login in by_net:
            score = by_net[sis_login]
            matched_by = 'Net ID'
            tc_hits.add(('net', sis_login))

        if score is not None:
            # Pad to target_idx so slim() can read it
            while len(row) <= target_idx:
                row.append('')
            row[target_idx] = score
            matched_rows.append((row_idx, matched_by))
            out_rows.append(slim(row))
        else:
            unmatched_rows.append(row_idx)
            # Skip rows with no new score — nothing to update for them.

    # Testing-center rows that didn't match any gradebook row
    tc_unmatched_byu = sorted(set(by_byu.keys()) -
                              {k for kind, k in tc_hits if kind == 'byu'})
    tc_unmatched_net = sorted(set(by_net.keys()) -
                              {k for kind, k in tc_hits if kind == 'net'})
    # A TC row with both BYU and Net ID could appear in both; narrow to really-unmatched
    tc_truly_unmatched = [k for k in tc_unmatched_byu
                          if not any(by_net.get(n) == by_byu[k] for n in tc_unmatched_net)]

    # ---------- Report ----------
    gb_target_header = gb_headers[target_idx]
    print(f'Testing-center scores read     : {tc_total}')
    print(f'Target column in gradebook     : {gb_target_header!r}')
    print(f'Students in gradebook (ex head): {len(gb_rows) - 2}')
    print(f'Students matched               : {len(matched_rows)}')
    print(f'  ...by BYU ID                 : '
          f'{sum(1 for _, kind in matched_rows if kind == "BYU ID")}')
    print(f'  ...by Net ID (fallback)      : '
          f'{sum(1 for _, kind in matched_rows if kind == "Net ID")}')
    print(f'Students without a score       : {len(unmatched_rows)}')
    if tc_truly_unmatched or len(tc_unmatched_byu) != len(matched_rows):
        # Give a count; don't print PII
        print(f'Testing-center rows that did NOT land in the gradebook: '
              f'{max(0, tc_total - len(matched_rows))}')

    # ---------- Stats + histograms ----------
    numeric_scores = []
    for _, row in enumerate(out_rows[2:]):           # skip header + Points Possible
        if len(row) > 5 and row[5]:
            try:
                numeric_scores.append(float(row[5]))
            except ValueError:
                pass                                   # non-numeric (e.g. "complete")

    points_possible = None
    if len(out_rows) >= 2 and len(out_rows[1]) > 5:
        try:
            points_possible = float(out_rows[1][5])
        except ValueError:
            pass

    if not args.no_stats:
        print_stats(numeric_scores, points_possible)
        ascii_histogram(numeric_scores, points_possible, bin_width=args.bin_width)

    if args.dry_run:
        print('\n(dry-run — no file written)')
        return

    out_path = args.out or args.gradebook.with_name(
        args.gradebook.stem + '-merged.csv')

    # Write out — same dialect Canvas uses (default csv).
    with out_path.open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        for row in out_rows:
            w.writerow(row)

    print(f'\nWrote {out_path}')

    if not args.no_stats and not args.no_plot and numeric_scores:
        png_path = out_path.with_suffix('.png')
        save_histogram_png(numeric_scores, points_possible, png_path,
                           title=gb_target_header, bin_width=args.bin_width)

    print('Upload to Canvas: Grades -> Actions -> Import -> this file.')
    print('Canvas will show a preview before applying any changes.')


if __name__ == '__main__':
    main()
