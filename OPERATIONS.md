# Canvas operations guide

Per-script reference for the toolkit. Complements [`README.md`](README.md)
(setup, overview) and [`HANDOFF.md`](HANDOFF.md) (original design
decisions during the Learning Suite migration).

All scripts live in `scripts/` and take `--course <dir>`. The token comes
from `<dir>/.env` (save it with `scripts/set_token.py`); the Canvas host
and course id come from `<dir>/class.yaml`.

## Scripts

### `scripts/list_assignments.py`
Every assignment grouped by category, with id, due date, points, and
publish state. Use this to find an assignment id before running any of
the other scripts.

```bash
python3 scripts/list_assignments.py
python3 scripts/list_assignments.py --unpublished-only
```

### `scripts/push_to_canvas.py`
Push HTML page sources in `pages/` to Canvas. Idempotent:
`PUT /api/v1/courses/:id/pages/:url` creates the page if the slug is
new, updates it otherwise. The `PAGES` dict at the top of the script
maps each filename to a page title and URL slug.

```bash
python3 scripts/push_to_canvas.py --dry-run
python3 scripts/push_to_canvas.py                     # push, keep current publish state
python3 scripts/push_to_canvas.py --publish           # push and publish
python3 scripts/push_to_canvas.py --only canvas-ml-homepage.html
```

It refuses to push anything if a page contains `REPLACE_ME`, `/courses/0`
or `/assignments/0`, and lists the file and line. Fix `class.yaml`,
re-render, and push again.

Note: once you are editing a page inside Canvas's Rich Content Editor,
stop re-pushing it from source — the push overwrites WYSIWYG edits.

### `scripts/push_quiz_to_canvas.py`
One-time Learning Suite → Canvas quiz importer. Trims a Canvas-native
Learning Suite export cartridge down to a single quiz and feeds that
mini-cartridge to Canvas's Content Migrations API.

```bash
python3 scripts/push_quiz_to_canvas.py --list
python3 scripts/push_quiz_to_canvas.py --quiz "Intro Quiz" --auto-schedule
python3 scripts/push_quiz_to_canvas.py --all --auto-access-code
```

`--auto-schedule` opens each quiz during class. It uses
`course.class_time` from class.yaml, or `--class-time HH:MM-HH:MM`.

`--export-root PATH` points at the unzipped cartridge. The default is
`../_archive/ls-exports/<cartridge folder>` (the cartridge moved there
after the migration finished); if you have an archive elsewhere, pass
`--export-root ~/path/to/cartridge`.

### `scripts/bulk_grade.py`
Post the same grade to every active student for one assignment. Prompts
for confirmation unless `--yes`.

```bash
python3 scripts/bulk_grade.py --assignment "Lab Late Days" --grade 4
python3 scripts/bulk_grade.py --assignment-id 1473008 --grade 4 --yes
python3 scripts/bulk_grade.py --assignment "Intro Quiz" --grade 3 --dry-run
```

Uses Canvas's async endpoint (`POST /assignments/:id/submissions/update_grades`)
and polls the returned Progress URL. ~130 students takes 60–90s.

### `scripts/fetch_page.py`
Prints the current live body of a page (or the syllabus) to stdout.
Useful before re-pushing a page that someone may have edited in Canvas.

```bash
python3 scripts/fetch_page.py syllabus > /tmp/live-syllabus.html
python3 scripts/fetch_page.py course-home
python3 scripts/fetch_page.py schedule | diff - pages/canvas-schedule.html
```

### `scripts/upload_file.py`
Uploads a local file to Canvas Files; prints the Canvas file id and the
embed URL fragment.

```bash
python3 scripts/upload_file.py "../Quinn's Slides/Cross-Entropy Loss Explorer.html" --folder slides
python3 scripts/upload_file.py handout.pdf --folder handouts --overwrite
```

### `scripts/submission_history.py`
Export each active student's submission timeline for one assignment.
Useful for debugging a grade dispute or for a one-off attendance check.

```bash
python3 scripts/submission_history.py --assignment "Midterm - Written"
```

### `scripts/merge_testing_center.py`
Merge a BYU Testing Center score CSV into a Canvas gradebook CSV
export. Produces a slim merged CSV containing only the five Canvas
identity columns (`Student`, `ID`, `SIS User ID`, `SIS Login ID`,
`Section`) plus the one target assignment column — so re-importing
touches that one assignment only.

To post the scores straight to Canvas instead of importing a CSV,
use the MCP tool `upload_testing_center_scores` (it previews matches
and posts only with `confirm=True`).

Also produces grade statistics (mean, median, percentiles, letter-grade
distribution) and a 2-point-bin histogram matching the Testing
Center's style (right-open `[a, b)` bins + a separate perfect-score
bar).

```bash
python3 scripts/merge_testing_center.py \
    --gradebook "$HOME/classes/cs270/Exams/results/<timestamp>_Grades-C_S_270-001.csv" \
    --results   "$HOME/classes/cs270/Exams/results/Student Results - C S 270 - Midterm Exam.csv" \
    --source-col "Midterm Exam" \
    --target-col "Midterm - Testing Center" \
    --out        "$HOME/classes/cs270/Exams/results/<timestamp>_Grades-C_S_270-001-merged.csv"
```

`--source-col` and `--target-col` are substring matches. Use `--dry-run`
once first to check that `Students matched` equals the number who sat
the exam and that `Testing-center rows that did NOT land in the
gradebook` is 0, then re-run without `--dry-run`.

### `scripts/plot_exam_histogram.py`
Pulls scores for one or more assignments live from Canvas and plots a
2-point-bin histogram. When multiple `--assignment` flags are given,
scores are summed per student (students missing any assignment are
excluded).

