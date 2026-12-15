# Example course content

This directory holds reference `class.yaml` + static pages from courses
run with the toolkit, kept as starter material for:

- **New adopters** who want a filled-in example to copy from rather
  than start blank.
- **Course successors** (e.g. a next-semester CS 270 prof) who want
  to reuse the previous instance's teaching-example pages as-is.

Each subdirectory is named by the slug of its `course.code` (lowercased,
no spaces): `cs270/`, `cs345/`, etc.

```
course-info.examples/
└── cs270/
    ├── class.yaml       ← scrubbed snapshot; name, email, Discord and TA-sheet links, course_id are placeholders
    └── pages-src/       ← Canvas page HTML (already public on Canvas)
```

## How these are used

### As a starter for a brand-new instance

Clone the toolkit, then copy the example to wherever you want your
live course data to live:

```sh
cp -r course-info.examples/cs270/ ~/classes/cs270/canvas-data/
# edit ~/classes/cs270/canvas-data/class.yaml and fill in REPLACE_ME values
python3 scripts/set_token.py --course ~/classes/cs270/canvas-data   # asks for your Canvas token
python3 scripts/render.py --course ~/classes/cs270/canvas-data
python3 scripts/push_to_canvas.py --course ~/classes/cs270/canvas-data --dry-run
```

Taking over the course from someone else? Follow
[`docs/TAKING-OVER-A-COURSE.md`](../docs/TAKING-OVER-A-COURSE.md).

### As a fallback for empty pages-src/

`scripts/render.py` also looks in `course-info.examples/<slug>/pages-src/`
when the active course's `pages-src/` is empty. The slug is derived
from `course.code` in the active `class.yaml`. This lets a long-running
course reuse committed example pages without copying them.

## Keeping the example in sync with the live course

If you're the instructor who maintains both the live course data
(private, outside the repo) and the public example, use
`scripts/sync_example.py` after you polish a page you want new
adopters to inherit:

```sh
python3 scripts/sync_example.py --course ~/classes/cs270/canvas-data
```

This scrubs `class.yaml` (Discord and TA-sheet links, instructor name and
email, class time, numeric Canvas ids) and copies pages-src/ with Discord
links, Google Sheets links and the course id swapped for tokens
(`{{DISCORD_INVITE_URL}}`, `{{TA_HOURS_URL}}`, `{{COURSE_ID}}`) that
`render.py` fills in from each course's `class.yaml`. Review the git diff
before committing.
