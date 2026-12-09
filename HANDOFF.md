# Handoff — Canvas course build, Introduction to Machine Learning

Context transfer for continuing this work in Claude Code.

**Instructor:** Quinn Snell, BYU CS (`snell@cs.byu.edu`)
**Task:** moving a class from BYU Learning Suite to Canvas
**Date of this handoff:** 2026-08-28

---

## The problem being solved

Learning Suite has a **Content tab** where the instructor stored pages: exam
study guides, assignment helps, TA info, etc. Canvas has no direct equivalent —
its Pages index is a flat alphabetical list that most institutions hide from
students.

The chosen solution: a **styled Front Page** that carries a course intro plus a
collapsible index of course resources, with week-by-week material living in
Modules. This recreates the Content-tab experience as a curated hub rather than
a raw page list.

Three alternative patterns were considered and are still available as
complements:

1. A pinned "Course Resources" **module** at the top of Modules.
2. The **Redirect Tool** app (Settings → Apps) to add a literal "Content" or
   "Resources" item to the left course navigation, pointing at a hub page.
3. The Front Page approach (chosen).

Worth knowing: Canvas shows a Front Page **or** the module list as the course
home, never both. That is why the home page ends with a "Go to Course Modules"
button.

Redundant linking is encouraged — link a study guide both in the Resources
section and in the module for the unit it covers. Canvas lets one page appear in
multiple modules with no duplication.

---

## Canvas technical constraints (verified, do not re-litigate)

