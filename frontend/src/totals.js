// One rule for what a row adds to spending and income, used by every view
// that shows a total — so a statement, a year, the filtered table and the
// dashboard can never show the same money as different numbers.
//
// A straight port of settle.contribution in settle.py, which is the source of
// truth (and is tested to reproduce the Settle Up totals exactly). Change both
// together.
//
// Peer transfers follow Settle Up: the server stamps each Zelle row with
// `settle_kind`. A friend paying you back reduces spending rather than posing
// as income; a large transfer awaiting your decision counts as neither.

// Money moving between your own accounts: neither spending nor income.
export const NON_CASHFLOW = new Set(['Transfers', 'Credit Card Bill'])

// { spend, income } — spend is a magnitude; a reimbursement or refund makes it negative.
export function contribution(t) {
  const amt = Number(t.amount) || 0
  if (NON_CASHFLOW.has(t.category)) return { spend: 0, income: 0 }
  if (t.category === 'Zelle') {
    if (t.settle_kind === 'settlement') return { spend: -amt, income: 0 }
    if (t.settle_kind === 'income')     return { spend: 0, income: amt }
    return { spend: 0, income: 0 }
  }
  // A refund (money back in a spending category) undoes spending; only rows
  // filed under Income count as earnings. See settle.is_refund.
  if (amt > 0 && t.category !== 'Income') return { spend: -amt, income: 0 }
  return amt < 0 ? { spend: -amt, income: 0 } : { spend: 0, income: amt }
}

// Rounded to cents at the end, not per row, matching the server.
export function sumTotals(txns) {
  let spending = 0, income = 0
  for (const t of txns) {
    const c = contribution(t)
    spending += c.spend
    income   += c.income
  }
  spending = Math.round(spending * 100) / 100
  income   = Math.round(income * 100) / 100
  return { spending, income, net: Math.round((income - spending) * 100) / 100 }
}

// True when a row is left out of (or reshaped in) the totals, so a view can
// say so instead of leaving the user to reconcile a list against a figure.
export function isAdjustedInTotals(t) {
  return NON_CASHFLOW.has(t.category) || t.category === 'Zelle'
}
