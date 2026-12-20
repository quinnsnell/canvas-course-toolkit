# Canvas Course Toolkit — MCP server

Exposes the toolkit's Canvas + class.yaml operations as MCP tools so an
agent (Claude Desktop, ChatGPT Desktop, any MCP client) can manage
a course through conversation. The server runs on your machine over
stdio, and files stay there. But **whatever a tool returns becomes part
of the chat and goes to the AI provider**, so tools that touch student
data return totals, not names, unless asked.

## Tool catalog (36 tools)

Every course-scoped tool takes `course=` (a folder name such as
`cs574`, a course code such as `CS 574`, a Canvas course id, or an
absolute path). Call `list_courses` to see the choices. The tools
marked *no `course=`* below act across courses or take their own
path / `course_id` argument.

### Phase 2A — low-level primitives

| Tool | What it does | Side effects |
|---|---|---|
| `read_class_yaml` | Return the full class.yaml as a dict | none |
| `render_pages` | Run `scripts/render.py` to rebuild `<course>/pages/` | writes locally |
| `push_pages` | Push rendered pages to Canvas | **requires `confirm=True`**; DRY-RUN by default; refuses pages with placeholders |
| `list_assignments` | Every Canvas assignment with id, group, due, published | read-only |
| `list_assignment_groups` | Groups + weights + assignment counts | read-only |
| `fetch_page` | Current body of a Canvas page or syllabus | read-only |
| `at_risk_report` | Flag struggling students on 4 dimensions | aggregate only; **names require `include_names=True`** |
| `map_assignment_ids` | Match class.yaml symbolic names to Canvas ids | **requires `confirm=True`** to write class.yaml |

### Phase 2B — class.yaml write tools (diff → confirm → commit)

| Tool | What it does | Side effects |
|---|---|---|
| `set_instructor` | Update instructor name/email/meeting note | dry-run → confirm |
| `set_course` | Update code/title/term/tagline/class_time/class_tz | dry-run → confirm |
| `set_canvas` | Update Canvas host and/or course_id (per-semester swap) | dry-run → confirm |
| `set_grading_breakdown` | Replace grading.categories; refuses if weights ≠ 100 | dry-run → confirm |
| `set_canvas_assignment_id` | Update one symbolic→id mapping | dry-run → confirm |
| `add_lab` / `remove_lab` | Manage labs.items list | dry-run → confirm |
| `create_in_class_quiz` | Create Canvas quiz w/ course conventions, open during `course.class_time`; asks if no class time is set | Canvas side; **confirm required** |
| `audit_canvas_vs_yaml` | 3-way drift check: groups, ids, grading | read-only |

### Phase 2C — course-building workflows

| Tool | What it does | Side effects |
|---|---|---|
| `start_new_course` | Reset class.yaml for a NEW course | **destructive**; refuses to overwrite non-stub unless `force=True` + `confirm=True` |
| `fork_course_for_new_semester` | Swap term + course_id + optional instructor + Discord | dry-run → confirm |
| `health_check` | Comprehensive readiness audit; unfilled placeholders are errors, a missing class time is a warning | read-only |
| `import_from_canvas` | Pull title, group weights, assignment ids and pages from live Canvas into class.yaml | dry-run → confirm; additive unless `overwrite=True` |
| `onboard_after_canvas_import` | fork → map ids → render → placeholder check (stops here if any) → push structural pages (from `pages.structural`) and pages with the previous instructor's links → health check | dry-run → confirm |

### Course registry, Canvas writes, scheduling

| Tool | What it does | Side effects |
|---|---|---|
| `list_courses` | Every course under `CANVAS_COURSES_ROOT` (*no `course=`*) | read-only |
| `set_canvas_assignment_group_weights` | Push `canvas_assignment_groups` weights to Canvas | Canvas side; **confirm required** |
| `set_course_home` | Publish a page, make it the front page, set the course home to it | Canvas side; **confirm required** |
| `upload_testing_center_scores` | Post a BYU Testing Center score CSV to an assignment's gradebook. The instructor names the assignment (never guessed from the file); several matches come back as choices with ids and points. Matches students by Net ID, then BYU ID, then name; checks Score against Percent | Canvas side; dry-run preview → **confirm required**; keeps different existing grades unless `overwrite=True`; names need `include_names=True` |
| `full_credit_for_attempted_quizzes` | Give full points on chosen quizzes to every student who took the quiz and scored above 0; missing quizzes, 0s, excused and unscored submissions stay as they are. The instructor names the quizzes (names, ids, or one assignment group); each quiz is raised to its own points possible. A 0 the missing policy entered counts as not taken; the preview separates that from 'took it, scored 0'. `published_only=True` skips unpublished quizzes; quizzes are listed by due date | Canvas side; preview per quiz → **confirm required**; `raise_zero_attempts=True` (opt-in) also raises submitted 0s; names need `include_names=True` |
| `shift_due_dates` | Shift every assignment date by N days, and the Class Planner notes on those days (*no `course=`; own `course_id`*) | Canvas side; **confirm required** |
| `reschedule_to_semester` | Move dates across semesters by (week, weekday) (*no `course=`; own `course_id`*) | Canvas side; **confirm** + `acknowledge_warnings` past `target_end` |
| `remove_lab` | Remove a lab from `labs.items` | dry-run → confirm |

