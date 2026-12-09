# Example course content

This directory holds hand-authored static pages from past courses run
with the toolkit, kept as reference material for:

- Adopters who want to see what a filled-in `pages-src/` looks like
  before authoring their own.
- Instructors inheriting the same course (e.g. a next-semester CS 270
  prof) who want to reuse the previous instance's teaching-example
  pages as-is.

Each subdirectory corresponds to one course, named by the slug of its
`course.code` (lowercased, no spaces): `cs270/`, `cs345/`, etc. Inside
each is a `pages-src/` with the HTML pages Canvas's Rich Content
Editor would render.

## How these are used

`scripts/render.py` looks for static pages in **two** locations and
copies both into `course-info/pages/`:

1. **`course-info/pages-src/*.html`** — the active course's own static
   pages. Takes precedence.
2. **`course-info.examples/<course_slug>/pages-src/*.html`** — fallback
   source. The slug comes from `course.code` in `class.yaml`.

So for Quinn's CS 270 operation, `course.code: "CS 270"` → slug
`cs270` → render reads the 15 example pages from here if the active
`course-info/pages-src/` is empty, and copies them through the normal
`{{COURSE_ID}}` substitution.

## For a new-course adopter

If you're adopting this toolkit for a different course:

- Leave `course-info/pages-src/` empty until you have pages worth
  pushing.
- Don't set `course.code` to one that matches an example directory
  here, or you'll inherit that example's pages. (The example slug
  lookup only matches if the directory exists.)
- Add your own examples to this directory as you build them, so
  future instances of your course can inherit them.

## For CS 270 specifically

The `cs270/` directory is Quinn's teaching artifacts: ARFF details,
backprop example walkthroughs, HAC debug outputs, Labor dataset
reference, etc. If you're taking over CS 270, Canvas's native
Export / Import will have already placed these pages in your Canvas
shell (with correct file-id rewrites). You don't need to re-push them
from the toolkit — the yaml-rendered pages (home + syllabus) are what
`onboard_after_canvas_import` touches.
