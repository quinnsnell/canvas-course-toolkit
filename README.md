# Canvas course toolkit

A Python toolkit for running a university course on Canvas, driven by a
structured `class.yaml` and an MCP server so an AI agent (Claude Desktop,
ChatGPT Enterprise, any MCP client) can manage the course through
conversation: push HTML pages, create in-class quizzes, bulk-grade,
merge external exam scores, plot grade histograms, and flag at-risk
students — all from the yaml plus the Canvas REST API.

The CS 270 instance in `course-info/` is kept as a working example.
Everything in `scripts/`, `templates/`, and `canvas_mcp/` is generic:
swap `course-info/class.yaml` for your course and the whole toolchain
works for any Canvas course at any institution.

See [`OPERATIONS.md`](OPERATIONS.md) for per-script reference,
[`canvas_mcp/README.md`](canvas_mcp/README.md) for the 21-tool MCP
server, [`templates/DESIGN-SYSTEM.md`](templates/DESIGN-SYSTEM.md) for
the page design conventions, and
[`HANDOFF.md`](HANDOFF.md) for the original Learning-Suite-to-Canvas
design history.

## Repository

Live at **<https://github.com/quinnsnell/canvas-course-toolkit>** — public,
MIT-licensed.

```bash
git clone https://github.com/quinnsnell/canvas-course-toolkit.git Canvas
```

Fork to back up your own customizations:

```bash
gh repo fork quinnsnell/canvas-course-toolkit --clone=false
git clone https://github.com/<you>/canvas-course-toolkit.git Canvas
```

Pull in future toolkit updates from upstream with:

```bash
git remote add upstream https://github.com/quinnsnell/canvas-course-toolkit.git
git pull upstream main
```

Your course's `course-info/class.yaml` and local `.env` stay in your
fork; everything else merges cleanly.

---

## I'm a new instructor adopting this toolkit

Six steps, ~15 minutes.

### 1. Fork and clone

```bash
# On GitHub: fork qsnell/canvas-course-toolkit → <you>/canvas-course-toolkit

# Then locally, into your course directory:
cd ~/classes/<your-course>
git clone git@github.com:<you>/canvas-course-toolkit.git Canvas
cd Canvas
```

### 2. Install the Python dependencies

```bash
python3 -m pip install --user -r requirements.txt
```

If pip complains about conflicts with existing packages, use a venv:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Create your Canvas access token

