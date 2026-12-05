import { useEffect, useMemo, useRef, useState } from 'react'
import { apiFetch } from '../api'
import { categoryColor } from '../constants'
import SettleUpCard from './SettleUpCard'
import { fmtAmt } from '../format'

// The month as an object: a calendar of what each day cost, a year of months
// above it, and what the money went on beside it. Totals come from the same
// rule as everywhere else (settle.contribution on the server), so a month's
// days add up to its Spent figure.

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
  'August', 'September', 'October', 'November', 'December']
const DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

function shiftMonth(ym, by) {
  const [y, m] = ym.split('-').map(Number)
  const d = new Date(y, m - 1 + by, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

function thisMonth() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

// "$1.5k": what a day of a thousand or more prints on a narrow phone, where
// "$1,450" doesn't fit its square. The day's label keeps the exact amount.
// Rounded on whole hundreds: 1.45.toFixed(1) is "1.4" in floating point.
const short = n => {
  const hundreds = Math.round(Math.abs(n) / 100)
  return hundreds >= 100 ? `$${Math.round(hundreds / 10)}k` : `$${hundreds / 10}k`
}
const money = (n, cents = true) => `$${cents ? fmtAmt(Math.abs(n)) : Math.round(Math.abs(n)).toLocaleString('en-US')}`

// OKLCH -> sRGB hex. The scale is designed in OKLCH (even steps in perceived
// lightness), but emitted as RGB so the contrast checker in
// scripts/verify-contrast.mjs can read the painted color.
function oklchHex(L, C, h) {
  const a = C * Math.cos(h * Math.PI / 180), b = C * Math.sin(h * Math.PI / 180)
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
  const lin = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s]
  return '#' + lin.map(x => {
    const v = x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055
    return Math.round(Math.min(1, Math.max(0, v)) * 255).toString(16).padStart(2, '0')
  }).join('')
}

// Two bands with a gap between them, so a day is either light (ink text,
// at least 7.6:1) or dark (white text, at least 4.9:1); a continuous ramp put
// mid-shade days where neither reached 4.5:1. r is 0..1.
function heat(r) {
  if (r <= 0) return null
  if (r < 0.2) {
    const t = r / 0.2
    return { bg: oklchHex(0.93 - 0.19 * t, 0.025 + 0.035 * t, 22), dark: false }
  }
  const t = Math.min(1, (r - 0.2) / 0.8)
  return { bg: oklchHex(0.56 - 0.18 * t, 0.1 + 0.05 * t, 22), dark: true }
}

// One unusually large day (tuition) would turn every other day white. Days
// above the cap are simply darkest, and their amount is printed anyway.
function scaleCap(values) {
  const v = values.filter(x => x > 0).sort((a, b) => a - b)
  if (!v.length) return 1
  const q3 = v[Math.floor(v.length * 0.75)]
  return Math.max(1, Math.min(v[v.length - 1], q3 * 3))
}

// ── Data ──────────────────────────────────────────────────────────────────────

function useFetch(url) {
  const [state, setState] = useState({ url: null, data: null, failed: false })
  const [token, setToken] = useState(0)
  useEffect(() => {
    if (!url) return
    let cancelled = false
    apiFetch(url)
      .then(r => { if (!r.ok) throw new Error(String(r.status)); return r.json() })
      .then(d => { if (!cancelled) setState({ url, token, data: d, failed: false }) })
      .catch(() => { if (!cancelled) setState({ url, token, data: null, failed: true }) })
    return () => { cancelled = true }
  }, [url, token])
  const current = state.url === url && state.token === token
  return { data: current ? state.data : null, loading: Boolean(url) && !current, failed: current && state.failed, retry: () => setToken(t => t + 1) }
}

// ── Main ──────────────────────────────────────────────────────────────────────

// Opens on the month there is to review: the newest one that's over and has
// anything in it (the server's answer), not the one still running, which on
// the 4th is a few card charges and a row of dashed days. The arrows still
// reach this month. If the question fails, this month it is.
export default function DashboardView({ onUpload }) {
  const opening = useFetch('/dashboard/opening-month')
  const start = opening.data?.month || (opening.failed ? thisMonth() : null)
  if (!start) return <div className="cal-page" aria-busy="true" />
  return <MonthView initial={start} onUpload={onUpload} />
}

function MonthView({ initial, onUpload }) {
  const latest = thisMonth()
  const [month, setMonth] = useState(initial > latest ? latest : initial)
  const [focus, setFocus] = useState(null)   // { kind: 'day', day } | { kind: 'category', category } | { kind: 'spending'|'income' }

  const summary = useFetch(`/dashboard?month=${month}`)
  const calendar = useFetch(`/dashboard/calendar?month=${month}`)
  const loading = summary.loading || calendar.loading
  const failed = summary.failed || calendar.failed

  function goTo(next) {
    if (next > latest) return
    setMonth(next)
    setFocus(null)
  }

  // Left/right arrows step months, unless the user is typing somewhere.
  useEffect(() => {
    function onKey(e) {
      if (e.target.closest?.('input, textarea, select, [contenteditable="true"]') || e.metaKey || e.ctrlKey || e.altKey) return
      if (e.key === 'ArrowLeft') { goTo(shiftMonth(month, -1)); e.preventDefault() }
      if (e.key === 'ArrowRight' && month < latest) { goTo(shiftMonth(month, 1)); e.preventDefault() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const [y, m] = month.split('-').map(Number)

  return (
    <div className="cal-page">
      <YearStrip months={calendar.data?.months} current={month} onPick={goTo} loading={calendar.loading}
        onPrev={() => goTo(shiftMonth(month, -1))} onNext={() => goTo(shiftMonth(month, 1))} canNext={month < latest} />

      <div className="cal-layout">
        <main className="cal-main">
          <MonthHeader
            year={y} month={m}
            summary={summary.data?.current_month}
            calendar={calendar.data}
            onJump={goTo} monthValue={month} latest={latest}
            focus={focus} setFocus={setFocus}
            loading={loading}
          />

          {calendar.data?.missing_accounts?.length > 0 && (
            <p className="cal-missing" role="note">
              No {MONTHS[m - 1]} statement yet from {calendar.data.missing_accounts.join(' and ')}, so its
              spending and income aren&rsquo;t counted here.{' '}
              <button type="button" className="cal-inline-link" onClick={onUpload}>Upload it</button>
            </p>
          )}

          {failed ? (
            <div className="cal-error" role="alert">
              <p>This month couldn&rsquo;t be loaded. The server may not be running.</p>
              <button type="button" className="cal-btn" onClick={() => { summary.retry(); calendar.retry() }}>Try again</button>
            </div>
          ) : (
            <Calendar
              year={y} month={m}
              calendar={calendar.data}
              loading={calendar.loading}
              focus={focus} setFocus={setFocus}
            />
          )}

          <Ledger month={month} monthName={MONTHS[m - 1]} focus={focus} setFocus={setFocus}
            recent={summary.data?.recent_transactions} />
        </main>

        <aside className="cal-side" aria-label="This month">
          {summary.data && <Sidebar data={summary.data} focus={focus} setFocus={setFocus} monthName={MONTHS[m - 1]} />}
          <SettleUpCard />
        </aside>
      </div>
    </div>
  )
}

// ── Year strip ────────────────────────────────────────────────────────────────

// Arrows at either end step the month you're viewing by one; the strip slides
// with it (it always shows the 12 months ending at the selected one).
function YearStrip({ months, current, onPick, loading, onPrev, onNext, canNext }) {
  const [cy, cm] = current.split('-').map(Number)
  const prevName = `${MONTHS[(cm + 10) % 12]} ${cm === 1 ? cy - 1 : cy}`
  const nextName = `${MONTHS[cm % 12]} ${cm === 12 ? cy + 1 : cy}`
  return (
    <div className="cal-strip">
      <button type="button" className="cal-strip-arrow" onClick={onPrev}
        aria-label={`Previous month, ${prevName}`} title={`${prevName} (left arrow key)`}>‹</button>
      <YearMonths months={months} current={current} onPick={onPick} loading={loading} />
      <button type="button" className="cal-strip-arrow" onClick={onNext} disabled={!canNext}
        aria-label={canNext ? `Next month, ${nextName}` : 'Already on the latest month'}
        title={canNext ? `${nextName} (right arrow key)` : 'Already on the latest month'}>›</button>
    </div>
  )
}

function YearMonths({ months, current, onPick, loading }) {
  const cap = useMemo(() => scaleCap((months || []).flatMap(mo => Object.values(mo.days))), [months])
  // Where the strip scrolls (narrow screens), keep the selected month in view:
  // it is always the last one, so on a phone it started off-screen.
  const ref = useRef(null)
  useEffect(() => {
    const el = ref.current
    if (el) el.scrollTo({ left: el.scrollWidth, behavior: 'instant' })
  }, [months, current])
  if (loading && !months) return <div className="cal-year cal-year-loading" aria-hidden="true" />
  if (!months) return <div className="cal-year" />
  return (
    <nav className="cal-year" ref={ref} aria-label="12 months ending at the selected month">
      {months.map(mo => {
        const [yy, mm] = mo.month.split('-').map(Number)
        const lead = new Date(yy, mm - 1, 1).getDay()
        const len = new Date(yy, mm, 0).getDate()
        const on = mo.month === current
        return (
          <button key={mo.month} type="button" className={`cal-year-month${on ? ' on' : ''}`}
            aria-current={on ? 'date' : undefined}
            aria-label={`${MONTHS[mm - 1]} ${yy}: ${money(mo.total)} spent`}
            title={on ? `${MONTHS[mm - 1]} ${yy}, showing now` : `Open ${MONTHS[mm - 1]} ${yy}`}
            onClick={() => onPick(mo.month)}>
            <span className="cal-year-head">
              <span>{MONTHS[mm - 1].slice(0, 3)}{mm === 1 ? ` ’${String(yy).slice(2)}` : ''}</span>
              <b>{money(mo.total, false)}</b>
            </span>
            <span className="cal-year-grid" aria-hidden="true">
              {Array.from({ length: lead }, (_, i) => <i key={`l${i}`} className="blank" />)}
              {Array.from({ length: len }, (_, i) => {
                const h = heat(Math.min(1, (mo.days[i + 1] || 0) / cap))
                return <i key={i} style={h ? { background: h.bg } : undefined} />
              })}
            </span>
          </button>
        )
      })}
    </nav>
  )
}

// ── Header ────────────────────────────────────────────────────────────────────

function MonthHeader({ year, month, summary, calendar, onJump, monthValue, latest, focus, setFocus, loading }) {
  const days = calendar?.months?.[11]?.days || {}
  const spentDays = Object.values(days).filter(v => v > 0).length
  const heaviest = Object.entries(days).sort((a, b) => b[1] - a[1])[0]
  const vm = summary?.vs_last_month
  const spent = summary ? -summary.spending : 0
  const more = vm ? -vm.spending_delta : 0

  const figure = (kind, label, value, cls) => (
    <button type="button" className={`cal-figure${focus?.kind === kind ? ' on' : ''}`}
      aria-pressed={focus?.kind === kind}
      onClick={() => setFocus(f => f?.kind === kind ? null : { kind })}>
      <span>{label}</span><b className={cls}>{value}</b>
    </button>
  )

  return (
    <div className="cal-head">
      <div className="cal-head-title">
        <h1 className="cal-month"><span>{MONTHS[month - 1].slice(0, 3)}</span> <small>{year}</small></h1>
        {/* Stepping a month is the arrows beside the year strip; this reaches
            anything older than the strip shows. */}
        <div className="cal-steps">
          <label className="cal-jump">
            <span>Jump to</span>
            <input type="month" value={monthValue} max={latest}
              onChange={e => e.target.value && onJump(e.target.value)} />
          </label>
        </div>
      </div>
      <div className="cal-head-text" aria-live="polite">
        {loading || !summary ? <p className="cal-lede cal-lede-loading">Loading {MONTHS[month - 1]}…</p> : spentDays === 0 ? (
          <p className="cal-lede">Nothing spent in {MONTHS[month - 1]} {year}, or no statement covers it yet.</p>
        ) : (
          <p className="cal-lede">
            <b className="spend">{money(spent)}</b> spent across {spentDays} day{spentDays === 1 ? '' : 's'}
            {vm && Math.abs(more) >= 0.01 && <>, {money(more)} {more > 0 ? 'more' : 'less'} than {vm.label}</>}.
            {heaviest && spentDays > 1 && <> The heaviest day was the {ordinal(+heaviest[0])}, {money(heaviest[1], false)}.</>}
          </p>
        )}
        {summary && (
          <div className="cal-figures">
            {figure('spending', 'Spent', money(spent), 'spend')}
            {figure('income', 'Income', money(summary.income), 'earn')}
            <span className="cal-figure static"><span>Net</span><b>{summary.net < 0 ? '−' : '+'}{money(summary.net)}</b></span>
          </div>
        )}
      </div>
    </div>
  )
}

function ordinal(n) {
  const s = ['th', 'st', 'nd', 'rd'], v = n % 100
  return n + (s[(v - 20) % 10] || s[v] || s[0])
}

// ── Calendar ──────────────────────────────────────────────────────────────────

function Calendar({ year, month, calendar, loading, focus, setFocus }) {
  const lead = new Date(year, month - 1, 1).getDay()
  const len = new Date(year, month, 0).getDate()
  const today = new Date()
  const isCurrent = today.getFullYear() === year && today.getMonth() + 1 === month
  const category = focus?.kind === 'category' ? focus.category : null

  const values = useMemo(() => {
    const out = {}
    if (!calendar) return out
    for (let d = 1; d <= len; d++) {
      out[d] = category
        ? Math.max(0, calendar.days_by_category?.[d]?.[category] || 0)
        : Math.max(0, calendar.months[11].days[d] || 0)
    }
    return out
  }, [calendar, category, len])
  const cap = scaleCap(Object.values(values))

  return (
    <div className={`cal-grid${loading ? ' loading' : ''}`} role="grid" aria-label={`${MONTHS[month - 1]} ${year}, spending per day${category ? `, ${category} only` : ''}`}>
      <div role="row" className="cal-row cal-dow">
        {DOW.map(d => <span key={d} role="columnheader">{d}</span>)}
      </div>
      <div role="row" className="cal-row cal-days">
        {Array.from({ length: lead }, (_, i) => <span key={`b${i}`} className="cal-day blank" aria-hidden="true" />)}
        {Array.from({ length: len }, (_, i) => {
          const day = i + 1
          const v = values[day] || 0
          const h = heat(Math.min(1, v / cap))
          const future = isCurrent && day > today.getDate()
          const selected = focus?.kind === 'day' && focus.day === day
          return (
            <button key={day} type="button" role="gridcell"
              className={`cal-day${h ? ' has' : ''}${h?.dark ? ' dark' : ''}${future ? ' future' : ''}${selected ? ' selected' : ''}`}
              style={h ? { background: h.bg } : undefined}
              aria-selected={selected}
              aria-label={`${MONTHS[month - 1]} ${day}: ${v ? `${money(v)} spent` : 'nothing spent'}${category ? ` on ${category}` : ''}`}
              disabled={loading}
              onClick={() => setFocus(f => f?.kind === 'day' && f.day === day ? null : { kind: 'day', day })}>
              <span className="cal-day-n">{day}</span>
              {v > 0 && (v >= 1000
                ? <span className="cal-day-v"><span className="cal-v-full">{money(v, false)}</span><span className="cal-v-short">{short(v)}</span></span>
                : <span className="cal-day-v">{money(v, false)}</span>)}
            </button>
          )
        })}
      </div>
      {category && (
        <p className="cal-filter-note">
          Showing {category} only. <button type="button" className="cal-inline-link" onClick={() => setFocus(null)}>Show everything</button>
        </p>
      )}
    </div>
  )
}

// ── Transactions under the calendar ──────────────────────────────────────────

function Ledger({ month, monthName, focus, setFocus, recent }) {
  const params = new URLSearchParams({ month })
  if (focus?.kind === 'category') params.set('category', focus.category)
  if (focus?.kind === 'spending' || focus?.kind === 'income') params.set('kind', focus.kind)
  const { data, loading, failed, retry } = useFetch(focus ? `/dashboard/transactions?${params}` : null)

  let rows = recent || []
  let title = 'Latest transactions'
  let note = 'All accounts, newest first'
  if (focus) {
    const all = data?.transactions || []
    if (focus.kind === 'day') {
      const dd = String(focus.day).padStart(2, '0')
      rows = all.filter(t => (t.date || '').slice(3, 5) === dd)
      title = `${monthName} ${focus.day}`
    } else {
      rows = all
      title = focus.kind === 'category' ? `${focus.category} in ${monthName}` : `${focus.kind === 'spending' ? 'Spending' : 'Income'} in ${monthName}`
    }
    note = loading ? 'Loading…' : `${rows.length} transaction${rows.length === 1 ? '' : 's'}`
  }

  return (
    <section className="cal-ledger" aria-live="polite">
      <div className="cal-section-head">
        <h2>{title}</h2>
        <span>{note}</span>
        {focus && <button type="button" className="cal-inline-link" onClick={() => setFocus(null)}>Clear</button>}
      </div>
      {failed ? (
        <p className="cal-empty">These transactions couldn&rsquo;t be loaded. <button type="button" className="cal-inline-link" onClick={retry}>Try again</button></p>
      ) : !loading && rows.length === 0 ? (
        <p className="cal-empty">{focus?.kind === 'day' ? 'Nothing spent that day.' : 'No transactions yet. Upload a statement to see them here.'}</p>
      ) : (
        <div className="cal-table-wrap">
        <table className="cal-table">
          <caption className="sr-only">{title}</caption>
          <thead><tr><th scope="col">Date</th><th scope="col">Merchant</th><th scope="col">Account</th><th scope="col">Category</th><th scope="col" className="num">Amount</th></tr></thead>
          <tbody>
            {rows.map((t, i) => (
              <tr key={i}>
                <td className="muted">{(t.date || '').slice(0, 5)}</td>
                <td>{t.display_name || t.description}</td>
                <td className="muted">{t.account_name || ''}</td>
                <td><span className="cal-cat"><i style={{ background: categoryColor(t.category) }} />{t.category}</span></td>
                <td className={`num ${t.amount > 0 ? 'earn' : ''}`}>{t.amount < 0 ? '−' : '+'}{money(t.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
    </section>
  )
}

// ── Sidebar ───────────────────────────────────────────────────────────────────

function Sidebar({ data, focus, setFocus, monthName }) {
  const { top_categories: cats, category_count, upcoming_recurring: upcoming, lapsed_recurring: lapsed = [], price_changes: changes = [] } = data
  const topAmt = cats[0]?.amount || 1
  return (
    <>
      <section className="cal-side-block">
        <h2>Where it went</h2>
        {cats.length === 0 ? <p className="cal-empty">No spending in {monthName}.</p> : (
          <ul className="cal-cats">
            {cats.map(c => {
              const on = focus?.kind === 'category' && focus.category === c.category
              return (
                <li key={c.category}>
                  <button type="button" className={`cal-cat-row${on ? ' on' : ''}`} aria-pressed={on}
                    aria-label={`${c.category}: ${money(c.amount)}, ${Math.round(c.pct)} percent. Show only ${c.category} on the calendar`}
                    onClick={() => setFocus(f => f?.kind === 'category' && f.category === c.category ? null : { kind: 'category', category: c.category })}>
                    <span>{c.category}</span><b>{money(c.amount)}</b>
                    <span className="cal-cat-bar"><i style={{ width: `${100 * c.amount / topAmt}%`, background: categoryColor(c.category) }} /></span>
                  </button>
                </li>
              )
            })}
          </ul>
        )}
        {category_count > cats.length && <p className="cal-more">and {category_count - cats.length} more</p>}
      </section>

      <section className="cal-side-block">
        <h2>Coming up</h2>
        {upcoming.length === 0 ? <p className="cal-empty">No recurring charges due.</p> : (
          <ul className="cal-list">
            {upcoming.map((r, i) => (
              <li key={i}><span>{r.display_name}<small>{r.days_until === 0 ? 'today' : `in ${r.days_until} day${r.days_until === 1 ? '' : 's'}`}</small></span><b>{money(r.typical_amount)}</b></li>
            ))}
          </ul>
        )}
      </section>

      {changes.length > 0 && (
        <section className="cal-side-block">
          <h2>Price changes</h2>
          <ul className="cal-list">
            {changes.map((p, i) => (
              <li key={i}><span>{p.display_name}<small>since {p.changed_on}, {p.annual_delta >= 0 ? '+' : '−'}{money(p.annual_delta)} a year</small></span><b>{money(p.from)} → {money(p.to)}</b></li>
            ))}
          </ul>
        </section>
      )}

      {lapsed.length > 0 && (
        <section className="cal-side-block">
          <h2>Stopped charging</h2>
          <ul className="cal-list">
            {lapsed.map((r, i) => (
              <li key={i}><span>{r.display_name}<small>last charged {r.days_since_last} days ago</small></span><b className="muted">{money(r.typical_amount)}</b></li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
