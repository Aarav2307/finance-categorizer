import { ScanText, Copy } from 'lucide-react'
import { fmtAmt } from '../format'

const money = n => `${n < 0 ? '−' : ''}$${fmtAmt(Math.abs(n))}`

/**
 * Surfaces two things about a just-completed upload that used to be silent:
 *
 *  - the statement was scanned rather than a native PDF, so it was read via
 *    OCR — reliable, but not as reliable as a real text layer, and worth a
 *    glance before trusting the numbers
 *  - reconciliation caught a transaction whose printed running balance didn't
 *    follow from the one before it (a misread digit is the usual cause)
 *  - rows in this upload that already exist elsewhere in history (an
 *    overlapping statement period) — flagged, never silently dropped
 */
export default function UploadNotice({ notice }) {
  if (!notice) return null
  const { ocrSource, balanceWarnings, duplicates } = notice
  if (!ocrSource && balanceWarnings.length === 0 && duplicates.length === 0) return null

  return (
    <div className="upload-notice">
      {ocrSource && (
        <div className="upload-notice-row">
          <ScanText size={15} aria-hidden="true" className="upload-notice-icon" />
          <span>
            This statement was a scanned image, read with OCR rather than a text layer.
            {balanceWarnings.length === 0
              ? ' Every running balance checked out, but it’s worth a quick look at the amounts below.'
              : ''}
          </span>
        </div>
      )}

      {balanceWarnings.length > 0 && (
        <div className="upload-notice-row">
          <ScanText size={15} aria-hidden="true" className="upload-notice-icon" />
          <div>
            <span>
              {balanceWarnings.length} transaction{balanceWarnings.length === 1 ? '' : 's'} didn't
              reconcile against the statement's own running balance — usually a misread digit. Check these against the original:
            </span>
            <ul className="upload-notice-list">
              {balanceWarnings.map((w, i) => (
                <li key={i}>
                  <strong>{w.description}</strong> — read as {money(w.amount)}, expected balance
                  ${w.expected_balance.toFixed(2)} but the statement shows ${w.printed_balance.toFixed(2)}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {duplicates.length > 0 && (
        <div className="upload-notice-row">
          <Copy size={15} aria-hidden="true" className="upload-notice-icon" />
          <div>
            <span>
              {duplicates.length} transaction{duplicates.length === 1 ? '' : 's'} in this upload
              already exist{duplicates.length === 1 ? 's' : ''} elsewhere in your history — likely an
              overlapping statement period. Nothing was removed; review below if that's unexpected.
            </span>
            <ul className="upload-notice-list">
              {duplicates.slice(0, 5).map((d, i) => (
                <li key={i}>{d.date} · {money(d.amount)} · {d.description}</li>
              ))}
              {duplicates.length > 5 && <li>and {duplicates.length - 5} more</li>}
            </ul>
          </div>
        </div>
      )}
    </div>
  )
}
