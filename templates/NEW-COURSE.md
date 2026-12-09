# Starting a new course from these templates

Step-by-step recipe for building a Canvas course from the four page
templates in this folder. Allow about half a day for the first run,
most of which is writing your own course content; the mechanics are
twenty minutes.

Prerequisites:
- A Canvas course shell with edit access.
- A Canvas personal access token (Account → Settings → New Access Token).
- Python 3 on your machine (stdlib only — no `pip install`).

## Step 1 — Set up credentials

```bash
cd /path/to/Canvas
cp .env.example .env
# edit .env and fill in CANVAS_HOST, CANVAS_COURSE, CANVAS_TOKEN
```

See [`../README.md`](../README.md) for how to find your course id and
generate a token. The token is **unscoped** — treat it like a password
and delete it when you are done with the build sprint.

## Step 2 — Copy the templates you want

The four page templates each match a Canvas-page archetype. Copy only
the ones you need:

| Template | Use it for |
|---|---|
| [`canvas-home.html`](canvas-home.html) | Course home page (collapsible resources hub). |
| [`canvas-syllabus.html`](canvas-syllabus.html) | The Canvas Syllabus tab — section-split with jump-link row. |
| [`canvas-exam-study-guide.html`](canvas-exam-study-guide.html) | Scannable exam study guide. Non-collapsible. |
| [`canvas-info-subpage.html`](canvas-info-subpage.html) | Any standalone info page (TA page, Lab Help, Policies). Copy once per page. |

```bash
mkdir -p ../pages
cp canvas-home.html ../pages/
cp canvas-syllabus.html ../pages/
cp canvas-exam-study-guide.html ../pages/
cp canvas-info-subpage.html ../pages/canvas-ta-page.html         # renamed per use
```

(Replace `../pages/` with wherever your course's page sources will
live. If this toolkit grows per-course directories later, it will be
`courses/<your-course>/pages/`.)

## Step 3 — Wire up the course id

Every template uses `/courses/COURSE_ID/` for internal links.
Find-and-replace it with your real course id:

```bash
# From the pages/ directory
sed -i '' 's|COURSE_ID|40123|g' canvas-*.html        # macOS BSD sed
# or
sed -i 's|COURSE_ID|40123|g' canvas-*.html           # GNU sed
```

If you prefer a GUI, your editor's project-wide find-and-replace works
too.

## Step 4 — Fill in the content

Open each template and search for `<!-- REPLACE: ... -->` markers.
Each marker names what should go in that slot. Leave every inline
`style="..."` attribute as-is — that's the design system — and change
only the text inside the tags.

Order of attack that I've found works best:

1. **Syllabus first.** It's the biggest, and writing it forces you to
   nail down grading, late policy, AI policy, and exam logistics —
   which the home page will then reference.
2. **Course home second.** Links to the syllabus sections you just
   wrote.
3. **Exam study guide third.** Fine to leave as a stub until mid-semester.
4. **Info sub-pages last.** TA page, Lab help, etc. Short and quick.

Add or remove sections by copying / deleting one whole `<details>`
block on the home page, one whole `<h2>` + body on the syllabus, or
one whole `<h3>` + `<ul>` on the study guide. The `<!-- ... -->` marker
comments in each template name the block boundaries.

If you need to assemble a shape that's not in the templates, see
[`COMPONENTS.md`](COMPONENTS.md) for the component vocabulary. Every
block you see in a template is one or more of those 13 components.

## Step 5 — Register each file in the uploader

Open [`../scripts/push_to_canvas.py`](../scripts/push_to_canvas.py)
and add an entry to the `PAGES` dict for each file:

```python
PAGES = {
    "canvas-home.html":              ("Course Home",       "course-home"),
    "canvas-syllabus.html":          ("Syllabus",          SYLLABUS_SLUG),
    "canvas-exam-study-guide.html":  ("Exam Study Guides", "exam-study-guides"),
    "canvas-ta-page.html":           ("TA Page",           "ta-page"),
    # ... etc
}
```

The first value is the Canvas page title, the second is the URL slug.
Use the `SYLLABUS_SLUG` constant for the syllabus body page — the
uploader handles it specially (writes to the Syllabus tab instead of
to a Page).

## Step 6 — Dry run, then push

```bash
# From Canvas/
python3 scripts/push_to_canvas.py --dry-run
```

The dry run connects, verifies your token, and lists every file it
would push. If anything looks wrong, fix and re-run.

```bash
# Real push
python3 scripts/push_to_canvas.py                   # creates / updates, keeps publish state
python3 scripts/push_to_canvas.py --publish         # same but publishes every page
python3 scripts/push_to_canvas.py --only canvas-home.html
```

The script is idempotent — push again and it updates in place. See
[`../OPERATIONS.md`](../OPERATIONS.md) for the full reference.

## Step 7 — Set the course home page

Once `canvas-home.html` is pushed and published:

1. Pages → ⋮ next to the page → **Use as Front Page**.
2. Settings → Course Details → Home Page → **Front Page** → Update
   Course Details.

Canvas shows the Front Page **or** the module list, never both. The
template's "Class Schedule" hero link is how students get to
week-by-week content.

## Step 8 — Validate and accessibility-check

Before the semester starts:

```
Canvas → Settings → Validate Links in Content
```

Fix any 404s. Then run the Pope Tech / Ally accessibility report if
your institution has it; the templates already follow the heading-tag
and `<th scope="row">` conventions, but your new content might
introduce a styled `<p>` that should be an `<h4>`, or a table without a
caption. See [`DESIGN-SYSTEM.md`](DESIGN-SYSTEM.md) for the
accessibility conventions.

## After launch

Once students are using the course, **stop re-pushing from source** —
the uploader overwrites WYSIWYG edits. Treat the HTML files as the
initial scaffold, edit in Canvas's Rich Content Editor from there, and
use [`../scripts/fetch_page.py`](../scripts/fetch_page.py) to pull a
page back into source form if you need a big structural change later.

## Troubleshooting

**Styling looks wrong after push** — Canvas silently strips disallowed
HTML. Diff your file against one that works. The allowlist is in
`DESIGN-SYSTEM.md`.

**Jump-link button points at a page section that doesn't exist** —
you deleted a section from the body but forgot to remove its button
from the jump-link row at the top. Canvas does not warn you.

**`401 Unauthorized`** — token expired or wrong. Regenerate.

**Collapsible section won't open by default** — correct; Canvas strips
the `open` attribute. If you need a section expanded on load, don't
make it collapsible. Use the exam study guide archetype instead.
