import { useEffect, useMemo, useRef, useState } from 'react'
import { apiFetch } from '../api'
import { categoryColor } from '../constants'
import { fmtAmt } from '../format'
import { shade } from '../heat'

// Each account as what it holds: which months have statements, what was
// spent through it, and which account pays which card. A card your bank pays
// that isn't an account here is called out first, because nothing bought on
// it is in any total.

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const monthYear = ym => (ym ? `${MON[+ym.slice(5, 7) - 1]} ${ym.slice(0, 4)}` : '')
const money = n => `$${fmtAmt(Math.abs(n), 0)}`
const cents = n => `$${fmtAmt(Math.abs(n))}`
const ordinal = n => {
  const s = n % 100 >= 11 && n % 100 <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th')
  return `${n}${s}`
}
const times = n => (n === 1 ? 'once' : n === 2 ? 'twice' : `${n} times`)
const shortDate = d => {
  const m = /^(\d{2})\/(\d{2})/.exec(d || '')
  return m ? `${MON[+m[1] - 1]} ${+m[2]}` : d
}
const KIND = {
  statement: 'statement', empty: 'no activity', missing: 'missing', due: 'due', none_issued: 'no statement issued',
  before: 'before this account', closed: 'not in use',
}

function Strip({ account, months, maxShade }) {
  return (
    <>
      <div className="ac-squares" role="img"
        aria-label={`${account.statements} statements; ${account.missing ? `${account.missing} missing` : 'none missing'}`}>
        {account.cells.map(c => {
          const h = c.kind === 'statement' ? shade(c.spending / maxShade) : null
          return <i key={c.month} className={`ac-sq ${c.kind}`} style={h ? { background: h.bg } : undefined}
            title={`${monthYear(c.month)}: ${KIND[c.kind] || c.kind}${c.kind === 'statement' && c.spending > 0 ? `, ${money(c.spending)} spent` : ''}`} />
        })}
      </div>
      <div className="ac-mons" aria-hidden="true">{months.map(m => <span key={m}>{MON[+m.slice(5) - 1][0]}</span>)}</div>
    </>
  )
}

function BillingDay({ account, onSave }) {
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const day = account.cycle_start_day

  async function save() {
    const v = value.trim()
    const n = v === '' ? null : Number(v)
    if (n !== null && !(Number.isInteger(n) && n >= 1 && n <= 28)) { setError('Enter a day from 1 to 28'); return }
    setSaving(true)
    try { await onSave(account.name, n); setEditing(false) } catch (e) { setError(e.message || 'Couldn’t save. Try again.') } finally { setSaving(false) }
  }

  if (!editing) {
    return (
      <button type="button" className="cal-inline-link ac-cycle" onClick={() => { setValue(day ? String(day) : ''); setError(''); setEditing(true) }}>
        {day ? `bills on the ${ordinal(day)}` : 'set billing day'}
      </button>
    )
  }
  return (
    <span className="ac-cycle-edit">
      Bills on the
      <input type="number" min="1" max="28" value={value} autoFocus aria-label={`Billing day for ${account.name}, 1 to 28`}
        onChange={e => { setValue(e.target.value); setError('') }}
        onKeyDown={e => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEditing(false) }} />
      <button type="button" className="st-btn primary ru-sm" onClick={save} disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
      <button type="button" className="st-btn ru-sm" onClick={() => setEditing(false)} disabled={saving}>Cancel</button>
      {error && <span className="ac-error" role="alert">{error}</span>}
    </span>
  )
}

