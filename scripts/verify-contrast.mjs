// Walks the LIVE rendered app and measures actual computed text contrast.
// Catches dark-theme leftovers a static palette check can't: anything whose
// effective background/foreground pairing is wrong after the cascade.
import { chromium } from 'playwright'

// A login token for the running backend. Tokens are signed with the key in
// .secret_key (or $SECRET_KEY), so mint one locally:
//   FC_TOKEN=$(./venv/bin/python -c "import main; print(main.create_token('<your account email>'))")
const TOKEN = process.env.FC_TOKEN
if (!TOKEN) { console.error('Set FC_TOKEN first — see scripts/README.md'); process.exit(1) }
// The token must belong to an existing account (the server checks); this is display-only.
const USER  = JSON.stringify({ email: 'contrast@check.local', first_name: 'Test', last_name: 'User' })

function auditFn() {
  const parse = c => {
    const m = c.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/)
    return m ? { r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : +m[4] } : null
  }
  const lum = ({ r, g, b }) => {
    const f = c => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4) }
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)
  }
  const over = (fg, bg) => ({
    r: Math.round(fg.r * fg.a + bg.r * (1 - fg.a)),
    g: Math.round(fg.g * fg.a + bg.g * (1 - fg.a)),
    b: Math.round(fg.b * fg.a + bg.b * (1 - fg.a)), a: 1,
  })
  // Collect the background stack from the element upward, then composite from
  // the bottom-most OPAQUE layer back down. Compositing top-down while treating
  // each translucent parent as opaque is wrong — it makes a 2.5%-alpha zebra
  // stripe read as a solid dark surface.
  const effBg = el => {
    const stack = []
    let node = el
    while (node && node.nodeType === 1) {
      const c = parse(getComputedStyle(node).backgroundColor)
      if (c && c.a > 0) { stack.push(c); if (c.a >= 1) break }
      node = node.parentElement
    }
    let base = stack.length && stack[stack.length - 1].a >= 1
      ? stack.pop()
      : { r: 255, g: 255, b: 255, a: 1 }
    for (let i = stack.length - 1; i >= 0; i--) base = over(stack[i], base)
    return base
  }
  const ratio = (f, b) => {
    const L1 = lum(f), L2 = lum(b)
    const [hi, lo] = L1 > L2 ? [L1, L2] : [L2, L1]
    return (hi + 0.05) / (lo + 0.05)
  }
  const out = []
  document.querySelectorAll('*').forEach(el => {
    if (!el.offsetParent && getComputedStyle(el).position !== 'fixed') return
    const txt = Array.from(el.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('')
    if (!txt) return
    const cs = getComputedStyle(el)
    if (cs.visibility === 'hidden' || cs.opacity === '0') return
    const fgRaw = parse(cs.color); if (!fgRaw) return
    const bg = effBg(el)
    const fg = fgRaw.a < 1 ? over(fgRaw, bg) : fgRaw
    const size = parseFloat(cs.fontSize), weight = +cs.fontWeight || 400
    const large = size >= 24 || (size >= 18.66 && weight >= 700)
    const min = large ? 3.0 : 4.5
    const r = ratio(fg, bg)
    if (r < min) {
      out.push({
        text: txt.slice(0, 40), cls: (el.className || '').toString().slice(0, 40),
        ratio: Math.round(r * 100) / 100, min, size: Math.round(size),
        fg: 'rgb(' + fg.r + ',' + fg.g + ',' + fg.b + ')',
        bg: 'rgb(' + bg.r + ',' + bg.g + ',' + bg.b + ')',
      })
    }
  })
  return out
}

