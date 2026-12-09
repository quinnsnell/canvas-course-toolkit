# Canvas course toolkit

A Python toolkit for running a university course on Canvas, driven by a
structured `class.yaml` and an MCP server so an AI agent (Claude Desktop,
ChatGPT Enterprise, any MCP client) can manage the course through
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

Six steps, ~15 minutes.

### 1. Fork and clone the toolkit

```bash
# On GitHub: fork quinnsnell/canvas-course-toolkit → <you>/canvas-course-toolkit

cd ~/classes      # or anywhere you like — path is not special
git clone git@github.com:<you>/canvas-course-toolkit.git
cd canvas-course-toolkit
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

### 3. Create your course directory from the example

```bash
# wherever you like — this is your private, local-only course data
mkdir -p ~/classes/<your-course>
cp -r course-info.examples/cs270/* ~/classes/<your-course>/canvas-data/
```

Edit `~/classes/<your-course>/canvas-data/class.yaml` and replace every
`REPLACE_ME` / `0  # TODO` with your course's real values
(course_id, email, Discord URL, etc.).

### 4. Create your Canvas access token + `.env`

In Canvas: **Account → Settings → + New Access Token** (under "Approved
Integrations"). Short expiry (one semester) is fine. Copy the token
immediately — Canvas will not show it again.

```bash
echo "CANVAS_TOKEN=paste-token-here" > ~/classes/<your-course>/canvas-data/.env
chmod 600 ~/classes/<your-course>/canvas-data/.env
```

Token is the only secret. Course id and host live in `class.yaml`.

### 5. Smoke-test

```bash
# from the toolkit clone:
python3 scripts/list_assignments.py --course ~/classes/<your-course>/canvas-data
```

If you see your Canvas assignments listed, the wiring works.

### 6. Point Claude Desktop (or ChatGPT Enterprise) at the MCP server

Edit `~/Library/Application Support/Claude/claude_desktop_config.json`
(macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows) and
add an entry to `mcpServers`. The `COURSE_DIR` env var tells the
server which course to drive:

```json
{
  "mcpServers": {
    "canvas-<yourcourse>": {
      "command": "python3",
      "args": ["/Users/<you>/classes/canvas-course-toolkit/canvas_mcp/server.py"],
      "env": { "COURSE_DIR": "/Users/<you>/classes/<your-course>/canvas-data" }
    }
  }
}
```

To drive multiple courses, add one server entry per course (distinct
`name` + `COURSE_DIR`). Restart Claude Desktop so it loads them.

### Troubleshooting

- **`401 Unauthorized`** — token wrong, expired, or missing. Regenerate
  in Canvas and update `<course>/canvas-data/.env`.
- **`404 Not Found` on the course** — wrong `course_id` in your
  course's `class.yaml`.
- **Claude Desktop doesn't see the tools** — check the path in
  `claude_desktop_config.json` is absolute and the Python at that path
  can import `mcp`. Run `python3 /path/to/canvas-course-toolkit/canvas_mcp/server.py`
  manually; it should print nothing and wait for input (stdio).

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