function AccountRow({ a, months, maxShade, unknown, onUpdateCycle, onSetInUse, onDelete }) {
  const [confirming, setConfirming] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [error, setError] = useState('')
  const card = a.type === 'credit_card'
  const last = [...a.cells].reverse().find(c => c.kind === 'statement' || c.kind === 'empty')
  const due = a.in_use ? a.cells.find(c => c.kind === 'due') : null
  const top = a.top_categories

  async function remove() {
    setRemoving(true); setError('')
    try { await onDelete(a.name) } catch (e) { setError(e.message || 'Couldn’t remove. Try again.'); setRemoving(false) }
  }

  return (
    <li className={`ac-row${a.in_use ? '' : ' off'}`}>
      <div className="ac-who">
        <h2 className="ac-name">{a.name}</h2>
        <p className="ac-kind">
          {card ? <>Credit card · <BillingDay account={a} onSave={onUpdateCycle} /></> : 'Bank account'}
        </p>
        {!a.in_use && <span className="ac-tag">Not in use since {monthYear(a.last)}</span>}
        <p className="ac-links">
          {a.pays.map(p => <span key={p.account}>Pays <b>{p.account}</b> · {p.count} payment{p.count === 1 ? '' : 's'}, {money(p.total)}</span>)}
          {unknown.map(u => <span key={u.issuer}>Pays a <b>{u.issuer} card</b> that isn&rsquo;t here · {u.count} payment{u.count === 1 ? '' : 's'}, {money(u.total)}</span>)}
          {a.paid_from.map(p => <span key={p.account}>Paid from <b>{p.account}</b></span>)}
          {card && a.paid_from.length === 0 && <span>Not paid from any of your accounts</span>}
        </p>
        {confirming ? (
          <div className="ac-confirm" role="group" aria-label={`Remove ${a.name}`}>
            <span>Remove {a.name}? Its statements are kept.</span>
            <button type="button" className="st-btn danger-solid ru-sm" onClick={remove} disabled={removing}>{removing ? 'Removing…' : 'Remove account'}</button>
            <button type="button" className="st-btn ru-sm" onClick={() => setConfirming(false)} disabled={removing}>Cancel</button>
            {error && <span className="ac-error" role="alert">{error}</span>}
          </div>
        ) : (
          <div className="ac-acts">
            <button type="button" className="cal-inline-link" onClick={() => onSetInUse(a.name, !a.in_use)}
              title={a.in_use ? 'A closed or unused account: its later months stop showing as missing on Statements' : 'Expect new statements again'}>
              {a.in_use ? 'Not in use' : 'Back in use'}
            </button>
            <button type="button" className="cal-inline-link" onClick={() => setConfirming(true)}>Remove account</button>
          </div>
        )}
      </div>

      <div className="ac-when">
        <span className="ac-lbl">Statements, {monthYear(months[0])} – {monthYear(months[months.length - 1])}</span>
        <Strip account={a} months={months} maxShade={maxShade} />
        <p className="ac-last">
          {last ? <>Last statement <b>{monthYear(last.month)}</b></> : 'No statements yet'}
          {due && <> · next due <b>{MON[+due.month.slice(5) - 1]}</b></>}
          {a.missing > 0 && <> · <span className="ac-missing">{a.missing} missing</span></>}
          {' · '}{a.transactions} transaction{a.transactions === 1 ? '' : 's'}
        </p>
      </div>

      <div className="ac-spent">
        <span className="ac-lbl">Spent through it</span>
        <p className="ac-amt">{money(a.spent)}{a.first && <small> since {monthYear(a.first)}</small>}</p>
        {top.length > 0 && (
          <>
            <div className="ac-bar" aria-hidden="true">
              {top.map(c => <i key={c.category} style={{ width: `${(c.spent / a.spent) * 100}%`, background: categoryColor(c.category) }} />)}
            </div>
            <dl className="ac-cats">
              {top.slice(0, 3).map(c => (
                <div key={c.category}>
                  <dt><i style={{ background: categoryColor(c.category) }} aria-hidden="true" />{c.category}</dt>
                  <dd>{money(c.spent)}</dd>
                </div>
              ))}
            </dl>
          </>
        )}
      </div>
    </li>
  )
}

function AddForm({ initial, onAdd, onUpdateCycle, onClose }) {
  const [name, setName] = useState(initial.name || '')
  const [type, setType] = useState(initial.type || 'bank')
  const [day, setDay] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ref = useRef(null)
  useEffect(() => {
    ref.current?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'center' })
  }, [])

  async function submit(e) {
    e.preventDefault()
    const n = name.trim()
    if (!n || busy) return
    const d = day.trim() === '' ? null : Number(day)
    if (type === 'credit_card' && d !== null && !(Number.isInteger(d) && d >= 1 && d <= 28)) { setError('Enter a billing day from 1 to 28, or leave it blank'); return }
    setBusy(true); setError('')
    try {
      await onAdd(n, type)
      if (type === 'credit_card' && d !== null) await onUpdateCycle(n, d)
      onClose()
    } catch (err) {
      setError(err.message || 'Couldn’t add the account. Try again.')
      setBusy(false)
    }
  }

  return (
    <form className="ac-add" onSubmit={submit} ref={ref} aria-label="Add an account">
      <input className="ac-input" type="text" value={name} autoFocus placeholder="Account name, e.g. Chase Credit Card"
        aria-label="Account name" onChange={e => { setName(e.target.value); setError('') }} />
      <div className="ac-seg" role="radiogroup" aria-label="Account type">
        {[['bank', 'Bank account'], ['credit_card', 'Credit card']].map(([v, l]) => (
          <label key={v} className={type === v ? 'on' : ''}>
            <input type="radio" name="ac-type" value={v} checked={type === v} onChange={() => setType(v)} />{l}
          </label>
        ))}
      </div>
      {type === 'credit_card' && (
        <label className="ac-day">Bills on the
          <input type="number" min="1" max="28" value={day} placeholder="day" onChange={e => { setDay(e.target.value); setError('') }} />
        </label>
      )}
      <button type="submit" className="st-btn primary" disabled={!name.trim() || busy}>{busy ? 'Adding…' : 'Add account'}</button>
      <button type="button" className="st-btn" onClick={onClose} disabled={busy}>Cancel</button>
      {error && <span className="ac-error" role="alert">{error}</span>}
      <p className="ac-note">
        {type === 'credit_card'
          ? 'Payments to it from your bank accounts are matched to it, so they aren’t counted twice. Then upload its first statement (PDF or QFX).'
          : 'Then upload its first statement (PDF, CSV or QFX).'}
      </p>
    </form>
  )
}

