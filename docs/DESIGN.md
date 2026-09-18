# ARE design system

ARE is a research instrument: people read papers and method cards, build pipelines, and check numbers for hours.
The interface should look like a precise, quiet tool, more lab notebook and scientific journal than a gaming dashboard.
These rules are binding for every screen. The source of truth for values is `apps/desktop/src/index.css`, which holds
tokens for both themes.

## Why (evidence, 2026-10-04 research)
- The previous UI showed the patterns critics list as signs of AI-generated interfaces:
  - navy-black with Tailwind's default -400 accents and violet tags ("the AI purple problem");
  - `backdrop-filter: blur` glass panels;
  - a gradient primary button;
  - emoji as icons;
  - a centred greeting hero above a grid of identical rounded cards;
  - Plus Jakarta Sans and Inter, loaded from a CDN.
  - Sources: bswen.com anti-patterns guide (2026), superdesign.dev, medium "The AI purple problem", github.com/pbakaus/impeccable.
- Light mode gives better reading performance for people with normal vision (NN/g, "Dark Mode vs. Light Mode"), so
  light is the default and dark is an equal, deliberate theme.
- Low information density raises interaction cost and task time (NN/g, "Content Dispersion"); experts need
  accelerators such as shortcuts and a command palette (Nielsen heuristic 7).
- Contrast: WCAG 2.2 requires 4.5:1 for text (SC 1.4.3) and 3:1 for UI component boundaries (SC 1.4.11). Every text
  token below meets 4.5:1 on every surface of its theme (checked 2026-10-04).

## Principles
1. **Structure, not effects.** Hierarchy comes from type, spacing, alignment and hairline rules. Never use glow, blur,
   gradients (except in data colour scales), glass, or decorative animation.
2. **One signal colour.** Neutrals carry the interface and the blue accent marks what is interactive or selected.
   Semantic colours (success, warning, danger) appear only where they mean something.
3. **Dense but calm.** Use a 13 px UI text size and compact controls, but give groups generous space around them.
   Prefer lists and tables to grids of identical cards.
4. **Say it in words.** Label things; use icons only next to labels or as well-known glyphs with a tooltip. No emoji
   in the interface. No sparkles: agent features are called by what they do ("Ask", "Tailor", "Wrap").
5. **Keyboard first.** Every page is reachable from the command palette (Ctrl/⌘ K), and frequent actions have shortcuts.
6. **Show the instrument's state.** Engines, jobs and model backends are visible in the status bar, not hidden.

## Colour
Warm "paper" neutrals with ink text. Steps follow Radix's semantics: backgrounds, component fills, borders, text.

| token | light | dark | use |
|---|---|---|---|
| `--bg` | #F6F5F1 | #131312 | app background |
| `--surface` | #FFFFFF | #1A1A18 | panels, tables, inputs |
| `--surface-2` | #EFEDE7 | #22221F | hover, toolbars, table headers |
| `--surface-3` | #E6E3DB | #2B2A27 | pressed, selected rows |
| `--line` | #DCD8CE | #33322E | hairline dividers (decorative) |
| `--line-strong` | #C9C4B8 | #45433E | panel edges, separators that matter |
| `--line-control` | #8F897E | #76726A | input and checkbox borders (≥ 3:1) |
| `--text` | #1E1C19 | #ECEAE4 | primary text |
| `--text-2` | #57534B | #B3AFA5 | secondary text, labels |
| `--text-3` | #6F6A61 | #938F85 | meta text, captions (still ≥ 4.5:1) |
| `--accent` | #0A66A6 | #5DB3E8 | links, primary buttons, focus, selection |
| `--accent-hover` | #08578E | #7FC3EE | |
| `--accent-soft` | #E3EEF6 | #15293A | selected backgrounds, accent tags |
| `--on-accent` | #FFFFFF | #0E1A22 | text on accent fills |
| `--success` / `-soft` | #17734B / #E2F1E8 | #5CC293 / #123224 | tested, passed, done |
| `--warning` / `-soft` | #8F5500 / #F8ECD6 | #E3A63E / #3A2A10 | untested, pending, caution |
| `--danger` / `-soft` | #B1261E / #F9E3E0 | #F08C80 / #3D1A16 | failed, errors, destructive |

