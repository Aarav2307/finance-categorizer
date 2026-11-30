import { Fragment, useEffect, useRef, useState } from 'react'
import { apiFetch } from '../api'
import { CATEGORIES, categoryColor } from '../constants'
import { fmtAmt } from '../format'

// How each transaction gets its category, as the thing you control. The
// steps run in order and the first that decides wins: saved answers, your
// rules, the built-in rules, then the AI. This page shows that order with
// live counts, and lets you change each step's answers in place.

const STEPS = [
  { key: 'saved',   title: 'Saved answers', note: d => `${d.saved.length} merchants you've corrected`, anchor: 'saved' },
  { key: 'rules',   title: 'Your rules',    anchor: 'rules', note: d => {
    const over = d.rules.reduce((n, r) => n + r.overridden, 0)
    const all = d.rules.reduce((n, r) => n + r.matches, 0)
    return over ? `${d.rules.length} rules match ${all}; saved answers win on ${over}` : `${d.rules.length} rule${d.rules.length === 1 ? '' : 's'} you wrote`
  } },
  { key: 'builtin', title: 'Built-in rules', note: d => `${d.builtin_rules} patterns, plus card payments`, anchor: 'builtin' },
  { key: 'ai',      title: 'AI guesses',    note: d => (d.review ? `${d.review} waiting in Review` : 'nothing waiting in Review'), anchor: null },
]

async function send(url, method, body) {
  const res = await apiFetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(typeof err.detail === 'string' ? err.detail : 'That couldn’t be saved. Try again.')
  }
  return res.json()
}

// Scroll within the page without touching the URL: the app keeps the current
// page in the hash (#accuracy), so an in-page link like #saved was read as an
// unknown page and sent you to Month.
function scrollToSection(id, focusId) {
  const el = document.getElementById(id)
  if (!el) return
  const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  // A table row ignores scroll-margin, so centre it rather than leave it under the sticky nav.
  el.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: focusId ? 'center' : 'start' })
  if (focusId) document.getElementById(focusId)?.focus({ preventScroll: true })
}

export default function RulesView({ onOpenReview }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [error, setError] = useState('')
  const [token, setToken] = useState(0)
  const reload = () => setToken(t => t + 1)

  useEffect(() => {
    let cancelled = false
    apiFetch('/rules/overview')
      .then(r => { if (!r.ok) throw new Error(); return r.json() })
      .then(d => { if (!cancelled) { setData(d); setFailed(false) } })
      .catch(() => { if (!cancelled) setFailed(true) })
    return () => { cancelled = true }
  }, [token])

  // Every change re-reads the overview: counts, matches and steps all move together.
  async function act(fn) {
    setError('')
    try { await fn(); reload() } catch (e) { setError(e.message) }
  }

  if (failed) {
    return (
      <div className="ru-page">
        <h1 className="st-title">Rules</h1>
        <div className="cal-error" role="alert">
          <p>Rules couldn&rsquo;t be loaded. The server may not be running.</p>
          <button type="button" className="cal-btn" onClick={reload}>Try again</button>
        </div>
      </div>
    )
  }
  if (!data) return <div className="ru-page"><h1 className="st-title">Rules</h1><p className="st-lede muted">Loading…</p></div>

  return (
    <div className="ru-page">
      <div className="ru-top">
        <div>
          <h1 className="st-title">Rules</h1>
          <p className="st-lede">How each of your <b>{data.total.toLocaleString()} transactions</b> gets its category. The steps run in order; the first that decides wins.</p>
        </div>
        <button type="button" className="st-btn primary ru-new-link" onClick={() => scrollToSection('new-rule', 'new-rule-input')}>+ New rule</button>
      </div>

      <ol className="ru-steps">
        {STEPS.map((s, i) => {
          const n = data.steps[s.key]
          const inner = (
            <>
              <span className="ru-step-k">{i + 1} <b>{s.title}</b></span>
              <span className="ru-step-v">{n.toLocaleString()} <small>transactions</small></span>
              <span className="ru-step-d">{s.note(data)}</span>
              <span className={`ru-step-bar${s.key === 'ai' ? ' ai' : ''}`}><i style={{ width: `${(100 * n / Math.max(1, data.total)).toFixed(1)}%` }} /></span>
            </>
          )
          const go = s.anchor ? () => scrollToSection(s.anchor) : onOpenReview
          const hint = s.anchor ? `Go to ${s.title.toLowerCase()}` : 'Open Review'
          return <li key={s.key}><button type="button" className="ru-step" onClick={go} title={hint}>{inner}</button></li>
        })}
      </ol>

      {error && <p className="label-edit-error ru-error" role="alert">{error}</p>}

      <RulesTable data={data} act={act} />
      <SavedAnswers saved={data.saved} act={act} />

      <section id="builtin" className="ru-section">
        <div className="cal-section-head"><h2>Built-in rules</h2><span>{data.builtin_rules} patterns</span></div>
        <p className="ru-text">
          Common merchants the app already knows (Chipotle is Dining, Uber is Transport) and card payments
          between your own accounts. They run after your rules, so a rule of yours wins when the two disagree.
        </p>
      </section>
    </div>
  )
}

