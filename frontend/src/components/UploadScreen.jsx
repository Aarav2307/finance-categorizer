import { useEffect, useRef, useState } from 'react'
import BlockedUpload from './BlockedUpload'
import { apiFetch } from '../api'

// Upload as the monthly routine: which statements you still need, then one
// file. The file is read the moment it's chosen (nothing saved, nothing sent
// to the model), so the page can say what it is, pick its account and label,
// and warn about a mismatch before the upload rather than after.

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const FULL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const monthYear = ym => `${FULL[+ym.slice(5, 7) - 1]} ${ym.slice(0, 4)}`
const labelFor = (account, ym) => [account === 'AMEX' ? 'Amex' : account, ym && `${MON[+ym.slice(5, 7) - 1]} ${ym.slice(0, 4)}`].filter(Boolean).join(' ')
const TYPE = { bank: 'bank', credit_card: 'credit card' }
const ACCEPT = ['.csv', '.pdf', '.ofx', '.qfx']
// The first word an account of each bank is named with.
const BANK_WORDS = { UWCU: ['UWCU'], Chase: ['CHASE'], Amex: ['AMEX', 'AMERICAN'], 'Wells Fargo': ['WELLS'] }
const ofBank = (account, bank) => (BANK_WORDS[bank] || [bank.toUpperCase()]).includes(account.toUpperCase().split(' ')[0])
const shortDate = d => { const m = /^(\d{2})\/(\d{2})/.exec(d || ''); return m ? `${MON[+m[1] - 1]} ${+m[2]}` : d }
const size = n => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`)

function nextUp(coverage) {
  const items = []
  for (const a of coverage.accounts) {
    if (!a.in_use) continue
    if (!a.first) items.push({ key: `${a.name}|first`, account: a.name, type: a.type, month: null, kind: 'first' })
    for (const c of a.cells) {
      if (c.kind === 'missing' || c.kind === 'due') items.push({ key: `${a.name}|${c.month}`, account: a.name, type: a.type, month: c.month, kind: c.kind })
    }
  }
  const order = { first: 0, missing: 1, due: 2 }
  return items.sort((x, y) => order[x.kind] - order[y.kind] || (x.month || '').localeCompare(y.month || '')).slice(0, 5)
}

// A month still running has no statement yet: listed so it can be picked
// once it's out, but not counted as one to add (Statements says the same).
const STATUS = { first: 'First statement', missing: 'Missing', due: 'Not out yet' }

// What the file check found, in one line, and whether it's good news.
function describe(c) {
  const what = [c.bank, c.account_type && TYPE[c.account_type]].filter(Boolean).join(' ')
  const range = c.first && c.last ? `, ${shortDate(c.first)} – ${shortDate(c.last)}` : ''
  const n = `${c.count} transaction${c.count === 1 ? '' : 's'}${range}`
  if (c.kind === 'ofx') {
    return c.adds_up === false
      ? { tone: 'warn', text: `Some transactions in this ${what} download couldn’t be read. You’ll see which before anything is saved.` }
      : { tone: 'ok', text: `${what ? `${what} download` : 'Bank download'}: ${n}. Every one is counted against the file.` }
  }
  if (c.kind === 'pdf') {
    const head = `${what ? `${what} statement` : 'Statement'}: ${n}.`
    if (c.adds_up === true) return { tone: 'ok', text: `${head} Adds up to its own totals.` }
    if (c.adds_up === false) return { tone: 'warn', text: `${head} It doesn’t add up to its own totals; you’ll see the difference and decide before anything is saved.` }
    return { tone: 'plain', text: `${head} This layout prints no totals to check against.` }
  }
  return { tone: 'plain', text: `CSV: ${n}. CSV files aren’t checked against anything; use a PDF or QFX if the bank offers one.` }
}

// Losing this Mac would lose the data unless something copies it to another drive.
function offMacNote({ state, last }) {
  if (state === 'excluded') return 'Time Machine is set to skip your data folder, so it has no copy off this Mac. Remove it from the exclusions in Time Machine’s options.'
  if (state === 'old' && last) {
    const [y, m, d] = last.split('-').map(Number)
    const when = new Date(y, m - 1, d)
    const days = Math.round((Date.now() - when) / 86400000)
    return `Time Machine last backed up this Mac on ${when.toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' })}, ${days} days ago. Connect its drive so your data has a recent copy off this Mac.`
  }
  return 'Nothing copies your data off this Mac, so losing the Mac would lose it. Turn on Time Machine with an external drive.'
}

