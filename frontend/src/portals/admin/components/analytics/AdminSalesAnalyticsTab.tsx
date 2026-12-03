import { useMemo } from 'react'
import type { AdminDashboardStatsResponse } from '../../types'
import { formatPrice } from '../../../../shared/utils/currency'
import { AdminDateFilter } from '../AdminDateFilter'

interface AdminSalesAnalyticsTabProps {
  stats: AdminDashboardStatsResponse | null
  isLoading: boolean
  dateRangeStart?: string
  dateRangeEnd?: string
  onDateRangeChange?: (start: string, end: string) => void
  onNavigateToOrders?: (filters?: {
    startDate?: string
    endDate?: string
    status?: string
    paymentStatus?: string
  }) => void
}

function getVisibleLabelIndices(total: number): Set<number> {
  const visible = new Set<number>()
  if (total <= 8) {
    for (let i = 0; i < total; i++) visible.add(i)
    return visible
  }
  const step = Math.ceil(total / 6)
  for (let i = 0; i < total; i += step) {
    visible.add(i)
  }
  if (!visible.has(total - 1)) {
    if (visible.has(total - 2) && total > 3) {
      visible.delete(total - 2)
    }
    visible.add(total - 1)
  }
  return visible
}

function formatChartDate(isoDate: string): string {
  if (!isoDate) return ''
  try {
    const parts = isoDate.split('-')
    if (parts.length === 3) {
      return `${parts[2].padStart(2, '0')}/${parts[1].padStart(2, '0')}`
    }
    const d = new Date(isoDate)
    const day = String(d.getDate()).padStart(2, '0')
    const month = String(d.getMonth() + 1).padStart(2, '0')
    return `${day}/${month}`
  } catch {
    return isoDate.slice(5)
  }
}

