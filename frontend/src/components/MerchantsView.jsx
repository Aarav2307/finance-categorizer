import { Fragment, useEffect, useMemo, useState } from 'react'
import { AlertTriangle } from 'lucide-react'
import { apiFetch } from '../api'
import { CATEGORIES, categoryColor } from '../constants'
import { fmtAmt } from '../format'

// Where you spend, regulars first. Each row carries its months of spending in
// the calendar's red, so a habit that's growing or has stopped shows at a
// glance; the trend tag beside it prints the averages it's based on. Tuition, rent and insurance sit apart so they don't dwarf everyday
// merchants; one-time places are a filter away. Click a merchant for its
// month-by-month spending, every transaction, and its category.

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const GROUPS = [
  { key: 'regular', label: 'Regulars', test: m => m.count >= 5 },
  { key: 'occasional', label: 'Occasional', test: m => m.count > 1 && m.count < 5 },
  { key: 'once', label: 'One-time', test: m => m.count === 1 },
  { key: 'all', label: 'All', test: () => true },
]
const SORTS = [
  { key: 'total', label: 'Total', fn: (a, b) => b.total - a.total },
  { key: 'visits', label: 'Visits', fn: (a, b) => b.count - a.count },
  { key: 'recent', label: 'Recent', fn: (a, b) => (b.last_iso || '').localeCompare(a.last_iso || '') },
  { key: 'rising', label: 'Rising', fn: (a, b) => lift(b) - lift(a) },
]
const TREND = { rising: 'rising', stopped: 'stopped', new: 'new' }
const TREND_MIN_MONTHS = 6     // merchants.TREND_MIN_MONTHS

const money = n => `$${fmtAmt(Math.abs(n), 0)}`
const cents = n => `$${fmtAmt(Math.abs(n))}`
const iso = d => (d && d.length === 10 && d[2] === '/' ? `${d.slice(6)}-${d.slice(0, 2)}-${d.slice(3, 5)}` : d || '')
// How much more a month the last 3 months with statements were than the ones
// before (the server's figures); merchants without a trend sort last.
const cap = t => t.charAt(0).toUpperCase() + t.slice(1)
const lift = m => (m.trend_detail ? m.trend_detail.recent - m.trend_detail.before : -1e12)
// What a trend tag means, in numbers (The Printed-Value Rule).
function trendText(m) {
  const d = m.trend_detail
  if (!d) return ''
  if (m.trend === 'rising') return `${money(d.recent)} a month over the last 3 months, up from ${money(d.before)}`
  if (m.trend === 'stopped') return `nothing in the last 3 months, after ${money(d.before)} a month before`
  if (m.trend === 'new') return `first seen in the last 3 months, ${money(d.recent)} a month`
  return ''
}
const monthLabel = ym => MON[+ym.slice(5) - 1]
const monthYear = ym => `${MON[+ym.slice(5) - 1]} ${ym.slice(0, 4)}`

// Same two-band red as the calendar.
function heat(r) {
  if (r <= 0) return 'rgba(25,21,21,0.07)'
  if (r < 0.2) return `oklch(${(0.9 - 0.16 * r / 0.2).toFixed(3)} 0.05 22)`
  const t = Math.min(1, (r - 0.2) / 0.8)
  return `oklch(${(0.6 - 0.22 * t).toFixed(3)} ${(0.1 + 0.05 * t).toFixed(3)} 22)`
}