export default function UploadScreen({ onUpload, error, accounts = [], blockedUpload = null, onForceUpload,
                                       onDismissBlocked, busy = false, uploading = false, draft = null, onOpenStatements }) {
  const inputRef = useRef(null)
  const [next, setNext] = useState([])
  const [last, setLast] = useState(null)
  const [target, setTarget] = useState(null)              // a "What's next" item
  const [file, setFile] = useState(() => draft?.file ?? null)
  const [check, setCheck] = useState(() => (draft?.file ? { state: 'reading' } : null))  // null | {state: 'reading'} | result | {state: 'error', message}
  const [account, setAccount] = useState(() => draft?.accountName ?? '')   // '' none, 'NEW' adding
  const [newName, setNewName] = useState('')
  const [newType, setNewType] = useState('bank')
  const [label, setLabel] = useState(() => draft?.label ?? '')
  const [labelTouched, setLabelTouched] = useState(Boolean(draft?.label))
  const [dragging, setDragging] = useState(false)
  const [fileError, setFileError] = useState('')
  const [synced, setSynced] = useState(null)   // "iCloud Drive" when the data folder syncs
  const [offMac, setOffMac] = useState(null)   // {state, last}: nothing recent copies the data to another drive

  useEffect(() => {
    let cancelled = false
    apiFetch('/statements/coverage').then(r => r.ok ? r.json() : null).then(d => {
      if (cancelled || !d) return
      const items = nextUp(d)
      setNext(items)
      // From Statements' "Upload it": select the matching item.
      if (draft?.accountName) {
        const hit = items.find(i => i.account === draft.accountName && (!draft.label || i.month && labelFor(i.account, i.month) === draft.label))
        if (hit) setTarget(hit)
      }
    }).catch(() => {})
    apiFetch('/history').then(r => r.ok ? r.json() : null).then(d => { if (!cancelled && d?.uploads?.length) setLast(d.uploads[0]) }).catch(() => {})
    apiFetch('/storage').then(r => r.ok ? r.json() : null).then(d => {
      if (cancelled || !d) return
      if (d.synced) setSynced(d.synced)
      if (d.off_mac) setOffMac(d.off_mac)
    }).catch(() => {})
    return () => { cancelled = true }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Read the file as soon as it's chosen. Only the latest file's answer counts.
  const checkSeq = useRef(0)
  function runCheck(f) {
    const seq = ++checkSeq.current
    const body = new FormData()
    body.append('file', f)
    return apiFetch('/upload/check', { method: 'POST', body })
      .then(async r => {
        const d = await r.json().catch(() => ({}))
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : 'That file couldn’t be read.')
        return d
      })
      .then(d => {
        if (seq !== checkSeq.current) return
        setCheck(d)
        // What the check found fills in the account, unless you chose one.
        if (!targetRef.current && !draft?.accountName) {
          if (d.account) setAccount(d.account)
          else if (d.new_account) { setAccount('NEW'); setNewName(d.new_account.name); setNewType(d.new_account.type) }
        }
      }, e => { if (seq === checkSeq.current) setCheck({ state: 'error', message: e.message }) })
  }
  const targetRef = useRef(null)
  useEffect(() => { targetRef.current = target }, [target])
  // A file carried over from a failed attempt is read once on arrival.
  useEffect(() => {
    if (draft?.file) runCheck(draft.file)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const toAdd = next.filter(i => i.kind !== 'due').length
  const accountName = account === 'NEW' ? newName.trim() : account
  const accountType = account === 'NEW' ? newType : (accounts.find(a => a.name === account)?.type || '')
  const period = target?.month || (check && !check.state ? check.period : null)
  const suggested = labelFor(accountName, period) || (check && !check.state ? check.label : '') || ''
  const shownLabel = labelTouched ? label : suggested

  function choose(f) {
    if (!f) return
    if (!ACCEPT.some(ext => f.name.toLowerCase().endsWith(ext))) {
      setFileError(`“${f.name}” isn’t a PDF, QFX/OFX or CSV file. Download the statement in one of those formats.`)
      return
    }
    setFileError('')
    setFile(f)
    setCheck({ state: 'reading' })
    runCheck(f)
  }

  function pick(item) {
    if (target?.key === item.key) { setTarget(null); return }
    setTarget(item)
    setAccount(item.account)
  }

  // Anything about the file that doesn't fit what you chose.
  const warnings = []
  if (check && !check.state) {
    const chosen = accounts.find(a => a.name === account)
    if (check.duplicate_of) warnings.push({ text: `This exact file was already uploaded as “${check.duplicate_of}”.` })
    // The fix is one click when the file clearly belongs to another of your accounts.
    const fix = check.account && check.account !== account ? check.account : null
    if (chosen && check.account_type && chosen.type !== check.account_type) {
      warnings.push({ text: `This looks like a ${TYPE[check.account_type]} statement, but ${chosen.name} is a ${TYPE[chosen.type]} account.`, fix })
    } else if (chosen && check.bank && !ofBank(chosen.name, check.bank)) {
      warnings.push({ text: `This looks like a ${check.bank} statement, not ${chosen.name}.`, fix })
    }
    if (target?.month && check.period && check.period !== target.month) {
      warnings.push({ text: `This file covers ${monthYear(check.period)}, not ${monthYear(target.month)}.` })
    }
  }
  const found = check && !check.state ? describe(check) : null
  const canUpload = file && !uploading && !busy && check && check.state !== 'reading' && !check?.duplicate_of
    && (account !== 'NEW' || newName.trim())

  function submit(e) {
    e.preventDefault()
    if (!canUpload) return
    onUpload(file, shownLabel.trim() || suggested || file.name, accountName, accountType)
  }

  const dropProps = {
    onDragOver: e => { e.preventDefault(); setDragging(true) },
    onDragLeave: () => setDragging(false),
    onDrop: e => { e.preventDefault(); setDragging(false); choose(e.dataTransfer.files[0]) },
  }

  return (
    <div className="up-page">
      <h1 className="st-title">Upload statement</h1>
      <p className="st-lede">
        {toAdd > 0
          ? <><b>{toAdd} statement{toAdd === 1 ? '' : 's'} to add.</b> Each one is checked before it&rsquo;s saved.</>
          : 'Each statement is checked before it’s saved.'}
      </p>
      {synced && (
        <p className="up-synced" role="note">
          Your data folder is inside {synced}, so it&rsquo;s copied off this Mac. Set <code>FC_DATA_DIR</code> to a folder that isn&rsquo;t synced.
        </p>
      )}
      {offMac && <p className="up-synced" role="note">{offMacNote(offMac)}</p>}

      {next.length > 0 && (
        <section className="up-next" aria-label="Statements to add">
          <div className="cal-section-head"><h2>What&rsquo;s next</h2><span>pick one, or drop any statement below</span></div>
          <ul role="radiogroup" aria-label="Statement to upload">
            {next.map(i => (
              <li key={i.key}>
                <button type="button" role="radio" aria-checked={target?.key === i.key}
                  className={`up-item${target?.key === i.key ? ' on' : ''}`} onClick={() => pick(i)}>
                  <span className="up-radio" aria-hidden="true" />
                  <span className="up-what"><b>{i.account}</b>{i.month ? ` · ${monthYear(i.month)}` : ''}</span>
                  <span className={`up-status ${i.kind}`}>{STATUS[i.kind]}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <input ref={inputRef} type="file" accept={ACCEPT.join(',')} hidden
        onChange={e => { choose(e.target.files[0]); e.target.value = '' }} />

      {!file ? (
        <div className={`up-drop${dragging ? ' dragging' : ''}`} {...dropProps}>
          <b>{target ? `Drop the ${target.account} statement here` : 'Drop a statement here'}</b>
          <p>or <button type="button" className="cal-inline-link" onClick={() => inputRef.current.click()}>choose a file</button> · PDF, QFX/OFX or CSV</p>
        </div>
      ) : (
        <form className={`up-file${dragging ? ' dragging' : ''}`} onSubmit={submit} {...dropProps} aria-label="Upload this file">
          <div className="up-file-head">
            <span className="up-file-name">{file.name}</span>
            <span className="up-file-meta">{size(file.size)}</span>
            <button type="button" className="cal-inline-link up-swap" onClick={() => inputRef.current.click()} disabled={uploading}>Choose another</button>
          </div>
          <p className={`up-found ${found?.tone || 'plain'}`} aria-live="polite">
            {check?.state === 'reading' && 'Reading the file…'}
            {check?.state === 'error' && check.message}
            {found && <>{found.tone === 'ok' && <span aria-hidden="true">✓ </span>}{found.text}</>}
          </p>
          {warnings.map(w => (
            <p key={w.text} className="up-found warn" role="alert">
              {w.text}
              {w.fix && <button type="button" className="cal-inline-link" onClick={() => { setTarget(null); setAccount(w.fix); setLabelTouched(false) }}>Use {w.fix}</button>}
            </p>
          ))}

          <div className="up-fields">
            <span className="up-lbl" id="up-acct-lbl">Account</span>
            <div className="up-accts" role="radiogroup" aria-labelledby="up-acct-lbl">
              {accounts.filter(a => a.in_use !== false || a.name === account).map(a => (
                <button key={a.name} type="button" role="radio" aria-checked={account === a.name}
                  className={`up-chip${account === a.name ? ' on' : ''}`} onClick={() => setAccount(account === a.name ? '' : a.name)}>
                  {a.name}
                </button>
              ))}
              <button type="button" role="radio" aria-checked={account === 'NEW'}
                className={`up-chip add${account === 'NEW' ? ' on' : ''}`} onClick={() => setAccount('NEW')}>+ New account</button>
            </div>
            {account === 'NEW' && (
              <>
                <span className="up-lbl">New account</span>
                <div className="up-new">
                  <input className="ac-input" value={newName} onChange={e => setNewName(e.target.value)} placeholder="e.g. Chase Credit Card" aria-label="New account name" />
                  <div className="ac-seg" role="radiogroup" aria-label="Account type">
                    {[['bank', 'Bank account'], ['credit_card', 'Credit card']].map(([v, l]) => (
                      <label key={v} className={newType === v ? 'on' : ''}>
                        <input type="radio" name="up-type" checked={newType === v} onChange={() => setNewType(v)} />{l}
                      </label>
                    ))}
                  </div>
                </div>
              </>
            )}
            <label className="up-lbl" htmlFor="up-label">Label</label>
            <input id="up-label" className="ac-input up-label" value={shownLabel} placeholder="e.g. UWCU Nov 2026"
              onChange={e => { setLabel(e.target.value); setLabelTouched(true) }} />
          </div>

          <div className="up-go">
            <button type="submit" className="up-submit" disabled={!canUpload}>
              {uploading ? 'Reading and categorizing…' : 'Upload and categorize'}
            </button>
            <span>{uploading ? 'This takes a few seconds.' : 'New merchants go to Review.'}</span>
          </div>
        </form>
      )}

      {fileError && <p className="up-found warn" role="alert">{fileError}</p>}
      {error && <p className="up-error" role="alert"><b>That statement couldn&rsquo;t be saved.</b> {error}</p>}
      <BlockedUpload blocked={blockedUpload} onForce={onForceUpload} onDismiss={onDismissBlocked} busy={busy} />

      <p className="up-foot">
        PDF statements are checked against their own totals and QFX files by count; CSV files aren&rsquo;t checked.
        {last && <> Last upload: <button type="button" className="cal-inline-link" onClick={onOpenStatements}>{last.label}</button>, {new Date(last.uploaded_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}.</>}
      </p>
    </div>
  )
}