export default function AccountsView({ accounts, onAdd, onDelete, onUpdateCycle, onSetInUse }) {
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [token, setToken] = useState(0)
  const [adding, setAdding] = useState(null)   // null, or the form's starting values

  // Re-read whenever the account list changes (App updates it after every edit).
  useEffect(() => {
    let cancelled = false
    apiFetch('/accounts/overview')
      .then(r => { if (!r.ok) throw new Error(); return r.json() })
      .then(d => { if (!cancelled) { setData(d); setFailed(false) } })
      .catch(() => { if (!cancelled) setFailed(true) })
    return () => { cancelled = true }
  }, [accounts, token])

  const maxShade = useMemo(() => {
    const v = (data?.accounts ?? []).flatMap(a => a.cells.map(c => c.spending)).filter(x => x > 0).sort((a, b) => a - b)
    return v.length ? Math.max(1, Math.min(v[v.length - 1], v[Math.floor(v.length * 0.75)] * 3)) : 1
  }, [data])

  if (failed) {
    return (
      <div className="ac-page">
        <h1 className="st-title">Accounts</h1>
        <div className="cal-error" role="alert">
          <p>Accounts couldn&rsquo;t be loaded. The server may not be running.</p>
          <button type="button" className="cal-btn" onClick={() => setToken(t => t + 1)}>Try again</button>
        </div>
      </div>
    )
  }
  if (!data) return <div className="ac-page"><h1 className="st-title">Accounts</h1><p className="st-lede">Loading…</p></div>

  const list = data.accounts
  const statements = list.reduce((s, a) => s + a.statements, 0)
  const inUse = list.filter(a => a.in_use).length
  const firstMonth = list.map(a => a.first).filter(Boolean).sort()[0]

  return (
    <div className="ac-page">
      <div className="ac-top">
        <div>
          <h1 className="st-title">Accounts</h1>
          <p className="st-lede">
            {list.length
              ? <><b>{list.length} account{list.length === 1 ? '' : 's'}, {statements} statement{statements === 1 ? '' : 's'}</b>{firstMonth && ` since ${monthYear(firstMonth)}`}. {inUse} in use.</>
              : 'Add the bank accounts and cards you upload statements from.'}
          </p>
        </div>
        {!adding && <button type="button" className="st-btn" onClick={() => setAdding({})}>Add account</button>}
      </div>

      {data.unknown_cards.map(u => (
        <div key={`${u.bank}-${u.issuer}`} className="ac-notice" role="note">
          <p>
            <b>{u.bank} paid a {u.issuer} card {times(u.count)}</b>{' '}
            ({u.payments.map(p => `${cents(p.amount)} on ${shortDate(p.date)}`).join(', ')}), but there&rsquo;s no {u.issuer} card here,
            so nothing you bought on it is counted in your spending.
          </p>
          {!adding && (
            <button type="button" className="st-btn ac-notice-btn" onClick={() => setAdding({ name: u.suggested_name, type: 'credit_card' })}>
              Add {u.suggested_name}
            </button>
          )}
        </div>
      ))}

      {list.length > 0 && (
        <ul className="ac-list">
          {list.map(a => (
            <AccountRow key={a.name} a={a} months={data.months} maxShade={maxShade}
              unknown={data.unknown_cards.filter(u => u.bank === a.name)}
              onUpdateCycle={onUpdateCycle} onSetInUse={onSetInUse} onDelete={onDelete} />
          ))}
        </ul>
      )}

      {(adding || list.length === 0) && (
        <AddForm key={JSON.stringify(adding)} initial={adding || {}} onAdd={onAdd} onUpdateCycle={onUpdateCycle}
          onClose={() => setAdding(null)} />
      )}
    </div>
  )
}
