---
name: Finance Categorizer
description: A local-first finance dashboard for monthly transaction review, categorization, and spending trends
colors:
  bg-base: "#fafafa"
  bg-surface: "#ffffff"
  bg-elevated: "#ffffff"
  border: "#e6e4e4"
  border-hover: "#cdc9c9"
  accent: "#191515"
  accent-bright: "#3a3333"
  spend: "#86262b"
  spend-bright: "#a8353a"
  text-primary: "#191515"
  text-secondary: "#524b4b"
  text-muted: "#6f6766"
  green: "#17653c"
  red: "#86262b"
  yellow: "#7b5518"
typography:
  display:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "4rem"
    fontWeight: 700
    lineHeight: 0.9
    letterSpacing: "-0.045em"
  headline:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 650
    lineHeight: 1.3
    letterSpacing: "normal"
  body:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 500
    lineHeight: 1.55
    letterSpacing: "normal"
  label:
    fontFamily: "Inter, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.3
    letterSpacing: "normal"
rounded:
  sm: "4px"
  md: "6px"
  lg: "8px"
  pill: "999px"
spacing:
  xs: "0.4rem"
  sm: "0.75rem"
  md: "1.25rem"
  lg: "2rem"
  xl: "3rem"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "#ffffff"
    rounded: "{rounded.md}"
    padding: "0.55rem 1.1rem"
  button-upload:
    backgroundColor: "transparent"
    textColor: "{colors.spend}"
    rounded: "{rounded.pill}"
    padding: "0.5rem 0.95rem"
  nav-link-current:
    backgroundColor: "{colors.accent}"
    textColor: "#ffffff"
    rounded: "{rounded.pill}"
  input:
    backgroundColor: "{colors.bg-elevated}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.md}"
    padding: "0.6rem 0.9rem"
---

# Design System: Finance Categorizer

## 1. Overview

**Creative North Star: "The Calendar"**

The month as an object you read at a glance. The dashboard is a calendar of what each day cost, under a strip of the last twelve months, each its own tiny calendar, with what the money went on beside it. Darker days cost more. You see *when* the money went before you read a single number, and every number is still printed, so nothing depends on reading a color.

