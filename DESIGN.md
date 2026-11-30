---
name: Finance Categorizer
description: A local-first finance dashboard for monthly transaction review, categorization, and spending trends
colors:
  bg-base: "#eceae5"
  bg-surface: "#faf9f7"
  bg-elevated: "#ffffff"
  border: "rgba(26,29,38,0.10)"
  border-hover: "rgba(26,29,38,0.22)"
  accent: "#1f3a5f"
  accent-bright: "#2d5486"
  accent-glow: "rgba(31,58,95,0.14)"
  text-primary: "#1a1d26"
  text-secondary: "#464b5a"
  text-muted: "#61677b"
  green: "#1e6f50"
  red: "#a33327"
  yellow: "#7d5b0e"
typography:
  display:
    fontFamily: "Fraunces, Georgia, serif"
    fontSize: "4rem"
    fontWeight: 600
    lineHeight: 1.05
    letterSpacing: "-0.025em"
  headline:
    fontFamily: "Fraunces, Georgia, serif"
    fontSize: "1.7rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "-0.015em"
  title:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "normal"
  body:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 500
    lineHeight: 1.65
    letterSpacing: "normal"
  label:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "0.72rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "0.07em"
rounded:
  sm: "3px"
  md: "5px"
  lg: "8px"
  pill: "999px"
spacing:
  xs: "0.4rem"
  sm: "0.75rem"
  md: "1.25rem"
  lg: "1.75rem"
  xl: "3rem"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "#ffffff"
    rounded: "{rounded.md}"
    padding: "0.6rem 1.5rem"
  button-primary-hover:
    backgroundColor: "{colors.accent-bright}"
    textColor: "#ffffff"
    rounded: "{rounded.md}"
  card:
    backgroundColor: "{colors.bg-surface}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.lg}"
    padding: "1.75rem"
  input:
    backgroundColor: "{colors.bg-elevated}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.md}"
    padding: "0.6rem 0.9rem"
  pill:
    backgroundColor: "{colors.bg-elevated}"
    textColor: "{colors.text-secondary}"
    rounded: "{rounded.pill}"
    padding: "0.28rem 0.85rem"
---

# Design System: Finance Categorizer

## 1. Overview

**Creative North Star: "The Paper Ledger"**

