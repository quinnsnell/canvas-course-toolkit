# Canvas course toolkit

A Python toolkit for running a university course on Canvas, driven by a
structured `class.yaml` and an MCP server so an AI agent (Claude Desktop,
ChatGPT Desktop, any MCP client) can manage the course through
conversation: push HTML pages, create in-class quizzes, bulk-grade,
merge external exam scores, plot grade histograms, and flag at-risk
students — all from the yaml plus the Canvas REST API.

The toolkit itself ships zero course-specific data. Your course lives
in its own private directory next to the public clone, and every
command takes a `--course <path>` so the same clone can drive any
number of courses:

```
~/classes/
├── canvas-course-toolkit/         ← this repo (public)
├── cs270/
│   └── canvas-data/               ← CS 270 private data (class.yaml, pages, .env)
└── cs574/
    └── canvas-data/               ← CS 574 private data
```

A scrubbed example (`course-info.examples/cs270/`) is committed as a
copy-and-edit starter. Take it over as your own course data — the
toolkit never reads it directly for a live push.

See [`OPERATIONS.md`](OPERATIONS.md) for per-script reference,
[`canvas_mcp/README.md`](canvas_mcp/README.md) for the MCP server,
[`templates/DESIGN-SYSTEM.md`](templates/DESIGN-SYSTEM.md) for page
design conventions, and [`HANDOFF.md`](HANDOFF.md) for the original
Learning-Suite-to-Canvas design history.

## Repository

Live at **<https://github.com/quinnsnell/canvas-course-toolkit>** — public,
MIT-licensed.

```bash
cd ~/classes
git clone https://github.com/quinnsnell/canvas-course-toolkit.git
```

Fork to back up your own customizations:

```bash
gh repo fork quinnsnell/canvas-course-toolkit --clone=false
cd ~/classes
git clone https://github.com/<you>/canvas-course-toolkit.git
```

Pull in future toolkit updates from upstream with:

```bash
git remote add upstream https://github.com/quinnsnell/canvas-course-toolkit.git
git pull upstream main
```

Your course data lives *outside* this repo (private); only toolkit
code changes merge.

---

## I'm a new instructor adopting this toolkit

Taking over a course that already runs on the toolkit? Follow
[`docs/TAKING-OVER-A-COURSE.md`](docs/TAKING-OVER-A-COURSE.md). The short
version:

### 1. Make a Canvas token

In Canvas: **Account → Settings → + New Access Token**. One semester's
expiry is fine. Keep it out of every chat.

