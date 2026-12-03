import { useMemo } from 'react'
import type { AdminDashboardStatsResponse } from '../../types'
import { formatPrice, formatCompactCurrency } from '../../../../shared/utils/currency'
import { formatDate } from '../../../../shared/utils/date'
import { AdminDateFilter } from '../AdminDateFilter'

interface AdminOverviewTabProps {
  stats: AdminDashboardStatsResponse | null
  isLoading: boolean
  error: string | null
  dateRangeStart: string
  dateRangeEnd: string
  onDateRangeChange: (start: string, end: string) => void
  onNavigateToUsers: (filters?: { role?: string; approvalStatus?: string; startDate?: string; endDate?: string }) => void
  onNavigateToApplications: (statusFilter?: string) => void
  onNavigateToProducts?: (filters?: { status?: 'active' | 'inactive' | 'ALL' }) => void
  onNavigateToProductAnalytics?: (productId?: number) => void
  onNavigateToSellerAnalytics?: (sellerId?: number) => void
  onNavigateToOrders?: (filters?: {
    startDate?: string
    endDate?: string
    status?: string
    paymentStatus?: string
  }) => void
  onNavigateToSalesAnalytics?: () => void
  onNavigateToReturns?: (filters?: {
    view?: 'returns' | 'refunds'
    status?: string
    startDate?: string
    endDate?: string
  }) => void
  onNavigateToRefunds?: (filters?: {
    status?: string
    startDate?: string
    endDate?: string
  }) => void
  onNavigateToQueries?: (statusFilter?: string) => void
  onNavigateToCategories?: () => void
  onReviewApplication: (applicationId: number, decision: 'APPROVED' | 'REJECTED') => Promise<void>
  actionInProgressId: number | null
  onRetry: () => void
  onLogout?: () => void
}

/**
 * Format ISO date string (YYYY-MM-DD) to standard short DD/MM.
 */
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

/**
 * Format ISO date string (YYYY-MM-DD) to full DD/MM/YYYY for chart tooltips.
 */
function formatTooltipDate(isoDate: string): string {
  return formatDate(isoDate)
}

/**
 * Determine which X-axis date label indices should show text to avoid overlap and clipping.
 */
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

/**
 * Helper to format compact currency (e.g. ₹1.2k, ₹273k).
 */
function formatCurrencyShort(amount: number): string {
  return formatCompactCurrency(amount)
}

/**
 * Tab 1: Platform Overview & Metrics
 * Displays real-time database KPIs, SVG user registration trend charts,
 * merchant application distribution, and recent platform activity.
 */
