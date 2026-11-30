// Archive-ink category palette — deep, desaturated pigments that read as
// filing-cabinet tabs rather than neon chart defaults. Every value is
// WCAG-AA verified against the paper base, the card surface, and its own
// 15% pill tint (see mutedPillStyle below).
//
// Accent separation is NOT complete: scripts/gen-palette.mjs flags three
// pigments within ΔE 25 of the ink-navy interface accent (#1f3a5f) —
// Housing (≈20.6), Transport (≈20.8) and Zelle (≈24.4). They stay
// distinguishable from interface chrome because category color only ever
// appears inside data (pills, chart marks) and every pill carries its label,
// but treat these three with care next to accent-coloured UI.
// Archive-ink category palette. Derived in LCh rather than hand-picked: hues
// walked around the wheel (money-green, health-red and transport-blue kept on
// convention), lightness solved per-pigment to the darkest value that clears
// WCAG AA three ways — as text on its own 15% pill tint, on the card, and on
// the paper base. Neutrals (Zelle, Other) hold low chroma on purpose so they
// read as "unclassified" rather than as another category.
//
// The AA-on-own-tint rule forces every pigment into a narrow dark band, which
// caps how far apart 15 hues can sit (min pairwise ΔE ≈ 13 — comfortably above
// the ~2.3 JND). Color is the secondary cue here; every pill carries its label,
// per PRODUCT.md's no-color-only-signaling rule.
export const CATEGORY_COLORS = {
  Groceries:          '#4d692b',
  Dining:             '#904b34',
  Transport:          '#006690',
  Shopping:           '#875528',
  Utilities:          '#006d58',
  Housing:            '#2c619d',
  Health:             '#98445b',
  Entertainment:      '#6e528e',
  Subscriptions:      '#006a74',
  Education:          '#6f5d1c',
  Income:             '#2e6a39',
  Transfers:          '#8d4875',
  Zelle:              '#53606a',
  'Credit Card Bill': '#974546',
  Other:              '#775a52',
}

// A category's pigment, falling back to Other's for anything unrecognised —
// the fallback used to be a hand-written hex that wasn't in the palette.
export function categoryColor(cat) {
  return CATEGORY_COLORS[cat] ?? CATEGORY_COLORS.Other
}

// Every category the app recognises, derived from the palette above so the two
// can never disagree. Every category picker imports this list.
export const CATEGORIES = Object.keys(CATEGORY_COLORS).sort()

// Single source of truth for "this category, rendered as a pill" — every
// category pill in the app (transaction table, chart legends) derives its
// color from CATEGORY_COLORS through this, so a category can never render
// as two different colors depending which screen it's on.
export function mutedPillStyle(hex) {
  if (!hex || hex.length < 7) return {}
  const r = parseInt(hex.slice(1, 3), 16)
  const g = parseInt(hex.slice(3, 5), 16)
  const b = parseInt(hex.slice(5, 7), 16)
  return {
    background: `rgba(${r},${g},${b},0.15)`,
    color: hex,
    border: `1px solid rgba(${r},${g},${b},0.3)`,
  }
}