### 2. Install (one command, macOS or Linux)

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/quinnsnell/canvas-course-toolkit/main/install.sh)"
```

The installer:

- installs [uv](https://docs.astral.sh/uv/) if needed, which brings its
  own Python, so nothing else needs installing first;
- installs the toolkit with `uv tool install` (no clone, no venv), which
  puts `canvas-mcp` and `canvas-toolkit` in `~/.local/bin`;
- asks for your courses folder (default `~/classes`) and your Canvas
  token, checks the token and saves it once in `~/classes/.env` (mode
  600) for every course;
- adds a `canvas` server entry to ChatGPT (`~/.codex/config.toml`) and/or
  Claude (`claude_desktop_config.json`), keeping a `.bak` copy.

Run it again to update. Then quit (⌘Q) and reopen ChatGPT or Claude, and
start a new chat.

Later on: `canvas-toolkit token` replaces the token, `canvas-toolkit
register chatgpt|claude` re-adds an app's entry, `canvas-toolkit check`
checks that each app can start the server, and
`canvas-toolkit run <script> ...` runs any of the scripts below.

**Working on the toolkit itself?** Clone it and run `./setup.sh`, which
runs the same installer against your clone in editable mode.

### 3. One conversation for everything else

> **New course from the example:**
>
> "Create a new course directory at `~/classes/cs574` from the cs270
> example. Course id is `40584`. I'm Jane Smith `<jsmith@byu.edu>`."

The agent calls `create_course_dir`, then `set_canvas`, `set_instructor`,
`import_from_canvas` (pulls course title, assignment-group weights, every
assignment's id and the list of Canvas pages into class.yaml), and the
other `set_*` / `add_*` tools for what Canvas doesn't carry. Any folder
under `~/classes` is found automatically; there is nothing to re-register.

> **Taking over the same course (Canvas Export → Import) from a previous instructor:**
>
> "I just imported CS 270 for Winter 2027. New course id 45678. I'm
> Jane Smith `<jsmith@byu.edu>`. Onboard me, dry run first."

The agent calls `onboard_after_canvas_import`, which chains: fork
class.yaml to the new term / course id / instructor → `map_assignment_ids`
→ `render_pages` → placeholder check → push this course's structural
pages (the ones listed in `pages.structural`, or home + syllabus by
default) plus any page carrying the previous instructor's Discord or
TA-hours links → `health_check`. It stops before the push if anything is
still a placeholder. The course directory and token must already exist
(`create_course_dir`, `scripts/set_token.py`).

> **Starting from a Canvas course that already has content (copied from a previous semester):**
>
> "My CS 574 course is already populated on Canvas — I just want the toolkit to know about it. Course id 40584. Pull what's there."

The agent calls `import_from_canvas`, which populates `canvas_assignment_groups`, `canvas_assignment_ids` (keyed by slug of each Canvas title), and `canvas_pages` from the live Canvas state. From there you only hand-author the fields Canvas doesn't carry (grading narrative, AI policy, late policy) and render.

### Driving multiple courses

One server entry drives every course. `CANVAS_COURSES_ROOT` (the
installer sets it; default `~/classes`, or the folder above a git clone)
is scanned for each `<sub>/canvas-data/class.yaml` or `<sub>/class.yaml`,
and every course-scoped tool takes `course=` (`list_courses` shows the
choices). The token comes from `<course>/.env` if a course has its own,
else the shared `CANVAS_COURSES_ROOT/.env`. class.yaml's `course.canvas`
host and id always win over anything in `.env`.

The older per-course setup (one entry per course, each with its own
`COURSE_DIR`) still works: calls without `course=` fall back to that
entry's `COURSE_DIR`.

### Troubleshooting

- **`401 Unauthorized`** — token wrong, expired, or missing. Regenerate
  in Canvas and re-run `scripts/set_token.py` in Terminal.
- **`404 Not Found` on the course** — wrong `course_id`. Re-run
  `set_canvas(course_id=<correct>)`.
- **Host doesn't see the tools** — run `canvas-toolkit check`. It reports
  a missing entry, a server that won't start the way the app starts it
  (bare PATH), and an IT allowlist (`/etc/codex/requirements.toml` or the
  `com.openai.codex` managed setting) that leaves out `canvas`. Fix what it
  says (often `canvas-toolkit register chatgpt` or `claude`), then quit and
  reopen the app. In ChatGPT, Settings → MCP servers should list `canvas`. Running `~/.local/bin/canvas-mcp`
  by hand should print nothing and wait for input (stdio). Logs for Claude
  Desktop land in `~/Library/Logs/Claude/mcp-server-<name>.log`.

---

## Layout

### Toolkit (public, this repo)

```
canvas-course-toolkit/
├── README.md, OPERATIONS.md, HANDOFF.md, LICENSE
├── .gitignore
├── requirements.txt                  Python dependencies
│
├── course-info.examples/             SCRUBBED STARTER DATA — per past course
│   └── cs270/
│       ├── class.yaml                    fully-fleshed example with REPLACE_ME
│       │                                 placeholders for sensitive fields
│       └── pages-src/                    hand-authored Canvas HTML (already
│                                         public on Canvas)
│
├── templates/                        GENERIC SCAFFOLDING — shared across courses
│   ├── DESIGN-SYSTEM.md                  palette, typography, Pope Tech conventions
│   ├── COMPONENTS.md                     reusable HTML snippet catalog
│   ├── NEW-COURSE.md                     how to bootstrap a new course
│   ├── class.yaml.j2                     stub rendered by start_new_course
│   ├── pages/                            Jinja templates (home + syllabus)
│   ├── _components/                      13 inline-styled HTML snippets
│   └── boilerplate/                      institutional policy block bundles
│       └── byu.yaml                          4 verbatim BYU policy blocks
│
├── scripts/                          GENERIC SCRIPTS — all take --course PATH
│   ├── _common.py                        course-dir resolution, env, api helpers
│   ├── render.py                         class.yaml + templates → pages/
│   ├── push_to_canvas.py                 <course>/pages/ → Canvas
│   ├── push_quiz_to_canvas.py            Learning Suite quiz cartridge importer
│   ├── set_token.py                      save your Canvas token, outside any chat
│   ├── fetch_page.py                     pull live page body
│   ├── upload_file.py                    upload a file to Canvas Files
│   ├── list_assignments.py               list assignments grouped by category
│   ├── bulk_grade.py                     post one grade to every active student
│   ├── submission_history.py             per-student submission timeline
│   ├── merge_testing_center.py           splice an external CSV into a gradebook export
│   ├── plot_exam_histogram.py            histogram of scores
│   ├── at_risk_report.py                 flag struggling students
│   └── sync_example.py                   copy your live course → scrubbed example
│
├── docs/
│   └── TAKING-OVER-A-COURSE.md           walkthrough for a course's next instructor
│
├── canvas_mcp/                       THE MCP SERVER — tools for AI agents
│   ├── server.py                         stdio transport; course via COURSE_DIR
│   └── README.md                         tool catalog + Claude Desktop config
│
└── notebooks/
```

### Course data (private, NOT in this repo)

Each course has its own directory wherever you like, with this shape:

```
~/classes/cs270/canvas-data/           (or anywhere — path is the --course arg)
├── class.yaml                         structured course config
├── .env                               CANVAS_TOKEN (chmod 600)
├── pages-src/                         hand-authored HTML (optional — see fallback
│                                      to course-info.examples/<slug>/pages-src/)
└── pages/                             build output from scripts/render.py
```

Course data never leaves your machine. The toolkit's `.gitignore`
blocks a legacy `course-info/` subdir from being accidentally
committed if you keep one next to the clone.

## Common workflows

Every script accepts `--course <path>`. You can also export
`COURSE_DIR` once per shell to avoid repeating it. Examples below use
the explicit flag for clarity.

```bash
# List assignments (use this to look up ids for other scripts).
python3 scripts/list_assignments.py --course ~/classes/cs270/canvas-data