export function AdminSalesAnalyticsTab({
  stats,
  isLoading,
  dateRangeStart,
  dateRangeEnd,
  onDateRangeChange,
  onNavigateToOrders,
}: AdminSalesAnalyticsTabProps) {
  const trends = useMemo(() => stats?.activity_trends || [], [stats?.activity_trends])

  const salesMetrics = useMemo(() => {
    if (!trends.length) return { total: 0, avg: 0, peak: 0 }
    const total = trends.reduce((acc, t) => acc + (Number(t.gross_sales) || 0), 0)
    const peak = Math.max(...trends.map((t) => Number(t.gross_sales) || 0), 0)
    const avg = trends.length > 0 ? Math.round(total / trends.length) : 0
    return { total, avg, peak }
  }, [trends])

  const maxActivitySales = useMemo(
    () => Math.max(...trends.map((item) => Number(item.gross_sales) || 0), 1),
    [trends]
  )

  const visibleSalesIndices = useMemo(
    () => getVisibleLabelIndices(trends.length),
    [trends.length]
  )

  if (isLoading && !stats) {
    return (
      <div className="admin-card" style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
        Loading sales analytics data…
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
      {/* Date Filter Toolbar */}
      {dateRangeStart && dateRangeEnd && onDateRangeChange && (
        <AdminDateFilter
          startDate={dateRangeStart}
          endDate={dateRangeEnd}
          onDateRangeChange={onDateRangeChange}
          isLoading={isLoading}
          title="Sales Analytics"
        />
      )}

      {/* Top Sales KPI Cards */}
      <div className="admin-stats-grid">
        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Total Paid Gross Sales (GMV)</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <line x1="12" y1="1" x2="12" y2="23" />
                <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value" style={{ color: '#10B981' }}>
            {formatPrice(salesMetrics.total)}
          </div>
          <div className="admin-stat-sub">
            <span>Cumulative gross merchandise volume in selected period</span>
          </div>
        </div>

        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Average Daily Sales</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M3 3v18h18" />
                <path d="m19 9-5 5-4-4-3 3" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value">
            {formatPrice(salesMetrics.avg)} / day
          </div>
          <div className="admin-stat-sub">
            <span>Daily mean paid order transaction volume</span>
          </div>
        </div>

        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Peak Single-Day Revenue</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value">
            {formatPrice(salesMetrics.peak)}
          </div>
          <div className="admin-stat-sub">
            <span>Highest gross daily volume recorded</span>
          </div>
        </div>
      </div>

      {/* Main Trend Chart */}
      <div className="admin-card">
        <div className="admin-card-header">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
              <h3 className="admin-card-title">Paid Gross Sales Trend</h3>
              <span className="admin-chart-legend-badge">
                <span className="admin-chart-legend-dot" style={{ backgroundColor: '#10B981' }} />
                Daily Sales
              </span>
            </div>
            <p className="admin-card-subtitle">Daily aggregate merchant merchandise volume from completed orders</p>
          </div>
          {onNavigateToOrders && (
            <button
              type="button"
              className="admin-tab-btn"
              onClick={() => onNavigateToOrders({
                startDate: dateRangeStart,
                endDate: dateRangeEnd,
                status: 'NON_CANCELLED',
                paymentStatus: 'PAID'
              })}
            >
              View All Orders →
            </button>
          )}
        </div>

        <div className="admin-chart-container">
          {!trends.length ? (
            <div className="admin-state-msg">No sales activity recorded for the active period.</div>
          ) : (
            <div className="admin-bar-chart">
              {trends.map((item, idx, arr) => {
                const salesValue = Number(item.gross_sales) || 0
                const barHeight =
                  salesValue > 0 ? Math.max(Math.round((salesValue / maxActivitySales) * 140), 6) : 0
                const isVisibleLabel = visibleSalesIndices.has(idx)
                const formattedDate = formatChartDate(item.date)
                const isFirst = idx <= 1
                const isLast = idx >= arr.length - 2

                return (
                  <div
                    key={item.date}
                    className="admin-chart-bar-group is-clickable"
                    onClick={() => onNavigateToOrders?.({ startDate: item.date, endDate: item.date, status: 'NON_CANCELLED', paymentStatus: 'PAID' })}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToOrders?.({ startDate: item.date, endDate: item.date, status: 'NON_CANCELLED', paymentStatus: 'PAID' })}
                    title={`Click to view orders for ${item.date}: ${formatPrice(salesValue)} (${item.orders} orders)`}
                  >
                    <div
                      className="admin-chart-tooltip"
                      style={{
                        left: isFirst ? '0' : isLast ? 'auto' : '50%',
                        right: isLast ? '0' : 'auto',
                        transform: isFirst || isLast ? 'none' : 'translateX(-50%)',
                      }}
                    >
                      {item.date}: {formatPrice(salesValue)} · {item.orders} orders
                    </div>
                    <div className="admin-chart-bar-wrapper">
                      <div
                        className="admin-chart-bar"
                        style={{ height: `${barHeight}px`, backgroundColor: '#10B981' }}
                      />
                    </div>
                    <div className="admin-chart-date-label">
                      {isVisibleLabel ? formattedDate : '\u00A0'}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Order & Payment Distributions */}
      <div className="admin-charts-grid">
        <div className="admin-card">
          <div className="admin-card-header">
            <div>
              <h3 className="admin-card-title">Order Status Distribution</h3>
              <p className="admin-card-subtitle">Orders breakdown by fulfillment lifecycle</p>
            </div>
          </div>
          <div className="admin-dist-list">
            {(stats?.order_status_distribution || []).map((item) => (
              <div className="admin-dashboard-distribution-row" key={item.label}>
                <span>{item.label.replaceAll('_', ' ')}</span>
                <strong>{item.count} orders</strong>
              </div>
            ))}
            {!stats?.order_status_distribution?.length && (
              <div className="admin-state-msg">No order records in period.</div>
            )}
          </div>
        </div>

        <div className="admin-card">
          <div className="admin-card-header">
            <div>
              <h3 className="admin-card-title">Payment Status Distribution</h3>
              <p className="admin-card-subtitle">Transaction status breakdown (Paid, Pending, Failed)</p>
            </div>
          </div>
          <div className="admin-dist-list">
            {(stats?.payment_status_distribution || []).map((item) => (
              <div className="admin-dashboard-distribution-row" key={item.label}>
                <span>{item.label}</span>
                <strong>{item.count} payments</strong>
              </div>
            ))}
            {!stats?.payment_status_distribution?.length && (
              <div className="admin-state-msg">No payment records in period.</div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
