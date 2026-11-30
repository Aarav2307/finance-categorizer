import { useState } from 'react'
import {
  PieChart, Pie, Tooltip, ResponsiveContainer, Cell, Legend,
} from 'recharts'
import { CATEGORY_COLORS, mutedPillStyle } from '../constants'
import { fmtAmt } from '../format'
import { contribution, sumTotals, isAdjustedInTotals } from '../totals'

function CustomTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const { category, amount } = payload[0].payload
  const total = payload[0].payload._total
  const pct = total ? ((amount / total) * 100).toFixed(1) : null
  return (
    <div className="chart-tooltip">
      <strong>{category}</strong>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: '1.5rem' }}>
        <span style={{ color: 'var(--text-muted)' }}>Amount</span>
        <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>
          ${fmtAmt(amount)}{pct ? <span style={{ color: 'var(--text-muted)', fontWeight: 400 }}> · {pct}%</span> : ''}
        </span>
      </div>
    </div>
  )
}

export default function SummaryPanel({ summary, transactions = [] }) {
  const allCategories = summary.map(s => s.category)
  const [hidden, setHidden] = useState(() => new Set())

  function toggle(cat) {
    setHidden(prev => {
      const next = new Set(prev)
      next.has(cat) ? next.delete(cat) : next.add(cat)
      return next
    })
  }

  // The table lists each category's raw statement total; the totals and the
  // chart use the same rule as the dashboard (see totals.js), so this panel
  // and the dashboard can't disagree about the same month.
  const visible = summary.filter(s => !hidden.has(s.category))
  const visibleTxns = transactions.filter(t => !hidden.has(t.category))
  const hasAdjusted = transactions.some(isAdjustedInTotals)

  const { spending: spent, income, net } = sumTotals(visibleTxns)

  const spendByCat = {}
  for (const t of visibleTxns) {
    const { spend } = contribution(t)
    if (spend) spendByCat[t.category] = (spendByCat[t.category] || 0) + spend
  }
  // Spending only: Income no longer lands in "Spending by Category".
  const rawChart = Object.entries(spendByCat)
    .map(([category, amount]) => ({ category, amount: Math.round(amount * 100) / 100 }))
    .filter(d => d.amount > 0)
    .sort((a, b) => b.amount - a.amount)
  const chartTotal = rawChart.reduce((s, d) => s + d.amount, 0)
  const chartData = rawChart.map(d => ({ ...d, _total: chartTotal }))

  return (
    <div className="summary">
      <div className="summary-header">
        <h2>Spending by Category</h2>
        <div className="category-filters">
          {allCategories.map(cat => (
            <button
              key={cat}
              className={`filter-pill ${hidden.has(cat) ? 'hidden' : ''}`}
              style={hidden.has(cat) ? {} : mutedPillStyle(CATEGORY_COLORS[cat] ?? '#6e6257')}
              onClick={() => toggle(cat)}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>

      {chartData.length > 0 ? (
        <ResponsiveContainer width="100%" height={320}>
          <PieChart>
            <Pie
              data={chartData}
              dataKey="amount"
              nameKey="category"
              cx="50%"
              cy="46%"
              outerRadius={118}
              innerRadius={62}
              paddingAngle={2}
              stroke="transparent"
            >
              {chartData.map(entry => (
                <Cell key={entry.category} fill={CATEGORY_COLORS[entry.category] ?? '#6e6257'} />
              ))}
            </Pie>
            <Tooltip content={<CustomTooltip />} />
            <Legend
              wrapperStyle={{ paddingTop: 10 }}
              formatter={v => (
                <span style={{ color: 'var(--text-muted)', fontSize: '0.78rem' }}>{v}</span>
              )}
            />
            {/* Center total */}
            <text x="50%" y="40%" textAnchor="middle" dominantBaseline="middle">
              <tspan
                x="50%"
                fontSize="20"
                fontWeight="800"
                fill="var(--text-primary)"
                letterSpacing="-0.5"
              >
                ${fmtAmt(chartTotal, 0)}
              </tspan>
              <tspan
                x="50%"
                dy="18"
                fontSize="9"
                fill="var(--text-muted)"
                letterSpacing="1"
              >
                TOTAL
              </tspan>
            </text>
          </PieChart>
        </ResponsiveContainer>
      ) : (
        <p style={{ color: 'var(--text-muted)', fontSize: '0.875rem', margin: '1.5rem 0' }}>
          No categories visible.
        </p>
      )}

      <div className="table-scroll">
      <table>
        <thead>
          <tr><th>Category</th><th style={{ textAlign: 'right' }}>Total</th></tr>
        </thead>
        <tbody>
          {visible.map(s => (
            <tr key={s.category}>
              <td>{s.category}</td>
              <td className={s.total < 0 ? 'negative' : 'positive'} style={{ textAlign: 'right' }}>
                {s.total < 0 ? '−' : '+'}{fmtAmt(Math.abs(s.total))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>

      <div className="totals">
        <div>
          <span>Total spending</span>
          {/* No sign on zero — a month with no activity showed "−0.00". A
              month where friends paid back more than you spent reads as +. */}
          <span className="negative">{spent > 0 ? '−' : spent < 0 ? '+' : ''}{fmtAmt(Math.abs(spent))}</span>
        </div>
        <div>
          <span>Income</span>
          <span className="positive">+{fmtAmt(income)}</span>
        </div>
        <div className="net">
          <span>Net</span>
          <span className={net >= 0 ? 'positive' : 'negative'}>
            {net >= 0 ? '+' : '−'}{fmtAmt(Math.abs(net))}
          </span>
        </div>
      </div>
      {hasAdjusted && (
        <p className="transfers-excluded-note">
          Card payments and transfers between your own accounts aren’t counted. Money friends paid back reduces spending; large transfers awaiting your call count as neither.
        </p>
      )}
    </div>
  )
}