The page is a plain near-white (#fafafa). Structure comes from spacing and hairline rules, not from boxes and shadows: a section is a heading over a 1.5px ink rule, not a card. Ink (#191515) carries every interface signal (the current nav item, focus, a selected day). One deep red (#86262b) means exactly one thing, **money spent**: the calendar's heat scale, spending figures, the Upload statement action. A red cell and a red number always say the same thing.

This replaced "The Paper Ledger" (beige paper, a serif headline, navy accent) in November 2026. A critique found that look read as AI-made: the cream page, the serif-plus-Inter pairing, an ALL-CAPS eyebrow on every card, three big-number stat tiles, and a narrow column of identical cards with no chart. Each of those is now a rule below.

**Key Characteristics:**
- Near-white page, white where something sits on it; no beige, no paper metaphor
- Ink for interface state, deep red for spending, green for income; nothing else is colored outside data
- One sans-serif family (Inter, bundled locally). The month name ("Nov") is the only display moment
- Sections are headings over rules, not cards. No ALL-CAPS labels anywhere
- Every color-coded value also prints its number

## 2. Colors

**Every text value is WCAG-AA checked against both the page and white** (ratios on the page: ink 17.4, secondary 8.2, muted 5.3, spend 8.7, green 6.8, amber 6.4).

### Interface
- **Ink** (`#191515`): primary text, the current nav pill, focus rings, a selected calendar day's outline. It is the interface's only signal color.
- **Secondary** (`#524b4b`) and **Muted** (`#6f6766`): supporting text and meta. Muted is a real text tone that clears 4.5:1, not decoration.
- **Page** (`#fafafa`), **Surface** (`#ffffff`): the page and things on it (empty calendar days, inputs, the few remaining cards on secondary pages).
- **Rule** (`#e6e4e4`) / **Strong rule** (`#cdc9c9`): hairlines. Section headings sit on a 1.5px Ink rule instead.

### Spending
- **Spend** (`#86262b`) and **Spend bright** (`#a8353a`): spending figures, the Upload statement action, the review count badge, and the calendar heat scale.
- **The heat scale has two bands with a gap between them.** A day is either light (`oklch(0.93 → 0.74, hue 22)`, dark text) or dark (`oklch(0.56 → 0.38, hue 22)`, white text), switching at 20% of the month's scale. A continuous ramp put mid-shade days where neither white nor dark text reached contrast; the gap removes that zone. Implemented in `heat()` in `DashboardView.jsx`.
- **The scale is capped** at three times the month's 75th-percentile day, so one very large day (tuition) is darkest without turning every other day white. Its amount is printed anyway.

### Reporting
- **Green** (`#17653c`) for income and "better", **Amber** (`#7b5518`) for warnings such as a month missing a statement. Red *is* Spend.
- **Category pigments** (`CATEGORY_COLORS` in `constants.js`): fifteen desaturated tones, derived rather than picked (lightness solved in LCh so each clears 4.5:1 as text on its own 15% tint and on white). Use `categoryColor()` / `mutedPillStyle()`; never hand-write a category color, so the table and charts can't disagree.

### Token Composition
Translucent fills use component variables: `rgba(var(--ink-rgb), 0.05)`, `rgba(var(--spend-rgb), 0.05)`, and likewise for green and amber. Don't restate a hex inside `rgba()`.

### Named Rules
**The One Meaning Rule.** Red means money spent, nowhere else. Not errors (errors are text plus amber or ink), not decoration, not a second brand accent. If red shows up on something that isn't spending, the calendar stops being readable at a glance.

**The Printed-Value Rule.** Color is never the only carrier. Every heat cell prints its amount; every category bar sits beside its figure; every delta says "more" or "less" in words.

**The Contrast Rule.** Verify any new color against the composited background the browser actually paints, not the one you assume is behind it. [`scripts/verify-contrast.mjs`](scripts/verify-contrast.mjs) walks the rendered DOM to do this.

## 3. Typography

**One family: Inter** (variable, bundled via `@fontsource-variable/inter`; nothing is fetched from a font service). Numbers use `tabular-nums` everywhere so columns align.

### Hierarchy
- **Display** (700, 4rem, letter-spacing −0.045em): the dashboard's month name only ("Nov"), with the year small beside it. The single loud moment.
- **Headline** (700, 1.75–2rem, −0.02em): page titles (Merchants, Review, a statement's label).
- **Title** (650, 0.875–0.95rem): section headings, always over a 1.5px ink rule.
- **Body** (500, 0.875rem): rows, copy, figures.
- **Label** (500, 0.72–0.78rem): table headers, meta, day numbers. Sentence case.

### Named Rules
**The No-Eyebrow Rule.** No ALL-CAPS, wide-tracked labels above sections. A section is named by its heading, in sentence case. (Removed app-wide in the redesign: ten rules.)

**The Weight-Over-Size Rule.** Hierarchy comes from weight steps (500 → 650 → 700), not a wide type scale. Most of the interface lives between 0.72rem and 1rem.

## 4. Elevation

Almost none. Structure is spacing and rules. `--shadow-resting` is a single faint 1px contact shadow for the few cards left on secondary pages; `--shadow-float` is for things genuinely above the page (menus, tooltips). Calendar days have no shadow; a hovered or selected day gets a ring (`0 0 0 2px page, 0 0 0 4px ink`).

## 5. Components

### Navigation (`AppNav.jsx`)
One bar on every page: Month, Statements, Merchants, Review (with a red count when guesses are waiting), Rules, Accounts, then **Upload statement** (red outline pill, filled when current) and the account. The current page is an ink pill with `aria-current="page"`. Sticky, translucent page color with a light blur and a hairline bottom rule. On phones it takes two rows: the mark, Upload statement ("Upload" under 360px) and the account on top, always in view; the six pages beneath, scrolling sideways if they must, with the cut-off edge faded and the current page kept in view.

### Calendar dashboard (`DashboardView.jsx`)
- **Opens on** the newest month that has ended and has any transactions (the month there is to review), not the one still running; the arrows still reach this month. This month only when nothing earlier has data.
- **Year strip:** twelve months, each a mini heat calendar aligned to weekdays, with its total. Click to switch; the current month has a red outline. Scrolls sideways under 1100px.
- **Header:** the month in Display type, steppers (and ← / → keys), one sentence of summary, then Spent / Income / Net as small outlined pills. Spent and Income are buttons that list their transactions. These replaced the three stat tiles.
- **Missing statement notice:** amber, names the accounts with no statement for the month (from `/dashboard/calendar`), only once the month has ended. A month still running has no statements yet; flagging it would make amber a false alarm early every month.
- **Calendar:** 7 columns, 88px days (54px on phones). Under 400px a day of $1,000 or more prints "$1.5k", since "$1,450" doesn't fit; its label keeps the exact amount. Each day is a button labelled with date and amount; clicking lists that day's transactions below. Future days in the current month are dashed.
- **Sidebar:** Where it went (click a category to narrow the calendar to it), Coming up, Price changes, Stopped charging, Settle up. Each is a heading over a rule, never a card.

### Review (`ReviewQueue.jsx`)
- **Queue:** one row per merchant in a single hairline-bordered list: the clean name (click to expand its transactions, ten at a time), the raw bank text in monospace under it, and count · total · last date · accounts on the right.
- **Picking:** "AI guessed" then the guess as a pre-selected ink chip, "or", up to three alternatives (the categories you've moved that guess to before, then sensible fallbacks), and an "Other…" menu with every category. Confirm says "Save as X" once the choice differs from the guess.
- **Keyboard:** ↑/↓ move (the focused row gets a 3px ink inset), ↵ confirms, 1–4 pick, U undoes. Never while a menu or field has focus, never with a modifier held.
- **Undo toast:** ink, bottom centre, 8 seconds, for every confirm, change and "Confirm all as guessed".
- **Empty state:** a green tick and "Nothing waiting.", then **Recently decided**: one line per merchant, newest first, eight then "Show all": a changed guess struck through → the category now; a confirmed one as its category ", as guessed"; each with Change.

### Accounts (`AccountsView.jsx`)
- **Notice first:** a bank account paying a card that isn't an account gets an amber dashed notice (with the payments listed) and an "Add <card>" button that opens the add form filled in.
- **One row per account,** under an ink rule, hairlines between: who it is (type, billing day as an inline link, "Not in use since…" tag, which account pays which card, then Not in use / Remove account as quiet links); a 15-month strip of squares on the Statements heat scale (white with a hairline: a statement with nothing spent; hatched: no activity; amber dashed: missing; grey dashed: due; a dash: before or after use); spent through it in red with its top categories as a thin bar and list.
- **Adding:** name, a Bank account / Credit card segmented control, the billing day for a card, and a line saying what happens next. Remove confirms inline and says the statements are kept.
- Phones stack the three parts.

### Upload statement (`UploadScreen.jsx`)
- **One column, 720px.** Title, one sentence ("2 statements to add."), then **What's next**: radio rows for each in-use account's first, missing or due statement, with a quiet status word (Missing in amber). Picking one fills in the account and label and names it in the drop zone.
- **Drop zone,** dashed hairline on white. Once a file is chosen it becomes the file card: name and size, one line saying what the file check found (green when it adds up or is counted; plain when there's nothing to check; amber when it doesn't add up), amber warnings for a wrong bank, type or month or a file already uploaded (with "Use <account>" when the file clearly belongs to another), account chips, the label, and the red **Upload and categorize** button. The upload runs in place ("Reading and categorizing…"), not behind a full-screen skeleton.
- **Footer:** one muted line on how each file type is checked, and the last upload as a link to Statements. No hero, badge or feature list.

### Buttons
- **Primary:** ink fill, white text, `{rounded.md}`. **Upload statement** is the one red action.
- **Secondary:** white with a hairline, ink text.
- **Inline link:** underlined ink text, used inside sentences ("Upload it", "Show everything").
- **Destructive:** ink like any other action, never red. The label names what goes ("Delete statement", "Remove account"), and the confirm step repeats it as an ink-filled button.

### Data tables
Borderless; rows separated by hairlines. Headers are muted sentence case. Amounts right-aligned and tabular; income in green. On phones, account and category columns drop so the amount stays visible.

## 6. Do's and Don'ts

### Do:
- **Do** show time before totals: the calendar and year strip come first.
- **Do** keep red for spending only, and print the number on anything colored.
- **Do** name sections with a sentence-case heading over an ink rule.
- **Do** derive category colors from `CATEGORY_COLORS` through the helpers.
- **Do** verify contrast against the painted background for any new color.

### Don't:
- **Don't** bring back a cream or beige page, a serif, or a second font family.
- **Don't** add ALL-CAPS eyebrows, stat tiles with a big number and a delta, or a grid of identical cards.
- **Don't** use red for errors, destructive actions, trend flags or decoration, and don't add a second accent hue.
- **Don't** use gradients, glows or glass.
- **Don't** add gamified budgeting energy: no badges, mascots or cartoon charts.