The accent is derived from the Okabe-Ito colour-blind-safe blue (#0072B2).

**Data colours (charts, categories, node families):** the Okabe-Ito palette, in order: blue #0072B2,
orange #E69F00, bluish green #009E73, vermilion #D55E00, reddish purple #CC79A7, sky blue #56B4E9, yellow #F0E442
(dark theme only), and neutral text grey for "other". Use `--viz-1` to `--viz-7`. Sequential data uses viridis, or
cividis when red-green colour blindness matters. Category colour is a small square marker next to the label: never a
coloured side stripe on a card, and never a tinted card background.

## Type
- **UI:** IBM Plex Sans (400, 500, 600). Base 13 px with a 1.45 line height; meta text 12 px; small labels 11 px in
  uppercase with tracking, only for table headers and section labels.
- **Reading and page titles:** IBM Plex Serif 600, with page titles at 20 px. Use it for document headings (reports,
  method cards, playbooks) but never for controls.
- **Data and code:** IBM Plex Mono 12 px for code, ids, file names, formulas and model syntax.
- Numbers in tables and stat rows use `font-variant-numeric: tabular-nums` and are right-aligned.
- Avoid gradient text, letter-spaced headlines, and weights above 600.

## Shape, depth, spacing
- **Radius:** 3 px for tags, 4 px for controls, 6 px for panels and dialogs. No pills except status dots.
- **Depth:** surfaces are separated by `--line` borders and background steps. Only floating layers (menus,
  popovers, dialogs, toasts) get a shadow: `--shadow-float`.
- **Spacing:** a 4 px grid. Controls are 28 px tall (compact) or 32 px (default). Panel padding is 12 or 16 px,
  section gaps 24 px.
- **Tables:** hairline row rules, sticky header on `--surface-2`, no zebra stripes; numbers right-aligned.

## Iconography
- lucide-react only, 16 px (14 px in dense lists), stroke 1.75, coloured `--text-2`, or `--accent` when active.
- Packs and node families use lucide glyphs with a data-colour square, never emoji.

## Motion
- 120 ms ease-out for hover and press, and 160 ms for panels opening. No ambient or looping animation except
  progress indicators.
- Respect `prefers-reduced-motion` (motion off).
- From React Bits, only components that carry information are used, restyled to these tokens: an animated list for
  activity, and a step indicator for multi-stage jobs. Its glow, aurora, glass, gradient-text and cursor effects are
  out of character and are not used.

## Layout
- **App shell:**
  - a labelled sidebar of 200 px, collapsible to 52 px;
  - a page header with a serif title, context and actions on the right;
  - a status bar showing the container engine, model backend, running jobs and the theme switch.
- **Home is a workbench, not a landing page:**
  - the Ask bar across the top;
  - recent work as a dense list;
  - suggested analyses and templates as compact lists grouped by source.
- **Dialogs:** a title row, a body, and a footer with the primary action on the right. Destructive actions need a
  second click.
- **No Back buttons:** the sidebar is always visible, so a page never needs its own way out.
- **No dead controls:** every button does something real; a capability that isn't built is left out, not shown
  disabled with no explanation.

## Components (`apps/desktop/src/components/`)
- `shell/PageHeader`: the page title row (serif title, one line of context, actions); children render below it as a
  toolbar row.
- `ui/Dialog`: every modal. Esc and a click on the scrim close it; `flush` hands the body to split views.
- `ui/Segmented`: switching views within a page or dialog (tabs, filter modes, file pickers); arrow keys move.
- `.list-rows` (index.css): a bordered list with hairline separators, used for tools, runtimes and templates
  instead of a grid of cards. Selected rows in side lists use `--accent-soft` with a 2 px accent rule on the left.
- `ui/AnimatedList`: live lists (Activity) where a new entry should be noticed; nothing else animates.
- `flow/categoryIcons`: the lucide glyph of a node family or pack.
