// Bare number with thousands separators: 1234.5 -> "1,234.50". Prefer
// fmtMoney below for anything shown as money.
export function fmtAmt(n, decimals = 2) {
  return n.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
}

// Money as the app always shows it: "$1,234.56", negatives with a true minus
// sign ("−$1,234.56", U+2212, never a hyphen). `signed` also puts "+" on
// non-negative values, for figures where direction is the point.
export function fmtMoney(n, { signed = false, decimals = 2 } = {}) {
  const sign = n < 0 ? '−' : signed ? '+' : ''
  return `${sign}$${fmtAmt(Math.abs(n), decimals)}`
}
