# Design system

The visual language used by every Canvas page in this toolkit. Any new
page should look like it belongs to the same course by using these
colors, type sizes, and block shapes.

## Canvas HTML constraints

Canvas's Rich Content Editor applies a strict HTML allowlist. The
design system is built to live inside it:

| What Canvas strips | What we do instead |
|---|---|
| `<script>` blocks | No JavaScript. Interactivity is `<details>` / `<summary>`. |
| `<style>` blocks | Every rule is an inline `style=` attribute. |
| `open` attribute on `<details>` | Every collapsible section ships collapsed. The exam study guide is deliberately non-collapsible because of this. |
| `class` is allowed but there is no stylesheet for it | We don't rely on classes for visual styling. |
| CSS layout: `flex`, `grid`, `position: fixed/sticky` | Single-column block layout only. Tables for tabular data. |
| Universal attributes | `id`, `role`, `aria-*` are kept — anchor jump-links work. |

Full Canvas allowlist reference:
<https://community.instructure.com/en/kb/articles/387066-canvas-html-editor-allowlist>

## Palette

BYU navy primary. Six-color core plus two accent families. Every hex
below appears in the CS 270 pages — if a new page uses a color not
listed here, it drifts from the system.

### Core

| Role | Hex | Where it shows up |
|---|---|---|
| **Navy primary** | `#002E5D` | Header banner, H2 border, section stripes, links, buttons, table emphasis |
| **Navy sub-text** | `#c3d3e4` | Subtitle inside navy header banner only |
| **Body text** | `#2b3440` | Paragraphs, list items, table body |
| **Secondary text** | `#5a6675` | Aside text after a link, small-caps labels, muted captions |
| **Light-blue panel fill** | `#eef2f7` | Collapsible summary, info panel, secondary button, topic tags |
| **Panel border** | `#d8dee6` | Collapsible outlines, secondary button borders |
| **Table row border** | `#e4e8ee` | Bottom border on table rows |
| **White** | `#ffffff` | Collapsible body fill (over `#eef2f7` summary), header banner text |

### Amber callout family (warnings, "know how to do the math")

| Role | Hex |
|---|---|
| Fill | `#fdf6e3` |
| Border | `#e8d9a8` |
| Left stripe | `#c99700` |
| Heading text | `#6b5200` |
| Body text | `#4a4130` |

### Status accents (AI policy page)

| Role | Hex | Usage |
|---|---|---|
| Positive (green) | `#2f6b3a` | "Fine" `<h4>` label |
| Negative (red) | `#9c2c2c` | "Not fine" `<h4>` label |

## Typography

System font stack (default — Canvas provides it). No `@font-face`, no
Google Fonts.

| Element | Size | Weight | Color | Line height |
|---|---|---|---|---|
| H1 (banner) | `1.8–1.9em` | bold | `#ffffff` | `1.2` |
| H2 (section divider) | `1.4–1.45em` | bold | `#002E5D` | default |
| H3 (summary / topic header) | `1.02–1.06em` | bold | `#002E5D` | default |
| H4 (uppercase small-caps label) | `0.93em` | bold | `#5a6675` | letter-spacing `0.04em`, `text-transform: uppercase` |
| Body paragraph | `~1em` (sometimes `1.05em`) | normal | `#2b3440` | `1.65–1.7` |
| Secondary aside after a link | `~1em` (inherit) | normal | `#5a6675` | inherit |
| Small caption / footer note | `0.93–0.95em` | normal | `#5a6675` | `1.7` |

**Headings always use real tags.** Pope Tech flags styled `<p>` that
visually acts as a heading. Uppercase labels are `<h4>`, not
`<p style="text-transform: uppercase">`.

## Spacing

Vertical rhythm is managed with margins, not padding. The common
values that recur:

- Header banner padding: `24–26px 28px`, bottom margin `18–20px`.
- H2 section: top margin `28–34px`, bottom margin `14–18px`, border-bottom `2px solid #002E5D` with `padding-bottom: 7px`.
- Collapsible section: margin-bottom `10px`, summary padding `13px 15px`, body padding `6px 20px 16px 20px`.
- Info / warning callout: padding `14px 18px`, margin-top `18–28px`.
- Inside a block, `<h4>` labels: margin `18px 0 6px 0`.
- Paragraphs after an H4: margin-top `0`.
- Table: row cell padding `7–10px 10px`, dotted bottom border on each row.

## Block types (named shapes, filled in by components)

1. **Header banner** — full-width navy rectangle with H1 and subtitle.
2. **Section divider** — H2 with navy underline.
3. **Collapsible section** — bordered box with light-blue summary and white body.
4. **Amber callout** — attention panel for warnings or "know how to do the math"-style.
5. **Light-blue info panel** — call-to-action or jump-link, less loud than amber.
6. **Primary button** — navy pill link.
7. **Secondary button** — light-blue outlined pill link.
8. **Topic tag pill** — small inline chip.
9. **Accessible table** — hidden caption + `<th scope="row">`.
10. **Uppercase small-caps label** — `<h4>` used inside bodies to group list sections.
11. **Fine/Not-fine label** — green/red small-caps `<h4>` for do/don't lists.
12. **Back-to-top / jump button** — oversized primary button.

Each is in `_components/`. The content of a page is made by picking a
sequence of these and filling them in — no new shapes needed for a new
course.

## Accessibility conventions (Pope Tech / BYU Ally)

Established on the CS 270 pages and non-negotiable for a new course:

- **Real headings** — every visual heading is a real `<h1>` through `<h4>`. Never a styled `<p>`.
- **Summary titles wrap inline `<h3>`** — Canvas's `<summary>` is not a heading, so we nest `<h3 style="display: inline; margin: 0; font-size: inherit; color: inherit; font-weight: inherit;">...</h3>` inside the `<summary>` text so scanners recognize it.
- **Tables use `<th scope="row">` on the header column** with a visually-hidden caption:
  ```html
  <caption style="position: absolute; left: -10000px;">Description of table</caption>
  ```
- **Syllabus anchor ids are prefixed `syl-`** (`syl-instructor`, `syl-late-days`, …) to avoid collisions with Canvas UI on the rendered `/assignments/syllabus` page. Homepage cross-links use `/courses/<id>/assignments/syllabus#syl-<anchor>`. Keep this prefix when adding new sections.
- **Every link that opens in a new tab should say so**, or omit `target="_blank"` (current pages do omit it).
- **Color contrast**: every text/background pair in the palette passes WCAG AA at the stated sizes. Don't introduce new combinations without checking.

## Starting a new course from this system

The quick path:

1. Copy `templates/*.html` into `your-course/pages/`.
2. Keep every block's inline `style="..."` exactly as-is.
3. Change text, links, course name, grading weights, instructor info.
4. Where a template says `<!-- REPLACE: ... -->`, swap the content inside that block.
5. Add new sections by copying an entire `<details>` block or a whole callout and editing the text.

If you need a shape the templates don't cover, see
[`COMPONENTS.md`](COMPONENTS.md) — the component library has every
small piece you need to compose a new page without inventing styles.

Related docs:
- [`COMPONENTS.md`](COMPONENTS.md) — reusable HTML snippets
- [`../OPERATIONS.md`](../OPERATIONS.md) — how to push HTML to Canvas and work with the API
- [`../HANDOFF.md`](../HANDOFF.md) — original Learning Suite → Canvas design decisions
