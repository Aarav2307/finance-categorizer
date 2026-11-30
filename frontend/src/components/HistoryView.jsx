import { useEffect, useMemo, useRef, useState } from 'react'
import { apiFetch } from '../api'
import { fmtAmt } from '../format'

// Statements as coverage: accounts × months, so "what do I have, and what's
// missing?" is answered at a glance instead of by reading 40 rows. The list
// below keeps search, sorting and every statement one click away.

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const FULL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

const monthName = ym => `${FULL[+ym.slice(5) - 1]} ${ym.slice(0, 4)}`
const money = n => `$${fmtAmt(Math.abs(n), 0)}`
const shortDate = iso => iso ? `${MON[+iso.slice(5, 7) - 1]} ${+iso.slice(8, 10)}` : ''
const displayAccount = n => (n === 'AMEX' ? 'Amex' : n)

// Same two-band red as the calendar: light cells take ink text, dark cells
// white text, nothing in the band between where neither reads.
function shade(r) {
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

export default function HistoryView({ onView, onDelete, onViewCombined, onRenameLabel, onUploadFor }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [reload, setReload] = useState(0)
  const [selected, setSelected] = useState(null)      // { account, month }

  useEffect(() => {
    let cancelled = false
    apiFetch('/statements/coverage')
      .then(r => { if (!r.ok) throw new Error(String(r.status)); return r.json() })
      .then(d => { if (!cancelled) { setData(d); setFailed(false) } })
      .catch(() => { if (!cancelled) setFailed(true) })
    return () => { cancelled = true }
  }, [reload])
  const refresh = () => setReload(n => n + 1)

  if (failed) {
    return (
      <div className="st-page">
        <h1 className="st-title">Statements</h1>
        <div className="cal-error" role="alert">
          <p>Statements couldn&rsquo;t be loaded. The server may not be running.</p>
          <button type="button" className="cal-btn" onClick={refresh}>Try again</button>
        </div>
      </div>
    )
  }
  if (!data) return <div className="st-page"><h1 className="st-title">Statements</h1><p className="st-lede muted">Loading…</p></div>
  if (data.statement_count === 0) {
    return (
      <div className="st-page">
        <h1 className="st-title">Statements</h1>
        <p className="st-lede">No statements yet. Upload one and it will appear here, on a grid of every account and month.</p>
        <button type="button" className="cal-btn" onClick={() => onUploadFor(null)}>Upload a statement</button>
      </div>
    )
  }

  const cell = selected && data.accounts.find(a => a.name === selected.account)?.cells.find(c => c.month === selected.month)
  const account = selected && data.accounts.find(a => a.name === selected.account)

  return (
    <div className="st-page">
      <h1 className="st-title">Statements</h1>
      <p className="st-lede">
        <b>{data.statement_count} statements</b> across {data.accounts.length} accounts, {monthName(data.months[0])} to {monthName(data.months[data.months.length - 1])}.
        {data.missing > 0 && <> <span className="st-warn">{data.missing} month{data.missing === 1 ? '' : 's'} missing</span>.</>}
        {data.missing === 0 && <> Nothing missing.</>}
      </p>

      <CoverageGrid data={data} selected={selected} onSelect={setSelected} onAccountChanged={refresh} />

      <div className="st-below">
        <StatementList data={data} onView={onView} onViewCombined={onViewCombined}
          onSelect={(account, month) => setSelected({ account, month })} />
        <aside className="st-detail" aria-live="polite">
          {cell ? (
            <CellDetail key={`${selected.account}|${selected.month}`} account={account} cell={cell}
              onView={onView} onDelete={async id => { await onDelete(id); setSelected(null); refresh() }}
              onRename={async (id, label) => { await onRenameLabel(id, label); refresh() }}
              onUploadFor={onUploadFor} onChanged={refresh} />
          ) : (
            <>
              <div className="cal-section-head"><h2>Select a month</h2></div>
              <p className="cal-empty">Click any cell to see that statement, or what&rsquo;s missing and how to add it.</p>
            </>
          )}
        </aside>
      </div>
    </div>
  )
}

// ── Grid ──────────────────────────────────────────────────────────────────────

function CoverageGrid({ data, selected, onSelect, onAccountChanged }) {
  // Narrow screens scroll the grid sideways; start at the newest months.
  const wrap = useRef(null)
  useEffect(() => { wrap.current?.scrollTo({ left: wrap.current.scrollWidth, behavior: 'instant' }) }, [data])
  const maxShade = useMemo(() => {
    const v = data.accounts.flatMap(a => a.cells.flatMap(c => c.statements.map(s => s.shade))).filter(x => x > 0).sort((a, b) => a - b)
    return v.length ? Math.max(1, Math.min(v[v.length - 1], v[Math.floor(v.length * 0.75)] * 3)) : 1
  }, [data])

  const years = []
  data.months.forEach(ym => {
    const y = ym.slice(0, 4)
    if (!years.length || years[years.length - 1].y !== y) years.push({ y, n: 0 })
    years[years.length - 1].n++
  })

  return (
    <div className="st-grid-wrap" ref={wrap}>
      <table className="st-grid">
        <caption className="sr-only">Statements by account and month</caption>
        <thead>
          <tr>
            <td />
            {years.map(({ y, n }) => <th key={y} colSpan={n} scope="colgroup" className="st-year">{y}</th>)}
          </tr>
          <tr>
            <td />
            {data.months.map(ym => <th key={ym} scope="col" className="st-mon">{MON[+ym.slice(5) - 1]}</th>)}
          </tr>
        </thead>
        <tbody>
          {data.accounts.map(a => (
            <tr key={a.name}>
              <th scope="row" className="st-acct">
                <b>{displayAccount(a.name)}</b>
                <small>{a.type === 'credit_card' ? 'Credit card' : a.type === 'bank' ? 'Bank account' : 'Account'}{!a.in_use && ' · not in use'}</small>
                {a.in_use && a.last && a.cells.filter(c => c.month > a.last && c.kind === 'missing').length >= 3 && (
                  <StillOpen account={a} onChanged={onAccountChanged} />
                )}
              </th>
              {a.cells.map(c => {
                const sel = selected?.account === a.name && selected?.month === c.month
                return <td key={c.month}><Cell account={a} cell={c} sel={sel} maxShade={maxShade} onSelect={() => onSelect({ account: a.name, month: c.month })} /></td>
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="st-legend" aria-hidden="true">
        <span><i className="lg-stmt" />Statement, darker = more spent (tuition left out)</span>
        <span><i className="lg-empty" />Uploaded, no activity</span>
        <span><i className="lg-missing" />Missing</span>
        <span><i className="lg-due" />Not out yet</span>
        <span><i className="lg-none" />No statement issued</span>
      </div>
    </div>
  )
}

function Cell({ account, cell, sel, maxShade, onSelect }) {
  const name = `${displayAccount(account.name)}, ${monthName(cell.month)}`
  const base = `st-cell${sel ? ' sel' : ''}`
  if (cell.kind === 'before' || cell.kind === 'closed') {
    return <span className={`st-cell blank${cell.kind === 'closed' ? ' closed' : ''}`} title={cell.kind === 'closed' ? `${name}: account not in use` : undefined} />
  }
  if (cell.kind === 'statement') {
    const count = cell.statements.reduce((s, x) => s + x.count, 0)
    const spent = cell.statements.reduce((s, x) => s + x.spending, 0)
    const h = shade(cell.statements.reduce((s, x) => s + x.shade, 0) / maxShade) || { bg: 'var(--bg-surface)', dark: false }
    return (
      <button type="button" className={`${base}${h.dark ? ' dark' : ''}`} style={{ background: h.bg }} aria-pressed={sel}
        aria-label={`${name}: ${count} transactions, ${money(spent)} spent`} onClick={onSelect}>
        <span className="n">{count}</span><span className="s">{money(spent)}</span>
      </button>
    )
  }
  const label = { empty: 'quiet', missing: '+ Upload', due: 'Not out yet', none_issued: 'none' }[cell.kind]
  const aria = {
    empty: `${name}: uploaded, no activity`, missing: `${name}: missing. Upload it`,
    due: `${name}: not issued yet`, none_issued: `${name}: no statement was issued`,
  }[cell.kind]
  return (
    <button type="button" className={`${base} ${cell.kind}`} aria-pressed={sel} aria-label={aria} onClick={onSelect}>
      {cell.kind === 'empty' ? <><span className="n">0</span><span className="s">{label}</span></> : <span className="c">{label}</span>}
    </button>
  )
}

function StillOpen({ account, onChanged }) {
  const [busy, setBusy] = useState(false)
  async function notInUse() {
    setBusy(true)
    try {
      await apiFetch('/accounts/in-use', { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: account.name, in_use: false }) })
      onChanged()
    } finally { setBusy(false) }
  }
  return (
    <span className="st-ask">
      No statement since {FULL[+account.last.slice(5) - 1]}.{' '}
      <button type="button" className="cal-inline-link" onClick={notInUse} disabled={busy}>Not in use any more?</button>
    </span>
  )
}

// ── Detail panel ─────────────────────────────────────────────────────────────

function CellDetail({ account, cell, onView, onDelete, onRename, onUploadFor, onChanged }) {
  const title = `${displayAccount(account.name)}, ${monthName(cell.month)}`
  const [error, setError] = useState('')

  async function setNoneIssued(none) {
    setError('')
    const r = await apiFetch('/accounts/no-statement', { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: account.name, month: cell.month, none_issued: none }) })
    if (!r.ok) { setError('That couldn’t be saved. Try again.'); return }
    onChanged()
  }

  if (cell.kind === 'missing' || cell.kind === 'due' || cell.kind === 'none_issued') {
    return (
      <>
        <div className="cal-section-head"><h2>{title}</h2></div>
        <p className="st-detail-text">
          {cell.kind === 'missing' && <>No statement for this month yet, so its transactions aren&rsquo;t in your totals.</>}
          {cell.kind === 'due' && <>This month&rsquo;s statement is issued after the month ends.</>}
          {cell.kind === 'none_issued' && <>You marked this month as having no statement, so it isn&rsquo;t counted as missing.</>}
        </p>
        <div className="st-actions">
          {cell.kind !== 'none_issued' && <button type="button" className="st-btn primary" onClick={() => onUploadFor(account.name, account.type, cell.month)}>Upload {monthName(cell.month)}</button>}
          {cell.kind === 'missing' && <button type="button" className="st-btn" onClick={() => setNoneIssued(true)}>The bank issued none</button>}
          {cell.kind === 'none_issued' && <button type="button" className="st-btn" onClick={() => setNoneIssued(false)}>Undo: expect a statement</button>}
        </div>
        {cell.kind === 'missing' && <p className="st-hint">A card with a zero balance often gets no statement that month.</p>}
        {error && <p className="label-edit-error" role="alert">{error}</p>}
      </>
    )
  }

  return (
    <>
      <div className="cal-section-head"><h2>{title}</h2></div>
      {cell.statements.map(s => (
        <StatementDetail key={s.id} s={s} onView={onView} onDelete={onDelete} onRename={onRename} />
      ))}
    </>
  )
}

function StatementDetail({ s, onView, onDelete, onRename }) {
  const [mode, setMode] = useState(null)   // 'rename' | 'delete'
  const [value, setValue] = useState(s.label)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function run(fn) {
    setBusy(true); setError('')
    try { await fn() } catch (e) { setError(e.message || 'That didn’t work. Try again.') } finally { setBusy(false) }
  }

  return (
    <div className="st-stmt">
      <dl className="st-dl">
        <dt>Statement</dt><dd>{s.label}</dd>
        <dt>Period</dt><dd>{s.start ? `${shortDate(s.start)} – ${shortDate(s.end)}, ${s.end.slice(0, 4)}` : 'No activity'}</dd>
        <dt>Transactions</dt><dd>{s.count}</dd>
        {!s.empty && <><dt>Spent</dt><dd className="spend">{money(s.spending)}</dd></>}
        {s.income > 0 && <><dt>Income</dt><dd className="earn">{money(s.income)}</dd></>}
        {s.uploaded_at && <><dt>Uploaded</dt><dd>{new Date(s.uploaded_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</dd></>}
      </dl>
      {mode === 'rename' ? (
        <div className="st-rename">
          <label className="sr-only" htmlFor={`rn-${s.id}`}>New name</label>
          <input id={`rn-${s.id}`} value={value} maxLength={50} autoFocus onChange={e => setValue(e.target.value)}
            onKeyDown={e => { if (e.key === 'Escape') setMode(null); if (e.key === 'Enter' && value.trim()) run(async () => { await onRename(s.id, value.trim()); setMode(null) }) }} />
          <button type="button" className="st-btn primary" disabled={busy || !value.trim()} onClick={() => run(async () => { await onRename(s.id, value.trim()); setMode(null) })}>{busy ? 'Saving…' : 'Save'}</button>
          <button type="button" className="st-btn" onClick={() => setMode(null)}>Cancel</button>
        </div>
      ) : mode === 'delete' ? (
        <div className="st-actions">
          <span className="st-confirm">Delete this statement? A backup is kept.</span>
          <button type="button" className="st-btn danger-solid" disabled={busy} onClick={() => run(() => onDelete(s.id))}>{busy ? 'Deleting…' : 'Delete'}</button>
          <button type="button" className="st-btn" onClick={() => setMode(null)}>Cancel</button>
        </div>
      ) : (
        <div className="st-actions">
          <button type="button" className="st-btn primary" onClick={() => onView(s.id)}>Open statement</button>
          <button type="button" className="st-btn" onClick={() => setMode('rename')}>Rename</button>
          <button type="button" className="st-btn danger" onClick={() => setMode('delete')}>Delete…</button>
        </div>
      )}
      {error && <p className="label-edit-error" role="alert">{error}</p>}
    </div>
  )
}

// ── List ──────────────────────────────────────────────────────────────────────

function StatementList({ data, onView, onViewCombined, onSelect }) {
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState('newest')

  const all = useMemo(() => data.accounts.flatMap(a => a.cells.flatMap(c =>
    c.statements.map(s => ({ ...s, account: a.name, month: c.month })))), [data])

  const q = query.trim().toLowerCase()
  const rows = all
    .filter(s => !q || `${s.label} ${displayAccount(s.account)} ${monthName(s.month)}`.toLowerCase().includes(q))
    .sort((a, b) => sort === 'largest' ? b.spending - a.spending
      : sort === 'account' ? (a.account + b.month).localeCompare(b.account + a.month)
        : (b.month + a.account).localeCompare(a.month + b.account))

  const years = [...new Set(all.map(s => s.month.slice(0, 4)))].sort().reverse()

  return (
    <section>
      <div className="cal-section-head">
        <h2>All statements</h2><span>{rows.length === all.length ? `${all.length}` : `${rows.length} of ${all.length}`}</span>
        <span className="st-years">
          {years.map(y => (
            <button key={y} type="button" className="cal-inline-link"
              onClick={() => onViewCombined(all.filter(s => s.month.startsWith(y)).map(s => s.id), y)}>
              Open all of {y}
            </button>
          ))}
        </span>
      </div>
      <div className="st-tools">
        <label className="sr-only" htmlFor="st-search">Search statements</label>
        <input id="st-search" type="search" placeholder="Search, e.g. “Chase” or “March”" value={query} onChange={e => setQuery(e.target.value)} />
        {[['newest', 'Newest first'], ['account', 'By account'], ['largest', 'Largest']].map(([k, l]) => (
          <button key={k} type="button" className={`st-chip${sort === k ? ' on' : ''}`} aria-pressed={sort === k} onClick={() => setSort(k)}>{l}</button>
        ))}
      </div>
      {rows.length === 0 ? <p className="cal-empty">No statement matches &ldquo;{query}&rdquo;.</p> : (
        <div className="cal-table-wrap">
          <table className="cal-table st-list">
            <caption className="sr-only">All statements</caption>
            <thead><tr><th scope="col">Period</th><th scope="col">Account</th><th scope="col">Statement</th><th scope="col" className="num">Transactions</th><th scope="col" className="num">Spent</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>
              {rows.map(s => (
                <tr key={s.id} onClick={() => onSelect(s.account, s.month)}>
                  <td>{s.start ? `${shortDate(s.start)} – ${shortDate(s.end)}` : monthName(s.month)}</td>
                  <td className="muted">{displayAccount(s.account)}</td>
                  <td>{s.label}</td>
                  <td className="num">{s.empty ? <span className="muted">none</span> : s.count}</td>
                  <td className="num">{s.empty ? '' : money(s.spending)}</td>
                  <td className="num"><button type="button" className="cal-inline-link" onClick={e => { e.stopPropagation(); onView(s.id) }}>Open</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