These were researched and confirmed against Instructure's official
[Canvas HTML Editor Allowlist](https://community.instructure.com/en/kb/articles/387066-canvas-html-editor-allowlist).

| Constraint | Consequence |
|---|---|
| `<script>` is stripped | No JavaScript. All interactivity must be native HTML. |
| `<style>` blocks are stripped | **All CSS must be inline `style` attributes.** Confirmed via Instructure community: the only sanctioned alternative is uploading CSS through the account-level Theme Editor, which needs an admin. |
| `<details>` / `<summary>` **are** allowed | This is how the collapsible sections work — no library needed. |
| The `open` attribute is **not** on the allowlist | Collapsible sections **always start collapsed**. You cannot ship a section expanded by default. This drove the exam-guide design decision below. |
| Allowed CSS properties | Everything used here is allowlisted: `border`, `border-radius`, `background-color`, `color`, `padding`, `margin`, `line-height`, `font-size`, `font-weight`, `text-decoration`, `text-transform`, `letter-spacing`, `cursor`, `display`. |
| Allowed universal attributes | `style`, `class`, `id`, `title`, `role`, `lang`, `dir`, `aria-*`, `data-*`. `id` is allowed, so **anchor links work**. |
| Layout | `flex` and `grid` were deliberately avoided for safety and mobile robustness. Single-column block layout throughout. |

**Network note:** `instructure.com` is blocked by the Cowork session's egress
allowlist, so the Canvas API cannot be called from the cloud container. General
traffic (PyPI etc.) works. Claude Code running locally on the Mac will not have
this restriction.

---

## Files

| File | Canvas page | Slug |
|---|---|---|
| `canvas-ml-homepage.html` | Course Home | `course-home` |
| `canvas-exam-study-guides.html` | Exam Study Guides | `exam-study-guides` |
| `canvas-discord-tas.html` | Discord and TAs | `discord-and-tas` |
| `push_to_canvas.py` | uploader (stdlib only) | — |
| `README.md` | setup steps | — |

All HTML files are **fragments**, not full documents — no doctype, `<html>`,
`<head>` or `<body>`. They paste directly into Canvas's `</>` HTML editor and
also render correctly when opened in a browser for preview.

---

## Design decisions and their reasoning

Preserve these unless there is a reason to change; each was a deliberate call.

- **Visual system:** BYU navy `#002E5D` as the primary; `#eef2f7` light-blue
  panel fill; `#d8dee6` borders; `#2b3440` body text; `#5a6675` secondary text.
  Amber callouts (`#fdf6e3` fill, `#c99700` left border, `#4a4130` text) are
  reserved for warnings and "know how to do the math" blocks.
- **Section blocks are visually identical to each other.** Copy-pasting a
  `<details>` block can never break the layout. This was chosen over prettier
  per-section variation specifically to keep editing safe.
- **The AI policy got its own top-level section** on the home page. In the
  syllabus it is buried inside "Working Together," but it is long, high-stakes,
  and something students search for deliberately. Restructured into
  Fine / Not fine lists.
- **The zyBooks registration warning sits above the accordions**, outside any
  collapsible section. Registering via the zyBooks site instead of a Canvas
  assignment is the most costly mistake in the syllabus, and a warning inside a
  collapsed section only reaches people already looking for it. Same reasoning
  for the partial-submission trap (finishing a partly-done assignment late
  silently spends a late day).
- **Grade percentages appear in the section headers** ("Labs — 30% of grade").
- **The exam study guide is deliberately NOT collapsible.** A study guide needs
  to be scanned end to end, Ctrl-F'd, and printed. Since Canvas strips `open`,
  any accordion version would always start fully collapsed. It uses `id` anchor
  jump-links to each exam instead.
- **Policy text lives on the page**, not only behind links. Collapsible sections
  make that free — collapsed, the page stays short.

---

## Course facts gathered so far

- **Text:** zyBooks. Students must register **by clicking a zyBooks assignment
  inside the course** — not via textbook links, not via the zyBooks site.
- **Labs:** scikit-learn, done in provided Jupyter notebook templates with code
  boxes and text boxes for results and conclusions.
- **Exams:** midterm and final in the Testing Center, multiple choice plus
  written. Separate Learning Suite AI/LLM exam worth 2%.
- **Attendance:** not taken; enforced via in-class-only quizzes with a password
  given in class. In-person only, no Zoom, no recordings.
- **Grading:** Labs 30% · Exams 40% (AI 2%, midterm 19%, final 19%) ·
  zyBooks 25% · in-class quizzes 5%.
- **Late policy:** 4 late days for labs, 4 separate for zyBooks, 1% extra credit
  for using none. Nothing accepted after the last day of instruction.
- **Discord:** server referred to as "CS 270". Channel per project/homework,
  plus `#general`. No code or detailed pseudocode may be posted.
- **TA hours:** in a Google Sheet (link is in `canvas-discord-tas.html`).
- **Grading is done by TAs**; grade questions go to them first, appeals to the
  TA who graded it.

---

## Outstanding TODO

1. **Lab titles and count.** The Labs section of the home page still has six
   placeholder entries (`Lab 1 — [title]` …). This is the last unfilled block.
2. **Verify the Discord invite.** The source syllabus text contained *two*
   different invites: `discord.gg/MYMkn8t3` (used in the page) and
   `discord.gg/wc8gPPAM`, which was hyperlinked onto the period character
   immediately after — almost certainly a stale leftover. Confirm which is live.
3. **Replace every `href="#"` placeholder** with real Canvas links, then run
   Settings → **Validate Links in Content**.
4. **Confirm exam structure** — whether the midterm and final are separate
   Testing Center windows or should be presented as one combined entry.
5. **Check the TA hours Google Sheet** is shared as anyone-with-the-link. It
   sits outside Canvas, so the link validator will not check it and it will not
   follow the course when copied to a future semester.
6. **Fix `../pages/course-home` back-links** if the actual home page slug differs.
7. **Course number inconsistency:** the home page carries no course number (by
   request), but the Discord page says "CS 270 Discord server."

### Syllabus edits still needed

The syllabus text references Learning Suite in **seven** places that need
rewriting for Canvas:

1. "All lab specifications … in the Content section of Learning Suite (LS)"
2. "a Learning Suite Exam regarding the use of AI"
3. "short in-class quizzes via Learning Suite"
4. "Check your grades regularly on LS"
5. zyBooks late work "marked in Learning Suite"
6. "exam study guide in the content section"
7. "See the TA page in Content"

The in-class quizzes migrate cleanly — Canvas quizzes support both an access
code and a strict availability window, so the password-during-class mechanic
works as-is. Worth confirming with BYU IT whether zyBooks is configured as an
LTI integration in Canvas, since that changes how completion and late marking
reach the gradebook compared with Learning Suite.

### Copy fixes already applied

`psuedocode` → pseudocode · `Boostrapping` → Bootstrapping · `T-SNE` → t-SNE ·
stray apostrophe on `Regression'`.

---

## Deployment

Chosen approach: Canvas REST API via `push_to_canvas.py`, into an **unpublished
sandbox course** first.

```bash
export CANVAS_HOST=byu.instructure.com
export CANVAS_COURSE=<course id>
export CANVAS_TOKEN=<token>
python3 push_to_canvas.py          # add --publish when ready
```

The script uses `PUT /api/v1/courses/:id/pages/:url`, which creates the page if
the slug is new and updates it if it exists — so re-running never duplicates.
It verifies the token and prints the course name before writing anything.

Canvas personal access tokens are **unscoped** — one grants full access to the
entire account. Use a short expiry and delete it afterward.

To make the home page the course front page: publish it, then Pages → ⋮ →
**Use as Front Page**, then Settings → Course Details → Home Page →
**Front Page**. Canvas requires the page to be published before it can be a
front page.
