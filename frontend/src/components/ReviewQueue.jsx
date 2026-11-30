import { useCallback, useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { apiFetch } from '../api'
import { CATEGORIES, categoryColor } from '../constants'
import { fmtMoney } from '../format'

// The AI's guesses nobody has confirmed, one merchant at a time. A decision
// applies to the merchant everywhere, now and on future statements, so the
// page is built for getting through the queue: the guess is pre-selected,
// the categories you usually move it to are one key away, and every decision
// can be undone from the toast.

async function send(url, body) {
  const res = await apiFetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(typeof err.detail === 'string' ? err.detail : 'That couldn’t be saved. Try again.')
  }
  return res.json()
}

const shortDate = d => {
  // "10/05/2026" or "2026-10-05T…" → "Oct 5"
  const m = /^(\d{2})\/(\d{2})/.exec(d) || /^\d{4}-(\d{2})-(\d{2})/.exec(d)
  if (!m) return d
  return new Date(2000, Number(m[1]) - 1, Number(m[2])).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

const isField = el => el && (el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.tagName === 'TEXTAREA' || el.isContentEditable)

function Chip({ category, on, hotkey, onClick }) {
  return (
    <button type="button" className={`rv-chip${on ? ' on' : ''}`} aria-pressed={on} onClick={onClick}>
      <i style={{ background: categoryColor(category) }} aria-hidden="true" />
      {category}
      {hotkey && <kbd aria-hidden="true">{hotkey}</kbd>}
    </button>
  )
}

function CategorySelect({ value, onChange, label, placeholder }) {
  return (
    <span className="ru-select rv-other">
      <i style={{ background: value ? categoryColor(value) : 'transparent' }} aria-hidden="true" />
      <select value={value || ''} onChange={e => onChange(e.target.value)} aria-label={label}>
        {placeholder && <option value="" disabled>{placeholder}</option>}
        {CATEGORIES.map(c => <option key={c}>{c}</option>)}
      </select>
    </span>
  )
}

const SHOWN = 10

function Item({ g, picked, onPick, onConfirm, focused, onFocus, open, onToggle, busy, itemRef }) {
  const [all, setAll] = useState(false)
  const choice = picked ?? g.category
  const quick = [g.category, ...g.alternatives]
  const other = quick.includes(choice) ? '' : choice
  const changed = choice !== g.category
  // Descriptors only when they differ between rows; otherwise they'd repeat the one above.
  const varied = new Set(g.transactions.map(t => t.description)).size > 1
  return (
    <li
      ref={itemRef}
      className={`rv-item${focused ? ' focus' : ''}`}
      tabIndex={focused ? 0 : -1}
      onFocus={onFocus}
      aria-label={`${g.name}, guessed ${g.category}`}
    >
      <div className="rv-head">
        <button type="button" className="rv-name" aria-expanded={open} onClick={onToggle}>
          <span className="rv-caret" aria-hidden="true">{open ? '▾' : '▸'}</span>{g.name}
        </button>
        {g.name.toUpperCase() !== g.description.toUpperCase() && <div className="rv-raw" title={g.description}>{g.description}</div>}
      </div>
      <div className="rv-meta">
        {g.count} {g.count === 1 ? 'transaction' : 'transactions'} · <b className={g.total < 0 ? 'spend' : ''}>{fmtMoney(g.total, { signed: true })}</b>
        {g.last_seen && <> · {shortDate(g.last_seen)}</>}
        {g.accounts.length > 0 && <> · {g.accounts.join(', ')}</>}
      </div>
      <div className="rv-pick">
        <span className="rv-lbl">AI guessed</span>
        <Chip category={g.category} on={choice === g.category} hotkey={focused ? '1' : null} onClick={() => onPick(g.category)} />
        <span className="rv-or">or</span>
        {g.alternatives.map((c, i) => (
          <Chip key={c} category={c} on={choice === c} hotkey={focused ? String(i + 2) : null} onClick={() => onPick(c)} />
        ))}
        <CategorySelect value={other} onChange={onPick} label={`Another category for ${g.name}`} placeholder="Other…" />
        <button type="button" className="st-btn primary rv-confirm" disabled={busy} onClick={() => onConfirm(choice)}>
          {busy ? 'Saving…' : changed ? `Save as ${choice}` : 'Confirm'}
        </button>
      </div>
      {open && (
        <div className="rv-txns">
          {(all ? g.transactions : g.transactions.slice(0, SHOWN)).map((t, i) => (
            <div key={i} className="rv-txn">
              <span>{t.date}</span>
              <span className="rv-txn-raw">{[t.account, varied && t.description].filter(Boolean).join(' · ')}</span>
              <span className={t.amount < 0 ? 'spend' : ''}>{fmtMoney(t.amount, { signed: true })}</span>
            </div>
          ))}
          {g.transactions.length > SHOWN && (
            <button type="button" className="cal-inline-link rv-more" onClick={() => setAll(a => !a)}>
              {all ? 'Show fewer' : `Show all ${g.transactions.length}`}
            </button>
          )}
        </div>
      )}
    </li>
  )
}

export default function ReviewQueue({ onResolved }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [error, setError] = useState('')
  const [picked, setPicked] = useState({})
  const [open, setOpen] = useState({})
  const [focus, setFocus] = useState(0)
  const [busy, setBusy] = useState(null)
  const [toast, setToast] = useState(null)       // { text, undo: {previous, logged_at} }
  const [changing, setChanging] = useState(null) // key of a recent decision being changed
  const itemRefs = useRef([])
  const toastTimer = useRef(null)
  const reduce = useReducedMotion()

  const load = useCallback(() => apiFetch('/review-queue')
    .then(r => { if (!r.ok) throw new Error(); return r.json() })
    .then(d => { setData(d); setFailed(false); onResolved?.(d.count) })
    .catch(() => setFailed(true)), [onResolved])

  useEffect(() => { load() }, [load])
  useEffect(() => () => clearTimeout(toastTimer.current), [])

  const pending = data?.pending ?? []
  const focusIdx = Math.min(focus, Math.max(pending.length - 1, 0))

  function showToast(text, undo) {
    clearTimeout(toastTimer.current)
    setToast({ text, undo })
    toastTimer.current = setTimeout(() => setToast(null), 8000)
  }

  async function run(key, fn) {
    setError('')
    setBusy(key)
    try { await fn(); await load() } catch (e) { setError(e.message) } finally { setBusy(null) }
  }

  // Confirming says the AI was right; changing says it was wrong and is
  // logged as a correction. Different endpoints for that reason.
  const resolve = (g, category) => run(g.key, async () => {
    const changed = category !== g.category
    const r = changed
      ? await send('/correct', { description: g.description, category, predicted_category: g.category,
                                 predicted_source: 'llm', predicted_confidence: g.confidence ?? null })
      : await send('/review', { description: g.description, category })
    setPicked(p => { const n = { ...p }; delete n[g.key]; return n })
    showToast(changed ? `${g.name} saved as ${category}` : `${g.name} confirmed as ${category}`,
              { previous: { [r.key]: r.previous ?? null }, logged_at: r.logged_at ?? null })
  })

  const confirmAll = () => run('all', async () => {
    const r = await send('/review/confirm-all', { keys: pending.map(g => g.key) })
    const n = r.confirmed.length
    showToast(`${n} merchant${n === 1 ? '' : 's'} confirmed as guessed`, { previous: r.previous })
  })

  const undo = useCallback(() => {
    if (!toast?.undo) return
    const u = toast.undo
    setToast(null)
    run('undo', async () => {
      await send('/review/undo', u)
      showToast('Undone', null)
    })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [toast])

  const changeRecent = (key, category) => run(key, async () => {
    const res = await apiFetch('/cache', {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ key, category }),
    })
    if (!res.ok) throw new Error('That couldn’t be saved. Try again.')
    setChanging(null)
  })

  // ↑ ↓ move, ↵ confirm, 1–4 pick, U undo. Not while typing or choosing in a
  // menu, and never with a modifier held (⌘R must still reload).
  useEffect(() => {
    function onKey(e) {
      if (e.metaKey || e.ctrlKey || e.altKey || isField(e.target)) return
      const k = e.key
      if (k === 'u' || k === 'U') { if (toast?.undo) { e.preventDefault(); undo() } return }
      if (!pending.length) return
      const g = pending[focusIdx]
      const move = d => {
        e.preventDefault()
        const i = Math.min(Math.max(focusIdx + d, 0), pending.length - 1)
        setFocus(i)
        itemRefs.current[i]?.focus()
      }
      if (k === 'ArrowDown' || k === 'j') move(1)
      else if (k === 'ArrowUp' || k === 'k') move(-1)
      else if (k === 'Enter' && e.target.tagName !== 'BUTTON') { e.preventDefault(); if (!busy) resolve(g, picked[g.key] ?? g.category) }
      else if (/^[1-4]$/.test(k)) {
        const c = [g.category, ...g.alternatives][Number(k) - 1]
        if (c) { e.preventDefault(); setPicked(p => ({ ...p, [g.key]: c })) }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  if (failed) {
    return (
      <div className="rv-page">
        <h1 className="st-title">Review</h1>
        <div className="cal-error" role="alert">
          <p>The review queue couldn&rsquo;t be loaded. The server may not be running.</p>
          <button type="button" className="cal-btn" onClick={load}>Try again</button>
        </div>
      </div>
    )
  }
  if (!data) return <div className="rv-page"><h1 className="st-title">Review</h1><p className="st-lede">Loading…</p></div>

  const { count, recent = [] } = data
  return (
    <div className="rv-page">
      <div className="rv-top">
        <div>
          <h1 className="st-title">Review</h1>
          <p className="st-lede">
            {pending.length
              ? <><b>{pending.length} merchant{pending.length === 1 ? '' : 's'}, {count} transaction{count === 1 ? '' : 's'}</b> the AI categorized. Confirm or change each; the answer is saved for that merchant everywhere.</>
              : 'Every category the AI chose has been confirmed.'}
          </p>
        </div>
        {pending.length > 1 && (
          <button type="button" className="st-btn" disabled={!!busy} onClick={confirmAll}>Confirm all as guessed</button>
        )}
      </div>

      {error && <p className="cal-error ru-error" role="alert">{error}</p>}

      {pending.length > 0 ? (
        <>
          <ul className="rv-queue" aria-label="Waiting for review">
            {pending.map((g, i) => (
              <Item
                key={g.key} g={g}
                itemRef={el => { itemRefs.current[i] = el }}
                picked={picked[g.key]}
                onPick={c => { setFocus(i); setPicked(p => ({ ...p, [g.key]: c })) }}
                onConfirm={c => resolve(g, c)}
                focused={i === focusIdx}
                onFocus={() => setFocus(i)}
                open={!!open[g.key]}
                onToggle={() => setOpen(o => ({ ...o, [g.key]: !o[g.key] }))}
                busy={busy === g.key || busy === 'all'}
              />
            ))}
          </ul>
          <p className="rv-keys">
            <kbd>↑</kbd> <kbd>↓</kbd> move <span /> <kbd>↵</kbd> confirm <span /> <kbd>1</kbd>–<kbd>{Math.min(4, 1 + (pending[focusIdx]?.alternatives.length ?? 0))}</kbd> pick a category <span /> <kbd>U</kbd> undo <span /> click a name to see its transactions
          </p>
        </>
      ) : (
        <div className="rv-empty">
          <span className="rv-tick" aria-hidden="true">✓</span>
          <div>
            <b>Nothing waiting.</b>
            <span>New guesses appear here after you upload a statement. The AI only decides what your saved answers and rules don&rsquo;t.</span>
          </div>
        </div>
      )}

      {recent.length > 0 && (
        <section className="rv-recent">
          <div className="cal-section-head"><h2>Recently decided</h2><span>your latest changes to the AI&rsquo;s guesses</span></div>
          <table className="rv-recent-table">
            <tbody>
              {recent.map(r => (
                <tr key={r.key}>
                  <td className="rv-when">{shortDate(r.at)}</td>
                  <td className="rv-recent-name">{r.name}</td>
                  <td>
                    {changing === r.key ? (
                      <CategorySelect value={r.to} onChange={c => changeRecent(r.key, c)} label={`Category for ${r.name}`} />
                    ) : (
                      <>
                        {r.from && r.from !== r.to && <><s className="rv-from">{r.from}</s><span className="rv-arrow" aria-label="changed to">→</span></>}
                        <span className="rv-to"><i style={{ background: categoryColor(r.to) }} aria-hidden="true" />{r.to}</span>
                      </>
                    )}
                  </td>
                  <td className="rv-act">
                    <button type="button" className="cal-inline-link" onClick={() => setChanging(changing === r.key ? null : r.key)}>
                      {changing === r.key ? 'Cancel' : 'Change'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <AnimatePresence>
        {toast && (
          <motion.div
            className="rv-toast" role="status"
            initial={reduce ? { opacity: 0 } : { opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduce ? { opacity: 0 } : { opacity: 0, y: 8 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
          >
            <span>{toast.text}</span>
            {toast.undo && <button type="button" onClick={undo}>Undo</button>}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