### Class Planner

| Tool | What it does | Side effects |
|---|---|---|
| `planner_read_schedule` | Last published planner schedule, per class day | read-only |
| `planner_add_notes` | Queue notes onto planner days | **confirm required** |
| `planner_delete_notes` | Delete notes by id | **confirm required** |
| `planner_remove_pending_notes` | Withdraw queued notes before the planner places them | **confirm required** |

### Bootstrap (*no `course=`*)

| Tool | What it does | Side effects |
|---|---|---|
| `create_course_dir` | Copy a scrubbed example into a new course dir (`onboard_after_canvas_import` also does this when the folder is missing) | writes locally |
| `set_canvas_token` | Write `CANVAS_TOKEN` to `<course_dir>/.env`. **Avoid:** the token passes through the chat. Use `scripts/set_token.py` in Terminal | writes locally |
| `claude_desktop_mcp_entry` | JSON snippet for `claude_desktop_config.json` | none |
| `chatgpt_desktop_mcp_entry` | TOML snippet for `~/.codex/config.toml` | none |

## Safety rules baked in

- **Destructive tools default to dry-run.** `push_pages` and
  `map_assignment_ids` return the proposed action; you have to pass
  `confirm=True` to actually execute.
- **Students never see placeholders.** `push_pages`, `set_course_home`,
  `onboard_after_canvas_import` and `scripts/push_to_canvas.py` refuse
  any page containing `REPLACE_ME`, `/courses/0` or `/assignments/0`.
  There is no override: fill in `class.yaml` and re-render.
  `health_check` lists every one, with the fix.
- **The token stays out of the chat.** `python3 scripts/set_token.py
  --course <dir>` asks for it in Terminal without showing it, checks it
  with Canvas, and writes `.env` at mode 600.
- **Class time is asked for, never assumed.** Store it once as
  `course.class_time` (`"HH:MM-HH:MM"`, 24-hour; `class_tz` defaults to
  `America/Denver`) with `set_course`. `create_in_class_quiz` uses it
  unless given its own `class_time`, and returns an error telling the
  agent to ask when there is neither.
- **PII is opt-in.** `at_risk_report` returns only aggregate counts
  (`active_students`, `past_due_labs`, flag totals) unless you pass
  `include_names=True`.
- **Canvas failures come back as tool errors.** `scripts/_common.py`
  reports a failed Canvas call or a missing token with `sys.exit`, which
  suits the CLI scripts. Every tool runs inside a wrapper that turns that
  `SystemExit` into an ordinary error for the agent, so one bad call
  can't end the server process.
- **One course at a time.** Each tool call runs under a process-wide
  lock with `os.environ` snapshotted and restored, so a call for one
  course can't see another course's `COURSE_DIR` or token.
- **Course config is machine-managed.** `class.yaml` is written only
  via tool calls, never hand-edited. Every write preserves comments
  and formatting (via `ruamel.yaml` round-trip).

## Install

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/quinnsnell/canvas-course-toolkit/main/install.sh)"
```

This installs uv and the toolkit (`uv tool install`, no clone or venv),
saves your Canvas token once in `~/classes/.env` (mode 600), and adds
the server to ChatGPT and/or Claude. From a clone, `./setup.sh` does the
same in editable mode. Details: [`docs/TAKING-OVER-A-COURSE.md`](../docs/TAKING-OVER-A-COURSE.md).

The token is read from `<course_dir>/.env` if that course has its own,
else from `$CANVAS_COURSES_ROOT/.env`, shared by every course. Course id
and host come from `<course_dir>/class.yaml`, not `.env`. (A legacy
`.env` at the toolkit root is still read last.)

## The server entry

`canvas-toolkit register chatgpt` or `canvas-toolkit register claude`
writes it for you. By hand, for Claude Desktop
(`~/Library/Application Support/Claude/claude_desktop_config.json` on
macOS, `%APPDATA%\Claude\claude_desktop_config.json` on Windows):

```json
{
  "mcpServers": {
    "canvas": {
      "command": "/Users/<you>/.local/bin/canvas-mcp",
      "args": [],
      "env": { "CANVAS_COURSES_ROOT": "/Users/<you>/classes" }
    }
  }
}
```

Then fully restart Claude Desktop (⌘Q, not just close the window).

For ChatGPT Desktop, which shares `~/.codex/config.toml` with the Codex
CLI and IDE extension (or use **Settings → MCP servers → Add server**):

```toml
[mcp_servers.canvas]
command = "/Users/<you>/.local/bin/canvas-mcp"
args = []