A private financial record printed on good paper, not an app glowing in the dark. The page is a sheet of cool stone-grey stock (#eceae5) — a desk, not a screen — and every card is a lighter sheet laid on top of it, separated by the soft shadow paper casts rather than by a change in tone. One deep ink navy (#1f3a5f) carries every interface signal: the primary action, the focus ring, the active nav underline, the ruled line at the top of the page. Everywhere else the surface stays quiet, warm-neutral, and printed.

The metaphor does real work. A ledger is a document you *read*, not an interface you *operate*: it has ruled lines instead of boxes, ink weights instead of glows, and margins instead of chrome. That's why the display face is a serif — this system's one moment of voice — set against a clean grotesque for every number, label, and table cell, where legibility over a long review session beats character. It's also why the corners are tight (3–8px, architectural) rather than softly rounded: precision instruments have crisp edges.

This system explicitly rejects both the "SaaS dark mode" look it replaces and the cartoon-bright consumer-budgeting aesthetic. There is no gradient, no glass, no glow, no mascot energy. Confidence comes from restraint: hairline ink rules, generous white space around dense data, and a single accent that earns attention by how rarely it competes for it.

**Key Characteristics:**
- Light, paper-toned surface stack (desk → sheet → floating), never pure white as the page ground
- One accent (ink navy, #1f3a5f) doing all the signaling work — flat fill, never a gradient
- Elevation is a *cast shadow*, not a tonal step — the inverse of a dark system, where "brighter" means "raised"
- A serif display voice over a grotesque body; the serif appears only at the top of the type scale
- Tight, architectural radii (3/5/8px) — no soft app-rounding
- Category and status color exist only inside data (charts, pills, deltas) — never as page chrome

## 2. Colors: The Paper Ledger Palette

A light, near-monochrome system built on three paper tones, with one ink accent doing all the signaling and a desaturated "archive pigment" palette reserved strictly for data. **Every value below is WCAG-AA verified against the surfaces it actually lands on** — see the Contrast Rule at the end of this section.

### Primary
- **Ink Navy** (`#1f3a5f`): the system's one signal. Primary buttons, active nav states, focus rings, links, the top margin rule, the net-trend line on charts, and the avatar. Flat fill only — a gradient here would read as the SaaS template this system rejects.
- **Lifted Navy** (`#2d5486`): hover state for the accent, and the accent's text-weight variant where full navy would be too heavy against a tint. Never used as a gradient partner.

### Neutral
- **Stone Paper** (`#eceae5`): the page ground — the desk the sheets sit on. Deliberately not white, so that white cards have something to sit *on*.
- **Sheet** (`#faf9f7`): the resting plane for cards, panels, and tables — a lighter sheet laid on the desk.
- **Bright Sheet** (`#ffffff`): the plane for things that float above content — inputs, dropdown menus, tooltips. In a light system, pure white is the *top* of the elevation stack, not the base.
- **Ink Hairline** (`rgba(26,29,38,0.10)`) / **Hover Hairline** (`rgba(26,29,38,0.22)`): the only structural lines in the system, built from the text ink rather than from black, so rules feel drawn rather than boxed.
- **Ink** (`#1a1d26`): primary text and the darkest value in the system, reserved for what must be read first (headline numbers, active labels).
- **Graphite** (`#464b5a`): secondary text — labels, captions, supporting copy that should recede behind the primary figure.
- **Pencil** (`#61677b`): muted text — card titles, table meta, timestamps, empty-state copy. **This is a full-strength text tone, not a decorative grey**: it clears 4.5:1 on both paper and card. The first draft of this palette set it at `#7b8090` on the assumption it was placeholder-only, and 50+ real AA failures across every surface came from exactly that assumption.

The three ink weights are stepped evenly in luminance (gaps of ~0.058 and ~0.066), so hierarchy stays visible without any of them dropping below AA.

### Reporting Palette (data only)
- **Ledger Green** (`#1e6f50`), **Ledger Red** (`#a33327`), **Ledger Amber** (`#7d5b0e`): reserved exclusively for financial meaning — positive/negative deltas, income vs. spending, recurring-charge status. These are *printed* colors, deep enough to read as ink on paper rather than as UI status lights.
- **Category pigments** (in `constants.js`): fifteen desaturated archive tones — moss, rust, steel, ochre, verdigris, plum, umber — that read like filing-cabinet tabs.

**These are derived, not picked.** Each pigment's hue is assigned deliberately (money-green, health-red and transport-blue follow convention; the rest are spaced around the wheel), and its *lightness is solved* — walked down in LCh until it clears 4.5:1 three ways: as text on its own 15% pill tint **over a zebra-striped row** (the darkest surface a pill actually lands on), on the card, and on the paper base. Hand-picking 15 hexes against 3 contrast constraints and 105 pairwise distances does not converge; the generator that produced them is worth rerunning rather than nudging a hex by hand.

Because the AA-on-own-tint rule forces every pigment into a narrow dark band, hue is doing most of the separation work: minimum pairwise ΔE lands around 13 — comfortably above the ~2.3 just-noticeable difference, but not so far apart that any pigment shouts. This is why **every pill carries its label**: color is the secondary cue here, per PRODUCT.md's no-color-only-signaling rule.

### Token Composition
Translucent fills are built from `--accent-rgb`, `--green-rgb`, `--red-rgb`, and `--yellow-rgb` component variables via `rgba(var(--token-rgb), 0.X)`, since CSS can't destructure a hex token inline. **Use these tokens — do not restate a hex in `rgba()` form.** The previous system accumulated dozens of literal `rgba(124,111,218,…)` values that all had to be found and rewritten by hand during the redesign; the component-variable convention exists specifically so that never happens again.

### Named Rules
**The One Signal Rule.** Ink Navy is the only accent used for interface chrome (actions, focus, active state, the top rule). If a second "brand" color appears outside a chart or category pill, it's a mistake — route it back to navy or to a neutral. This rule is load-bearing: this codebase has twice shipped a category color that collided with the interface accent, and both times it made "selected" and "categorized" visually ambiguous.

**The Cast-Shadow Rule.** Depth comes from a soft shadow beneath a lighter sheet, never from making a surface *brighter* — in a light system there is nothing above white to lift into. Resting cards get `--shadow-resting`; things that genuinely float (menus, tooltips, the auth card) get `--shadow-float`.

**The Contrast Rule.** Any new color — a category pigment, a status tint, a text tone — must be verified against every surface it can *actually* land on before it ships, not eyeballed. Two things this rule caught during the redesign, both invisible to the eye and to a static palette check:

1. A token assumed to be "decorative grey" was in fact carrying card titles and empty states, failing AA in ~50 places.
2. Category pills were verified against the card but *render* on zebra-striped rows, which are fractionally darker — enough to put eight pigments at 4.45:1 instead of 4.5:1.

The lesson generalizes: verify against the composited background the browser actually paints, not the one you think is behind the element. The live checker in [`scripts/verify-contrast.mjs`](scripts/verify-contrast.mjs) walks the rendered DOM and composites the real background stack — a from-scratch palette is exactly where AA regresses silently, and a finance tool that's hard to read has failed at its only job.

## 3. Typography

**Display Font:** Fraunces (with `Georgia, 'Times New Roman', serif` fallback)
**Body & Data Font:** Inter (with `system-ui, sans-serif` fallback)

**Character:** A pairing with a clear division of labor. Fraunces — a warm, high-contrast serif with real personality in its terminals — speaks only at the top of the scale, where the product has something to *say*: the upload hero, page titles, month and year markers. Inter handles everything the user has to *read and compare*: transaction rows, amounts, labels, table headers. Numbers stay in the grotesque, always, because tabular alignment and digit legibility over a long reconciliation session matter more than character.

### Hierarchy
- **Display** (Fraunces 600, 4rem, line-height 1.05, letter-spacing −0.025em): the upload-screen headline only. The single loudest moment in the product.
- **Headline** (Fraunces 600, 1.6–2rem, letter-spacing −0.015em to −0.02em): page-level titles — auth card title, statement label, dashboard month, history year markers, Accounts heading.
- **Title** (Inter 600, 1rem): card and section headers (`h2`). Weight carries the hierarchy, not size.
- **Body** (Inter 500, 0.875rem, line-height 1.65): transaction rows, form labels, descriptive copy.
- **Label** (Inter 600, 0.7–0.78rem, letter-spacing 0.06–0.1em, uppercase where used): category badges, section eyebrows, pill text. Uppercase is reserved for these short structural labels only — never for sentences.

### Named Rules
**The Serif-Speaks-Once Rule.** The serif appears only at Display and Headline tiers. The moment it shows up on a label, a button, or a table cell, the system loses the contrast that makes the headline land — and dense data loses the grotesque's legibility. If you're reaching for the serif below 1.6rem, use weight instead.

**The Weight-Over-Size Rule.** Within the grotesque tiers, hierarchy is built through font-weight steps (500 → 600 → 700), not through a wide type scale. Most of the interface lives between 0.7rem and 1rem.

## 4. Elevation

The system is shadow-layered, not tone-layered — the exact inverse of the dark system it replaces. A card is a lighter sheet than the desk it sits on, and the shadow underneath it is what says "this is a separate piece of paper." Shadows are always soft, ink-toned (built from `rgba(26,29,38,…)`, never pure black), and diffuse; a hard or dark shadow would read as a drop-shadow effect rather than as paper.

### Shadow Vocabulary
- **Resting** (`--shadow-resting`: `0 1px 2px rgba(26,29,38,0.04), 0 2px 8px rgba(26,29,38,0.05)`): every content card — dashboard cards, table wrap, summary, recurring, year blocks. Two layers: a tight contact shadow and a wider ambient one, the way real paper sits.
- **Float** (`--shadow-float`: `0 4px 12px rgba(26,29,38,0.08), 0 12px 32px rgba(26,29,38,0.12)`): things genuinely above the page — dropdown menus, statement pickers, chart tooltips, the auth card.

### Named Rules
**The Two-Layer Shadow Rule.** Every shadow in this system is two layers: a tight, near-opaque contact shadow and a wide, faint ambient one. A single-layer shadow reads as a CSS default; the pair reads as an object resting on a surface.

## 5. Components

Quiet and structured: components recede at rest and respond with restraint. Borders darken from 0.10 → 0.22 ink opacity on hover; buttons shift to Lifted Navy; nothing bounces or scales past 0.97–1.0. The vocabulary is small on purpose — cards, pills, inputs, and one button cover nearly the entire product.

### Buttons
- **Shape:** `{rounded.md}` (5px) on primary actions; `{rounded.sm}` (3px) on compact actions.
- **Primary:** flat `{colors.accent}` fill, white text, weight 600, padding `0.6rem 1.5rem`. No gradient, no glow.
- **Hover / Focus:** background shifts to Lifted Navy (`#2d5486`) and the button lifts `translateY(-1px)`; `:active` compresses to `scale(0.97)`.
- **Secondary / Ghost:** `bg-surface` background with an ink hairline; Graphite text darkening to Ink, border darkening to Hover Hairline on interaction. No fill — restraint is the differentiator from primary.

### Pills & Badges
- **Filter / type pills:** `{rounded.pill}`, hairline border, Graphite text that shifts to Ink Navy and bolds when active — color signals state, not a fill change.
- **Category pills (`cat-pill`):** 15% category-pigment tint as background with the full-strength pigment as text, derived from `CATEGORY_COLORS` through `mutedPillStyle()` in `constants.js`. **This helper is the single source of truth for category color** — the transaction table and the chart legends both read from it, so a category cannot render as two different colors on two different screens. Never hand-write a category color.

### Cards / Containers
- **Corner Style:** `{rounded.lg}` (8px) for content cards; `{rounded.md}` (5px) for compact rows (history rows, account cards).
- **Background:** `bg-surface` (#faf9f7), a lighter sheet on the stone-paper desk.
- **Shadow:** `--shadow-resting` at rest — see the Cast-Shadow Rule.
- **Border:** 1px ink hairline, darkening to Hover Hairline on hover.
- **Internal Padding:** 1.75rem (`{spacing.lg}`) standard; 2.5–3rem for centered, single-focus surfaces (auth card, upload dropzone).

### Inputs / Fields
- **Style:** `bg-elevated` (pure white — inputs float above the sheet they sit in), ink hairline, `{rounded.md}`, Ink text, Pencil placeholder.
- **Focus:** border shifts to `rgba(var(--accent-rgb),0.5)` — a single-property change, no ring or glow.
- **Error:** Ledger Red text directly beneath the field; no red border or background wash.

### Navigation
- **Style:** flat text links in Graphite, darkening to Ink on hover, with a 1.5px navy underline that scales in from `scaleX(0)` — the only moving chrome in the system, reserved for primary navigation.
- **Top bar:** `rgba(236,234,229,0.82)` translucent paper with `blur(20px)` backdrop-filter and a hairline bottom rule.
- **Page rule:** a flat 2px navy line pinned to the top edge of every page — the ledger's margin rule. Flat ink, full width, no gradient.

### Data Tables
- **Style:** borderless `border-collapse`; rows separated only by an ink hairline. Even rows carry a `rgba(26,29,38,0.025)` wash — barely-there ruling, the way ledger paper is banded.
- **Hover:** the row's cells lift to `bg-elevated` (white) and the leading cell's left edge darkens from transparent to Ink Navy. The edge exists at `2px solid transparent` at rest, so it reads as a focus cue, not a static stripe.
- **Cell roles:** date and account in Pencil, transaction name in Ink, amount in weight-600 with Ledger Green / Ledger Red by sign, category as a `cat-pill`.
- **Horizontal scroll:** any table wider than its container sits in `.table-scroll`, which carries a two-part background — a "cover" gradient in the card color and an ink "shadow" gradient — so a truncated table visibly announces that it scrolls. **This is required, not optional:** the table's `min-width: 640px` will silently hide the Amount and Category columns on a phone otherwise.

## 6. Do's and Don'ts

### Do:
- **Do** keep the page on stone paper (#eceae5) with sheets (#faf9f7) on top; white (#ffffff) is the *floating* layer, not the ground.
- **Do** let Ink Navy be the only chrome accent — actions, focus, active nav, the top rule.
- **Do** reserve saturated color (the reporting palette and `CATEGORY_COLORS`) for data: charts, pills, deltas.
- **Do** derive every category color from `mutedPillStyle(CATEGORY_COLORS[cat])` so the table and the charts can never disagree.
- **Do** verify contrast for any new color against every surface it lands on, before shipping.
- **Do** use the two-layer shadow tokens for elevation, and keep radii tight (3/5/8px).

### Don't:
- **Don't** reintroduce gradients — not on buttons, not on avatars, not on chart bars. Flat ink is the whole point; a gradient fill is the SaaS tell this system was built to escape.
- **Don't** add glows. The previous system signaled interactivity with a violet halo; on paper, emphasis is weight and darkness, never luminosity.
- **Don't** use the serif below the Headline tier, and don't set numbers in it — see the Serif-Speaks-Once Rule.
- **Don't** write a literal `rgba(31,58,95,…)`; use `rgba(var(--accent-rgb), …)`. Same for green, red, and amber.
- **Don't** introduce a second accent hue for chrome. If something needs to stand out, increase weight or contrast — don't reach for a new color.
- **Don't** signal elevation by making a surface brighter, or add a resting card shadow heavier than `--shadow-resting` — a card that looks like it's hovering reads as a modal.
- **Don't** add gamified consumer-budgeting energy: no reward badges, no cartoon chart skins, no mascot copy. The pills and badges are informational.
