import { useState, useEffect, useMemo } from 'react'
import type { SellerOverviewStats, SellerActiveTab, SellerNavigateOptions, SalesTrendPoint } from '../../types'
import type { AuthUser } from '../../../../shared/types/auth'
import { formatPrice, formatCompactCurrency } from '../../../../shared/utils/currency'
import { formatDate } from '../../../../shared/utils/date'
import { getSellerAnalytics } from '../../services/sellerService'

/**
 * Format ISO date string (YYYY-MM-DD) to chart axis label (e.g. "19/11").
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
 * Format ISO date string (YYYY-MM-DD) to full DD/MM/YYYY for chart tooltip.
 */
function formatTooltipDate(isoDate: string): string {
  return formatDate(isoDate)
}

/**
 * Determine which X-axis date label indices should show text to avoid overlap and clipping.
 */
function getVisibleLabelIndices(total: number): Set<number> {
  const visible = new Set<number>()
  if (total <= 7) {
    for (let i = 0; i < total; i++) visible.add(i)
    return visible
  }
  if (total <= 14) {
    for (let i = 0; i < total; i += 2) visible.add(i)
    visible.add(total - 1)
    return visible
  }
  if (total <= 31) {
    const step = Math.ceil(total / 7)
    for (let i = 0; i < total; i += step) visible.add(i)
    visible.add(total - 1)
    return visible
  }
  const step = Math.ceil(total / 10)
  for (let i = 0; i < total; i += step) visible.add(i)
  visible.add(total - 1)
  return visible
}

export interface SellerOverviewTabProps {
  stats: SellerOverviewStats | null
  isLoading: boolean
  error: string | null
  onNavigateTab: (tab: SellerActiveTab, options?: SellerNavigateOptions) => void
  onOpenAddProductModal: () => void
  currentUser?: AuthUser
}

type TrendPeriod = 'today' | '7d' | '30d'

