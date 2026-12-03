import { useMemo } from 'react'
import type { AdminDashboardStatsResponse } from '../../types'
import { formatPrice } from '../../../../shared/utils/currency'
import { AdminDateFilter } from '../AdminDateFilter'

interface AdminSellerAnalyticsTabProps {
  stats: AdminDashboardStatsResponse | null
  isLoading: boolean
  selectedSellerId?: number | null
  onClearSelectedSeller?: () => void
  dateRangeStart?: string
  dateRangeEnd?: string
  onDateRangeChange?: (start: string, end: string) => void
  onNavigateToSellers?: () => void
  onNavigateToApplications?: (filters?: { status?: string; startDate?: string; endDate?: string }) => void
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

export function AdminSellerAnalyticsTab({
  stats,
  isLoading,
  selectedSellerId,
  onClearSelectedSeller,
  dateRangeStart,
  dateRangeEnd,
  onDateRangeChange,
  onNavigateToSellers,
  onNavigateToApplications,
}: AdminSellerAnalyticsTabProps) {
  const topSellers = useMemo(() => stats?.top_sellers || [], [stats?.top_sellers])
  const appDistribution = useMemo(() => stats?.application_distribution || [], [stats?.application_distribution])
  const sellerRegTrends = useMemo(() => stats?.seller_registration_trends || [], [stats?.seller_registration_trends])

  const selectedSeller = useMemo(() => {
    if (!selectedSellerId) return null
    return topSellers.find((s) => s.seller_id === selectedSellerId) || null
  }, [topSellers, selectedSellerId])

  const maxSellerTrend = useMemo(() => {
    if (!sellerRegTrends.length) return 5
    const counts = sellerRegTrends.map((t) => t.count)
    return Math.max(...counts, 5)
  }, [sellerRegTrends])

  const visibleSellerRegIndices = useMemo(
    () => getVisibleLabelIndices(sellerRegTrends.length),
    [sellerRegTrends.length]
  )

  const sellerRegMetrics = useMemo(() => {
    if (!sellerRegTrends.length) return { total: 0, avg: '0', peak: 0 }
    const total = sellerRegTrends.reduce((acc, t) => acc + (t.count || 0), 0)
    const peak = Math.max(...sellerRegTrends.map((t) => t.count || 0), 0)
    const avg = sellerRegTrends.length > 0 ? (total / sellerRegTrends.length).toFixed(1) : '0'
    return { total, avg, peak }
  }, [sellerRegTrends])

  if (isLoading && !stats) {
    return (
      <div className="admin-card" style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
        Loading seller analytics data…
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
          title="Seller Analytics"
        />
      )}

      {/* Selected Merchant Performance Spotlight */}
      {selectedSellerId && (
        <div
          className="admin-card"
          style={{
            borderLeft: '4px solid #10B981',
            backgroundColor: 'var(--admin-surface-bg, #FFFFFF)',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem' }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
                <span
                  style={{
                    backgroundColor: 'rgba(16, 185, 129, 0.12)',
                    color: '#059669',
                    fontWeight: 700,
                    fontSize: '0.75rem',
                    padding: '0.2rem 0.55rem',
                    borderRadius: '4px',
                  }}
                >
                  Active Merchant Spotlight
                </span>
                <span style={{ fontSize: '0.82rem', color: 'var(--admin-text-muted, #64748B)' }}>
                  Seller ID: {selectedSellerId}
                </span>
              </div>
              <h3 style={{ margin: '0 0 0.35rem 0', fontSize: '1.15rem', color: 'var(--admin-text-primary, #0F172A)' }}>
                {selectedSeller?.shop_name || `Merchant ${selectedSellerId}`}
              </h3>
              <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--admin-text-muted, #64748B)' }}>
                Merchant: <strong>{selectedSeller?.seller_name || 'Registered Seller'}</strong>
              </p>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '1.5rem', flexWrap: 'wrap' }}>
              <div>
                <div style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--admin-text-muted, #64748B)' }}>
                  Orders Fulfilled
                </div>
                <div style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--admin-text-primary, #0F172A)' }}>
                  {selectedSeller ? `${selectedSeller.orders} orders` : '—'}
                </div>
              </div>

              <div>
                <div style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--admin-text-muted, #64748B)' }}>
                  Gross Revenue
                </div>
                <div style={{ fontSize: '1.25rem', fontWeight: 700, color: '#10B981' }}>
                  {selectedSeller ? formatPrice(selectedSeller.gross_sales) : '—'}
                </div>
              </div>

              {onClearSelectedSeller && (
                <button
                  type="button"
                  className="admin-tab-btn"
                  onClick={onClearSelectedSeller}
                  style={{ alignSelf: 'center', borderColor: 'var(--admin-border, #E2E8F0)' }}
                  title="Clear seller spotlight and view all merchants"
                >
                  Clear Spotlight ✕
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Seller KPI Summary */}
      <div className="admin-stats-grid">
        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Total Registered Sellers</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
                <circle cx="9" cy="7" r="4" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value">{stats?.overview?.total_sellers ?? 0}</div>
          <div className="admin-stat-sub">
            <span>Approved vendor storefronts on marketplace</span>
          </div>
        </div>

        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Active Listing Merchants</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value" style={{ color: '#10B981' }}>
            {stats?.overview?.active_sellers ?? 0}
          </div>
          <div className="admin-stat-sub">
            <span>Vendors with active sellable catalog products</span>
          </div>
        </div>

        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Pending Onboarding Queue</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="10" />
                <polyline points="12 6 12 12 14 14" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value" style={{ color: '#F59E0B' }}>
            {stats?.overview?.pending_applications ?? 0}
          </div>
          <div className="admin-stat-sub">
            <span>Applications awaiting admin KYC verification</span>
          </div>
        </div>
      </div>

      {/* Seller Registration Trends Chart */}
      <div className="admin-card">
        <div className="admin-card-header">
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
              <h3 className="admin-card-title">Seller Registration &amp; Application Trends</h3>
              <span className="admin-chart-legend-badge">
                <span className="admin-chart-legend-dot" style={{ backgroundColor: '#8B5CF6' }} />
                New Applications
              </span>
            </div>
            <p className="admin-card-subtitle">Daily merchant application influx for the selected reporting period</p>
          </div>
          <div style={{ display: 'flex', gap: '1rem', alignItems: 'center' }}>
            <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              Total: <strong style={{ color: 'var(--text-primary)' }}>{sellerRegMetrics.total}</strong>
            </div>
            <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              Avg: <strong style={{ color: 'var(--text-primary)' }}>{sellerRegMetrics.avg}</strong> / day
            </div>
            <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              Peak: <strong style={{ color: 'var(--text-primary)' }}>{sellerRegMetrics.peak}</strong>
            </div>
          </div>
        </div>

        <div className="admin-chart-container">
          {!sellerRegTrends.length ? (
            <div className="admin-state-msg">No seller onboarding activity recorded in this period.</div>
          ) : (
            <div className="admin-bar-chart">
              {sellerRegTrends.map((item, idx, arr) => {
                const barHeight =
                  item.count > 0 ? Math.max(Math.round((item.count / maxSellerTrend) * 140), 6) : 0
                const isVisibleLabel = visibleSellerRegIndices.has(idx)
                const formattedDate = formatChartDate(item.date)
                const isFirst = idx <= 1
                const isLast = idx >= arr.length - 2

                return (
                  <div
                    key={item.date}
                    className="admin-chart-bar-group is-clickable"
                    onClick={() => onNavigateToApplications?.({ startDate: item.date, endDate: item.date })}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToApplications?.({ startDate: item.date, endDate: item.date })}
                    title={`Click to view seller applications submitted on ${item.date} (${item.count} applications)`}
                  >
                    <div
                      className="admin-chart-tooltip"
                      style={{
                        left: isFirst ? '0' : isLast ? 'auto' : '50%',
                        right: isLast ? '0' : 'auto',
                        transform: isFirst || isLast ? 'none' : 'translateX(-50%)',
                      }}
                    >
                      {item.date}: {item.count} {item.count === 1 ? 'application' : 'applications'}
                    </div>
                    <div className="admin-chart-bar-wrapper">
                      <div
                        className="admin-chart-bar"
                        style={{ height: `${barHeight}px`, backgroundColor: '#8B5CF6' }}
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

      {/* Top Sellers Leaderboard Table */}
      <div className="admin-card">
        <div className="admin-card-header">
          <div>
            <h3 className="admin-card-title">Top Performing Merchants</h3>
            <p className="admin-card-subtitle">Ranked by gross sales volume and completed order items</p>
          </div>
          {onNavigateToSellers && (
            <button type="button" className="admin-tab-btn" onClick={onNavigateToSellers}>
              View All Sellers →
            </button>
          )}
        </div>

        <div className="admin-table-container">
          <table className="admin-table">
            <thead>
              <tr>
                <th>Rank</th>
                <th>Boutique &amp; Merchant</th>
                <th>Orders Fulfilled</th>
                <th style={{ textAlign: 'right' }}>Gross Sales</th>
              </tr>
            </thead>
            <tbody>
              {topSellers.length === 0 ? (
                <tr>
                  <td colSpan={4} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
                    No merchant sales data recorded for the selected period.
                  </td>
                </tr>
              ) : (
                topSellers.map((seller, idx) => {
                  const isSelected = seller.seller_id === selectedSellerId
                  return (
                    <tr
                      key={seller.seller_id}
                      style={
                        isSelected
                          ? {
                            backgroundColor: 'rgba(16, 185, 129, 0.08)',
                            boxShadow: 'inset 3px 0 0 #10B981',
                          }
                          : undefined
                      }
                    >
                      <td>
                        <span style={{ fontWeight: 700, color: idx === 0 ? '#F59E0B' : 'var(--text-muted)' }}>
                          {idx + 1}
                        </span>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                          {seller.shop_name}
                          {isSelected && (
                            <span
                              style={{
                                marginLeft: '0.5rem',
                                fontSize: '0.7rem',
                                fontWeight: 700,
                                backgroundColor: '#10B981',
                                color: '#FFFFFF',
                                padding: '0.15rem 0.4rem',
                                borderRadius: '3px',
                              }}
                            >
                              Spotlight
                            </span>
                          )}
                        </div>
                        <small style={{ color: 'var(--text-muted)' }}>
                          {seller.seller_name} (ID: {seller.seller_id})
                        </small>
                      </td>
                      <td>{seller.orders} orders</td>
                      <td style={{ textAlign: 'right' }}>
                        <strong style={{ color: '#10B981' }}>{formatPrice(seller.gross_sales)}</strong>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Merchant Application Lifecycle Breakdown */}
      <div className="admin-card">
        <div className="admin-card-header">
          <div>
            <h3 className="admin-card-title">Seller Onboarding Distribution</h3>
            <p className="admin-card-subtitle">Historical application decisions and funnel breakdown</p>
          </div>
          {onNavigateToApplications && (
            <button type="button" className="admin-tab-btn" onClick={() => onNavigateToApplications()}>
              Manage Applications →
            </button>
          )}
        </div>

        <div className="admin-dist-list">
          {appDistribution.map((item) => (
            <div key={item.status} className="admin-dist-item">
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.4rem', fontSize: '0.85rem' }}>
                <span style={{ fontWeight: 600 }}>{item.status}</span>
                <span>{item.count} applications ({item.percentage}%)</span>
              </div>
              <div
                style={{
                  height: '8px',
                  borderRadius: '4px',
                  backgroundColor: 'var(--border-subtle, #E2E8F0)',
                  overflow: 'hidden',
                }}
              >
                <div
                  style={{
                    height: '100%',
                    width: `${item.percentage}%`,
                    backgroundColor:
                      item.status === 'APPROVED' ? '#10B981' : item.status === 'PENDING' ? '#F59E0B' : '#EF4444',
                  }}
                />
              </div>
            </div>
          ))}
          {!appDistribution.length && (
            <div className="admin-state-msg">No seller application records.</div>
          )}
        </div>
      </div>
    </div>
  )
}