export function AdminOverviewTab({
  stats,
  isLoading,
  error,
  dateRangeStart,
  dateRangeEnd,
  onDateRangeChange,
  onNavigateToUsers,
  onNavigateToApplications,
  onNavigateToProducts,
  onNavigateToProductAnalytics,
  onNavigateToSellerAnalytics,
  onNavigateToOrders,
  onNavigateToSalesAnalytics,
  onNavigateToReturns,
  onNavigateToRefunds,
  onNavigateToQueries,
  onNavigateToCategories,
  onReviewApplication,
  actionInProgressId,
  onRetry,
  onLogout,
}: AdminOverviewTabProps) {
  // Compute maximum count for SVG bar chart scaling
  const maxTrendCount = useMemo(() => {
    if (!stats?.registration_trends || stats.registration_trends.length === 0) return 10
    const counts = stats.registration_trends.map((t) => t.count)
    return Math.max(...counts, 5)
  }, [stats])
  const maxActivitySales = useMemo(
    () => Math.max(...(stats?.activity_trends || []).map((item) => Number(item.gross_sales) || 0), 1),
    [stats]
  )

  // Summary metrics for User Registration Trends
  const regMetrics = useMemo(() => {
    const trends = stats?.registration_trends || []
    if (!trends.length) return { total: 0, avg: '0', peak: 0 }
    const total = trends.reduce((acc, t) => acc + (t.count || 0), 0)
    const peak = Math.max(...trends.map((t) => t.count || 0), 0)
    const avg = trends.length > 0 ? (total / trends.length).toFixed(1) : '0'
    return { total, avg, peak }
  }, [stats?.registration_trends])

  // Summary metrics for Paid Gross Sales Trend
  const salesMetrics = useMemo(() => {
    const trends = stats?.activity_trends || []
    if (!trends.length) return { total: 0, avg: 0, peak: 0 }
    const total = trends.reduce((acc, t) => acc + (Number(t.gross_sales) || 0), 0)
    const peak = Math.max(...trends.map((t) => Number(t.gross_sales) || 0), 0)
    const avg = trends.length > 0 ? Math.round(total / trends.length) : 0
    return { total, avg, peak }
  }, [stats?.activity_trends])

  const visibleRegIndices = useMemo(
    () => getVisibleLabelIndices(stats?.registration_trends?.length || 0),
    [stats?.registration_trends]
  )

  const visibleSalesIndices = useMemo(
    () => getVisibleLabelIndices(stats?.activity_trends?.length || 0),
    [stats?.activity_trends]
  )

  if (error) {
    const isAuthError =
      error.toLowerCase().includes('auth') ||
      error.toLowerCase().includes('session') ||
      error.toLowerCase().includes('privilege') ||
      error.toLowerCase().includes('token')

    return (
      <div className="admin-card">
        <div className="admin-state-box">
          <div
            className="admin-state-icon"
            style={{ backgroundColor: 'rgba(239, 68, 68, 0.15)', color: 'var(--status-danger-text)' }}
          >
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="8" x2="12" y2="12" />
              <line x1="12" y1="16" x2="12.01" y2="16" />
            </svg>
          </div>
          <div className="admin-error-title">Failed to Load Dashboard Statistics</div>
          <div className="admin-state-msg">{error}</div>
          <div style={{ display: 'flex', gap: '0.75rem', marginTop: '1rem', justifyContent: 'center' }}>
            <button type="button" className="admin-btn-retry" onClick={onRetry}>
              Retry Request
            </button>
            {isAuthError && onLogout && (
              <button
                type="button"
                className="admin-btn-retry"
                style={{
                  backgroundColor: 'rgba(239, 68, 68, 0.15)',
                  color: 'var(--status-danger-text)',
                  borderColor: 'rgba(239, 68, 68, 0.4)',
                }}
                onClick={onLogout}
              >
                Sign In Again
              </button>
            )}
          </div>
        </div>
      </div>
    )
  }

  if (isLoading && !stats) {
    return (
      <div className="admin-card">
        <div className="admin-state-box">
          <div className="admin-spinner" style={{ marginBottom: '0.75rem' }} />
          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>Loading Platform Metrics...</div>
          <div className="admin-state-msg">Retrieving operational data and merchant statistics.</div>
        </div>
      </div>
    )
  }

  return (
    <>
      <AdminDateFilter
        startDate={dateRangeStart}
        endDate={dateRangeEnd}
        onDateRangeChange={onDateRangeChange}
        isLoading={isLoading}
        title="Platform Overview"
      />

      <div
        className="admin-overview-data-container"
        style={{
          opacity: isLoading ? 0.6 : 1,
          transition: 'opacity 0.2s ease',
          pointerEvents: isLoading ? 'none' : 'auto',
        }}
      >
        {/* 1. Core Platform Statistics Grid */}
        <div className="admin-stats-grid">
          {/* Total Users */}
          <div
            className="admin-stat-card is-clickable"
            onClick={() => onNavigateToUsers()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToUsers()}
            title="Click to view and manage all registered users"
          >
            <div className="admin-stat-card-header">
              <span className="admin-stat-label">Total Users</span>
              <div className="admin-stat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
                  <circle cx="9" cy="7" r="4" />
                  <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
                  <path d="M16 3.13a4 4 0 0 1 0 7.75" />
                </svg>
              </div>
            </div>
            <div className="admin-stat-value">{stats?.overview?.total_users ?? 0}</div>
            <div className="admin-stat-sub">
              <span
                className="is-clickable"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateToUsers({ role: 'BUYER' })
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateToUsers({ role: 'BUYER' })
                  }
                }}
                title="Click to view registered buyers"
              >
                <span style={{ color: 'var(--color-purple)', fontWeight: 600 }}>{stats?.overview?.total_buyers ?? 0}</span> buyers
              </span>
              <span style={{ opacity: 0.4 }}>•</span>
              <span
                className="is-clickable"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateToUsers({ role: 'SELLER', approvalStatus: 'APPROVED' })
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateToUsers({ role: 'SELLER', approvalStatus: 'APPROVED' })
                  }
                }}
                title="Click to view approved active sellers"
              >
                <span style={{ color: 'var(--status-success-text)', fontWeight: 600 }}>{stats?.overview?.approved_sellers ?? 0}</span> approved sellers
              </span>
            </div>
          </div>

          {/* Seller Submissions */}
          <div
            className="admin-stat-card is-clickable"
            onClick={() => onNavigateToApplications('ALL')}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToApplications('ALL')}
            title="Click to view and review seller applications"
          >
            <div className="admin-stat-card-header">
              <span className="admin-stat-label">Seller Submissions</span>
              <div className="admin-stat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                  <polyline points="14 2 14 8 20 8" />
                  <line x1="16" y1="13" x2="8" y2="13" />
                  <line x1="16" y1="17" x2="8" y2="17" />
                  <polyline points="10 9 9 9 8 9" />
                </svg>
              </div>
            </div>
            <div className="admin-stat-value">{stats?.overview?.total_applications ?? 0}</div>
            <div className="admin-stat-sub">
              <span
                className="is-clickable"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateToApplications('PENDING')
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateToApplications('PENDING')
                  }
                }}
                title="Click to view pending seller applications"
              >
                <span style={{ color: 'var(--status-warning-text, #F59E0B)', fontWeight: 600 }}>{stats?.overview?.pending_applications ?? 0}</span> pending
              </span>
              <span style={{ opacity: 0.4 }}>•</span>
              <span
                className="is-clickable"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateToApplications('APPROVED')
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateToApplications('APPROVED')
                  }
                }}
                title="Click to view approved seller applications"
              >
                <span style={{ color: 'var(--status-success-text, #059669)', fontWeight: 600 }}>{stats?.overview?.approved_applications ?? 0}</span> approved
              </span>
              <span style={{ opacity: 0.4 }}>•</span>
              <span
                className="is-clickable"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateToApplications('REJECTED')
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateToApplications('REJECTED')
                  }
                }}
                title="Click to view rejected seller applications"
              >
                <span style={{ color: 'var(--status-danger-text, #DC2626)', fontWeight: 600 }}>{stats?.overview?.rejected_applications ?? 0}</span> rejected
              </span>
            </div>
          </div>

          {/* Seller Products */}
          <div
            className={`admin-stat-card ${onNavigateToProducts ? 'is-clickable' : ''}`}
            onClick={() => onNavigateToProducts?.()}
            role={onNavigateToProducts ? 'button' : undefined}
            tabIndex={onNavigateToProducts ? 0 : undefined}
            onKeyDown={(e) => onNavigateToProducts && (e.key === 'Enter' || e.key === ' ') && onNavigateToProducts()}
            title="Click to view seller products catalog"
          >
            <div className="admin-stat-card-header">
              <span className="admin-stat-label">Marketplace Catalog</span>
              <div className="admin-stat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="m7.5 4.27 9 5.15" />
                  <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
                  <path d="m3.3 7 8.7 5 8.7-5" />
                  <path d="M12 22V12" />
                </svg>
              </div>
            </div>
            <div className="admin-stat-value">{stats?.overview?.total_products || 0}</div>
            <div className="admin-stat-sub">
              <span
                className={onNavigateToProducts ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToProducts) {
                    e.stopPropagation()
                    onNavigateToProducts({ status: 'active' })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (onNavigateToProducts && (e.key === 'Enter' || e.key === ' ')) {
                    e.stopPropagation()
                    onNavigateToProducts({ status: 'active' })
                  }
                }}
                title="Click to view active products"
              >
                <span style={{ color: 'var(--status-success-text)', fontWeight: 600 }}>{stats?.overview?.active_products ?? 0}</span> active
              </span>
              <span style={{ opacity: 0.4 }}>•</span>
              <span
                className={onNavigateToProducts ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToProducts) {
                    e.stopPropagation()
                    onNavigateToProducts({ status: 'inactive' })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (onNavigateToProducts && (e.key === 'Enter' || e.key === ' ')) {
                    e.stopPropagation()
                    onNavigateToProducts({ status: 'inactive' })
                  }
                }}
                title="Click to view inactive products"
              >
                <span style={{ color: 'var(--text-muted)', fontWeight: 600 }}>{stats?.overview?.inactive_products ?? 0}</span> inactive
              </span>
            </div>
          </div>

          {/* Orders */}
          <div
            className={`admin-stat-card ${onNavigateToOrders ? 'is-clickable' : ''}`}
            onClick={() => onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'ALL' })}
            role={onNavigateToOrders ? 'button' : undefined}
            tabIndex={onNavigateToOrders ? 0 : undefined}
            onKeyDown={(e) => onNavigateToOrders && (e.key === 'Enter' || e.key === ' ') && onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'ALL' })}
            title="Click to view orders filtered by selected period"
          >
            <div className="admin-stat-card-header">
              <span className="admin-stat-label">Orders · Period</span>
              <div className="admin-stat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="8" cy="21" r="1" />
                  <circle cx="19" cy="21" r="1" />
                  <path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12" />
                </svg>
              </div>
            </div>
            <div className="admin-stat-value">{stats?.overview?.total_orders ?? 0}</div>
            <div className="admin-stat-sub">
              <span
                className={onNavigateToOrders ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToOrders) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'IN_PROGRESS' })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (onNavigateToOrders && (e.key === 'Enter' || e.key === ' ')) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'IN_PROGRESS' })
                  }
                }}
                title="Click to view in-progress orders"
              >
                <span style={{ color: 'var(--status-warning-text, #D97706)', fontWeight: 600 }}>{stats?.overview?.pending_orders ?? 0}</span> in progress
              </span>
              <span style={{ opacity: 0.4 }}>•</span>
              <span
                className={onNavigateToOrders ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToOrders) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'DELIVERED' })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (onNavigateToOrders && (e.key === 'Enter' || e.key === ' ')) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'DELIVERED' })
                  }
                }}
                title="Click to view completed orders"
              >
                <span style={{ color: 'var(--status-success-text, #059669)', fontWeight: 600 }}>{stats?.overview?.completed_orders ?? 0}</span> completed
              </span>
              <span style={{ opacity: 0.4 }}>•</span>
              <span
                className={onNavigateToOrders ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToOrders) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'CANCELLED' })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (onNavigateToOrders && (e.key === 'Enter' || e.key === ' ')) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'CANCELLED' })
                  }
                }}
                title="Click to view cancelled orders"
              >
                <span style={{ color: 'var(--status-danger-text, #DC2626)', fontWeight: 600 }}>{stats?.overview?.cancelled_orders ?? 0}</span> cancelled
              </span>
            </div>
          </div>

          {/* Gross Sales */}
          <div
            className={`admin-stat-card ${(onNavigateToSalesAnalytics || onNavigateToOrders) ? 'is-clickable' : ''}`}
            onClick={() => (onNavigateToSalesAnalytics ? onNavigateToSalesAnalytics() : onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'PAID' }))}
            role={onNavigateToSalesAnalytics || onNavigateToOrders ? 'button' : undefined}
            tabIndex={onNavigateToSalesAnalytics || onNavigateToOrders ? 0 : undefined}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (onNavigateToSalesAnalytics ? onNavigateToSalesAnalytics() : onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'PAID' }))}
            title="Click to view sales and revenue analytics"
          >
            <div className="admin-stat-card-header">
              <span className="admin-stat-label">Gross Sales · Period</span>
              <div className="admin-stat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <line x1="12" y1="2" x2="12" y2="22" />
                  <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
                </svg>
              </div>
            </div>
            <div className="admin-stat-value" style={{ color: 'var(--status-success-text, #10B981)' }}>
              {formatPrice(stats?.overview?.gross_sales ?? 0)}
            </div>
            <div className="admin-stat-sub">
              <span
                className={onNavigateToSalesAnalytics ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToSalesAnalytics) {
                    e.stopPropagation()
                    onNavigateToSalesAnalytics()
                  }
                }}
                title="Click to explore sales analytics breakdown"
              >
                Paid item totals before refunds →
              </span>
            </div>
          </div>

          {/* Payments */}
          <div
            className={`admin-stat-card ${onNavigateToOrders ? 'is-clickable' : ''}`}
            onClick={() => onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'PAID' })}
            role={onNavigateToOrders ? 'button' : undefined}
            tabIndex={onNavigateToOrders ? 0 : undefined}
            onKeyDown={(e) => onNavigateToOrders && (e.key === 'Enter' || e.key === ' ') && onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'PAID' })}
            title="Click to view paid order transactions for selected period"
          >
            <div className="admin-stat-card-header">
              <span className="admin-stat-label">Payments · Period</span>
              <div className="admin-stat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <rect x="1" y="4" width="22" height="16" rx="2" ry="2" />
                  <line x1="1" y1="10" x2="23" y2="10" />
                </svg>
              </div>
            </div>
            <div className="admin-stat-value">{stats?.overview?.completed_payments ?? 0} paid</div>
            <div className="admin-stat-sub">
              <span
                className={onNavigateToOrders ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToOrders) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'PENDING' })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (onNavigateToOrders && (e.key === 'Enter' || e.key === ' ')) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'PENDING' })
                  }
                }}
                title="Click to view pending payments"
              >
                <span style={{ color: 'var(--status-warning-text, #D97706)', fontWeight: 600 }}>{stats?.overview?.pending_payments ?? 0}</span> pending
              </span>
              <span style={{ opacity: 0.4 }}>•</span>
              <span
                className={onNavigateToOrders ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToOrders) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'FAILED' })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (onNavigateToOrders && (e.key === 'Enter' || e.key === ' ')) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'FAILED' })
                  }
                }}
                title="Click to view failed payments"
              >
                <span style={{ color: 'var(--status-danger-text, #DC2626)', fontWeight: 600 }}>{stats?.overview?.failed_payments ?? 0}</span> failed
              </span>
              <span style={{ opacity: 0.4 }}>•</span>
              <span
                className={onNavigateToOrders ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToOrders) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'REFUNDED' })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (onNavigateToOrders && (e.key === 'Enter' || e.key === ' ')) {
                    e.stopPropagation()
                    onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: 'REFUNDED' })
                  }
                }}
                title="Click to view refunded payments"
              >
                <span style={{ color: 'var(--color-purple, #7C3AED)', fontWeight: 600 }}>{stats?.overview?.refunded_payments ?? 0}</span> refunded
              </span>
            </div>
          </div>

          {/* Returns & Refunds */}
          <div
            className={`admin-stat-card ${(onNavigateToReturns || onNavigateToRefunds) ? 'is-clickable' : ''}`}
            onClick={() => (onNavigateToReturns ? onNavigateToReturns({ view: 'returns', startDate: dateRangeStart, endDate: dateRangeEnd }) : onNavigateToRefunds?.({ startDate: dateRangeStart, endDate: dateRangeEnd }))}
            role={onNavigateToReturns || onNavigateToRefunds ? 'button' : undefined}
            tabIndex={onNavigateToReturns || onNavigateToRefunds ? 0 : undefined}
            onKeyDown={(e) => (onNavigateToReturns || onNavigateToRefunds) && (e.key === 'Enter' || e.key === ' ') && (onNavigateToReturns ? onNavigateToReturns({ view: 'returns', startDate: dateRangeStart, endDate: dateRangeEnd }) : onNavigateToRefunds?.({ startDate: dateRangeStart, endDate: dateRangeEnd }))}
            title="Click to manage customer returns & refunds"
          >
            <div className="admin-stat-card-header">
              <span className="admin-stat-label">Returns &amp; Refunds</span>
              <div className="admin-stat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                  <path d="M3 3v5h5" />
                </svg>
              </div>
            </div>
            <div
              className="admin-stat-value is-clickable"
              onClick={(e) => {
                if (onNavigateToReturns) {
                  e.stopPropagation()
                  onNavigateToReturns({ view: 'returns', startDate: dateRangeStart, endDate: dateRangeEnd })
                }
              }}
              title="Click to view return records for this period"
            >
              {stats?.overview?.return_requests ?? 0} returns
            </div>
            <div className="admin-stat-sub">
              <span
                className={(onNavigateToRefunds || onNavigateToReturns) ? 'is-clickable' : undefined}
                onClick={(e) => {
                  e.stopPropagation()
                  if (onNavigateToRefunds) {
                    onNavigateToRefunds({ startDate: dateRangeStart, endDate: dateRangeEnd })
                  } else if (onNavigateToReturns) {
                    onNavigateToReturns({ view: 'refunds', startDate: dateRangeStart, endDate: dateRangeEnd })
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    if (onNavigateToRefunds) {
                      onNavigateToRefunds({ startDate: dateRangeStart, endDate: dateRangeEnd })
                    } else if (onNavigateToReturns) {
                      onNavigateToReturns({ view: 'refunds', startDate: dateRangeStart, endDate: dateRangeEnd })
                    }
                  }
                }}
                title="Click to view refund requests for this period"
              >
                <span style={{ color: 'var(--status-danger-text)', fontWeight: 600 }}>{stats?.overview?.refund_requests ?? 0}</span> refund requests recorded
              </span>
            </div>
          </div>

          {/* Customer Queries */}
          <div
            className={`admin-stat-card ${onNavigateToQueries ? 'is-clickable' : ''}`}
            onClick={() => onNavigateToQueries?.('ALL')}
            role={onNavigateToQueries ? 'button' : undefined}
            tabIndex={onNavigateToQueries ? 0 : undefined}
            onKeyDown={(e) => onNavigateToQueries && (e.key === 'Enter' || e.key === ' ') && onNavigateToQueries('ALL')}
            title="Click to resolve customer queries & support tickets"
          >
            <div className="admin-stat-card-header">
              <span className="admin-stat-label">Customer Queries</span>
              <div className="admin-stat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                </svg>
              </div>
            </div>
            <div className="admin-stat-value">{stats?.overview?.customer_queries ?? 0}</div>
            <div className="admin-stat-sub">
              <span
                className={onNavigateToQueries ? 'is-clickable' : undefined}
                onClick={(e) => {
                  if (onNavigateToQueries) {
                    e.stopPropagation()
                    onNavigateToQueries('OPEN')
                  }
                }}
                title="Click to filter by open support queries"
              >
                Support records created in this period →
              </span>
            </div>
          </div>
        </div>

        {/* 2. Visual Charts Row: Registration Trends & Application Distribution */}
        <div className="admin-charts-grid">
          {/* SVG Registration Trends Bar Chart */}
          <div className="admin-card">
            <div className="admin-card-header">
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                  <h3 className="admin-card-title">User Registration Trends</h3>
                  <span className="admin-chart-legend-badge">
                    <span className="admin-chart-legend-dot" style={{ backgroundColor: 'var(--color-purple)' }} />
                    Registrations
                  </span>
                </div>
                <p className="admin-card-subtitle">Daily new user registrations</p>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                <div className="admin-chart-summary-pills">
                  <div
                    className="admin-chart-summary-pill is-clickable"
                    onClick={() => onNavigateToUsers()}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToUsers()}
                    title="Total registrations in period (Click to view users)"
                  >
                    <span className="pill-label">Total</span>
                    <span className="pill-val">{regMetrics.total}</span>
                  </div>
                  <div
                    className="admin-chart-summary-pill is-clickable"
                    onClick={() => onNavigateToUsers()}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToUsers()}
                    title="Average registrations per day (Click to view users)"
                  >
                    <span className="pill-label">Avg/Day</span>
                    <span className="pill-val">{regMetrics.avg}</span>
                  </div>
                  <div
                    className="admin-chart-summary-pill is-clickable"
                    onClick={() => onNavigateToUsers()}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToUsers()}
                    title="Peak single-day registrations (Click to view users)"
                  >
                    <span className="pill-label">Peak</span>
                    <span className="pill-val">{regMetrics.peak}</span>
                  </div>
                </div>
                <button
                  type="button"
                  className="admin-section-nav-btn"
                  onClick={() => onNavigateToUsers()}
                  title="View registered users"
                >
                  <span>Users</span>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="7" y1="17" x2="17" y2="7" />
                    <polyline points="7 7 17 7 17 17" />
                  </svg>
                </button>
              </div>
            </div>

            <div className="admin-chart-container">
              {!stats?.registration_trends || stats.registration_trends.length === 0 ? (
                <div style={{ margin: 'auto', color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                  No historical trend records found.
                </div>
              ) : (
                <div className="admin-bar-chart">
                  {stats.registration_trends.map((item, idx, arr) => {
                    const barHeight = item.count > 0 ? Math.max(Math.round((item.count / maxTrendCount) * 140), 6) : 0
                    const isVisibleLabel = visibleRegIndices.has(idx)
                    const formattedDate = formatChartDate(item.date)
                    const tooltipDate = formatTooltipDate(item.date)
                    const isFirst = idx <= 1
                    const isLast = idx >= arr.length - 2

                    return (
                      <div
                        key={item.date}
                        className="admin-chart-bar-group is-clickable"
                        onClick={() => onNavigateToUsers({ startDate: item.date, endDate: item.date })}
                        role="button"
                        tabIndex={0}
                        onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToUsers({ startDate: item.date, endDate: item.date })}
                        title={`Click to view users registered on ${tooltipDate} (${item.count} users)`}
                      >
                        <div
                          className="admin-chart-tooltip"
                          style={{
                            left: isFirst ? '0' : isLast ? 'auto' : '50%',
                            right: isLast ? '0' : 'auto',
                            transform: isFirst || isLast ? 'none' : 'translateX(-50%)',
                          }}
                        >
                          {tooltipDate}: {item.count} {item.count === 1 ? 'user' : 'users'}
                        </div>
                        <div className="admin-chart-bar-wrapper">
                          <div
                            className="admin-chart-bar"
                            style={{ height: `${barHeight}px` }}
                            aria-label={`${tooltipDate}: ${item.count} users`}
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

          {/* Seller Application Distribution Progress Breakdown */}
          <div className="admin-card">
            <div className="admin-card-header">
              <div>
                <h3 className="admin-card-title">Seller Applications Status</h3>
                <p className="admin-card-subtitle">Distribution across review stages</p>
              </div>
              <button
                type="button"
                className="admin-section-nav-btn"
                onClick={() => onNavigateToApplications('ALL')}
                title="View all seller applications"
              >
                <span>Applications</span>
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <line x1="7" y1="17" x2="17" y2="7" />
                  <polyline points="7 7 17 7 17 17" />
                </svg>
              </button>
            </div>

            <div className="admin-dist-list">
              {stats?.application_distribution?.map((item) => {
                const isApproved = item.status === 'APPROVED'
                const isPending = item.status === 'PENDING'
                const isDraft = item.status === 'DRAFT'
                const color = isApproved
                  ? 'var(--status-success-text)'
                  : isPending
                    ? 'var(--status-warning-text)'
                    : isDraft
                      ? 'var(--color-purple)'
                      : 'var(--status-danger-text)'

                return (
                  <div
                    key={item.status}
                    className="admin-dist-item is-clickable"
                    onClick={() => onNavigateToApplications(item.status)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateToApplications(item.status)}
                    title={`View ${item.status.toLowerCase()} seller applications`}
                  >
                    <div className="admin-dist-header">
                      <span className="admin-dist-label">
                        <span className="admin-dist-dot" style={{ backgroundColor: color }} />
                        {item.status.charAt(0) + item.status.slice(1).toLowerCase()}
                      </span>
                      <span style={{ fontWeight: 700, color: 'var(--text-primary)', display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}>
                        {item.count} ({item.percentage}%)
                        <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ opacity: 0.5 }}>
                          <polyline points="9 18 15 12 9 6" />
                        </svg>
                      </span>
                    </div>
                    <div className="admin-dist-bar-track">
                      <div
                        className="admin-dist-bar-fill"
                        style={{
                          width: `${item.percentage}%`,
                          backgroundColor: color,
                        }}
                      />
                    </div>
                  </div>
                )
              })}
            </div>

            <div style={{ marginTop: 'auto', paddingTop: '1.25rem' }}>
              <button
                type="button"
                className="admin-btn-retry"
                style={{
                  width: '100%',
                  justifyContent: 'center',
                  borderColor: stats?.overview?.pending_applications ? 'var(--status-warning-text)' : 'var(--border-medium, rgba(0,0,0,0.15))',
                  color: stats?.overview?.pending_applications ? 'var(--status-warning-text)' : 'var(--text-primary)',
                  backgroundColor: stats?.overview?.pending_applications
                    ? 'rgba(245, 158, 11, 0.1)'
                    : 'var(--bg-surface-hover)',
                }}
                onClick={() => onNavigateToApplications(stats?.overview?.pending_applications ? 'PENDING' : 'ALL')}
              >
                Review Pending Applications {stats?.overview?.pending_applications ? `(${stats.overview.pending_applications})` : ''} →
              </button>
            </div>
          </div>
        </div>

        <div className="admin-charts-grid">
          <div className="admin-card">
            <div className="admin-card-header">
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                  <h3 className="admin-card-title">Paid Gross Sales Trend</h3>
                  <span className="admin-chart-legend-badge">
                    <span className="admin-chart-legend-dot" style={{ backgroundColor: 'var(--status-success-text)' }} />
                    Paid Sales (₹)
                  </span>
                </div>
                <p className="admin-card-subtitle">Paid, non-cancelled order item value; excludes shipping and refunds</p>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                <div className="admin-chart-summary-pills">
                  <div
                    className={`admin-chart-summary-pill ${(onNavigateToSalesAnalytics || onNavigateToOrders) ? 'is-clickable' : ''}`}
                    onClick={() => (onNavigateToSalesAnalytics ? onNavigateToSalesAnalytics() : onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'NON_CANCELLED', paymentStatus: 'PAID' }))}
                    role={onNavigateToSalesAnalytics || onNavigateToOrders ? 'button' : undefined}
                    tabIndex={onNavigateToSalesAnalytics || onNavigateToOrders ? 0 : undefined}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (onNavigateToSalesAnalytics ? onNavigateToSalesAnalytics() : onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'NON_CANCELLED', paymentStatus: 'PAID' }))}
                    title="Total gross sales in period (Click to view sales)"
                  >
                    <span className="pill-label">Total</span>
                    <span className="pill-val">{formatCurrencyShort(salesMetrics.total)}</span>
                  </div>
                  <div
                    className={`admin-chart-summary-pill ${(onNavigateToSalesAnalytics || onNavigateToOrders) ? 'is-clickable' : ''}`}
                    onClick={() => (onNavigateToSalesAnalytics ? onNavigateToSalesAnalytics() : onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'NON_CANCELLED', paymentStatus: 'PAID' }))}
                    role={onNavigateToSalesAnalytics || onNavigateToOrders ? 'button' : undefined}
                    tabIndex={onNavigateToSalesAnalytics || onNavigateToOrders ? 0 : undefined}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (onNavigateToSalesAnalytics ? onNavigateToSalesAnalytics() : onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'NON_CANCELLED', paymentStatus: 'PAID' }))}
                    title="Average gross sales per day (Click to view sales)"
                  >
                    <span className="pill-label">Avg/Day</span>
                    <span className="pill-val">{formatCurrencyShort(salesMetrics.avg)}</span>
                  </div>
                  <div
                    className={`admin-chart-summary-pill ${(onNavigateToSalesAnalytics || onNavigateToOrders) ? 'is-clickable' : ''}`}
                    onClick={() => (onNavigateToSalesAnalytics ? onNavigateToSalesAnalytics() : onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'NON_CANCELLED', paymentStatus: 'PAID' }))}
                    role={onNavigateToSalesAnalytics || onNavigateToOrders ? 'button' : undefined}
                    tabIndex={onNavigateToSalesAnalytics || onNavigateToOrders ? 0 : undefined}
                    onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (onNavigateToSalesAnalytics ? onNavigateToSalesAnalytics() : onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, status: 'NON_CANCELLED', paymentStatus: 'PAID' }))}
                    title="Peak single-day gross sales (Click to view sales)"
                  >
                    <span className="pill-label">Peak</span>
                    <span className="pill-val">{formatCurrencyShort(salesMetrics.peak)}</span>
                  </div>
                </div>
                {onNavigateToOrders && (
                  <button
                    type="button"
                    className="admin-section-nav-btn"
                    onClick={() => onNavigateToOrders()}
                    title="View orders and sales"
                  >
                    <span>Orders</span>
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                      <line x1="7" y1="17" x2="17" y2="7" />
                      <polyline points="7 7 17 7 17 17" />
                    </svg>
                  </button>
                )}
              </div>
            </div>
            <div className="admin-chart-container">
              {!stats?.activity_trends?.length ? (
                <div className="admin-state-msg">No activity for the selected period.</div>
              ) : (
                <div className="admin-bar-chart">
                  {stats.activity_trends.map((item, idx, arr) => {
                    const barHeight = item.gross_sales > 0 ? Math.max(Math.round((item.gross_sales / maxActivitySales) * 140), 6) : 0
                    const isVisibleLabel = visibleSalesIndices.has(idx)
                    const formattedDate = formatChartDate(item.date)
                    const tooltipDate = formatTooltipDate(item.date)
                    const isFirst = idx <= 1
                    const isLast = idx >= arr.length - 2

                    return (
                      <div
                        key={item.date}
                        className={`admin-chart-bar-group ${onNavigateToOrders ? 'is-clickable' : ''}`}
                        onClick={() => onNavigateToOrders?.({ startDate: item.date, endDate: item.date, status: 'NON_CANCELLED', paymentStatus: 'PAID' })}
                        role={onNavigateToOrders ? 'button' : undefined}
                        tabIndex={onNavigateToOrders ? 0 : undefined}
                        onKeyDown={(e) => onNavigateToOrders && (e.key === 'Enter' || e.key === ' ') && onNavigateToOrders({ startDate: item.date, endDate: item.date, status: 'NON_CANCELLED', paymentStatus: 'PAID' })}
                        title={`Click to view orders for ${tooltipDate}`}
                      >
                        <div
                          className="admin-chart-tooltip"
                          style={{
                            left: isFirst ? '0' : isLast ? 'auto' : '50%',
                            right: isLast ? '0' : 'auto',
                            transform: isFirst || isLast ? 'none' : 'translateX(-50%)',
                          }}
                        >
                          {tooltipDate}: {formatPrice(item.gross_sales)} · {item.orders} {item.orders === 1 ? 'order' : 'orders'}
                        </div>
                        <div className="admin-chart-bar-wrapper">
                          <div
                            className="admin-chart-bar admin-chart-bar-sales"
                            style={{ height: `${barHeight}px` }}
                            aria-label={`${tooltipDate}: ${item.gross_sales} gross sales`}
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

          <div className="admin-card">
            <div className="admin-card-header">
              <div>
                <h3 className="admin-card-title">Order &amp; Payment Status</h3>
                <p className="admin-card-subtitle">Counts for the selected date range</p>
              </div>
              {onNavigateToOrders && (
                <button
                  type="button"
                  className="admin-section-nav-btn"
                  onClick={() => onNavigateToOrders()}
                  title="View orders oversight"
                >
                  <span>Orders</span>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="7" y1="17" x2="17" y2="7" />
                    <polyline points="7 7 17 7 17 17" />
                  </svg>
                </button>
              )}
            </div>
            <div className="admin-dashboard-distributions">
              <section>
                <h4>Orders</h4>
                {stats?.order_status_distribution?.length ? stats.order_status_distribution.map((item) => (
                  <div
                    className={`admin-dashboard-distribution-row ${onNavigateToOrders ? 'is-clickable' : ''}`}
                    key={`order-${item.label}`}
                    onClick={() => onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, status: item.label })}
                    role={onNavigateToOrders ? 'button' : undefined}
                    tabIndex={onNavigateToOrders ? 0 : undefined}
                    onKeyDown={(e) => onNavigateToOrders && (e.key === 'Enter' || e.key === ' ') && onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, status: item.label })}
                    title={`Click to view ${item.label.replaceAll('_', ' ')} orders`}
                  >
                    <span>{item.label.replaceAll('_', ' ')}</span>
                    <strong>{item.count}</strong>
                  </div>
                )) : <p className="admin-state-msg">No orders in this period.</p>}
              </section>
              <section>
                <h4>Payments</h4>
                {stats?.payment_status_distribution?.length ? stats.payment_status_distribution.map((item) => (
                  <div
                    className={`admin-dashboard-distribution-row ${onNavigateToOrders ? 'is-clickable' : ''}`}
                    key={`payment-${item.label}`}
                    onClick={() => onNavigateToOrders?.({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: item.label })}
                    role={onNavigateToOrders ? 'button' : undefined}
                    tabIndex={onNavigateToOrders ? 0 : undefined}
                    onKeyDown={(e) => onNavigateToOrders && (e.key === 'Enter' || e.key === ' ') && onNavigateToOrders({ startDate: dateRangeStart, endDate: dateRangeEnd, paymentStatus: item.label })}
                    title={`Click to view ${item.label.replaceAll('_', ' ')} payment orders`}
                  >
                    <span>{item.label.replaceAll('_', ' ')}</span>
                    <strong>{item.count}</strong>
                  </div>
                )) : <p className="admin-state-msg">No payment records in this period.</p>}
              </section>
            </div>
          </div>
        </div>

        <div className="admin-tables-grid">
          <div className="admin-card">
            <div className="admin-card-header">
              <div>
                <h3 className="admin-card-title">Top Products</h3>
                <p className="admin-card-subtitle">By paid item value in the selected period</p>
              </div>
              {onNavigateToProductAnalytics ? (
                <button
                  type="button"
                  className="admin-section-nav-btn"
                  onClick={() => onNavigateToProductAnalytics()}
                  title="View product analytics"
                >
                  <span>Product Analytics</span>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="7" y1="17" x2="17" y2="7" />
                    <polyline points="7 7 17 7 17 17" />
                  </svg>
                </button>
              ) : onNavigateToProducts && (
                <button
                  type="button"
                  className="admin-section-nav-btn"
                  onClick={() => onNavigateToProducts()}
                  title="View seller products"
                >
                  <span>Products</span>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="7" y1="17" x2="17" y2="7" />
                    <polyline points="7 7 17 7 17 17" />
                  </svg>
                </button>
              )}
            </div>
            <div className="admin-table-container">
              <table className="admin-table">
                <thead><tr><th>Product</th><th>Seller</th><th>Units</th><th>Gross sales</th></tr></thead>
                <tbody>
                  {stats?.top_products?.length ? stats.top_products.map((item) => (
                    <tr
                      key={item.product_id}
                      className={onNavigateToProductAnalytics || onNavigateToProducts ? 'is-clickable' : undefined}
                      onClick={() => {
                        if (onNavigateToProductAnalytics) {
                          onNavigateToProductAnalytics(item.product_id)
                        } else {
                          onNavigateToProducts?.()
                        }
                      }}
                      title={`Click to view product analytics for ${item.product_name}`}
                    >
                      <td><span style={{ fontWeight: 600 }}>{item.product_name}</span></td>
                      <td>{item.seller_name}</td>
                      <td>{item.units_sold}</td>
                      <td><strong>{formatPrice(item.gross_sales)}</strong></td>
                    </tr>
                  )) : <tr><td colSpan={4}>No paid product sales in this period.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
          <div className="admin-card">
            <div className="admin-card-header">
              <div>
                <h3 className="admin-card-title">Top Sellers</h3>
                <p className="admin-card-subtitle">By paid item value in the selected period</p>
              </div>
              {onNavigateToSellerAnalytics ? (
                <button
                  type="button"
                  className="admin-section-nav-btn"
                  onClick={() => onNavigateToSellerAnalytics()}
                  title="View seller analytics"
                >
                  <span>Seller Analytics</span>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="7" y1="17" x2="17" y2="7" />
                    <polyline points="7 7 17 7 17 17" />
                  </svg>
                </button>
              ) : (
                <button
                  type="button"
                  className="admin-section-nav-btn"
                  onClick={() => onNavigateToUsers({ role: 'SELLER', approvalStatus: 'APPROVED' })}
                  title="View registered sellers"
                >
                  <span>Users</span>
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="7" y1="17" x2="17" y2="7" />
                    <polyline points="7 7 17 7 17 17" />
                  </svg>
                </button>
              )}
            </div>
            <div className="admin-table-container">
              <table className="admin-table">
                <thead><tr><th>Seller</th><th>Orders</th><th>Gross sales</th></tr></thead>
                <tbody>
                  {stats?.top_sellers?.length ? stats.top_sellers.map((item) => (
                    <tr
                      key={item.seller_id}
                      className="is-clickable"
                      onClick={() => {
                        if (onNavigateToSellerAnalytics) {
                          onNavigateToSellerAnalytics(item.seller_id)
                        } else {
                          onNavigateToUsers({ role: 'SELLER' })
                        }
                      }}
                      title={`Click to view seller analytics for ${item.shop_name}`}
                    >
                      <td><div><span style={{ fontWeight: 600 }}>{item.shop_name}</span></div><small style={{ color: 'var(--text-muted)' }}>{item.seller_name}</small></td>
                      <td>{item.orders}</td>
                      <td><strong>{formatPrice(item.gross_sales)}</strong></td>
                    </tr>
                  )) : <tr><td colSpan={3}>No paid seller sales in this period.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div className="admin-card">
          <div className="admin-card-header">
            <div>
              <h3 className="admin-card-title">Product Category Distribution</h3>
              <p className="admin-card-subtitle">Current product catalog, independent of date filter</p>
            </div>
            {onNavigateToCategories && (
              <button
                type="button"
                className="admin-section-nav-btn"
                onClick={onNavigateToCategories}
                title="Manage product categories"
              >
                <span>Categories</span>
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <line x1="7" y1="17" x2="17" y2="7" />
                  <polyline points="7 7 17 7 17 17" />
                </svg>
              </button>
            )}
          </div>
          <div className="admin-dashboard-category-list">
            {(stats?.product_category_distribution || []).map((item) => (
              <div
                className={`admin-dashboard-distribution-row ${onNavigateToCategories ? 'is-clickable' : ''}`}
                key={item.label}
                onClick={onNavigateToCategories}
                role={onNavigateToCategories ? 'button' : undefined}
                tabIndex={onNavigateToCategories ? 0 : undefined}
                onKeyDown={(e) => onNavigateToCategories && (e.key === 'Enter' || e.key === ' ') && onNavigateToCategories()}
                title="Click to manage categories"
              >
                <span>{item.label}</span>
                <strong>{item.count}</strong>
              </div>
            ))}
            {!stats?.product_category_distribution?.length && <p className="admin-state-msg">No product categories found.</p>}
          </div>
        </div>

        {/* 3. Recent Activity Split Tables */}
        <div className="admin-tables-grid">
          {/* Recent Users Table */}
          <div className="admin-card">
            <div className="admin-card-header">
              <div>
                <h3 className="admin-card-title">Recent User Registrations</h3>
                <p className="admin-card-subtitle">Latest members joined</p>
              </div>
              <button type="button" className="admin-tab-btn" onClick={() => onNavigateToUsers()}>
                View All →
              </button>
            </div>

            <div className="admin-table-container">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>User</th>
                    <th>Role</th>
                    <th>Joined</th>
                  </tr>
                </thead>
                <tbody>
                  {!stats?.recent_users || stats.recent_users.length === 0 ? (
                    <tr>
                      <td colSpan={3} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
                        No registered user records found.
                      </td>
                    </tr>
                  ) : (
                    stats.recent_users.map((u) => (
                      <tr
                        key={u.id}
                        className="is-clickable"
                        onClick={() => onNavigateToUsers({ role: u.role })}
                        title={`Click to view ${u.role} in user management`}
                      >
                        <td>
                          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{u.name}</div>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>{u.email}</div>
                        </td>
                        <td>
                          <span className={`admin-role-pill admin-role-${u.role}`}>
                            {u.role}
                          </span>
                        </td>
                        <td>{formatDate(u.created_at)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* Recent Seller Applications Table */}
          <div className="admin-card">
            <div className="admin-card-header">
              <div>
                <h3 className="admin-card-title">Recent Seller Submissions</h3>
                <p className="admin-card-subtitle">Merchant storefront applications</p>
              </div>
              <button
                type="button"
                className="admin-tab-btn"
                onClick={() => onNavigateToApplications('ALL')}
              >
                Manage →
              </button>
            </div>

            <div className="admin-table-container">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>Storefront</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {!stats?.recent_applications || stats.recent_applications.length === 0 ? (
                    <tr>
                      <td colSpan={3} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
                        No merchant applications submitted yet.
                      </td>
                    </tr>
                  ) : (
                    stats.recent_applications.map((app) => (
                      <tr
                        key={app.id}
                        className="is-clickable"
                        onClick={() => onNavigateToApplications(app.status)}
                        title={`Click to view ${app.status} seller applications`}
                      >
                        <td>
                          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{app.shop_name}</div>
                          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                            {app.applicant_name} ({app.applicant_email})
                          </div>
                        </td>
                        <td>
                          <span className={`admin-status-pill admin-status-${app.status}`}>
                            {app.status}
                          </span>
                        </td>
                        <td>
                          {app.status === 'PENDING' ? (
                            <button
                              type="button"
                              className="admin-action-btn-approve"
                              onClick={() => onReviewApplication(app.id, 'APPROVED')}
                              disabled={actionInProgressId === app.id}
                            >
                              {actionInProgressId === app.id ? '...' : 'Approve'}
                            </button>
                          ) : (
                            <span style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                              {formatDate(app.created_at)}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </>
  )
}
