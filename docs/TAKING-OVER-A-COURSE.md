# Taking over a course

For an instructor inheriting a Canvas course that already runs on this
toolkit. CS 270 is the running example. Allow about an hour.

You need Python 3.10+, an empty Canvas shell for your semester, and either
ChatGPT Desktop or Claude Desktop. The commands below are for a Mac.

## 1. Copy the Canvas course

1. The previous instructor opens the old course: **Settings → Export
   Course Content → Course**, and sends you the `.imscc` file.
2. In your new shell: **Settings → Import Course Content → Canvas Course
   Export Package**. Wait for it to finish.

Keep the course **unpublished** until step 8. The imported pages still
have the previous instructor's name, Discord link and dates on them.

## 2. Install the toolkit

In Terminal:

```bash
mkdir -p ~/classes && cd ~/classes
git clone https://github.com/quinnsnell/canvas-course-toolkit.git
cd canvas-course-toolkit
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## 3. Connect your AI app

Replace `<you>` with your Mac username. Use the venv's Python, as shown,
so the server can find what you just installed.

**ChatGPT Desktop:** add this to `~/.codex/config.toml` (create the file
if it isn't there), then start a new chat.

```toml
[mcp_servers.canvas]
command = "/Users/<you>/classes/canvas-course-toolkit/.venv/bin/python"
args = ["/Users/<you>/classes/canvas-course-toolkit/canvas_mcp/server.py"]

[mcp_servers.canvas.env]
CANVAS_COURSES_ROOT = "/Users/<you>/classes"
```

Check it by asking: "What Canvas course toolkit tools do you have?"

> **On a university ChatGPT workspace (BYU's included):** IT can limit
> which MCP servers are allowed. If the tools don't appear, ask IT to
> allow a local MCP server. They will need the server name (`canvas`) and
> the exact `command` above. See OpenAI's
> [managed configuration](https://developers.openai.com/codex/enterprise/managed-configuration)
> page.

**Claude Desktop** works too: use the JSON entry in
[`canvas_mcp/README.md`](../canvas_mcp/README.md#configure-in-claude-desktop)
with the same Python path, then quit (⌘Q) and reopen.

## 4. Create your course folder

Ask your AI app:

> Create a course directory at `~/classes/cs270` from the cs270 example.

**Teaching two sections?**

- **Separate Canvas shells:** make one folder per shell, such as
  `~/classes/cs270-sec1` and `~/classes/cs270-sec2`. Do steps 1 and 4–8
  for each, and name the folder in your prompts ("in cs270-sec1, …").
  "CS 270" alone matches both, so the tools will ask which you mean.
- **One cross-listed shell:** make one folder. Bulk grading and date
  changes then reach every student in both sections.

## 5. Save your Canvas token (in Terminal, never in chat)

In Canvas: **Account → Settings → + New Access Token**. Set it to expire
at the end of the semester. Then, in Terminal:

```bash
python3 ~/classes/canvas-course-toolkit/scripts/set_token.py --course ~/classes/cs270
```

Paste the token when asked; nothing shows as you paste. It should answer
with your name. The token can do anything you can do in Canvas, so treat
it like a password. If it ever lands in a chat, delete it in Canvas and
make a new one.

## 6. Gather what is yours

The toolkit can't fill these in for you:

| What | Notes |
|---|---|
| Discord invite link | Create your own server. Set the invite to never expire. |
| TA-hours sheet link | Your own Google Sheet, viewable by students. |
| Class time | For example `09:30-10:45`. It sets when in-class quizzes open and close. |
| Name, email, meeting note | The meeting note is the line on the syllabus about how to meet with you. |

If one cross-listed shell has sections that meet at different times,
store one time and give the other in the prompt when you make that
section's quiz. Then assign each quiz to its section in Canvas.

## 7. Onboard, with a dry run first

> I imported CS 270 for Winter 2027 into Canvas course `12345`. Use the
> course folder `cs270`. I'm Jane Smith, `jsmith@byu.edu`. My Discord
> invite is `…`, my TA-hours sheet is `…`, and class meets 09:30-10:45.
> Run onboard_after_canvas_import as a dry run and show me what it would do.

Read the preview. If it looks right, reply "Go ahead with confirm=True."
It updates your course file, matches up assignments, builds the pages,
and pushes the home page, the syllabus and the Discord/TA page.

If anything is still a placeholder, it **stops before pushing** and lists
what is missing. Supply those values and ask it to run again.

Assignment dates are still last semester's. Ask for a dry run of
`reschedule_to_semester` for your Canvas course id, with both semesters'
start dates and your end date.

## 8. Check before students see it

> Run health_check on cs270.

There must be **no errors**. Warnings are worth reading but won't block
you. The toolkit refuses to push any page that still says `REPLACE_ME` or
links to assignment 0.

Then look through the course in Canvas's Student View, read the syllabus
for policies you would change, and publish.

## Good to know

- **Student privacy (FERPA).** What a tool returns goes to the AI
  provider. In chat, keep `at_risk_report` on its default, which gives
  counts and no names. For names, run it yourself in Terminal:
  ```bash
  ~/classes/canvas-course-toolkit/.venv/bin/python ~/classes/canvas-course-toolkit/scripts/at_risk_report.py --course ~/classes/cs270
  ```
- **Class Planner tools (`planner_…`) are optional.** They need a
  separate planner project, which the previous instructor can introduce
  you to. Everything else works without it.
- **Nothing changes Canvas without a yes.** Tools that write to Canvas
  preview first and act only with `confirm=True`.