[mcp_servers.canvas.env]
CANVAS_COURSES_ROOT = "/Users/<you>/classes"
```

Then start a new conversation. Verify by asking: "What MCP tools do you
have for the Canvas course toolkit?"

One `canvas` entry drives every course it finds under
`CANVAS_COURSES_ROOT` (`<sub>/canvas-data/class.yaml` or
`<sub>/class.yaml`); prompt "Show me CS 270's assignment groups" and it
passes `course="cs270"`. Running from a git clone without installing,
use your Python as the command and `<clone>/canvas_mcp/server.py` as the
one argument.

The older per-course setup still works: give an entry
`"env": { "COURSE_DIR": "/Users/<you>/classes/cs270/canvas-data" }`
and calls without `course=` fall back to that directory.
`claude_desktop_mcp_entry` and `chatgpt_desktop_mcp_entry` return such a
per-course snippet.

## Example prompts

**Reading and reporting**
- "What's CS 270's grading breakdown?" → `read_class_yaml`
- "Show me the Canvas assignment groups and their weights." → `list_assignment_groups`
- "Does CS 270's Canvas state match class.yaml?" → `audit_canvas_vs_yaml` or `health_check`
- "Fetch the current syllabus HTML from Canvas." → `fetch_page(slug='syllabus')`
- "Who's struggling in CS 270 right now?" → `at_risk_report` (aggregate first)
- "Give me the names of those 8 multi-flagged students." → `at_risk_report(include_names=True)`

- "Post the CS 270 final from ~/Downloads/final.csv." → ask which Canvas assignment → `upload_testing_center_scores(csv_path=..., assignment="Final", course="cs270")` → review the preview (`include_names=True` to see who missed) → `confirm=True`.
- "Quizzes they took can't hurt them: give full credit on Quizzes 1–5." → ask which quizzes if unclear → `full_credit_for_attempted_quizzes(quizzes=["Quiz 1", ...], course="cs270")` (or `assignment_group="Reading Quizzes"`) → review the per-quiz preview → `confirm=True`.

**Modifying the course**
- "Change the AI policy exam id to 1486211." → `set_canvas_assignment_id('ai_policy_exam', 1486211)` → dry-run → confirm.
- "Bump Exams to 45% and drop Zybooks to 20%." → `set_grading_breakdown([...])` → refuses if ≠ 100, re-propose until balanced → confirm → `render_pages` → `push_pages(confirm=True)`.
- "Add an SVM lab." → `add_lab('SVM', 'https://github.com/...', 'https://colab...')`.
- "Create an in-class quiz for Monday called 'Backprop Basics', password 'ChainRule'." → `create_in_class_quiz`.

**End-of-semester / new-semester**
- "Fork CS 270 to Winter 2027 with course_id 40123." → `fork_course_for_new_semester` → dry-run → confirm → `map_assignment_ids(confirm=True)` → `render_pages` → `push_pages(confirm=True, publish=True)`.
- "Set up CS 345 Compilers for Fall 2027." → `start_new_course` → then walk through `set_*`/`add_*` tools for each section.
- "Is CS 270 ready for students?" → `health_check`.

## Design notes

- **stdio over HTTP.** The server launches as a subprocess of the LLM
  client. One client, one server. No network. No auth. No deployment.
- **Each tool is a thin wrapper** over the underlying `scripts/*.py`
  or a shared helper in `scripts/_common.py`. The scripts remain
  independently runnable from a terminal.
- **Context size.** `read_class_yaml` returns a ~5–10 KB dict. The
  LLM reads it once at the start of a session and plans edits
  against it. Writes are atomic field updates (Phase 2B tools) so
  the LLM never regenerates the whole yaml.
- **One file.** `server.py` is the whole tool surface. Course-scoped
  tools wear `@_course_param` under `@mcp.tool(...)`; the rest wear
  `@_guarded`. Both run the call under `_COURSE_LOCK` with `os.environ`
  restored afterwards and `SystemExit` turned into `RuntimeError`.
