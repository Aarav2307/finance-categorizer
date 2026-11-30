import { useRef, useState } from 'react'
import { motion } from 'framer-motion'
import BlockedUpload from './BlockedUpload'
import { FileText, Sparkles, Lock, UploadCloud, CheckCircle2 } from 'lucide-react'

function defaultLabel() {
  return new Date().toLocaleString('default', { month: 'long', year: 'numeric' })
}

export default function UploadScreen({ onUpload, onViewHistory, onViewAccounts, onViewDashboard, error, userBadge, accounts = [],
                                       blockedUpload = null, onForceUpload, onDismissBlocked, busy = false, draft = null }) {
  // `draft` is the last attempt that didn't go through (App keeps it across
  // the remount the loading skeleton causes), so a failed or blocked upload
  // comes back with its file, label and account still chosen.
  const draftIsKnownAccount = Boolean(draft?.accountName) && accounts.some(a => a.name === draft.accountName)
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [pending, setPending] = useState(() => draft?.file ?? null)
  const [label, setLabel] = useState(() => draft?.label ?? defaultLabel())
  const [selectedAccount, setSelectedAccount] = useState(() =>  // '' = none, 'NEW' = adding new
    !draft?.accountName ? '' : draftIsKnownAccount ? draft.accountName : 'NEW')
  const [newAccountName, setNewAccountName] = useState(() =>
    draft?.accountName && !draftIsKnownAccount ? draft.accountName : '')
  const [newAccountType, setNewAccountType] = useState(() =>
    draft?.accountName && !draftIsKnownAccount && draft.accountType ? draft.accountType : 'bank')
  const [submitting, setSubmitting] = useState(false)
  const [fileError, setFileError] = useState(null)

  // Case-insensitive: banks often name downloads "Statement.PDF", which used
  // to be ignored without a word, so the drop looked like it hadn't happened.
  function handleFile(file) {
    if (!file) return
    const name = file.name.toLowerCase()
    if (['.csv', '.pdf', '.ofx', '.qfx'].some(ext => name.endsWith(ext))) {
      setPending(file)
      setFileError(null)
    } else {
      setFileError(`“${file.name}” isn’t a CSV, PDF or OFX file. Download the statement in one of those formats.`)
    }
  }

  function getAccountName() {
    if (selectedAccount === 'NEW') return newAccountName.trim()
    return selectedAccount
  }

  function getAccountType() {
    if (selectedAccount === 'NEW') return newAccountType
    const acct = accounts.find(a => a.name === selectedAccount)
    return acct?.type || ''
  }

  function handleSubmit(e) {
    e.preventDefault()
    if (!pending || submitting) return
    setSubmitting(true)
    // Reset once the attempt settles, success or not, so a failure never
    // leaves the button stuck on "Categorizing…".
    Promise.resolve(onUpload(pending, label, getAccountName(), getAccountType()))
      .finally(() => setSubmitting(false))
  }

  function openFilePicker() {
    inputRef.current.click()
  }

  function handleDropZoneKeyDown(e) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      openFilePicker()
    }
  }

  const canSubmit = pending && (
    selectedAccount === '' ||
    (selectedAccount === 'NEW' && newAccountName.trim()) ||
    (selectedAccount !== 'NEW' && selectedAccount !== '')
  )

  return (
    <div className="upload-screen">
      <nav className="upload-nav">
        <button className="back-btn" onClick={onViewDashboard}>← Dashboard</button>
        <div className="upload-nav-right">
          <button className="nav-link" onClick={onViewAccounts}>Accounts</button>
          <button className="nav-link" onClick={onViewHistory}>History →</button>
          {userBadge}
        </div>
      </nav>

      <motion.div className="upload-hero" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.22, ease: 'easeOut' }}>
        <div className="upload-badge"><Sparkles size={11} aria-hidden="true" /> AI-Powered · Runs Locally</div>

        <h1 className="upload-title">Understand your<br/>money instantly.</h1>

        <p className="upload-subtitle">
          Drop a bank statement and get every transaction categorized,
          charted, and ready to explore.
        </p>

        <div
          className={`drop-zone ${dragging ? 'dragging' : ''} ${pending ? 'has-file' : ''}`}
          role="button"
          tabIndex={0}
          aria-label={pending ? `Selected file: ${pending.name}. Press Enter to choose a different file.` : 'Choose a CSV, PDF or OFX statement to upload, or drop one here'}
          onClick={openFilePicker}
          onKeyDown={handleDropZoneKeyDown}
          onDragOver={e => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={e => {
            e.preventDefault()
            setDragging(false)
            handleFile(e.dataTransfer.files[0])
          }}
        >
          <div className="drop-icon-wrap" aria-hidden="true">
            {pending ? <CheckCircle2 size={24} /> : <UploadCloud size={24} />}
          </div>
          <p className="drop-text">
            {pending ? pending.name : 'Drop your CSV, PDF or OFX here'}
          </p>
          {!pending && <p className="drop-subtext">or click to browse files</p>}
          <input
            ref={inputRef}
            type="file"
            accept=".csv,.pdf,.ofx,.qfx"
            tabIndex={-1}
            aria-hidden="true"
            style={{ display: 'none' }}
            onChange={e => handleFile(e.target.files[0])}
          />
        </div>

        {pending && (
          <form className="upload-meta-form" onSubmit={handleSubmit}>
            <div className="upload-meta-row">
              <input
                type="text"
                className="label-input"
                value={label}
                onChange={e => setLabel(e.target.value)}
                placeholder="Label (e.g. UWCU Jan 2026)"
                aria-label="Statement label"
              />
            </div>

            <div className="account-row">
              <select
                className="account-select"
                aria-label="Account this statement belongs to"
                value={selectedAccount}
                onChange={e => setSelectedAccount(e.target.value)}
              >
                <option value="">No account</option>
                {accounts.map(a => (
                  <option key={a.name} value={a.name}>{a.name} ({a.type === 'bank' ? 'Bank' : 'Credit card'})</option>
                ))}
                <option value="NEW">+ Add new account…</option>
              </select>
            </div>

            {selectedAccount === 'NEW' && (
              <div className="new-account-row">
                <input
                  type="text"
                  className="label-input"
                  placeholder="Account name (e.g. Chase Checking)"
                  aria-label="New account name"
                  value={newAccountName}
                  onChange={e => setNewAccountName(e.target.value)}
                  autoFocus
                />
                <div className="account-type-toggle">
                  <label className={`acct-type-btn ${newAccountType === 'bank' ? 'active' : ''}`}>
                    <input type="radio" name="acctType" value="bank" checked={newAccountType === 'bank'} onChange={() => setNewAccountType('bank')} />
                    Bank account
                  </label>
                  <label className={`acct-type-btn ${newAccountType === 'credit_card' ? 'active' : ''}`}>
                    <input type="radio" name="acctType" value="credit_card" checked={newAccountType === 'credit_card'} onChange={() => setNewAccountType('credit_card')} />
                    Credit card
                  </label>
                </div>
              </div>
            )}

            <div className="upload-meta-row">
              <button type="submit" className="submit-btn" disabled={!canSubmit || submitting || busy}>
                {submitting ? 'Categorizing…' : 'Categorize →'}
              </button>
            </div>
          </form>
        )}

        <BlockedUpload
          blocked={blockedUpload}
          onForce={onForceUpload}
          onDismiss={onDismissBlocked}
          busy={busy}
        />

        {fileError && (
          <div className="upload-error" role="alert">
            <p className="upload-error-text">{fileError}</p>
          </div>
        )}

        {error && (
          <div className="upload-error" role="alert">
            <p className="upload-error-text"><strong>Could not process this statement.</strong> {error}</p>
          </div>
        )}

        <div className="upload-features">
          <span className="feat"><FileText size={13} aria-hidden="true" /> CSV, PDF & OFX</span>
          <span className="feat-divider" />
          <span className="feat"><Sparkles size={13} aria-hidden="true" /> AI categorized</span>
          <span className="feat-divider" />
          <span className="feat"><Lock size={13} aria-hidden="true" /> Runs locally</span>
        </div>
      </motion.div>
    </div>
  )
}
