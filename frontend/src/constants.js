export const CATEGORY_COLORS = {
  Groceries:          '#00c853',
  Dining:             '#ff6b35',
  Transport:          '#3d5afe',
  Shopping:           '#ff9100',
  Utilities:          '#1de9b6',
  Housing:            '#2979ff',
  Health:             '#ff1744',
  Entertainment:      '#d500f9',
  Subscriptions:      '#00e5ff',
  Education:          '#b8860b',
  Income:             '#00e676',
  Transfers:          '#f50057',
  Zelle:              '#64748b',
  'Credit Card Bill': '#ef4444',
  Other:              '#ff6e40',
}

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