const browser = await chromium.launch()
const surfaces = [
  ['dashboard',    async p => { await p.waitForTimeout(1600) }],
  ['upload',       async p => { await p.click('button.app-nav-upload'); await p.waitForSelector('.drop-zone'); await p.waitForTimeout(400) }],
  ['history',      async p => { await p.click('button.app-nav-link:has-text("Statements")'); await p.waitForSelector('.st-grid'); await p.locator('button.st-cell.missing, button.st-cell').first().click(); await p.waitForTimeout(600) }],
  ['transactions', async p => { await p.click('button.app-nav-link:has-text("Statements")'); await p.waitForSelector('.st-grid'); await p.waitForTimeout(600); await p.locator('.st-list tr:has-text("Amex") button:has-text("Open")').first().click(); await p.waitForSelector('.results-page'); await p.waitForTimeout(1200) }],
  ['charts',       async p => { await p.click('button.app-nav-link:has-text("Statements")'); await p.waitForSelector('.st-grid'); await p.waitForTimeout(400); await p.locator('button:has-text("Open all of 2026")').first().click(); await p.waitForSelector('.results-page'); await p.waitForTimeout(1800) }],
  ['accounts',     async p => { await p.click('button.app-nav-link:has-text("Accounts")'); await p.waitForTimeout(800) }],
  ['merchants',    async p => { await p.click('button.app-nav-link:has-text("Merchants")'); await p.waitForSelector('.mc-table'); await p.locator('.mc-name').first().click(); await p.waitForTimeout(600) }],
  ['review',       async p => { await p.click('button.app-nav-link:has-text("Review")'); await p.waitForSelector('.rv-queue, .rv-empty'); if (await p.locator('.rv-name').count()) await p.locator('.rv-name').first().click(); await p.waitForTimeout(600) }],
  ['rules',        async p => { await p.click('button.app-nav-link:has-text("Rules")'); await p.waitForSelector('.ru-steps'); await p.locator('.ru-matches').first().click(); await p.waitForTimeout(600) }],
]

let total = 0
for (const [name, prep] of surfaces) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  // FC_API=http://localhost:8001 checks against another backend (a sandbox
  // copy of the data, say, with a non-empty Review queue).
  if (process.env.FC_API) await ctx.route('http://localhost:8000/**', r => r.continue({ url: r.request().url().replace('http://localhost:8000', process.env.FC_API) }))
  const page = await ctx.newPage()
  await page.goto('http://localhost:5173')
  await page.evaluate(([t, u]) => { localStorage.setItem('token', t); localStorage.setItem('user', u) }, [TOKEN, USER])
  await page.reload()
  await page.waitForSelector('.app-nav', { timeout: 10000 }).catch(() => {})
  // A page the checker couldn't reach is a failure, not a pass: auditing
  // whatever happened to be on screen instead checks nothing.
  try { await prep(page) } catch (e) {
    console.log(`\n-- ${name}: COULD NOT REACH THIS PAGE (${e.message.slice(0, 60)})`)
    total += 1
    await ctx.close()
    continue
  }
  const fails = await page.evaluate(auditFn)
  total += fails.length
  console.log(`\n-- ${name}: ${fails.length === 0 ? 'PASS' : fails.length + ' contrast failures'}`)
  fails.slice(0, 12).forEach(f => console.log(`   ${f.ratio}:1 (need ${f.min}) "${f.text}" [${f.cls}] ${f.fg} on ${f.bg}`))
  await ctx.close()
}
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await ctx.newPage()
  await page.goto('http://localhost:5173')
  await page.evaluate(() => localStorage.clear())
  await page.reload(); await page.waitForTimeout(900)
  const fails = await page.evaluate(auditFn)
  total += fails.length
  console.log(`\n-- auth: ${fails.length === 0 ? 'PASS' : fails.length + ' contrast failures'}`)
  fails.slice(0, 12).forEach(f => console.log(`   ${f.ratio}:1 (need ${f.min}) "${f.text}" [${f.cls}] ${f.fg} on ${f.bg}`))
  await ctx.close()
}
await browser.close()
console.log(`\n${total === 0 ? 'ALL SURFACES PASS WCAG AA' : total + ' total failures'}`)
