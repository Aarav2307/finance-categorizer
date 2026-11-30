# Design-system verification scripts

Two scripts that keep the palette honest (see [DESIGN.md](../DESIGN.md) §2).

## `gen-palette.mjs`

Derives the 15 `CATEGORY_COLORS` in `frontend/src/constants.js`. Hues are
assigned deliberately; **lightness is solved**, not chosen — each pigment is
walked down in LCh until it clears WCAG AA 4.5:1 three ways:

- as text on its own 15% pill tint, over a **zebra-striped table row** (the
  darkest surface a pill actually renders on)
- as text on the card surface
- as text on the paper base

It also reports perceptual distance (CIE76 ΔE) between every pair and against
the ink-navy interface accent.

```bash
node scripts/gen-palette.mjs
```

Prints a paste-ready `CATEGORY_COLORS` block. **Edit the hue/chroma table in
this script and regenerate — don't hand-tune the hexes in `constants.js`.**
Hand-picking 15 values against 3 contrast constraints and 105 pairwise
distances doesn't converge.

## `verify-contrast.mjs`

Walks the **live rendered app** and measures the real computed contrast of
every text node on 10 surfaces — sign-in, the calendar dashboard, upload,
Statements (with a cell selected), one statement's transactions, a year's
charts, accounts, Merchants (with one opened), Review (with the first merchant
expanded, or the empty state) and Rules (with a rule's matches open) —
compositing the actual background stack (including translucent parents) rather
than assuming what's behind an element. A page it can't reach counts as a
failure, not a pass.

An empty Review queue only checks the empty state. To check the queue itself,
run a backend over a copy of the data with some guesses left unconfirmed and
point the checker at it with `FC_API=http://localhost:8001`.

Requires the backend and dev server running (`cd frontend && npm run dev`),
`playwright` installed, and a login token in `FC_TOKEN`. Exits after printing
per-surface results.

```bash
export FC_TOKEN=$(./venv/bin/python -c "import main; print(main.create_token('<your account email>'))")
node scripts/verify-contrast.mjs
```

This catches what a static palette check can't — a token used somewhere its
author didn't intend, or an element whose effective background differs from
the nominal one. Both classes of bug shipped during the redesign and were only
found this way; see DESIGN.md's *Contrast Rule*.

## `backfill_dates.py`

One-off migration. Restores real transaction dates in `history/` by re-parsing
the source statements in `Statements/`.

Eight uploads were ingested before the parser extracted dates — 390 of 749
transactions (52%) had `date: null`, and the app papered over it by stamping
every row in such a file with `YYYY-MM-01` from its label. That was worse than
missing: it made seven genuinely distinct transfers look like one transaction
repeated seven times, and it defeated duplicate detection entirely.

```bash
python scripts/backfill_dates.py            # dry run
python scripts/backfill_dates.py --apply    # backup, then write
```

`history/` is not tracked by git, so `--apply` takes a timestamped backup
first. A file is only rewritten when the re-parse matches the stored upload
exactly — same count, same (amount, description) at every position. Anything
less is skipped and reported rather than guessed at.
