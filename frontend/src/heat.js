// The red heat scale for statement cells (Statements grid, Accounts strips).
// Same two-band red as the calendar: light cells take ink text, dark cells
// white text, nothing in the band between where neither reads.
export function shade(r) {
  if (r <= 0) return null
  const hex = (L, C) => {
    const h = 22 * Math.PI / 180, a = C * Math.cos(h), b = C * Math.sin(h)
    const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    const s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return '#' + [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
      -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
      -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s].map(x => {
      const v = x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055
      return Math.round(Math.min(1, Math.max(0, v)) * 255).toString(16).padStart(2, '0')
    }).join('')
  }
  if (r < 0.2) { const t = r / 0.2; return { bg: hex(0.93 - 0.19 * t, 0.025 + 0.035 * t), dark: false } }
  const t = Math.min(1, (r - 0.2) / 0.8)
  return { bg: hex(0.56 - 0.18 * t, 0.1 + 0.05 * t), dark: true }
}
