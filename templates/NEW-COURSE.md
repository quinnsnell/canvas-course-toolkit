# Starting a new course

Pick the path that fits:

| You are… | Start here |
|---|---|
| Taking over a course that already uses this toolkit | [`docs/TAKING-OVER-A-COURSE.md`](../docs/TAKING-OVER-A-COURSE.md) |
| Setting up a different course | [README → I'm a new instructor](../README.md#im-a-new-instructor-adopting-this-toolkit), then the notes below |

## How a course is put together

- `<course>/class.yaml` holds everything about the course: Canvas host and
  course id, instructor, class time, grading, policies, labs, links.
- `<course>/.env` holds only `CANVAS_TOKEN`. Write it with
  `python3 scripts/set_token.py --course <course>` in Terminal.
- `<course>/pages-src/` holds hand-written pages (optional).
- `<course>/pages/` is build output. Don't edit it; it gets overwritten.

Install once with `pip install -r requirements.txt` (a venv is best).

## The loop

1. Change `class.yaml`, by asking your AI app (the `set_*` and `add_*`
   tools) or in an editor.
2. `render_pages` rebuilds `pages/`.
3. `health_check` must show no errors.
4. `push_pages` previews; `push_pages(confirm=True)` sends the pages to
   Canvas. It refuses any page that still has a placeholder.

The same from Terminal:

```bash
python3 scripts/render.py --course ~/classes/cs345/canvas-data
python3 scripts/push_to_canvas.py --course ~/classes/cs345/canvas-data --dry-run
python3 scripts/push_to_canvas.py --course ~/classes/cs345/canvas-data --publish
```

Then `set_course_home` makes the home page the course's front page.

## Adding your own pages

1. Write an HTML fragment in `<course>/pages-src/`. Start from a template
   in this folder (`canvas-info-subpage.html`,
   `canvas-exam-study-guide.html`) or from [`COMPONENTS.md`](COMPONENTS.md).
2. For anything that changes by semester, use a token and `render.py`
   fills it in from `class.yaml`: `{{COURSE_ID}}`,
   `{{DISCORD_INVITE_URL}}`, `{{TA_HOURS_URL}}`.
3. Register the page in `class.yaml`:

   ```yaml
   pages:
     canvas_slugs:
       canvas-ta-page.html: ["TA Page", "ta-page"]
   ```

To use different home or syllabus templates, list them under
`pages.structural`. Templates live in [`pages/`](pages/).

## Before the semester starts

Run **Canvas → Settings → Validate Links in Content**, and your
accessibility checker if you have one. [`DESIGN-SYSTEM.md`](DESIGN-SYSTEM.md)
has the accessibility conventions and the list of HTML Canvas allows.

Pushing overwrites edits made in Canvas's own editor. If you edited a page
there, pull it back with [`scripts/fetch_page.py`](../scripts/fetch_page.py)
before pushing again.