Requires `matplotlib` (install with `python3 -m pip install matplotlib`
or run with a Python interpreter that already has it, e.g. Homebrew
`/opt/homebrew/bin/python3.12`).

```bash
python3 scripts/plot_exam_histogram.py \
    --assignment "Midterm - Written" \
    --out        Exams/results/midterm-written.png

python3 scripts/plot_exam_histogram.py \
    --assignment "Midterm - Written" \
    --assignment "Midterm - Testing Center" \
    --out        Exams/results/midterm-combined.png
```

### `scripts/at_risk_report.py`
Flag students struggling on four independent dimensions:

| Dimension | Default threshold |
|---|---|
| OVERALL — current course grade | < 70% |
| LABS — sum of lab scores / lab points possible | < 70% |
| ZYBOOKS — same for the Zybooks assignment group | < 70% |
| QUIZ ATTENDANCE — fraction of past-due in-class quizzes submitted | < 50% |

Missing scores on past-due assignments count as 0 for the group
percentage; submitted-but-not-yet-graded assignments are skipped. The
multi-flag section at the end is usually the most useful intervention
list.

```bash
python3 scripts/at_risk_report.py --dry-run                    # counts only
python3 scripts/at_risk_report.py                              # full report
python3 scripts/at_risk_report.py --out at-risk-$(date +%F).txt
python3 scripts/at_risk_report.py --overall-threshold 65 --quiz-attendance-threshold 60
```

Threshold flags: `--overall-threshold`, `--lab-threshold`,
`--zybooks-threshold`, `--quiz-attendance-threshold`. Assignment-group
names can be renamed with `--labs-group`, `--zybooks-group`,
`--quiz-group` if your course uses different group titles.

## Canvas API patterns worth knowing

**Auth**: every request needs `Authorization: Bearer $CANVAS_TOKEN`.
Personal access tokens are **unscoped** — they carry full account
privileges. Use short expiry and delete when done.

**Pagination**: list endpoints return at most 100 per page. Follow the
`Link: <...>; rel="next"` header until it stops appearing.
`_common.paginate()` handles this.

**Async jobs**: the bulk-grade endpoint (and a few others) return
`{id, url, workflow_state: 'queued'}` immediately. Poll `url` until
`workflow_state` is `completed` or `failed`.

**Files**: two-step upload — `POST /courses/:id/files` with metadata to
get an `upload_url` + `upload_params`, then multipart POST the file to
that URL. `upload_file.py` shows the pattern.

**Enrollments filter**: `type[]=StudentEnrollment&state[]=active` gets
you the student roster minus TAs, instructors, waitlist, and concluded.
Same-named enrollments (a student in two sections) still return
multiple rows — dedupe on `user_id`.

**Submission scoring semantics**: for each submission from the API,
- `score=None, submitted_at=None` → never submitted. If past due, treat as 0.
- `score=None, submitted_at=set` → submitted, awaiting grading. Skip from averages.
- `score=N` → graded.
`at_risk_report.py` implements this.

## Page conventions

Beyond the design decisions in `HANDOFF.md`, these were established while
iterating on Pope Tech Accessibility feedback:

- **`<summary>` titles wrap their text in an inline `<h3>`** so scanners
  recognize the disclosure title as a heading:
  ```html
  <summary style="..."><h3 style="display:inline; margin:0; font-size:inherit; color:inherit; font-weight:inherit;">Section</h3></summary>
  ```
- **Uppercase small-caps labels are `<h4>`**, not styled `<p>`.
- **Topic labels (study guides, resource cards) are `<h3>`**.
- **Tables use `<th scope="row">` on the header column** with a
  visually-hidden caption:
  ```html
  <table>
    <caption style="position: absolute; left: -10000px;">Description</caption>
    <tbody>
      <tr><th scope="row" ...>Label</th><td ...>Value</td></tr>
    </tbody>
  </table>
  ```
- **Syllabus anchor ids are prefixed `syl-`** (`syl-instructor`,
  `syl-late-days`, etc.) to avoid collisions with Canvas UI elements on
  the rendered `/assignments/syllabus` page. Homepage cross-links use
  `/courses/<id>/assignments/syllabus#syl-<anchor>`.

## Lab notebook workflow (CS 270)

The four lab notebooks live in the `BYU-CS-472/CS472` GitHub repo
(cloned at `../CS472/`), **not** in Canvas. Each Canvas lab assignment
links to the notebook on GitHub; students open them in Colab.

- Edit in the local repo, commit, push to `origin/master` — students see
  the update on their next open.
- `cs472ta/CS472` redirects to `BYU-CS-472/CS472` (same repo). All URLs
  are the `BYU-CS-472` form.

## Deep-linking Canvas assignments (CS 270)

Prefer `/courses/<id>/assignments/<id>` over `/courses/<id>/assignments`
(the list view). Look ids up with `list_assignments.py`. Ids that came
in handy so far:

| Assignment | Id |
|---|---|
| Intro Quiz | 1474021 |
| AI Policy | 1473605 |
| k-Nearest Neighbor Lab | 1473083 |
| Decision Tree Lab | 1473084 |
| Neural Network Lab | 1473085 |
| Clustering Lab | 1473087 |
| Midterm | 1473011 |
| Final | 1473026 |
| Lab Late Days | 1473008 |
| Zybooks Late Days | 1473009 |

## Uploaded Canvas files

| File | Purpose | Canvas id |
|---|---|---|
| `Cross-Entropy Loss Explorer.html` | Nov 3 slides link (Schedule) | `13617249` |