export default function MerchantsView() {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [token, setToken] = useState(0)
  const [group, setGroup] = useState('regular')
  const [sort, setSort] = useState('total')
  const [category, setCategory] = useState('')
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState(null)
  const [showBills, setShowBills] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    apiFetch('/merchants?sort=total')
      .then(r => { if (!r.ok) throw new Error(); return r.json() })
      .then(d => { if (!cancelled) { setData(d); setFailed(false) } })
      .catch(() => { if (!cancelled) setFailed(true) })
    return () => { cancelled = true }
  }, [token])
  const reload = () => setToken(t => t + 1)

  async function act(url, method, body) {
    setError('')
    const res = await apiFetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
    if (!res.ok) { setError('That couldn’t be saved. Try again.'); return }
    reload()
  }

  const all = useMemo(() => (data?.merchants || []).map(m => ({ ...m, last_iso: iso(m.last_seen) })), [data])
  const everyday = all.filter(m => !m.bill)
  const bills = all.filter(m => m.bill)
  const cats = [...new Set(everyday.flatMap(m => m.categories))].sort()

  if (failed) {
    return (
      <div className="mc-page">
        <h1 className="st-title">Merchants</h1>
        <div className="cal-error" role="alert"><p>Merchants couldn&rsquo;t be loaded. The server may not be running.</p>
          <button type="button" className="cal-btn" onClick={reload}>Try again</button></div>
      </div>
    )
  }
  if (!data) return <div className="mc-page"><h1 className="st-title">Merchants</h1><p className="st-lede muted">Loading…</p></div>
  if (all.length === 0) {
    return <div className="mc-page"><h1 className="st-title">Merchants</h1><p className="st-lede">No spending yet. Upload a statement and the places you spend will show up here.</p></div>
  }

  const q = query.trim().toLowerCase()
  const g = GROUPS.find(x => x.key === group)
  const trendsReady = data.trend_months >= TREND_MIN_MONTHS
  const sorts = SORTS.filter(s => s.key !== 'rising' || trendsReady)
  const sortBy = sorts.find(s => s.key === sort) || sorts[0]
  const rows = everyday
    .filter(g.test)
    .filter(m => !category || m.categories.includes(category))
    .filter(m => !q || m.display_name.toLowerCase().includes(q))
    .sort(sortBy.fn)
  const yearSpend = everyday.reduce((s, m) => s + m.series.reduce((a, b) => a + b, 0), 0)
  const once = everyday.filter(m => m.count === 1)

  return (
    <div className="mc-page">
      <h1 className="st-title">Merchants</h1>
      <p className="st-lede">
        <b>{all.length} places.</b> {money(yearSpend)} of everyday spending since {monthYear(data.months[0])}.
        Tuition, rent and insurance are listed separately below.
        {!trendsReady && ` Rising and stopped habits show once there are ${TREND_MIN_MONTHS} months of statements; there are ${data.trend_months} so far.`}
      </p>

      <div className="mc-tools">
        <label className="sr-only" htmlFor="mc-search">Search merchants</label>
        <input id="mc-search" type="search" placeholder="Search merchants" value={query} onChange={e => setQuery(e.target.value)} />
        <div className="mc-seg" role="group" aria-label="Show">
          {GROUPS.map(x => (
            <button key={x.key} type="button" className={group === x.key ? 'on' : ''} aria-pressed={group === x.key}
              onClick={() => setGroup(x.key)}>{x.label} <span>{everyday.filter(x.test).length}</span></button>
          ))}
        </div>
        <label className="sr-only" htmlFor="mc-cat">Category</label>
        <select id="mc-cat" className="mc-cat" value={category} onChange={e => setCategory(e.target.value)}>
          <option value="">All categories</option>
          {cats.map(c => <option key={c} value={c}>{c}</option>)}
        </select>
        <div className="mc-sorts" role="group" aria-label="Sort by">
          Sort:
          {sorts.map(s => (
            <button key={s.key} type="button" className={sortBy.key === s.key ? 'on' : ''} aria-pressed={sortBy.key === s.key} onClick={() => setSort(s.key)}>{s.label}</button>
          ))}
        </div>
      </div>

      {error && <p className="label-edit-error" role="alert">{error}</p>}

      <div className="cal-table-wrap">
        <table className="cal-table mc-table">
          <caption className="sr-only">Merchants</caption>
          <thead>
            <tr>
              <th scope="col">Merchant</th><th scope="col">Category</th><th scope="col" className="num">Visits</th>
              <th scope="col" className="num">Total</th><th scope="col" className="num">Typical</th>
              <th scope="col" className="mc-strip-th">
                <span className="mc-strip-ends">
                  <span>{monthYear(data.months[0])}</span>
                  <span className="sr-only"> to </span>
                  <span>{monthYear(data.months[data.months.length - 1])}</span>
                </span>
              </th><th scope="col"><span className="sr-only">Trend</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={7} className="muted">No merchant matches.</td></tr>}
            {rows.map(m => (
              <MerchantRow key={m.key} m={m} months={data.months} open={open === m.key}
                onToggle={() => setOpen(o => (o === m.key ? null : m.key))} act={act} />
            ))}
            {group === 'regular' && once.length > 0 && !q && !category && (
              <tr className="mc-fold"><td colSpan={7}>
                <button type="button" className="cal-inline-link" onClick={() => setGroup('once')}>
                  {once.length} one-time places
                </button>, {money(once.reduce((s, m) => s + m.total, 0))} in total
              </td></tr>
            )}
            {bills.length > 0 && !q && (
              <>
                <tr className="mc-fold"><td colSpan={7}>
                  <button type="button" className="cal-inline-link" aria-expanded={showBills} onClick={() => setShowBills(v => !v)}>
                    Bills and school
                  </button>: {bills.slice(0, 3).map(b => `${b.display_name} ${money(b.total)}`).join(' · ')}
                  {bills.length > 3 && ` · and ${bills.length - 3} more`}
                </td></tr>
                {showBills && bills.map(m => (
                  <MerchantRow key={m.key} m={m} months={data.months} open={open === m.key}
                    onToggle={() => setOpen(o => (o === m.key ? null : m.key))} act={act} />
                ))}
              </>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// One square per month, all the same size: the colour carries the amount, so
// the rows keep an even rhythm (bars of every height read as noise). A
// slightly wider gap marks where a new year starts.
function Strip({ series, months }) {
  const max = Math.max(...series, 1)
  const label = series.map((v, i) => `${monthYear(months[i])} ${v ? cents(v) : 'nothing'}`).join(', ')
  return (
    <span className="mc-strip" role="img" aria-label={`By month: ${label}`}>
      {series.map((v, i) => (
        <Fragment key={i}>
          {i > 0 && months[i].endsWith('-01') && <b className="mc-yr" />}
          <i title={`${monthYear(months[i])}: ${v ? cents(v) : 'nothing'}`} style={{ background: heat(v / max) }} />
        </Fragment>
      ))}
    </span>
  )
}

function MerchantRow({ m, months, open, onToggle, act }) {
  const flagged = m.anomalies.filter(a => !a.dismissed)
  return (
    <>
      <tr className={`mc-row${open ? ' open' : ''}`} onClick={onToggle}>
        <td>
          <button type="button" className="mc-name" aria-expanded={open} onClick={e => { e.stopPropagation(); onToggle() }}>
            {m.display_name}
          </button>
          {flagged.length > 0 && <AlertTriangle size={13} className="mc-flag" aria-label={`${flagged.length} unusual charge`} />}
        </td>
        <td className="mc-cats"><i style={{ background: categoryColor(m.categories[0]) }} aria-hidden="true" />{m.categories.join(', ')}</td>
        <td className="num">{m.count}</td>
        <td className="num"><b>{money(m.total)}</b></td>
        <td className="num muted">{cents(m.median)}</td>
        <td><Strip series={m.series} months={months} /></td>
        <td>{m.trend && <span className={`mc-tag ${m.trend}`} title={cap(trendText(m))}>{TREND[m.trend]}<span className="sr-only">: {trendText(m)}</span></span>}</td>
      </tr>
      {open && (
        <tr className="mc-detail"><td colSpan={7}><MerchantDetail m={m} months={months} act={act} /></td></tr>
      )}
    </>
  )
}

function MerchantDetail({ m, months, act }) {
  const [all, setAll] = useState(false)
  const max = Math.max(...m.series, 1)
  const txns = all ? m.transactions : m.transactions.slice(0, 8)
  const category = m.saved_category || m.categories[0]

  return (
    <div className="mc-det">
      <div>
        <h3>{m.display_name}, month by month</h3>
        <p className="mc-det-text">
          {m.categories.join(', ')} · {m.count} visit{m.count === 1 ? '' : 's'} since {m.first_seen}
          {m.accounts.length > 0 && <> · on {m.accounts.join(' and ')}</>}
        </p>
        {m.trend && <p className="mc-det-text">{cap(TREND[m.trend])}: {trendText(m)}.</p>}
        <div className="mc-bars" style={{ gridTemplateColumns: `repeat(${m.series.length}, 1fr)` }}>
          {m.series.map((v, i) => (
            <div key={i}>
              <span>{v ? money(v) : ''}</span>
              <i style={{ height: v ? Math.max(4, 64 * v / max) : 2, background: heat(v / max) }} />
              <span>{monthLabel(months[i])}</span>
            </div>
          ))}
        </div>
        <p className="mc-det-text" style={{ marginTop: '1rem' }}>Category for every {m.display_name} charge</p>
        <span className="ru-select">
          <i style={{ background: categoryColor(category) }} aria-hidden="true" />
          <select value={category} aria-label={`Category for ${m.display_name}`}
            onChange={e => act('/cache', 'PATCH', { key: m.key, category: e.target.value })}>
            {CATEGORIES.map(c => <option key={c} value={c}>{c}</option>)}
          </select>
        </span>
        <p className="mc-hint">{m.saved_category ? 'Your saved answer, the same one as on Rules.' : 'Choosing one saves an answer for this merchant, as on Rules.'}</p>
        {m.anomalies.map(a => (
          <div key={a.key} className={`mc-unusual${a.dismissed ? ' dismissed' : ''}`}>
            <AlertTriangle size={13} aria-hidden="true" />
            <span>{a.date}: <b>{cents(a.amount)}</b>, about {a.times_usual}× the usual {cents(a.usual)}{a.dismissed && ' (dismissed)'}</span>
            <button type="button" className="cal-inline-link"
              onClick={() => (a.dismissed
                ? act(`/merchants/dismiss?key=${encodeURIComponent(a.key)}`, 'DELETE')
                : act('/merchants/dismiss', 'POST', { key: a.key }))}>
              {a.dismissed ? 'Restore' : 'Dismiss'}
            </button>
          </div>
        ))}
      </div>
      <div>
        <h3>Transactions</h3>
        {txns.map((t, i) => (
          <div key={i} className="mc-tx">
            <span className="muted">{t.date}</span>
            <span>{t.account || ''}{t.category !== category && <span className="muted"> · {t.category}</span>}</span>
            <span className="num">−{cents(t.amount)}</span>
          </div>
        ))}
        {m.transactions.length > 8 && (
          <button type="button" className="cal-inline-link mc-more" onClick={() => setAll(v => !v)}>
            {all ? 'Show fewer' : `Show all ${m.transactions.length}`}
          </button>
        )}
      </div>
    </div>
  )
}

