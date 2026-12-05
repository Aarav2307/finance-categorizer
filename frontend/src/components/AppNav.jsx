// The one navigation bar, on every page. Each page used to draw its own: six
// links on the dashboard, a different "← Back" bar everywhere else, so there
// was no way to tell where you were or reach Merchants without going home.
// On phones the pages sit on a row of their own that can scroll sideways; the
// current one is kept in view.

import { useEffect, useRef } from 'react'

const ITEMS = [
  { view: 'dashboard', label: 'Month' },
  { view: 'history',   label: 'Statements', also: ['results'] },
  { view: 'merchants', label: 'Merchants' },
  { view: 'review',    label: 'Review' },
  { view: 'accuracy',  label: 'Rules' },
  { view: 'accounts',  label: 'Accounts' },
]

export default function AppNav({ view, onNavigate, reviewCount = 0, user, onLogout }) {
  const pages = useRef(null)
  useEffect(() => {
    const box = pages.current
    if (!box) return
    // Fade whichever edge has pages cut off, so it's clear there's more.
    const edges = () => {
      box.classList.toggle('more-start', box.scrollLeft > 1)
      box.classList.toggle('more-end', box.scrollLeft + box.clientWidth < box.scrollWidth - 1)
    }
    const on = box.querySelector('.current')
    if (on && box.scrollWidth > box.clientWidth) {
      const left = on.offsetLeft - box.offsetLeft, right = left + on.offsetWidth
      if (left < box.scrollLeft) box.scrollLeft = left - 16
      else if (right > box.scrollLeft + box.clientWidth) box.scrollLeft = right - box.clientWidth + 16
    }
    edges()
    box.addEventListener('scroll', edges, { passive: true })
    window.addEventListener('resize', edges)
    return () => { box.removeEventListener('scroll', edges); window.removeEventListener('resize', edges) }
  }, [view])
  return (
    <header className="app-nav">
      <span className="app-nav-mark">Ledger</span>
      <nav aria-label="Main" ref={pages}>
        <ul className="app-nav-list">
          {ITEMS.map(item => {
            const current = item.view === view || item.also?.includes(view)
            return (
              <li key={item.view}>
                <button
                  type="button"
                  className={`app-nav-link${current ? ' current' : ''}`}
                  aria-current={current ? 'page' : undefined}
                  onClick={() => onNavigate(item.view)}
                >
                  {item.label}
                  {item.view === 'review' && reviewCount > 0 && (
                    <span className="app-nav-count" aria-label={`${reviewCount} waiting`}>{reviewCount}</span>
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      </nav>
      <div className="app-nav-end">
        <button
          type="button"
          className={`app-nav-upload${view === 'upload' ? ' current' : ''}`}
          aria-current={view === 'upload' ? 'page' : undefined}
          onClick={() => onNavigate('upload')}
          aria-label="Upload statement"
        >
          Upload<span className="app-nav-upload-more"> statement</span>
        </button>
        <span className="app-nav-user" title={user?.email}>
          <span className="app-nav-avatar" aria-hidden="true">{(user?.first_name || '?')[0].toUpperCase()}</span>
          <button type="button" className="app-nav-logout" onClick={onLogout}>Log out</button>
        </span>
      </div>
    </header>
  )
}