// ── Category picker ───────────────────────────────────────────────────────────

function CategorySelect({ value, onChange, label, disabled }) {
  return (
    <span className="ru-select">
      <i style={{ background: categoryColor(value) }} aria-hidden="true" />
      <select value={value} onChange={e => onChange(e.target.value)} aria-label={label} disabled={disabled}>
        {CATEGORIES.map(c => <option key={c} value={c}>{c}</option>)}
      </select>
    </span>
  )
}

// ── Rules: yours, suggested, new ──────────────────────────────────────────────

function Matches({ m, open, onToggle, id }) {
  return (
    <button type="button" className="ru-matches" aria-expanded={open} aria-controls={id} onClick={onToggle}
      disabled={m.matches === 0}>
      {m.matches} <span aria-hidden="true">{open ? '⌄' : '›'}</span>
    </button>
  )
}

function MatchList({ m, category, id }) {
  return (
    <div className="ru-peek" id={id}>
      {m.overridden > 0 && (
        <p className="ru-peek-note">
          {m.overridden === m.matches
            ? `All ${m.matches} are from merchants with a saved answer, which comes first, so this rule doesn't change them. It catches new descriptions in future uploads.`
            : `${m.overridden} of ${m.matches} are from merchants with a saved answer, which comes first. These are the others:`}
        </p>
      )}
      {m.sample.map((t, i) => (
        <div key={i} className="ru-peek-row">
          <span className="muted">{t.date}</span>
          <span>{t.name}{category && t.category !== category && m.overridden < m.matches &&
            <span className="ru-change"> now {t.category}, would become {category}</span>}</span>
          <span className="num">{t.amount < 0 ? '−' : '+'}${fmtAmt(Math.abs(t.amount))}</span>
        </div>
      ))}
      {m.matches - m.overridden > m.sample.length && <p className="ru-peek-more">and {m.matches - m.overridden - m.sample.length} more</p>}
    </div>
  )
}

