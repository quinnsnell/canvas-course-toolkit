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

**Taking over a course that already uses this toolkit?** Follow
[`docs/TAKING-OVER-A-COURSE.md`](docs/TAKING-OVER-A-COURSE.md) instead;
it is the same setup in order, for that case.

Most of the setup happens through conversation with the MCP server:
creating the course directory and filling in class.yaml are MCP tool
calls. Your Canvas token is the exception. You save it yourself in
Terminal, so it never passes through an AI chat.

### 1. Clone + install

```bash
# On GitHub: fork quinnsnell/canvas-course-toolkit → <you>/canvas-course-toolkit

cd ~/classes      # or anywhere you like — path is not special
git clone git@github.com:<you>/canvas-course-toolkit.git
cd canvas-course-toolkit
python3 -m pip install --user -r requirements.txt
```

If pip complains, use a venv:
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Register a bare MCP entry in your AI host

Pick the host(s) you'll drive the course from. Both can point at the
same server; you can register in both.

**Claude Desktop** — edit
`~/Library/Application Support/Claude/claude_desktop_config.json`
(macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows) and
add to `mcpServers`:

```json
{
  "mcpServers": {
    "canvas-toolkit": {
      "command": "python3",
      "args": ["/Users/<you>/classes/canvas-course-toolkit/canvas_mcp/server.py"]
    }
  }
}
```

**ChatGPT Desktop** (macOS) — edit `~/.codex/config.toml` (create it if
missing; the file is shared with the Codex CLI and IDE extension) and
append:

```toml
[mcp_servers.canvas-toolkit]
command = "python3"
args = ["/Users/<you>/classes/canvas-course-toolkit/canvas_mcp/server.py"]
```

No `COURSE_DIR` yet in either host — the server starts without one.
You'll use it to create the course directory. After that, add
`"env": { "CANVAS_COURSES_ROOT": "/Users/<you>/classes" }` to this one
entry and it drives every course under that folder (see "Driving
multiple courses" below).

Reload so the host picks up the entry:
- **Claude Desktop** reads its config only at launch — **fully quit**
  (⌘Q, not just close the window) and reopen.
- **ChatGPT Desktop** watches `~/.codex/config.toml` and picks up new
  `[mcp_servers.*]` entries in the next conversation — no restart
  needed. (A full restart is still fine, just not required.)

### 3. Generate your Canvas access token

In Canvas: **Account → Settings → + New Access Token** (under "Approved
Integrations"). Short expiry (one semester) is fine. Copy the token
immediately — Canvas will not show it again.

Don't paste it into a chat: it carries all of your Canvas access. Once
the course directory exists (step 4), save it in Terminal:

```bash
python3 scripts/set_token.py --course ~/classes/cs574/canvas-data
```

The script hides what you paste, checks it with Canvas, and writes
`<course>/.env` at mode 600.

### 4. One conversation for everything else

Open your AI host (Claude Desktop or ChatGPT Desktop) and prompt:

> **New course from the example:**
>
> "Create a new course directory at `~/classes/cs574/canvas-data` from
> the cs270 example. Course id is `40584`. I'm Jane Smith
> `<jsmith@byu.edu>`. Class meets 09:30-10:45. Generate the MCP entry I
> need to re-register the server with that course."

The agent calls, with your approval:
1. `create_course_dir(dest=..., from_example='cs270')` — mkdir, copy example, chmod stub `.env`
2. *(you, in Terminal)* `python3 scripts/set_token.py --course <dir>`, as in step 3
3. Pick the one that matches your host:
   - `claude_desktop_mcp_entry(server_name=..., course_dir=...)` — returns a JSON snippet for `claude_desktop_config.json`
   - `chatgpt_desktop_mcp_entry(server_name=..., course_dir=...)` — returns a TOML snippet for `~/.codex/config.toml`

Paste the snippet into your host's config and reload (⌘Q + reopen for
Claude Desktop; just start a new chat for ChatGPT Desktop). The agent
now operates on that course. Then continue filling in details:

4. `set_canvas(course_id=..., host=...)`
5. `set_instructor(name=..., email=...)`
6. `import_from_canvas` — pulls course title, assignment-group weights, every assignment's id, and the list of Canvas pages into class.yaml. Additive; `overwrite=True` to replace differing values.
7. `set_course(class_time="09:30-10:45")` — when your class meets. In-class quizzes use it; the toolkit asks rather than assuming one.
8. `add_lab`, `set_grading_breakdown`, etc. — fill in the fields Canvas doesn't carry.
9. `health_check` — must show no errors. Pages that still contain `REPLACE_ME` or a link to assignment 0 can't be pushed.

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

One server entry drives every course. Set `CANVAS_COURSES_ROOT` (default:
the folder above the toolkit) and leave `COURSE_DIR` unset; the server
finds each `<sub>/canvas-data/class.yaml` or `<sub>/class.yaml` under it,
and every course-scoped tool takes `course=` (`list_courses` shows the
choices). Each course keeps its own `.env` token, and class.yaml's
`course.canvas` host and id always win over anything in `.env`.

The older per-course setup (one entry per course, each with its own
`COURSE_DIR`) still works: calls without `course=` fall back to that
entry's `COURSE_DIR`.

### Troubleshooting

- **`401 Unauthorized`** — token wrong, expired, or missing. Regenerate
  in Canvas and re-run `scripts/set_token.py` in Terminal.
- **`404 Not Found` on the course** — wrong `course_id`. Re-run
  `set_canvas(course_id=<correct>)`.
- **Host doesn't see the tools** — check the path in the host's config
  (`claude_desktop_config.json` or `~/.codex/config.toml`) is absolute
  and the Python at that path can import `mcp`. Run
  `python3 /path/to/canvas-course-toolkit/canvas_mcp/server.py` manually;
  it should print nothing and wait for input (stdio). Logs for Claude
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
