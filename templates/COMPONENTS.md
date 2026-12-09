# Component catalog

HTML snippets that make up every page in `../pages/`. Copy one, paste
into your page, edit the text. No CSS lives outside these snippets —
the whole design system is inline styles.

If you are starting a new course, read
[`DESIGN-SYSTEM.md`](DESIGN-SYSTEM.md) first for the palette, typography,
and accessibility conventions. This file is the component reference.

## Where the files are

Each component is one file under `_components/`. Numbered so a listing
reads in a sensible order (page-top shapes first, inline pieces later).

| # | File | Component |
|---|---|---|
| 01 | [`_components/01-header-banner.html`](_components/01-header-banner.html) | Header banner |
| 02 | [`_components/02-section-divider.html`](_components/02-section-divider.html) | Section divider (H2) |
| 03 | [`_components/03-collapsible-section.html`](_components/03-collapsible-section.html) | Collapsible section |
| 04 | [`_components/04-amber-callout.html`](_components/04-amber-callout.html) | Amber callout (bold + slim) |
| 05 | [`_components/05-info-panel.html`](_components/05-info-panel.html) | Light-blue info panel |
| 06 | [`_components/06-primary-button.html`](_components/06-primary-button.html) | Primary button |
| 07 | [`_components/07-secondary-button.html`](_components/07-secondary-button.html) | Secondary button |
| 08 | [`_components/08-topic-tag.html`](_components/08-topic-tag.html) | Topic tag pill row |
| 09 | [`_components/09-accessible-table.html`](_components/09-accessible-table.html) | Accessible table (narrow + wide) |
| 10 | [`_components/10-small-caps-label.html`](_components/10-small-caps-label.html) | Small-caps label (H4, incl. Fine / Not fine) |
| 11 | [`_components/11-topic-card.html`](_components/11-topic-card.html) | Topic card (study-guide section) |
| 12 | [`_components/12-jump-nav.html`](_components/12-jump-nav.html) | Anchor jump-link row |
| 13 | [`_components/13-back-to-home.html`](_components/13-back-to-home.html) | Back-to-home button |

## Component reference

### 01 — Header banner
Full-width navy block that opens every page. H1 title + one-sentence
subtitle in the lighter navy-tint.

- H1 size: `1.8em` on sub-pages, `1.9em` on the home page.
- Keep the subtitle short — one sentence.
- Never add anything else inside the banner (no logo, no second CTA).
- Appears first on: `canvas-ml-homepage.html`, `canvas-discord-tas.html`, `canvas-exam-study-guides.html`.

### 02 — Section divider (H2)
Starts a top-level section on a non-collapsible page (syllabus, exam
guide, TA page).

- Add `id="your-anchor"` when you want it to be a jump target.
- Syllabus anchors use the `syl-` prefix (see DESIGN-SYSTEM.md).

### 03 — Collapsible section
The main workhorse of the home page's resource hub. One bordered box
with a light-blue summary header and a white body.

- `<details>` ships collapsed — Canvas strips the `open` attribute.
- The summary wraps an inline `<h3>` so scanners read it as a heading.
- Width of the left stripe (`5px`) and row `margin-bottom` (`10px`)
  are the signature look; keep them.
- The optional subtitle (`&mdash; 30% of grade`) sits in a `<span>`
  with lighter weight and `#5a6675`.

### 04 — Amber callout
Attention block. Two variants in the same file:

- **Variant A (bold)** — framed with a thin border and a thick left
  stripe, with a heading (`<h3 style="color: #6b5200;">`). Use for
  the "Start here" checklist or "Know how to do the math" summary
  on the exam guide.
- **Variant B (slim)** — left stripe only, no border, no heading.
  Use for inline warnings inside a collapsible section body ("Watch
  out for partial submissions", "How to register").

### 05 — Light-blue info panel
Lower-emphasis counterpart to the amber callout. Uses the navy +
light-blue palette and reads as information rather than warning.

- Typical use: hero jump-link ("Class Schedule" on the home page), or
  a concluding summary ("For every topic above, be able to explain it
  conceptually…" on the exam guide).

### 06 — Primary button (navy fill)
Oversized call-to-action link, rendered as an inline-block `<a>` so
Canvas's HTML sanitizer doesn't strip it.

- Reserve for the single dominant action on a page (e.g., "Join the
  Discord").
- The arrow glyph `&rarr;` is part of the convention.

### 07 — Secondary button (light fill)
Lower-emphasis call-to-action — pairs with the primary button, or
stands alone for links like "TA hours spreadsheet".

### 08 — Topic tag pill
Row of small `#eef2f7` chips. Used on the home page to list the topics
the course covers.

- Wrap in a `<p>` with `white-space: nowrap; overflow-x: auto;` so a
  long row scrolls horizontally on narrow screens instead of wrapping
  oddly.

### 09 — Accessible table
Pope Tech / Ally conforming tables: visually-hidden `<caption>` and
`<th scope="row">` on the first column so screen readers announce each
cell's row.

- **Variant A (narrow)** — grade breakdown on the home page. Value
  column is right-aligned, navy, bold. `max-width: 460px`.
- **Variant B (wide)** — two-column reference table (Discord & TAs
  "Where to post"). Row-label column is navy bold.

### 10 — Small-caps label (H4)
Inside a section body, use these `<h4>`s to introduce a sub-list.

- Standard muted color: `#5a6675`.
- Status variants: green `#2f6b3a` for "Fine", red `#9c2c2c` for
  "Not fine" — reserved for the AI policy page's do/don't lists.
- Never use a styled `<p>` to simulate this — Pope Tech flags it.

### 11 — Topic card (study-guide section)
Bordered white card with a navy left stripe, holding topic headings
(`<h3>`) and short bullet lists. Used for the Midterm and Final
sections on the exam study guide.

- Deliberately non-collapsible — Canvas strips `<details open>`, and
  a study guide needs to be scannable, Ctrl-F-able, and printable.

### 12 — Anchor jump-link row
A row of oversized secondary buttons that jump to `#anchor` targets
further down the same page. Used at the top of the exam study guide
(two buttons: Midterm, Final).

### 13 — Back-to-home button
Closing nav on a sub-page. Full-width navy button pointing at the
course home slug.

- Replace `COURSE_ID` with your Canvas course id.
- Place inside the final `<p>` on the page; no further content below.

## How these fit together

The three page archetypes used in CS 270:

**Course Home** — collapsible hub.
1. Header banner (01)
2. Welcome paragraphs
3. Topic tag row (08)
4. "Start here" amber callout (04A)
5. Hero jump-link info panel (05)
6. Section divider "Course Resources" (02)
7. Several collapsible sections (03), each with lists, H4 labels
   (10), optional nested amber callouts (04B) and tables (09).

**Standalone info sub-page** (Discord & TAs, Lab Help).
1. Header banner (01)
2. Repeated section dividers (02) with paragraphs, tables (09),
   buttons (06, 07), occasional amber callouts (04).
3. Back-to-home button (13).

**Scannable reference** (exam study guide).
1. Header banner (01)
2. "This list is not exhaustive" callout (04A)
3. Jump-link row (12) to the two exams
4. Per-exam topic cards (11) with H3 topics and bullets
5. "For every topic…" info panel (05)
6. "Know how to do the math" amber callout (04A)
7. Back-to-home button (13).

A new course page is just a sequence of these components with your
course's content in the slots.