function RulesTable({ data, act }) {
  const [open, setOpen] = useState(null)
  const toggle = k => setOpen(o => (o === k ? null : k))
  const [showAll, setShowAll] = useState(false)
  const suggestions = showAll ? data.suggestions : data.suggestions.slice(0, 4)
  const total = data.rules.reduce((s, r) => s + r.matches, 0)

  return (
    <section id="rules" className="ru-section">
      <div className="cal-section-head">
        <h2>Your rules</h2>
        <span>{data.rules.length} rule{data.rules.length === 1 ? '' : 's'} · match {total} transaction{total === 1 ? '' : 's'}</span>
      </div>
      <div className="cal-table-wrap">
        <table className="cal-table ru-table">
          <caption className="sr-only">Your rules, suggested rules, and a new rule</caption>
          <thead>
            <tr><th scope="col">When the description contains</th><th scope="col">File it as</th><th scope="col" className="num">Matches</th><th scope="col"><span className="sr-only">Actions</span></th></tr>
          </thead>
          <tbody>
            {data.rules.length === 0 && (
              <tr><td colSpan={4} className="muted">No rules yet. Add one below, or start from a suggestion.</td></tr>
            )}
            {data.rules.map(r => {
              const k = `r:${r.pattern}`
              return (
                <Fragment key={k}>
                  <tr>
                    <td><code className="ru-pattern">{r.pattern}</code></td>
                    <td><CategorySelect value={r.category} label={`Category for rule ${r.pattern}`}
                      onChange={c => act(() => send('/rules', 'PATCH', { pattern: r.pattern, category: c }))} /></td>
                    <td className="num"><Matches m={r} open={open === k} onToggle={() => toggle(k)} id={`m-${k}`} /></td>
                    <td className="num"><button type="button" className="cal-inline-link ru-quiet"
                      onClick={() => act(() => send(`/rules?pattern=${encodeURIComponent(r.pattern)}`, 'DELETE'))}>Remove</button></td>
                  </tr>
                  {open === k && <tr className="ru-detail"><td colSpan={4}><MatchList m={r} category={r.category} id={`m-${k}`} /></td></tr>}
                </Fragment>
              )
            })}

            {data.suggestions.length > 0 && (
              <tr className="ru-group"><td colSpan={4}>Suggested from your corrections</td></tr>
            )}
            {suggestions.map(s => (
              <SuggestionRow key={s.pattern} s={s} open={open === `s:${s.pattern}`} onToggle={() => toggle(`s:${s.pattern}`)} act={act} />
            ))}
            {data.suggestions.length > 4 && (
              <tr><td colSpan={4} className="ru-more">
                <button type="button" className="cal-inline-link" onClick={() => setShowAll(v => !v)}>
                  {showAll ? 'Show fewer' : `Show ${data.suggestions.length - 4} more suggestions`}
                </button>
              </td></tr>
            )}

            <NewRuleRows act={act} />
          </tbody>
        </table>
      </div>
    </section>
  )
}

function SuggestionRow({ s, open, onToggle, act }) {
  const [category, setCategory] = useState(s.category)
  const k = `s:${s.pattern}`
  return (
    <>
      <tr className="ru-suggest">
        <td><code className="ru-pattern suggest">{s.pattern}</code></td>
        <td><CategorySelect value={category} onChange={setCategory} label={`Category for suggested rule ${s.pattern}`} /></td>
        <td className="num"><Matches m={s} open={open} onToggle={onToggle} id={`m-${k}`} /></td>
        <td className="num"><button type="button" className="st-btn ru-sm" onClick={() => act(() => send('/rules', 'POST', { pattern: s.pattern, category }))}>Add rule</button></td>
      </tr>
      {open && <tr className="ru-detail"><td colSpan={4}><MatchList m={s} category={category} id={`m-${k}`} /></td></tr>}
    </>
  )
}

function NewRuleRows({ act }) {
  const [pattern, setPattern] = useState('')
  const [category, setCategory] = useState('Other')
  const [preview, setPreview] = useState(null)   // { for, m }
  const timer = useRef(null)

  // A short pause after typing, then ask what the rule would catch. Writes nothing.
  useEffect(() => {
    clearTimeout(timer.current)
    const p = pattern.trim()
    if (p.length < 2) return
    timer.current = setTimeout(() => {
      send('/rules/preview', 'POST', { pattern: p, category })
        .then(m => setPreview({ for: `${p}|${category}`, m }))
        .catch(() => {})
    }, 250)
    return () => clearTimeout(timer.current)
  }, [pattern, category])

  const p = pattern.trim()
  const current = p.length >= 2 && preview?.for === `${p}|${category}` ? preview.m : null

  async function save() {
    await act(() => send('/rules', 'POST', { pattern: p, category }))
    setPattern(''); setPreview(null)
  }

  return (
    <>
      <tr className="ru-group" id="new-rule"><td colSpan={4}>New rule</td></tr>
      <tr className="ru-new">
        <td>
          <label className="sr-only" htmlFor="new-rule-input">Text the description contains</label>
          <input id="new-rule-input" className="ru-input" value={pattern} placeholder="e.g. VENMO" maxLength={60}
            onChange={e => setPattern(e.target.value.toUpperCase())}
            onKeyDown={e => { if (e.key === 'Enter' && p.length >= 2) save() }} />
        </td>
        <td><CategorySelect value={category} onChange={setCategory} label="Category for the new rule" /></td>
        <td className="num ru-preview-count" aria-live="polite">
          {p.length < 2 ? <span className="muted">type to preview</span> : current ? `${current.matches} match${current.matches === 1 ? '' : 'es'}` : '…'}
        </td>
        <td className="num"><button type="button" className="st-btn primary ru-sm" disabled={p.length < 2} onClick={save}>Save rule</button></td>
      </tr>
      {current && current.matches > 0 && (
        <tr className="ru-detail"><td colSpan={4}><MatchList m={current} category={category} id="m-new" /></td></tr>
      )}
      {current && current.matches === 0 && (
        <tr className="ru-detail"><td colSpan={4} className="muted ru-none">Nothing in your statements contains &ldquo;{p}&rdquo; yet. The rule would still apply to future uploads.</td></tr>
      )}
    </>
  )
}

