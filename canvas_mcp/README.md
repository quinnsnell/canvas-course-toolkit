# Canvas Course Toolkit — MCP server

Exposes the toolkit's Canvas + class.yaml operations as MCP tools so an
agent (Claude Desktop, ChatGPT Desktop, any MCP client) can manage
a course through conversation. **All data stays on your machine** —
stdio transport, no network between agent and tool, student PII never
leaves your laptop unless you explicitly paste it into chat.

## Tool catalog (28 tools)

### Phase 2A — low-level primitives

| Tool | What it does | Side effects |
|---|---|---|
| `read_class_yaml` | Return the full class.yaml as a dict | none |
| `render_pages` | Run `scripts/render.py` to rebuild `course-info/pages/` | writes locally |
| `push_pages` | Push rendered pages to Canvas | **requires `confirm=True`**; DRY-RUN by default |
| `list_assignments` | Every Canvas assignment with id, group, due, published | read-only |
| `list_assignment_groups` | Groups + weights + assignment counts | read-only |
| `fetch_page` | Current body of a Canvas page or syllabus | read-only |
| `at_risk_report` | Flag struggling students on 4 dimensions | aggregate only; **names require `include_names=True`** |
| `map_assignment_ids` | Match class.yaml symbolic names to Canvas ids | **requires `confirm=True`** to write class.yaml |

### Phase 2B — class.yaml write tools (diff → confirm → commit)

| Tool | What it does | Side effects |
|---|---|---|
| `set_instructor` | Update instructor name/email/meeting note | dry-run → confirm |
| `set_course` | Update code/title/term/tagline | dry-run → confirm |
| `set_canvas` | Update Canvas host and/or course_id (per-semester swap) | dry-run → confirm |
| `set_grading_breakdown` | Replace grading.categories; refuses if weights ≠ 100 | dry-run → confirm |
| `set_canvas_assignment_id` | Update one symbolic→id mapping | dry-run → confirm |
| `add_lab` / `remove_lab` | Manage labs.items list | dry-run → confirm |
| `create_in_class_quiz` | Create Canvas quiz w/ course conventions | Canvas side; **confirm required** |
| `audit_canvas_vs_yaml` | 3-way drift check: groups, ids, grading | read-only |

### Phase 2C — course-building workflows

| Tool | What it does | Side effects |
|---|---|---|
| `start_new_course` | Reset class.yaml for a NEW course | **destructive**; refuses to overwrite non-stub unless `force=True` + `confirm=True` |
| `fork_course_for_new_semester` | Swap term + course_id + optional instructor + Discord | dry-run → confirm |
| `health_check` | Comprehensive readiness audit (6 categories of checks) | read-only |

## Safety rules baked in

- **Destructive tools default to dry-run.** `push_pages` and
  `map_assignment_ids` return the proposed action; you have to pass
  `confirm=True` to actually execute.
- **PII is opt-in.** `at_risk_report` returns only aggregate counts
  (`active_students`, `past_due_labs`, flag totals) unless you pass
  `include_names=True`.
- **Course config is machine-managed.** `class.yaml` is written only
  via tool calls, never hand-edited. Every write preserves comments
  and formatting (via `ruamel.yaml` round-trip).

## Install

Dependencies (system Python 3.10+):

```bash
python3 -m pip install --user "mcp[cli]" ruamel.yaml jinja2
```

The toolkit's `.env` at the repo root must have:

```
CANVAS_TOKEN=your-canvas-personal-access-token
```

Course id and host come from `course-info/class.yaml`, not `.env` —
so one token works across every course you have cloned.

## Configure in Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json`
(macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows) and
add an `mcpServers` entry:

```json
{
  "mcpServers": {
    "canvas-cs270": {
      "command": "python3",
      "args": ["/Users/<you>/classes/canvas-course-toolkit/canvas_mcp/server.py"],
      "env": { "COURSE_DIR": "/Users/<you>/classes/cs270/canvas-data" }
    }
  }
}
```

Fully restart Claude Desktop (⌘Q, not just close the window — the
config is read only at launch). The `canvas-cs270` tools appear in
the server list; prompt Claude with "Show me CS 270's assignment
groups" or similar.

For multiple courses, add one `mcpServers` entry per course, each with
its own `COURSE_DIR`. The entry name ("canvas-cs270") is how you
address that course when you have several active.

## Configure in ChatGPT Desktop (macOS)

ChatGPT Desktop uses Codex under the hood, which reads
`~/.codex/config.toml` (shared with the Codex CLI and IDE extension).
Create the file if it doesn't exist and append:

```toml
[mcp_servers.canvas-cs270]
command = "python3"
args = ["/Users/<you>/classes/canvas-course-toolkit/canvas_mcp/server.py"]

[mcp_servers.canvas-cs270.env]
COURSE_DIR = "/Users/<you>/classes/cs270/canvas-data"
```

Start a new ChatGPT Desktop conversation — Codex watches
`~/.codex/config.toml` and picks up new `[mcp_servers.*]` entries
automatically, no app restart needed. Verify by asking: "What MCP
tools do you have for the Canvas course toolkit?"

Both hosts can be registered at the same time, pointing at the same
server. To generate the correct snippet for a given course from the
agent itself, call `claude_desktop_mcp_entry` or
`chatgpt_desktop_mcp_entry` — both return a snippet + the config file
path to paste it into.

## Example prompts

**Reading and reporting**
- "What's CS 270's grading breakdown?" → `read_class_yaml`
- "Show me the Canvas assignment groups and their weights." → `list_assignment_groups`
- "Does CS 270's Canvas state match class.yaml?" → `audit_canvas_vs_yaml` or `health_check`
- "Fetch the current syllabus HTML from Canvas." → `fetch_page(slug='syllabus')`
- "Who's struggling in CS 270 right now?" → `at_risk_report` (aggregate first)
- "Give me the names of those 8 multi-flagged students." → `at_risk_report(include_names=True)`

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
- **Phase 2B/2C** will add mid-level operations (`create_in_class_quiz`,
  `add_lab`, `set_grading_breakdown`, `audit_canvas_vs_yaml`) and
  course-building workflows (`start_new_course`,
  `fork_course_for_new_semester`, `health_check`,
  `pre_semester_checklist`).