# Push all HTML pages to Canvas (idempotent).
python3 scripts/push_to_canvas.py --course ~/classes/cs270/canvas-data --dry-run
python3 scripts/push_to_canvas.py --course ~/classes/cs270/canvas-data --publish

# Bulk-grade one assignment.
python3 scripts/bulk_grade.py --course ~/classes/cs270/canvas-data \
    --assignment "Lab Late Days" --grade 4

# Score histogram for the midterm written portion.
python3 scripts/plot_exam_histogram.py --course ~/classes/cs270/canvas-data \
    --assignment "Midterm - Written" --out midterm-written.png

# Flag students struggling on grades / labs / zybooks / attendance.
python3 scripts/at_risk_report.py --course ~/classes/cs270/canvas-data --dry-run

# Driving a second course from the same toolkit:
python3 scripts/list_assignments.py --course ~/classes/cs574/canvas-data
```

Full per-script reference, including the Testing Center merge and
Learning Suite quiz import, is in [`OPERATIONS.md`](OPERATIONS.md).

## Adapting the pages for another course

Start from `templates/`. For a filled-in example of the design system,
look at `course-info.examples/cs270/pages-src/`.

1. Read [`templates/NEW-COURSE.md`](templates/NEW-COURSE.md) — the
   how a course fits together and how to add pages.
2. Browse [`templates/DESIGN-SYSTEM.md`](templates/DESIGN-SYSTEM.md)
   for the palette and accessibility rules.
3. See [`templates/COMPONENTS.md`](templates/COMPONENTS.md) for the
   13-component HTML vocabulary every page is built from.

Every page is an HTML **fragment** — no `<html>`, `<head>`, or
`<body>` wrapper — so it pastes directly into Canvas's `</>` HTML view
if you ever skip the uploader.

## Page HTML constraints (worth knowing before editing)

- `<script>` and `<style>` blocks are stripped by Canvas. All CSS is
  inline `style=`. All interactivity is native HTML (`<details>` /
  `<summary>`).
- `<details open>` is also stripped — collapsible sections always start
  collapsed. The exam study guide is deliberately not collapsible for
  this reason.
- Full allowlist and the Pope Tech accessibility conventions (real
  `<h3>`/`<h4>` headings, `<th scope="row">` + hidden `<caption>` on
  tables, `syl-` prefix on syllabus anchor ids) are documented in
  [`HANDOFF.md`](HANDOFF.md) and [`OPERATIONS.md`](OPERATIONS.md).

## Student PII and privacy

Several scripts read student identifiers and grades. Guidance:

- The repo has no PII in it. Anything printed to the terminal — class
  rosters, scores, at-risk names — stays on your machine unless you
  copy it elsewhere.
- Testing-Center-style CSV workflows (`merge_testing_center.py`) take
  local CSV files as input; they emit a slim output CSV with only the
  five Canvas identity columns plus the target grade column, so a
  Canvas re-import touches only one assignment.
- Never paste the output of `at_risk_report.py`, a gradebook CSV, or
  any submission dump into a chat with a model you don't trust with
  FERPA-covered data. Run scripts locally; keep results in files you
  control.

## Troubleshooting

**`401 Unauthorized`** — token is wrong, expired, or revoked. Create a
new one and run `scripts/set_token.py --course <dir>` in Terminal.

**`404 Not Found` on the course** — wrong `course_id` in class.yaml, or the token
owner is not enrolled in that course with edit permission.

**Network error** — some sandboxed environments block
`*.instructure.com`. Run locally.

**Page appears but styling is off** — Canvas silently stripped a tag
or property. Diff your file against another working one.