export function SellerOverviewTab({
  stats,
  isLoading,
  error,
  onNavigateTab,
  onOpenAddProductModal,
  currentUser,
}: SellerOverviewTabProps) {
  // Sales Trend State
  const [trendPeriod, setTrendPeriod] = useState<TrendPeriod>('30d')
  const [trendPoints, setTrendPoints] = useState<SalesTrendPoint[]>([])
  const [periodGrossRevenue, setPeriodGrossRevenue] = useState<number>(0)
  const [periodTotalOrders, setPeriodTotalOrders] = useState<number>(0)
  const [periodAov, setPeriodAov] = useState<number>(0)

  // Fetch real analytics trend data
  useEffect(() => {
    let isMounted = true

    getSellerAnalytics(trendPeriod)
      .then((data) => {
        if (!isMounted) return
        if (data && Array.isArray(data.sales_trend) && data.sales_trend.length > 0) {
          setTrendPoints(data.sales_trend)
          setPeriodGrossRevenue(data.gross_sales ?? data.total_sales ?? 0)
          setPeriodTotalOrders(data.total_orders ?? 0)
          setPeriodAov(data.average_order_value ?? 0)
        } else {
          setTrendPoints([])
          setPeriodGrossRevenue(0)
          setPeriodTotalOrders(0)
          setPeriodAov(0)
        }
      })
      .catch(() => {
        if (isMounted) {
          setTrendPoints([])
          setPeriodGrossRevenue(0)
          setPeriodTotalOrders(0)
          setPeriodAov(0)
        }
      })

    return () => {
      isMounted = false
    }
  }, [trendPeriod])

  // Display trend points with fallback baseline
  const displayTrendData = useMemo(() => {
    if (trendPoints.length > 0) {
      return trendPoints
    }
    const count = trendPeriod === 'today' ? 1 : trendPeriod === '7d' ? 7 : 30
    const now = new Date()
    const baseline: SalesTrendPoint[] = []

    for (let i = count - 1; i >= 0; i--) {
      const d = new Date()
      d.setDate(now.getDate() - i)
      baseline.push({
        date: d.toISOString().split('T')[0],
        sales: 0,
        orders: 0,
      })
    }
    return baseline
  }, [trendPoints, trendPeriod])

  // Maximum sales for bar chart height scaling (exact parity with Admin Dashboard)
  const maxTrendSales = useMemo(() => {
    if (!displayTrendData.length) return 1
    return Math.max(...displayTrendData.map((t) => Number(t.sales) || 0), 1)
  }, [displayTrendData])

  // Summary metrics for Sales Trend matching Admin layout
  const salesMetrics = useMemo(() => {
    const pts = displayTrendData || []
    if (!pts.length) return { total: 0, avg: 0, peak: 0 }
    const total = pts.reduce((sum, p) => sum + (Number(p.sales) || 0), 0)
    const peak = Math.max(...pts.map((p) => Number(p.sales) || 0), 0)
    const avg = pts.length > 0 ? Math.round(total / pts.length) : 0
    return { total, avg, peak }
  }, [displayTrendData])

  const visibleDateIndices = useMemo(
    () => getVisibleLabelIndices(displayTrendData.length),
    [displayTrendData.length]
  )

  if (isLoading) {
    return (
      <div className="seller-loading-state">
        <div className="seller-spinner" />
        <p>Loading real storefront statistics...</p>
      </div>
    )
  }

  if (error || !stats) {
    return (
      <div className="seller-card" style={{ borderColor: 'var(--status-danger-border, rgba(239, 68, 68, 0.3))' }}>
        <h3 style={{ color: 'var(--status-danger-text, #EF4444)', marginBottom: '0.5rem' }}>Unable to load dashboard data</h3>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.88rem' }}>{error || 'No stats received from backend.'}</p>
      </div>
    )
  }

  const shopInitial = stats.shop_name
    ? stats.shop_name.charAt(0).toUpperCase()
    : currentUser?.name
      ? currentUser.name.charAt(0).toUpperCase()
      : 'M'

  const awaitingShipment = stats.awaiting_shipment ?? (stats.processing_orders + stats.new_orders)
  const totalReturnsRefunds = stats.pending_returns + stats.pending_refunds
  const grossSalesVal = stats.gross_sales ?? stats.total_sales ?? 0
  const totalOrdersCount = stats.total_orders ?? (stats.completed_orders + (stats.cancelled_orders ?? 0) + awaitingShipment + (stats.shipped_orders ?? 0))

  return (
    <div className="seller-overview">
      {/* Merchant Store Header Panel */}
      <div className="seller-card seller-workspace-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
          <div
            style={{
              width: 48,
              height: 48,
              borderRadius: 8,
              backgroundColor: 'var(--seller-sidebar-active-bg, #0F172A)',
              color: 'var(--seller-sidebar-active-text, #FFFFFF)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: '1.25rem',
              fontWeight: 700,
              flexShrink: 0,
            }}
          >
            {shopInitial}
          </div>
          <div className="seller-workspace-info">
            <h2 className="seller-workspace-title">{stats.shop_name || 'My Storefront'}</h2>
            <p className="seller-workspace-desc">
              Manage catalog products, inventory levels, orders, and customer queries.
            </p>
          </div>
        </div>

        <div className="seller-workspace-actions">
          <button
            type="button"
            className="seller-btn-primary"
            onClick={onOpenAddProductModal}
          >
            + Add Product
          </button>
          <button
            type="button"
            className="seller-btn-secondary"
            onClick={() => onNavigateTab('inventory', { stockFilter: 'ALL' })}
          >
            Manage Stock
          </button>
        </div>
      </div>

      {/* KPI Cards Grid */}
      <div className="seller-kpi-grid">
        {/* 1. Products KPI Card */}
        <div
          className="seller-kpi-card"
          onClick={() => onNavigateTab('products', { productStatus: 'ALL' })}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              onNavigateTab('products', { productStatus: 'ALL' })
            }
          }}
          title="Click to view all products"
          style={{ cursor: 'pointer' }}
        >
          <div className="seller-kpi-header">
            <span className="seller-kpi-label">Products</span>
            <div className="seller-kpi-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="m7.5 4.27 9 5.15" />
                <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
              </svg>
            </div>
          </div>
          <div className="seller-kpi-value">{stats.total_products}</div>
          <div className="seller-kpi-subtext">
            <span
              className="seller-kpi-sublink"
              onClick={(e) => {
                e.stopPropagation()
                onNavigateTab('products', { productStatus: 'ACTIVE' })
              }}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.stopPropagation()
                  onNavigateTab('products', { productStatus: 'ACTIVE' })
                }
              }}
              title="Click to filter active products"
            >
              {stats.active_products} active
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
              <span>&bull;</span>
              <span
                className="seller-kpi-sublink"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateTab('products', { productStatus: 'INACTIVE' })
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateTab('products', { productStatus: 'INACTIVE' })
                  }
                }}
                title="Click to filter inactive/draft products"
              >
                {stats.inactive_products} inactive
              </span>
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
              <span>&bull;</span>
              <span
                className="seller-kpi-sublink"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateTab('inventory', { stockFilter: 'ALL' })
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateTab('inventory', { stockFilter: 'ALL' })
                  }
                }}
                title="Click to view total inventory units"
              >
                {stats.total_inventory ?? 0} units
              </span>
            </span>
          </div>
        </div>

        {/* 2. Total Orders KPI Card */}
        <div
          className="seller-kpi-card"
          onClick={() => onNavigateTab('orders', { orderStatus: 'ALL' })}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              onNavigateTab('orders', { orderStatus: 'ALL' })
            }
          }}
          title="Click to view all orders"
          style={{ cursor: 'pointer' }}
        >
          <div className="seller-kpi-header">
            <span className="seller-kpi-label">Total Orders</span>
            <div className="seller-kpi-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                <path d="M3 6h18" />
                <path d="M16 10a4 4 0 0 1-8 0" />
              </svg>
            </div>
          </div>
          <div className="seller-kpi-value">
            {totalOrdersCount}
          </div>
          <div className="seller-kpi-subtext">
            <span
              className="seller-kpi-sublink"
              role="button"
              tabIndex={0}
              title="Click to view delivered orders"
              onClick={(e) => {
                e.stopPropagation()
                onNavigateTab('orders', { orderStatus: 'DELIVERED', paymentStatus: 'ALL' })
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.stopPropagation()
                  e.preventDefault()
                  onNavigateTab('orders', { orderStatus: 'DELIVERED', paymentStatus: 'ALL' })
                }
              }}
            >
              {stats.completed_orders} delivered
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
              <span>&bull;</span>
              <span
                className="seller-kpi-sublink"
                role="button"
                tabIndex={0}
                title="Click to view cancelled orders"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateTab('orders', { orderStatus: 'CANCELLED', paymentStatus: 'ALL' })
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    e.preventDefault()
                    onNavigateTab('orders', { orderStatus: 'CANCELLED', paymentStatus: 'ALL' })
                  }
                }}
              >
                {stats.cancelled_orders ?? 0} cancelled
              </span>
            </span>
          </div>
        </div>

        {/* 3. Orders Awaiting Shipment Card */}
        <div
          className="seller-kpi-card"
          onClick={() => onNavigateTab('orders', { orderStatus: 'AWAITING_FULFILLMENT' })}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              onNavigateTab('orders', { orderStatus: 'AWAITING_FULFILLMENT' })
            }
          }}
          title="Click to view orders awaiting shipment"
          style={{ cursor: 'pointer' }}
        >
          <div className="seller-kpi-header">
            <span className="seller-kpi-label">Awaiting Shipment</span>
            <div className="seller-kpi-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="8" cy="21" r="1" />
                <circle cx="19" cy="21" r="1" />
                <path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12" />
              </svg>
            </div>
          </div>
          <div className="seller-kpi-value">{awaitingShipment}</div>
          <div className="seller-kpi-subtext">
            <span
              className="seller-kpi-sublink"
              onClick={(e) => {
                e.stopPropagation()
                onNavigateTab('orders', { orderStatus: 'AWAITING_FULFILLMENT' })
              }}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.stopPropagation()
                  onNavigateTab('orders', { orderStatus: 'AWAITING_FULFILLMENT' })
                }
              }}
              title="Click to view new unfulfilled orders"
            >
              {stats.new_orders} new
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
              <span>&bull;</span>
              <span
                className="seller-kpi-sublink"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateTab('orders', { orderStatus: 'PROCESSING' })
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateTab('orders', { orderStatus: 'PROCESSING' })
                  }
                }}
                title="Click to view packing in progress orders"
              >
                {stats.processing_orders} packing
              </span>
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
              <span>&bull;</span>
              <span
                className="seller-kpi-sublink"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateTab('orders', { orderStatus: 'SHIPPED' })
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateTab('orders', { orderStatus: 'SHIPPED' })
                  }
                }}
                title="Click to view shipped orders"
              >
                {stats.shipped_orders ?? 0} shipped
              </span>
            </span>
          </div>
        </div>

        {/* 4. Gross Sales Card */}
        <div
          className="seller-kpi-card"
          onClick={() => onNavigateTab('analytics', { analyticsSubTab: 'overview' })}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              onNavigateTab('analytics', { analyticsSubTab: 'overview' })
            }
          }}
          title="Click to view sales and revenue analytics in Overview Trends"
          style={{ cursor: 'pointer' }}
        >
          <div className="seller-kpi-header">
            <span className="seller-kpi-label">Gross Sales (MTD)</span>
            <div className="seller-kpi-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <line x1="12" x2="12" y1="2" y2="22" />
                <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
              </svg>
            </div>
          </div>
          <div className="seller-kpi-value" style={{ color: 'var(--status-success-text, #10B981)' }}>
            {formatPrice(grossSalesVal)}
          </div>
          <div className="seller-kpi-subtext">
            <span
              className="seller-kpi-sublink"
              role="button"
              tabIndex={0}
              title="Click to view orders filtered by Paid payment status"
              onClick={(e) => {
                e.stopPropagation()
                onNavigateTab('orders', { paymentStatus: 'PAID', orderStatus: 'ALL' })
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.stopPropagation()
                  e.preventDefault()
                  onNavigateTab('orders', { paymentStatus: 'PAID', orderStatus: 'ALL' })
                }
              }}
            >
              Paid: {formatPrice(stats.paid_revenue ?? 0)}
            </span>
          </div>
        </div>

        {/* 5. Returns & Refunds Card */}
        <div
          className="seller-kpi-card"
          onClick={() => onNavigateTab('returns', { subTab: 'returns', returnStatus: 'PENDING' })}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              onNavigateTab('returns', { subTab: 'returns', returnStatus: 'PENDING' })
            }
          }}
          title="Click to review pending returns"
          style={{ cursor: 'pointer' }}
        >
          <div className="seller-kpi-header">
            <span className="seller-kpi-label">Returns &amp; Refunds</span>
            <div className="seller-kpi-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
                <path d="M3 3v5h5" />
              </svg>
            </div>
          </div>
          <div className="seller-kpi-value">{totalReturnsRefunds}</div>
          <div className="seller-kpi-subtext">
            <span
              className="seller-kpi-sublink"
              onClick={(e) => {
                e.stopPropagation()
                onNavigateTab('returns', { subTab: 'returns', returnStatus: 'PENDING' })
              }}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.stopPropagation()
                  onNavigateTab('returns', { subTab: 'returns', returnStatus: 'PENDING' })
                }
              }}
              title="Click to view pending return requests"
            >
              {stats.pending_returns} returns
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
              <span>&bull;</span>
              <span
                className="seller-kpi-sublink"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateTab('returns', { subTab: 'returns', returnStatus: 'PICKUP_IN_PROGRESS' })
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateTab('returns', { subTab: 'returns', returnStatus: 'PICKUP_IN_PROGRESS' })
                  }
                }}
                title="Click to view returns in transit"
              >
                in transit
              </span>
            </span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem', whiteSpace: 'nowrap' }}>
              <span>&bull;</span>
              <span
                className="seller-kpi-sublink"
                onClick={(e) => {
                  e.stopPropagation()
                  onNavigateTab('returns', { subTab: 'refunds' })
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.stopPropagation()
                    onNavigateTab('returns', { subTab: 'refunds' })
                  }
                }}
                title="Click to view refunds under review"
              >
                {stats.pending_refunds} refunds
              </span>
            </span>
          </div>
        </div>
      </div>

      {/* Sales Trend Interactive Section (Pre-Stitch clean layout) */}
      <div className="seller-card">
        <div className="seller-card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
              <h3 className="seller-card-title" style={{ margin: 0 }}>Sales Trend</h3>
              <span className="seller-chart-legend-badge">
                <span className="seller-chart-legend-dot" style={{ backgroundColor: '#10B981' }} />
                Gross Sales
              </span>
            </div>
            <p className="seller-card-subtitle" style={{ margin: '0.25rem 0 0' }}>Daily gross revenue run rate &amp; performance</p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', flexWrap: 'wrap' }}>
            <div className="seller-chart-summary-pills">
              <div
                className="seller-chart-summary-pill is-clickable"
                onClick={() => onNavigateTab('analytics', { analyticsSubTab: 'overview' })}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateTab('analytics', { analyticsSubTab: 'overview' })}
                title="Total gross sales in period (Click to view analytics)"
              >
                <span className="pill-label">Total</span>
                <span className="pill-val">{formatCompactCurrency(salesMetrics.total)}</span>
              </div>
              <div
                className="seller-chart-summary-pill is-clickable"
                onClick={() => onNavigateTab('analytics', { analyticsSubTab: 'overview' })}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateTab('analytics', { analyticsSubTab: 'overview' })}
                title="Average gross sales per day (Click to view analytics)"
              >
                <span className="pill-label">Avg/Day</span>
                <span className="pill-val">{formatCompactCurrency(salesMetrics.avg)}</span>
              </div>
              <div
                className="seller-chart-summary-pill is-clickable"
                onClick={() => onNavigateTab('analytics', { analyticsSubTab: 'overview' })}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateTab('analytics', { analyticsSubTab: 'overview' })}
                title="Peak single-day gross sales (Click to view analytics)"
              >
                <span className="pill-label">Peak</span>
                <span className="pill-val">{formatCompactCurrency(salesMetrics.peak)}</span>
              </div>
            </div>

            <div className="seller-filter-tabs">
              <button
                type="button"
                className={`seller-filter-tab ${trendPeriod === 'today' ? 'is-active' : ''}`}
                onClick={() => setTrendPeriod('today')}
              >
                Today
              </button>
              <button
                type="button"
                className={`seller-filter-tab ${trendPeriod === '7d' ? 'is-active' : ''}`}
                onClick={() => setTrendPeriod('7d')}
              >
                Last 7 Days
              </button>
              <button
                type="button"
                className={`seller-filter-tab ${trendPeriod === '30d' ? 'is-active' : ''}`}
                onClick={() => setTrendPeriod('30d')}
              >
                Last 30 Days
              </button>
            </div>

            <button
              type="button"
              className="seller-btn-secondary seller-btn-sm"
              onClick={() => onNavigateTab('analytics', { analyticsSubTab: 'overview' })}
              title="View detailed sales analytics and trends"
              style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem' }}
            >
              <span>View Analytics</span>
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <line x1="7" y1="17" x2="17" y2="7" />
                <polyline points="7 7 17 7 17 17" />
              </svg>
            </button>
          </div>
        </div>

        {/* Trend Summary Metric Badges */}
        <div style={{ display: 'flex', gap: '1.25rem', marginBottom: '1.25rem', flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Period Gross Revenue</span>
            <span style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--status-success-text, #10B981)' }}>
              {formatPrice(periodGrossRevenue)}
            </span>
          </div>
          <div className="seller-trend-metric-divider" />
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Average Order Value</span>
            <span style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--text-primary)' }}>
              {formatPrice(periodAov)}
            </span>
          </div>
          <div className="seller-trend-metric-divider" />
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Period Orders</span>
            <span style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--text-primary)' }}>
              {periodTotalOrders}
            </span>
          </div>
        </div>

        {/* Responsive Bar Chart (Exact Visual & Interaction Parity with Admin Dashboard) */}
        <div className="seller-chart-container">
          {!displayTrendData.length ? (
            <div className="seller-empty-state" style={{ margin: 'auto', padding: '2rem 1rem' }}>
              No activity for the selected period.
            </div>
          ) : (
            <div
              className="seller-bar-chart"
              style={{
                justifyContent: displayTrendData.length <= 3 ? 'center' : 'space-between',
                gap: displayTrendData.length <= 3 ? '2rem' : '0.25rem',
              }}
            >
              {displayTrendData.map((item, idx, arr) => {
                const barHeight = item.sales > 0 ? Math.max(Math.round((item.sales / maxTrendSales) * 140), 6) : 0
                const isVisibleLabel = visibleDateIndices.has(idx)
                const formattedDate = formatChartDate(item.date)
                const tooltipDate = formatTooltipDate(item.date)
                const isSingle = arr.length <= 1
                const edgeThreshold = Math.max(1, Math.ceil(arr.length * 0.15))
                const isNearLeft = !isSingle && idx < edgeThreshold
                const isNearRight = !isSingle && idx >= arr.length - edgeThreshold
                const isClickable = item.orders > 0

                return (
                  <div
                    key={item.date}
                    className={`seller-chart-bar-group ${isClickable ? 'is-clickable' : ''}`}
                    onClick={() => {
                      if (isClickable) {
                        onNavigateTab('orders', {
                          orderStatus: 'NON_CANCELLED',
                          startDate: item.date,
                          endDate: item.date,
                        })
                      }
                    }}
                    role={isClickable ? 'button' : undefined}
                    tabIndex={isClickable ? 0 : undefined}
                    onKeyDown={(e) => {
                      if (isClickable && (e.key === 'Enter' || e.key === ' ')) {
                        onNavigateTab('orders', {
                          orderStatus: 'NON_CANCELLED',
                          startDate: item.date,
                          endDate: item.date,
                        })
                      }
                    }}
                    title={
                      isClickable
                        ? `Click to view ${item.orders} order${item.orders === 1 ? '' : 's'} for ${tooltipDate}`
                        : `${tooltipDate}: No orders`
                    }
                    style={{ cursor: isClickable ? 'pointer' : 'default' }}
                  >
                    <div
                      className={`seller-chart-tooltip ${isNearLeft ? 'is-near-left' : isNearRight ? 'is-near-right' : ''}`}
                      style={{
                        left: isNearLeft ? '0' : isNearRight ? 'auto' : '50%',
                        right: isNearRight ? '0' : 'auto',
                        transform: isNearLeft || isNearRight ? 'none' : 'translateX(-50%)',
                      }}
                    >
                      {tooltipDate}: {formatPrice(item.sales)} · {item.orders} {item.orders === 1 ? 'order' : 'orders'}
                    </div>
                    <div className="seller-chart-bar-wrapper">
                      <div
                        className="seller-chart-bar is-sales"
                        style={{ height: `${barHeight}px` }}
                        aria-label={`${tooltipDate}: ${item.sales} gross sales`}
                      />
                    </div>
                    <div className="seller-chart-date-label">
                      {isVisibleLabel ? formattedDate : '\u00A0'}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Grid: Recent Orders & Low Stock Alerts */}
      <div className="seller-two-col-grid">
        {/* Recent Orders */}
        <div className="seller-card" style={{ margin: 0 }}>
          <div className="seller-card-header">
            <div>
              <h3 className="seller-card-title">Recent Shop Orders</h3>
              <p className="seller-card-subtitle">Orders containing items from your boutique</p>
            </div>
            <button
              type="button"
              className="seller-btn-secondary seller-btn-sm"
              onClick={() => onNavigateTab('orders', { orderStatus: 'ALL' })}
            >
              View All
            </button>
          </div>

          {stats.recent_orders.length === 0 ? (
            <div className="seller-empty-state" style={{ padding: '2rem' }}>
              <p>No orders received yet. Once customers place orders, they will appear here.</p>
            </div>
          ) : (
            <div className="seller-table-container">
              <table className="seller-table">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th>Customer</th>
                    <th>Total</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {stats.recent_orders.map((item) => (
                    <tr
                      key={item.id}
                      className="seller-table-row-clickable"
                      onClick={() => onNavigateTab('orders', { orderStatus: item.fulfillment_status })}
                      title={`Click to view ${item.fulfillment_status} orders`}
                    >
                      <td>
                        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{item.product_name}</div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Qty: {item.quantity}</div>
                      </td>
                      <td>
                        <div style={{ fontSize: '0.82rem' }}>{item.customer_name}</div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{item.customer_email}</div>
                      </td>
                      <td style={{ fontWeight: 700, color: 'var(--color-primary-dark)' }}>
                        {formatPrice(item.total_item_price)}
                      </td>
                      <td>
                        <span
                          className={`status-pill ${item.fulfillment_status === 'DELIVERED' ? 'success' : item.fulfillment_status === 'SHIPPED' ? 'info' : item.fulfillment_status === 'CANCELLED' ? 'danger' : 'warning'}`}
                          onClick={(e) => {
                            e.stopPropagation()
                            onNavigateTab('orders', { orderStatus: item.fulfillment_status })
                          }}
                          role="button"
                          tabIndex={0}
                          style={{ cursor: 'pointer' }}
                          title={`Click to filter orders by ${item.fulfillment_status}`}
                        >
                          {item.fulfillment_status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Low Stock Alerts */}
        <div className="seller-card" style={{ margin: 0 }}>
          <div className="seller-card-header">
            <div>
              <h3 className="seller-card-title">Low Stock Warning</h3>
              <p className="seller-card-subtitle">Items requiring inventory replenishment</p>
            </div>
            <button
              type="button"
              className="seller-btn-secondary seller-btn-sm"
              onClick={() => onNavigateTab('inventory', { stockFilter: 'LOW_STOCK' })}
            >
              Manage Inventory
            </button>
          </div>

          {stats.low_stock_items.length === 0 ? (
            <div className="seller-empty-state" style={{ padding: '2rem' }}>
              <p style={{ color: 'var(--status-success-text, #10B981)' }}>All products currently have healthy inventory levels!</p>
            </div>
          ) : (
            <div className="seller-table-container">
              <table className="seller-table">
                <thead>
                  <tr>
                    <th>Product</th>
                    <th>Category</th>
                    <th>Stock</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {stats.low_stock_items.map((prod) => (
                    <tr
                      key={prod.id}
                      className="seller-table-row-clickable"
                      onClick={() => onNavigateTab('inventory', { stockFilter: prod.stock_quantity === 0 ? 'OUT_OF_STOCK' : 'LOW_STOCK' })}
                      title={`Click to view ${prod.stock_quantity === 0 ? 'out of stock' : 'low stock'} inventory`}
                    >
                      <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{prod.name}</td>
                      <td style={{ color: 'var(--text-muted)' }}>{prod.category_name || 'N/A'}</td>
                      <td style={{ fontWeight: 800, color: prod.stock_quantity === 0 ? '#EF4444' : '#F59E0B' }}>
                        {prod.stock_quantity}
                      </td>
                      <td>
                        <span
                          className={`status-pill ${prod.stock_quantity === 0 ? 'danger' : 'warning'}`}
                          onClick={(e) => {
                            e.stopPropagation()
                            onNavigateTab('inventory', { stockFilter: prod.stock_quantity === 0 ? 'OUT_OF_STOCK' : 'LOW_STOCK' })
                          }}
                          role="button"
                          tabIndex={0}
                          style={{ cursor: 'pointer' }}
                          title={`Click to filter inventory by ${prod.stock_quantity === 0 ? 'OUT_OF_STOCK' : 'LOW_STOCK'}`}
                        >
                          {prod.stock_quantity === 0 ? 'Out of Stock' : 'Low Stock'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
