# Taking over a course

For an instructor inheriting a Canvas course that already runs on this
toolkit. CS 270 is the running example. Allow about an hour.

You need a Mac, an empty Canvas shell for your semester, and either
ChatGPT Desktop or Claude Desktop. You don't need to install Python
first; the installer takes care of it.

## 1. Copy the Canvas course

1. The previous instructor opens the old course: **Settings → Export
   Course Content → Course**, and sends you the `.imscc` file.
2. In your new shell: **Settings → Import Course Content → Canvas Course
   Export Package**. Wait for it to finish.

Keep the course **unpublished** until step 6. The imported pages still
have the previous instructor's name, Discord link and dates on them.

## 2. Make a Canvas token

In Canvas: **Account → Settings → + New Access Token**. Set it to expire
at the end of the semester, and copy it. The token can do anything you
can do in Canvas, so treat it like a password. It goes into Terminal in
the next step, **never into a chat**. If it ever lands in a chat, delete
it in Canvas and make a new one.

## 3. Install (one command)

Open Terminal and paste:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/quinnsnell/canvas-course-toolkit/main/install.sh)"
```

It asks three things:

1. **Folder for your courses.** Press Return for `~/classes`.
2. **Canvas address.** Press Return for `byu.instructure.com`.
3. **Your token.** Paste it; nothing shows as you paste. It answers with
   your name and saves the token in `~/classes/.env`, readable only by you.
   One token covers every course and section you teach.

Then it asks whether to connect the toolkit to ChatGPT and to Claude
(answer `y` for the app you use, even if it says it didn't find it),
keeps a `.bak` copy of any settings file it changes, and checks that the
app can start the toolkit and see its tools. When it finishes:

- **ChatGPT:** quit it fully (⌘Q), reopen it, and start a new chat.
  Check it by asking "What Canvas course toolkit tools do you have?"
- **Claude:** quit it fully (⌘Q) and reopen it.

**If the app doesn't find the toolkit,** run `canvas-toolkit check` in
Terminal. It says whether the app has a `canvas` entry, whether the
server starts and lists its tools, and whether an IT rule on the Mac
blocks it. In ChatGPT, open **Settings → MCP servers**: `canvas` should
be listed and on; press **Restart** next to it.

Run the same command again any time to update the toolkit.

> **On a university ChatGPT workspace (BYU's included):** IT can limit
> which MCP servers are allowed. If the tools don't appear, ask IT to
> allow a local MCP server named `canvas` whose command is
> `/Users/<you>/.local/bin/canvas-mcp`. See OpenAI's
> [managed configuration](https://developers.openai.com/codex/enterprise/managed-configuration)
> page.

<details>
<summary>What the installer does, if you'd rather do it by hand</summary>

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh        # uv, which brings its own Python
uv tool install git+https://github.com/quinnsnell/canvas-course-toolkit
canvas-toolkit token                                    # saves ~/classes/.env
canvas-toolkit register chatgpt                         # and/or: claude
```

`register` writes this entry into `~/.codex/config.toml` (ChatGPT) or
`claude_desktop_config.json` (Claude):

```toml
[mcp_servers.canvas]
command = "/Users/<you>/.local/bin/canvas-mcp"
args = []

[mcp_servers.canvas.env]
CANVAS_COURSES_ROOT = "/Users/<you>/classes"
```

In ChatGPT you can also add it under **Settings → MCP servers → Add
server** (STDIO) with that command and environment variable.
</details>

**Teaching two sections?**

- **Separate Canvas shells:** use one course folder per shell, such as
  `cs270-sec1` and `cs270-sec2`. Do steps 1, 5 and 6 for each, and name
  the folder in your prompts ("in cs270-sec1, …"). "CS 270" alone
  matches both, so the tools will ask which you mean.
- **One cross-listed shell:** use one folder. Bulk grading and date
  changes then reach every student in both sections.

## 4. Gather what is yours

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

## 5. Onboard, with a dry run first

> I imported CS 270 for Winter 2027 into Canvas course `12345`. Use the
> course folder `cs270`. I'm Jane Smith, `jsmith@byu.edu`. My Discord
> invite is `…`, my TA-hours sheet is `…`, and class meets 09:30-10:45.
> Run onboard_after_canvas_import as a dry run and show me what it would do.

If `~/classes/cs270` doesn't exist yet, this first makes it from the
CS 270 example, so there is no separate step for the course folder.

Read the preview. If it looks right, reply "Go ahead with confirm=True."
It updates your course file, matches up assignments, builds the pages,
and pushes the home page, the syllabus and the Discord/TA page.

If anything is still a placeholder, it **stops before pushing** and lists
what is missing. Supply those values and ask it to run again.

Assignment dates are still last semester's. Ask for a dry run of
`reschedule_to_semester` for your Canvas course id, with both semesters'
start dates and your end date.

## 6. Check before students see it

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
  canvas-toolkit run at_risk_report --course ~/classes/cs270
  ```
- **Class Planner tools (`planner_…`) are optional.** They need a
  separate planner project, which the previous instructor can introduce
  you to. Everything else works without it.
- **Nothing changes Canvas without a yes.** Tools that write to Canvas
  preview first and act only with `confirm=True`.