// ── Saved answers ─────────────────────────────────────────────────────────────

function SavedAnswers({ saved, act }) {
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState('used')
  const [limit, setLimit] = useState(15)
  const [confirm, setConfirm] = useState(null)

  const q = query.trim().toLowerCase()
  const rows = saved
    .filter(s => !q || s.name.toLowerCase().includes(q) || s.category.toLowerCase().includes(q))
    .sort((a, b) => (sort === 'az' ? a.name.localeCompare(b.name) : b.transactions - a.transactions))

  return (
    <section id="saved" className="ru-section">
      <div className="cal-section-head">
        <h2>Saved answers</h2><span>{saved.length} merchants</span>
      </div>
      <p className="ru-text">One answer per merchant, saved each time you correct a category. Change one and every transaction from that merchant follows it.</p>
      <div className="st-tools">
        <label className="sr-only" htmlFor="saved-search">Search saved answers</label>
        <input id="saved-search" type="search" placeholder="Search merchants or categories" value={query} onChange={e => setQuery(e.target.value)} />
        {[['used', 'Most used'], ['az', 'A–Z']].map(([k, l]) => (
          <button key={k} type="button" className={`st-chip${sort === k ? ' on' : ''}`} aria-pressed={sort === k} onClick={() => setSort(k)}>{l}</button>
        ))}
      </div>
      {rows.length === 0 ? <p className="cal-empty">No saved answer matches &ldquo;{query}&rdquo;.</p> : (
        <div className="cal-table-wrap">
          <table className="cal-table ru-table">
            <caption className="sr-only">Saved answers</caption>
            <thead><tr><th scope="col">Merchant</th><th scope="col">Category</th><th scope="col" className="num">Transactions</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>
              {rows.slice(0, limit).map(s => (
                <tr key={s.key}>
                  <td>{s.name}</td>
                  <td><CategorySelect value={s.category} label={`Category for ${s.name}`}
                    onChange={c => act(() => send('/cache', 'PATCH', { key: s.key, category: c }))} /></td>
                  <td className="num">{s.transactions}</td>
                  <td className="num">
                    {confirm === s.key ? (
                      <span className="ru-confirm">
                        Forget? <button type="button" className="cal-inline-link" onClick={() => { setConfirm(null); act(() => send(`/cache?key=${encodeURIComponent(s.key)}`, 'DELETE')) }}>Yes</button>{' '}
                        <button type="button" className="cal-inline-link ru-quiet" onClick={() => setConfirm(null)}>No</button>
                      </span>
                    ) : (
                      <button type="button" className="cal-inline-link ru-quiet" onClick={() => setConfirm(s.key)}
                        title="The merchant goes back to your rules, the built-in rules, or the AI">Forget</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > limit && (
        <p className="ru-more"><button type="button" className="cal-inline-link" onClick={() => setLimit(l => l + 30)}>Show more ({rows.length - limit} left)</button></p>
      )}
    </section>
  )
}