In Canvas: **Account → Settings → + New Access Token** (under "Approved
Integrations"). Short expiry (one semester) is fine. Copy the token
immediately — Canvas will not show it again.

### 4. Create your `.env`

```bash
cp .env.example .env
# edit .env — paste your token into CANVAS_TOKEN
```

The token is the only secret. Course id and host live in `class.yaml`,
not `.env`.

### 5. Point Claude Desktop (or ChatGPT Enterprise) at the MCP server

Edit `~/Library/Application Support/Claude/claude_desktop_config.json`
(macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows) and
add an entry to `mcpServers`:

```json
{
  "mcpServers": {
    "canvas-<yourcourse>": {
      "command": "python3",
      "args": ["/Users/<you>/classes/<your-course>/Canvas/canvas_mcp/server.py"]
    }
  }
}
```

Restart Claude Desktop so it loads the server. See
[`canvas_mcp/README.md`](canvas_mcp/README.md) for the full tool
catalog and ChatGPT Enterprise notes.

### 6. One conversation to configure your course

Open Claude Desktop and prompt the agent:

> **If you're taking over the same course (e.g. CS 270) from the previous
instructor:**
>
> "I'm taking over CS 270 from Quinn. My Canvas course id is `45678`.
> I'm Peter Killian <pkillian@byu.edu>. Fork the course for me."

The agent runs, with your approval at each step:
1. `fork_course_for_new_semester(canvas_course_id=45678, instructor_name='Peter Killian', instructor_email='pkillian@byu.edu', ...)` — dry-run diff → confirm
2. `map_assignment_ids(confirm=True)` — resolves each symbolic name against your Canvas shell
3. `render_pages` — rebuilds `course-info/pages/` from your updated yaml
4. `push_pages(confirm=True, publish=True)` — deploys to your Canvas

Then tweak anything you want differently from the previous instructor
through further conversation: `set_grading_breakdown`, `set_discord`,
`set_ai_policy`, `add_lab`, etc.

> **If you're starting a different course from this toolkit:**
>
> "Set up CS 345 Compilers for Fall 2027. Canvas course 42817. I'm
> Jane Smith <jsmith@byu.edu>."

The agent runs `start_new_course(...)` to reset `course-info/class.yaml`
to a blank-but-valid skeleton for your course identity, then walks
through each section (grading, late policy, AI policy, labs, exams,
Discord) with `set_*`/`add_*` tool calls.

### Troubleshooting

- **`401 Unauthorized`** — token wrong, expired, or missing. Regenerate
  in Canvas and update `.env`.
- **`404 Not Found` on the course** — wrong course id in `class.yaml`.
  Use `set_canvas(course_id=<correct>)` or edit `class.yaml` directly.
- **Claude Desktop doesn't see the tools** — check the path in
  `claude_desktop_config.json` is absolute and the Python at that path
  can import `mcp`. Run `python3 /path/to/Canvas/canvas_mcp/server.py`
  manually; it should print nothing and wait for input (stdio).

---

## Layout

```
Canvas/
├── README.md, OPERATIONS.md, HANDOFF.md, LICENSE
├── .env                              credentials (git-ignored)
├── .env.example                      template for .env
├── .gitignore
├── requirements.txt                  Python dependencies
│
├── course-info/                      THE PER-COURSE DATA — the thing that varies
│   ├── class.yaml                        structured course config (grading, late
│   │                                     policy, AI policy, labs, exams, Discord,
│   │                                     assignment-id mapping, BYU boilerplate
│   │                                     reference, etc.) — machine-managed via
│   │                                     the MCP server; do not hand-edit
│   ├── pages-src/                        hand-authored HTML for pages that don't
│   │                                     fit a template (exam study guide, lab
│   │                                     help, discipline-specific examples)
│   └── pages/                            build output: generated + copied HTML,
│                                         pushed to Canvas by push_to_canvas.py
│
├── course-info.examples/             REFERENCE STATIC PAGES — per past course
│   └── cs270/pages-src/                  example pages from CS 270; render.py
│                                         reads these as a fallback when the
│                                         active course-info/pages-src/ is empty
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
├── scripts/                          GENERIC SCRIPTS — all take --course from env
│   ├── _common.py                        shared: load_env, api, paginate, ...
│   ├── render.py                         class.yaml + templates → pages/
│   ├── push_to_canvas.py                 course-info/pages/ → Canvas
│   ├── push_quiz_to_canvas.py            Learning Suite quiz cartridge importer
│   ├── fetch_page.py                     pull live page body
│   ├── upload_file.py                    upload a file to Canvas Files
│   ├── list_assignments.py               list assignments grouped by category
│   ├── bulk_grade.py                     post one grade to every active student
│   ├── submission_history.py             per-student submission timeline
│   ├── merge_testing_center.py           splice an external CSV into a gradebook export
│   ├── plot_exam_histogram.py            histogram of scores
│   └── at_risk_report.py                 flag struggling students
│
├── canvas_mcp/                       THE MCP SERVER — 20 tools for AI agents
│   ├── server.py                         Phase 2A/2B/2C tools, stdio transport
│   └── README.md                         tool catalog + Claude Desktop config
│
└── notebooks/
    └── zybooks_time_analysis.ipynb
```

## Setup reference

If you already walked through the "I'm a new instructor adopting this
toolkit" section above, you're set up. This is the reference version.

### 1. Canvas access token

In Canvas: **Account → Settings → New Access Token** (under "Approved
Integrations").

- Short expiration — a semester is fine.
- Save it immediately; Canvas will not show it again.
- Personal access tokens are **unscoped** — one token carries your full
  Canvas privileges. Treat it like a password.

### 2. `.env`

```bash
cp .env.example .env
# edit .env — paste your token into CANVAS_TOKEN
```

Only `CANVAS_TOKEN` lives in `.env`. Course id and host come from
`course-info/class.yaml`. Every script auto-loads `.env` at the repo
root; shell environment
variables still win if you prefer that.

## Common workflows

```bash
# List assignments (use this to look up ids for other scripts).
python3 scripts/list_assignments.py

# Push all HTML pages to Canvas (idempotent).
python3 scripts/push_to_canvas.py --dry-run
python3 scripts/push_to_canvas.py --publish

# Bulk-grade one assignment.
python3 scripts/bulk_grade.py --assignment "Lab Late Days" --grade 4

# Score histogram for the midterm written portion.
python3 scripts/plot_exam_histogram.py \
    --assignment "Midterm - Written" --out midterm-written.png

# Flag students struggling on grades / labs / zybooks / attendance.
python3 scripts/at_risk_report.py --dry-run     # counts only
python3 scripts/at_risk_report.py               # full report with names
```

Full per-script reference, including the Testing Center merge and
Learning Suite quiz import, is in [`OPERATIONS.md`](OPERATIONS.md).

## Adapting the pages for another course

Start from `templates/`, not from `pages/`. `pages/canvas-*.html` are
CS 270's live page sources; they're kept as a working example of what
the design system looks like filled in. The reusable scaffold is in
`templates/`:

1. Read [`templates/NEW-COURSE.md`](templates/NEW-COURSE.md) — the
   step-by-step recipe for setting up a new course end-to-end.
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
new one and update `.env`.

**`404 Not Found` on the course** — wrong `CANVAS_COURSE`, or the token
owner is not enrolled in that course with edit permission.

**Network error** — some sandboxed environments block
`*.instructure.com`. Run locally.

**Page appears but styling is off** — Canvas silently stripped a tag
or property. Diff your file against another working one.
