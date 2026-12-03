import React, { useState, useEffect, useMemo, useRef } from 'react'
import type { SellerAnalyticsData, SellerActiveTab, SellerNavigateOptions } from '../../types'
import { getSellerAnalytics } from '../../services/sellerService'
import { formatPrice, formatCompactCurrency as formatCurrencyShort } from '../../../../shared/utils/currency'
import { formatDate } from '../../../../shared/utils/date'
import { SellerNotification } from '../notifications/SellerNotification'
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification'
import { SellerProfitabilityView } from './SellerProfitabilityView'
import { SellerDemandInsightsView } from './SellerDemandInsightsView'
import { SellerShippingAnalyticsView } from './SellerShippingAnalyticsView'
import { SellerCustomerInsightsView } from './SellerCustomerInsightsView'

interface SellerAnalyticsTabProps {
  onNavigateTab?: (tab: SellerActiveTab, options?: SellerNavigateOptions) => void
  initialSubTab?: 'overview' | 'profitability' | 'demand' | 'shipping' | 'customers'
}

type AnalyticsPeriod = 'today' | '7d' | '30d' | '90d' | 'year' | 'all' | 'custom'

/**
 * Format currency in Indian Rupees (INR / ₹) with comma grouping.
 */
function formatCurrency(amount: number, showDecimals = false): string {
  return formatPrice(amount, { showDecimals })
}

/**
 * Format ISO date string (YYYY-MM-DD) to chart axis label (e.g. "Nov 06").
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

export const SellerAnalyticsTab: React.FC<SellerAnalyticsTabProps> = ({ onNavigateTab, initialSubTab }) => {
  const [period, setPeriod] = useState<AnalyticsPeriod>('30d')
  const [customStartDate, setCustomStartDate] = useState<string>('')
  const [customEndDate, setCustomEndDate] = useState<string>('')
  const [data, setData] = useState<SellerAnalyticsData | null>(null)
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [analyticsSubTab, setAnalyticsSubTab] = useState<'overview' | 'profitability' | 'demand' | 'shipping' | 'customers'>(initialSubTab || 'overview')

  const [prevInitialSubTab, setPrevInitialSubTab] = useState(initialSubTab)
  if (initialSubTab !== prevInitialSubTab) {
    setPrevInitialSubTab(initialSubTab)
    if (initialSubTab) {
      setAnalyticsSubTab(initialSubTab)
    }
  }
  const [refreshTrigger, setRefreshTrigger] = useState<number>(0)
  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3000)

  const overviewRequestIdRef = useRef<number>(0)
  const [fetchedOverviewKey, setFetchedOverviewKey] = useState<string>('')

  const effectivePeriod = period
  const effectiveStartDate: string | undefined = period === 'custom' && customStartDate ? customStartDate : undefined
  const effectiveEndDate: string | undefined = period === 'custom' && customEndDate ? customEndDate : undefined
  const overviewFetchKey = `${effectivePeriod}_${effectiveStartDate || ''}_${effectiveEndDate || ''}_${refreshTrigger}`

  useEffect(() => {
    if (effectivePeriod === 'custom' && (!effectiveStartDate || !effectiveEndDate)) {
      Promise.resolve().then(() => {
        setIsLoading(false)
      })
      return
    }

    const currentReqId = ++overviewRequestIdRef.current
    Promise.resolve().then(() => {
      if (currentReqId === overviewRequestIdRef.current) {
        setIsLoading(true)
      }
    })

    getSellerAnalytics(effectivePeriod, effectiveStartDate, effectiveEndDate)
      .then((res) => {
        if (currentReqId === overviewRequestIdRef.current) {
          setData(res)
          setFetchedOverviewKey(overviewFetchKey)
          setIsLoading(false)
        }
      })
      .catch((err: unknown) => {
        if (currentReqId === overviewRequestIdRef.current) {
          const msg = err instanceof Error ? err.message : 'Failed to load merchant analytics'
          showError(msg)
          setIsLoading(false)
        }
      })
  }, [effectivePeriod, effectiveStartDate, effectiveEndDate, refreshTrigger, overviewFetchKey, showError])

  const handlePeriodChange = (newPeriod: AnalyticsPeriod) => {
    setPeriod(newPeriod)
  }

  const handleRefresh = () => {
    setRefreshTrigger((prev) => prev + 1)
    showSuccess('Analytics refreshed with latest store metrics.')
  }

  // Visual scaling helpers for Sales Trend
  const salesTrend = useMemo(() => data?.sales_trend || [], [data?.sales_trend])
  const maxTrendSales = useMemo(() => {
    return salesTrend.reduce((max, pt) => Math.max(max, pt.sales), 0) || 1
  }, [salesTrend])

  const totalPeriodSales = useMemo(() => {
    return salesTrend.reduce((sum, pt) => sum + pt.sales, 0)
  }, [salesTrend])

  const avgDailySales = useMemo(() => {
    return salesTrend.length > 0 ? totalPeriodSales / salesTrend.length : 0
  }, [salesTrend, totalPeriodSales])

  const visibleSalesIndices = useMemo(() => {
    return getVisibleLabelIndices(salesTrend.length)
  }, [salesTrend.length])

  // Visual scaling helpers for Orders Trend
  const ordersTrend = useMemo(() => data?.orders_trend || [], [data?.orders_trend])
  const maxTrendOrders = useMemo(() => {
    return ordersTrend.reduce((max, pt) => Math.max(max, pt.orders), 0) || 1
  }, [ordersTrend])

  const totalPeriodOrders = useMemo(() => {
    return ordersTrend.reduce((sum, pt) => sum + pt.orders, 0)
  }, [ordersTrend])

  const visibleOrdersIndices = useMemo(() => {
    return getVisibleLabelIndices(ordersTrend.length)
  }, [ordersTrend.length])

  // Max product revenue for progress bar scaling
  const maxProductRevenue = useMemo(() => {
    return data?.top_products?.reduce((max, p) => Math.max(max, p.revenue), 0) || 1
  }, [data?.top_products])

  const grossSales = data?.gross_sales ?? data?.total_sales ?? 0
  const paidRevenue = data?.paid_revenue ?? 0
  const netEarnings = data?.seller_earnings ?? Math.max(0, paidRevenue - (data?.refunds_amount ?? 0))

  return (
    <div className="seller-analytics-tab">
      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />


      {/* Analytics Subtab Navigation */}
      <div
        className="seller-subtab-nav"
        style={{
          display: 'flex',
          gap: '0.5rem',
          borderBottom: '1px solid var(--border-subtle, rgba(0, 0, 0, 0.08))',
          paddingBottom: '0.75rem',
          marginBottom: '1.25rem',
          overflowX: 'auto',
        }}
      >
        <button
          type="button"
          className={`seller-filter-tab ${analyticsSubTab === 'overview' ? 'is-active' : ''}`}
          onClick={() => setAnalyticsSubTab('overview')}
          style={{ fontSize: '0.85rem', padding: '0.45rem 0.9rem' }}
        >
          Overview Trends
        </button>
        <button
          type="button"
          className={`seller-filter-tab ${analyticsSubTab === 'profitability' ? 'is-active' : ''}`}
          onClick={() => setAnalyticsSubTab('profitability')}
          style={{ fontSize: '0.85rem', padding: '0.45rem 0.9rem' }}
        >
          Profitability &amp; Margins
        </button>
        <button
          type="button"
          className={`seller-filter-tab ${analyticsSubTab === 'demand' ? 'is-active' : ''}`}
          onClick={() => setAnalyticsSubTab('demand')}
          style={{ fontSize: '0.85rem', padding: '0.45rem 0.9rem' }}
        >
          Product Demand Insights
        </button>
        <button
          type="button"
          className={`seller-filter-tab ${analyticsSubTab === 'shipping' ? 'is-active' : ''}`}
          onClick={() => setAnalyticsSubTab('shipping')}
          style={{ fontSize: '0.85rem', padding: '0.45rem 0.9rem' }}
        >
          Logistics &amp; Shipping
        </button>
        <button
          type="button"
          className={`seller-filter-tab ${analyticsSubTab === 'customers' ? 'is-active' : ''}`}
          onClick={() => setAnalyticsSubTab('customers')}
          style={{ fontSize: '0.85rem', padding: '0.45rem 0.9rem' }}
        >
          Customer Insights
        </button>
      </div>

      {/* Authoritative Global Timeframe Selector for All Analytics Subtabs */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1.25rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
          <span style={{ fontSize: '0.82rem', fontWeight: 600, color: 'var(--seller-text-secondary, #64748B)' }}>
            Timeframe:
          </span>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
            {(
              [
                { id: 'today', label: 'Today' },
                { id: '7d', label: '7 Days' },
                { id: '30d', label: '30 Days' },
                { id: '90d', label: '90 Days' },
                { id: 'year', label: 'This Year' },
                { id: 'all', label: 'All Time' },
                { id: 'custom', label: 'Custom' },
              ] as const
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => handlePeriodChange(opt.id)}
                className={`seller-period-btn ${period === opt.id ? 'is-active' : ''}`}
                style={{ fontSize: '0.8rem', padding: '0.35rem 0.8rem' }}
              >
                {opt.label}
              </button>
            ))}
          </div>
          {period === 'custom' && (
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', marginLeft: '0.35rem', flexWrap: 'wrap' }}>
              <input
                type="date"
                aria-label="Start Date"
                value={customStartDate}
                onChange={(e) => setCustomStartDate(e.target.value)}
                style={{
                  fontSize: '0.78rem',
                  padding: '0.25rem 0.45rem',
                  borderRadius: '6px',
                  border: '1px solid var(--border-medium, #CBD5E1)',
                  backgroundColor: 'var(--input-bg, var(--bg-surface))',
                  color: 'var(--text-primary)',
                }}
              />
              <span style={{ fontSize: '0.78rem', color: 'var(--text-muted, #64748B)' }}>to</span>
              <input
                type="date"
                aria-label="End Date"
                value={customEndDate}
                onChange={(e) => setCustomEndDate(e.target.value)}
                style={{
                  fontSize: '0.78rem',
                  padding: '0.25rem 0.45rem',
                  borderRadius: '6px',
                  border: '1px solid var(--border-medium, #CBD5E1)',
                  backgroundColor: 'var(--input-bg, var(--bg-surface))',
                  color: 'var(--text-primary)',
                }}
              />
            </div>
          )}
        </div>
        <span style={{ fontSize: '0.78rem', color: 'var(--seller-text-muted, #94A3B8)' }}>
          {period === 'today'
            ? 'Showing live metrics for today'
            : period === '7d'
              ? 'Showing metrics for past 7 days'
              : period === '30d'
                ? 'Showing metrics for past 30 days'
                : period === '90d'
                  ? 'Showing metrics for past 90 days'
                  : period === 'year'
                    ? 'Showing metrics for this year'
                    : period === 'all'
                      ? 'Showing all-time historical metrics'
                      : customStartDate && customEndDate
                        ? `Showing metrics from ${customStartDate} to ${customEndDate}`
                        : 'Select start and end dates'}
        </span>
      </div>

      <div style={{ display: analyticsSubTab === 'profitability' ? 'block' : 'none' }}>
        <SellerProfitabilityView
          period={effectivePeriod}
          startDate={effectiveStartDate}
          endDate={effectiveEndDate}
          refreshTrigger={refreshTrigger}
          isActive={analyticsSubTab === 'profitability'}
          onNavigateTab={onNavigateTab}
        />
      </div>
      <div style={{ display: analyticsSubTab === 'demand' ? 'block' : 'none' }}>
        <SellerDemandInsightsView
          period={effectivePeriod}
          startDate={effectiveStartDate}
          endDate={effectiveEndDate}
          refreshTrigger={refreshTrigger}
          isActive={analyticsSubTab === 'demand'}
          onNavigateTab={onNavigateTab}
        />
      </div>
      <div style={{ display: analyticsSubTab === 'shipping' ? 'block' : 'none' }}>
        <SellerShippingAnalyticsView
          period={effectivePeriod}
          startDate={effectiveStartDate}
          endDate={effectiveEndDate}
          refreshTrigger={refreshTrigger}
          isActive={analyticsSubTab === 'shipping'}
          onNavigateTab={onNavigateTab}
        />
      </div>
      <div style={{ display: analyticsSubTab === 'customers' ? 'block' : 'none' }}>
        <SellerCustomerInsightsView
          period={effectivePeriod}
          startDate={effectiveStartDate}
          endDate={effectiveEndDate}
          refreshTrigger={refreshTrigger}
          isActive={analyticsSubTab === 'customers'}
          onNavigateTab={onNavigateTab}
        />
      </div>

      <div style={{ display: analyticsSubTab === 'overview' ? 'block' : 'none' }}>
        {isLoading && (!data || fetchedOverviewKey !== overviewFetchKey) ? (
          <div className="seller-loading-state" style={{ minHeight: '40vh' }}>
            <div className="seller-spinner" />
            <p>Calculating store performance &amp; sales data from database...</p>
          </div>
        ) : !data ? (
          <div className="seller-card" style={{ textAlign: 'center', padding: '3rem' }}>
            <p style={{ color: 'var(--seller-text-muted)' }}>Unable to load analytics data at this time.</p>
            <button
              type="button"
              className="seller-btn-primary"
              onClick={handleRefresh}
              style={{ marginTop: '1rem' }}
            >
              Try Again
            </button>
          </div>
        ) : (
          <>
            {/* Top KPI Cards */}
            <div className="seller-kpi-grid" style={{ marginBottom: '1.25rem' }}>
              {/* Gross Revenue */}
              <div className="seller-kpi-card">
                <div className="seller-kpi-header">
                  <span className="seller-kpi-label">Gross Sales</span>
                  <div className="seller-kpi-icon" style={{ backgroundColor: 'var(--status-success-bg, rgba(16, 185, 129, 0.12))', color: 'var(--status-success-text, #10B981)' }}>
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <line x1="12" x2="12" y1="2" y2="22" />
                      <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
                    </svg>
                  </div>
                </div>
                <div className="seller-kpi-value" style={{ color: 'var(--status-success-text, #10B981)', fontFamily: 'ui-monospace, monospace' }}>
                  {formatCurrency(grossSales)}
                </div>
                <div className="seller-kpi-subtext" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.25rem' }}>
                  <span>Across {data.total_orders} total orders</span>
                  <span style={{ fontWeight: 600, color: 'var(--seller-text-secondary)' }}>
                    Paid: {formatCurrencyShort(paidRevenue)}
                  </span>
                </div>
              </div>

              {/* Seller Earnings */}
              <div className="seller-kpi-card">
                <div className="seller-kpi-header">
                  <span className="seller-kpi-label">Net Seller Earnings</span>
                  <div className="seller-kpi-icon" style={{ backgroundColor: 'var(--status-info-bg, rgba(59, 130, 246, 0.12))', color: 'var(--status-info-text, #3B82F6)' }}>
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <rect x="2" y="4" width="20" height="16" rx="2" />
                      <line x1="2" y1="10" x2="22" y2="10" />
                    </svg>
                  </div>
                </div>
                <div className="seller-kpi-value" style={{ color: 'var(--status-success-text, #059669)', fontFamily: 'ui-monospace, monospace' }}>
                  {formatCurrency(netEarnings)}
                </div>
                <div className="seller-kpi-subtext">
                  {data.refunds_amount > 0 ? (
                    <span style={{ color: 'var(--status-danger-text, #EF4444)' }}>
                      Refunds deducted: -{formatCurrency(data.refunds_amount)}
                    </span>
                  ) : (
                    <span>Zero refund deductions in period</span>
                  )}
                </div>
              </div>

              {/* Total Orders & AOV */}
              <div
                className="seller-kpi-card"
                onClick={() =>
                  onNavigateTab?.('orders', {
                    orderStatus: 'NON_CANCELLED',
                    startDate: data.period_start ?? effectiveStartDate ?? undefined,
                    endDate: data.period_end ?? effectiveEndDate ?? undefined,
                  })
                }
                style={{ cursor: onNavigateTab ? 'pointer' : 'default' }}
                title="Click to view contributing orders for this period"
              >
                <div className="seller-kpi-header">
                  <span className="seller-kpi-label">Orders &amp; AOV</span>
                  <div className="seller-kpi-icon" style={{ backgroundColor: 'rgba(99, 102, 241, 0.12)', color: '#6366F1' }}>
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <circle cx="8" cy="21" r="1" />
                      <circle cx="19" cy="21" r="1" />
                      <path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12" />
                    </svg>
                  </div>
                </div>
                <div className="seller-kpi-value">
                  {data.total_orders}{' '}
                  <span style={{ fontSize: '0.85rem', fontWeight: 500, color: 'var(--seller-text-muted)' }}>
                    (AOV: {formatCurrency(data.average_order_value)})
                  </span>
                </div>
                <div className="seller-kpi-subtext">
                  {data.delivered_orders} delivered &bull; {data.processing_orders + data.ready_to_ship_orders} in progress
                </div>
              </div>

              {/* Catalog & Inventory Units */}
              <div
                className="seller-kpi-card"
                onClick={() => onNavigateTab?.('inventory', { stockFilter: 'ALL' })}
                style={{ cursor: onNavigateTab ? 'pointer' : 'default' }}
                title="Click to view all inventory"
              >
                <div className="seller-kpi-header">
                  <span className="seller-kpi-label">Stock &amp; Catalog</span>
                  <div className="seller-kpi-icon" style={{ backgroundColor: 'rgba(245, 158, 11, 0.12)', color: '#F59E0B' }}>
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
                      <polyline points="3.27 6.96 12 12.01 20.73 6.96" />
                      <line x1="12" y1="22.08" x2="12" y2="12" />
                    </svg>
                  </div>
                </div>
                <div className="seller-kpi-value">
                  {data.total_inventory ?? 0}{' '}
                  <span style={{ fontSize: '0.85rem', fontWeight: 500, color: 'var(--seller-text-muted)' }}>
                    units
                  </span>
                </div>
                <div className="seller-kpi-subtext">
                  {data.active_products} active listings
                  {data.low_stock_products > 0 && (
                    <span style={{ color: 'var(--status-warning-text, #F59E0B)', fontWeight: 600 }}>
                      {' '}&bull; {data.low_stock_products} low stock
                    </span>
                  )}
                  {data.out_of_stock_products > 0 && (
                    <span style={{ color: 'var(--status-danger-text, #EF4444)', fontWeight: 600 }}>
                      {' '}&bull; {data.out_of_stock_products} out
                    </span>
                  )}
                </div>
              </div>
            </div>

            {/* Dual Charts Grid: Sales Velocity & Orders Velocity */}
            <div className="seller-charts-grid">
              {/* Sales Velocity Chart */}
              <div className="seller-card" style={{ margin: 0 }}>
                <div className="seller-card-header" style={{ flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div>
                    <h3 className="seller-card-title">Sales Trend</h3>
                    <p className="seller-card-subtitle">Daily gross sales volume across selected period</p>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                    <div className="seller-chart-legend-badge">
                      <span className="seller-chart-legend-dot" style={{ backgroundColor: '#10B981' }} />
                      Gross Sales
                    </div>
                    <div className="seller-chart-summary-pills">
                      <div className="seller-chart-summary-pill">
                        <span className="pill-label">Total:</span>
                        <span className="pill-val">{formatCurrencyShort(totalPeriodSales)}</span>
                      </div>
                      <div className="seller-chart-summary-pill">
                        <span className="pill-label">Avg/Day:</span>
                        <span className="pill-val">{formatCurrencyShort(avgDailySales)}</span>
                      </div>
                    </div>
                  </div>
                </div>

                {salesTrend.length === 0 || maxTrendSales === 0 ? (
                  <div className="seller-empty-state" style={{ padding: '3rem 1rem' }}>
                    <p>No sales activity recorded during this period.</p>
                  </div>
                ) : (
                  <div className="seller-chart-responsive-wrap">
                    <div className="seller-chart-container">
                      <div className="seller-bar-chart">
                        {salesTrend.map((pt, idx, arr) => {
                          const barHeight = pt.sales > 0
                            ? Math.max(Math.round((pt.sales / maxTrendSales) * 140), 6)
                            : 0
                          const isVisibleLabel = visibleSalesIndices.has(idx)
                          const formattedDate = formatChartDate(pt.date)
                          const tooltipDate = formatTooltipDate(pt.date)
                          const isSingle = arr.length <= 1
                          const edgeThreshold = Math.max(1, Math.ceil(arr.length * 0.15))
                          const isNearLeft = !isSingle && idx < edgeThreshold
                          const isNearRight = !isSingle && idx >= arr.length - edgeThreshold
                          const isFirstLabel = !isSingle && idx === 0
                          const isLastLabel = !isSingle && idx === arr.length - 1

                          return (
                            <div
                              key={pt.date}
                              className={`seller-chart-bar-group ${pt.orders > 0 ? 'is-clickable' : ''}`}
                              onClick={() => {
                                if (pt.orders > 0) {
                                  onNavigateTab?.('orders', {
                                    orderStatus: 'NON_CANCELLED',
                                    startDate: pt.date,
                                    endDate: pt.date,
                                  })
                                }
                              }}
                              onKeyDown={(e) => {
                                if (pt.orders > 0 && (e.key === 'Enter' || e.key === ' ')) {
                                  e.preventDefault()
                                  onNavigateTab?.('orders', {
                                    orderStatus: 'NON_CANCELLED',
                                    startDate: pt.date,
                                    endDate: pt.date,
                                  })
                                }
                              }}
                              role={pt.orders > 0 ? 'button' : undefined}
                              tabIndex={pt.orders > 0 ? 0 : undefined}
                              style={{ cursor: pt.orders > 0 ? 'pointer' : 'default' }}
                              title={`${tooltipDate}: ${formatCurrency(pt.sales)} (${pt.orders} orders)`}
                            >
                              <div
                                className={`seller-chart-tooltip ${isNearLeft ? 'is-near-left' : isNearRight ? 'is-near-right' : ''}`}
                                style={{
                                  left: isNearLeft ? '0' : isNearRight ? 'auto' : '50%',
                                  right: isNearRight ? '0' : 'auto',
                                  transform: isNearLeft || isNearRight ? 'none' : 'translateX(-50%)',
                                }}
                              >
                                <div style={{ fontWeight: 700, marginBottom: '2px' }}>{tooltipDate}</div>
                                <div>Gross: {formatCurrency(pt.sales)}</div>
                                <div style={{ color: 'var(--seller-text-muted)' }}>Orders: {pt.orders}</div>
                              </div>
                              <div className="seller-chart-bar-wrapper">
                                <div
                                  className="seller-chart-bar is-sales"
                                  style={{ height: `${barHeight}px` }}
                                  aria-label={`${tooltipDate}: ${formatCurrency(pt.sales)}`}
                                />
                              </div>
                              <div
                                className={`seller-chart-date-label ${isFirstLabel ? 'is-first-label' : isLastLabel ? 'is-last-label' : ''}`}
                                style={{
                                  transform: isFirstLabel
                                    ? 'translateX(max(0px, calc(50% - 6px)))'
                                    : isLastLabel
                                      ? 'translateX(min(0px, calc(-50% + 6px)))'
                                      : undefined,
                                }}
                              >
                                {isVisibleLabel ? formattedDate : '\u00A0'}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Orders Volume Chart */}
              <div className="seller-card" style={{ margin: 0 }}>
                <div className="seller-card-header" style={{ flexWrap: 'wrap', gap: '0.5rem' }}>
                  <div>
                    <h3 className="seller-card-title">Orders Trend</h3>
                    <p className="seller-card-subtitle">Daily order volume &amp; fulfillment progress</p>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                    <div className="seller-chart-legend-badge">
                      <span className="seller-chart-legend-dot" style={{ backgroundColor: '#6366F1' }} />
                      Orders Placed
                    </div>
                    <div className="seller-chart-summary-pills">
                      <div className="seller-chart-summary-pill">
                        <span className="pill-label">Total:</span>
                        <span className="pill-val">{totalPeriodOrders}</span>
                      </div>
                      <div className="seller-chart-summary-pill">
                        <span className="pill-label">Delivered:</span>
                        <span className="pill-val">{data.delivered_orders}</span>
                      </div>
                    </div>
                  </div>
                </div>

                {ordersTrend.length === 0 || maxTrendOrders === 0 ? (
                  <div className="seller-empty-state" style={{ padding: '3rem 1rem' }}>
                    <p>No order transactions placed during this period.</p>
                  </div>
                ) : (
                  <div className="seller-chart-responsive-wrap">
                    <div className="seller-chart-container">
                      <div className="seller-bar-chart">
                        {ordersTrend.map((pt, idx, arr) => {
                          const barHeight = pt.orders > 0
                            ? Math.max(Math.round((pt.orders / maxTrendOrders) * 140), 6)
                            : 0
                          const isVisibleLabel = visibleOrdersIndices.has(idx)
                          const formattedDate = formatChartDate(pt.date)
                          const tooltipDate = formatTooltipDate(pt.date)
                          const isSingle = arr.length <= 1
                          const edgeThreshold = Math.max(1, Math.ceil(arr.length * 0.15))
                          const isNearLeft = !isSingle && idx < edgeThreshold
                          const isNearRight = !isSingle && idx >= arr.length - edgeThreshold
                          const isFirstLabel = !isSingle && idx === 0
                          const isLastLabel = !isSingle && idx === arr.length - 1

                          const deliveredCount = pt.delivered ?? pt.delivered_orders ?? 0
                          const inProgressCount = pt.in_progress ?? pt.in_progress_orders ?? 0
                          return (
                            <div
                              key={pt.date}
                              className={`seller-chart-bar-group ${pt.orders > 0 ? 'is-clickable' : ''}`}
                              onClick={() => {
                                if (pt.orders > 0) {
                                  onNavigateTab?.('orders', {
                                    orderStatus: 'ALL',
                                    startDate: pt.date,
                                    endDate: pt.date,
                                  })
                                }
                              }}
                              onKeyDown={(e) => {
                                if (pt.orders > 0 && (e.key === 'Enter' || e.key === ' ')) {
                                  e.preventDefault()
                                  onNavigateTab?.('orders', {
                                    orderStatus: 'ALL',
                                    startDate: pt.date,
                                    endDate: pt.date,
                                  })
                                }
                              }}
                              role={pt.orders > 0 ? 'button' : undefined}
                              tabIndex={pt.orders > 0 ? 0 : undefined}
                              style={{ cursor: pt.orders > 0 ? 'pointer' : 'default' }}
                              title={`${tooltipDate}: ${pt.orders} orders (${deliveredCount} delivered)`}
                            >
                              <div
                                className={`seller-chart-tooltip ${isNearLeft ? 'is-near-left' : isNearRight ? 'is-near-right' : ''}`}
                                style={{
                                  left: isNearLeft ? '0' : isNearRight ? 'auto' : '50%',
                                  right: isNearRight ? '0' : 'auto',
                                  transform: isNearLeft || isNearRight ? 'none' : 'translateX(-50%)',
                                }}
                              >
                                <div style={{ fontWeight: 700, marginBottom: '2px' }}>{tooltipDate}</div>
                                <div>Total Orders: {pt.orders}</div>
                                <div style={{ color: '#10B981' }}>Delivered: {deliveredCount}</div>
                                {inProgressCount > 0 && (
                                  <div style={{ color: '#F59E0B' }}>In Progress: {inProgressCount}</div>
                                )}
                              </div>
                              <div className="seller-chart-bar-wrapper">
                                <div
                                  className="seller-chart-bar is-orders"
                                  style={{ height: `${barHeight}px` }}
                                  aria-label={`${tooltipDate}: ${pt.orders} orders`}
                                />
                              </div>
                              <div
                                className={`seller-chart-date-label ${isFirstLabel ? 'is-first-label' : isLastLabel ? 'is-last-label' : ''}`}
                                style={{
                                  transform: isFirstLabel
                                    ? 'translateX(max(0px, calc(50% - 6px)))'
                                    : isLastLabel
                                      ? 'translateX(min(0px, calc(-50% + 6px)))'
                                      : undefined,
                                }}
                              >
                                {isVisibleLabel ? formattedDate : '\u00A0'}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>



            {/* Two-Column Grid: Fulfillment Breakdown & Top Products */}
            <div className="seller-two-col-grid">
              {/* Fulfillment Pipeline Breakdown */}
              <div className="seller-card" style={{ margin: 0 }}>
                <div className="seller-card-header">
                  <div>
                    <h3 className="seller-card-title">Fulfillment Pipeline</h3>
                    <p className="seller-card-subtitle">Active distribution of merchant order items</p>
                  </div>
                  <button
                    type="button"
                    className="seller-btn-secondary seller-btn-sm"
                    onClick={() => onNavigateTab?.('orders', { orderStatus: 'ALL' })}
                  >
                    Manage Orders
                  </button>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem', marginTop: '0.5rem' }}>
                  <div
                    role="button"
                    tabIndex={0}
                    style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.65rem 0.85rem', backgroundColor: 'var(--bg-surface-hover, #F8FAFC)', borderRadius: '8px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer', transition: 'all 0.15s ease' }}
                    onClick={() => onNavigateTab?.('orders', { orderStatus: 'PENDING' })}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        onNavigateTab?.('orders', { orderStatus: 'PENDING' })
                      }
                    }}
                    title="Filter: Pending Dispatch Orders"
                  >
                    <span style={{ fontSize: '0.85rem', color: 'var(--seller-text-primary)' }}>Pending Dispatch</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                      <span className="status-pill warning">{data.pending_orders} orders</span>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ color: 'var(--text-muted)' }}>
                        <polyline points="9 18 15 12 9 6" />
                      </svg>
                    </div>
                  </div>
                  <div
                    role="button"
                    tabIndex={0}
                    style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.65rem 0.85rem', backgroundColor: 'var(--bg-surface-hover, #F8FAFC)', borderRadius: '8px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer', transition: 'all 0.15s ease' }}
                    onClick={() => onNavigateTab?.('orders', { orderStatus: 'PROCESSING' })}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        onNavigateTab?.('orders', { orderStatus: 'PROCESSING' })
                      }
                    }}
                    title="Filter: Processing Orders"
                  >
                    <span style={{ fontSize: '0.85rem', color: 'var(--seller-text-primary)' }}>Processing / Packing</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                      <span className="status-pill info">{data.processing_orders} orders</span>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ color: 'var(--text-muted)' }}>
                        <polyline points="9 18 15 12 9 6" />
                      </svg>
                    </div>
                  </div>
                  <div
                    role="button"
                    tabIndex={0}
                    style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.65rem 0.85rem', backgroundColor: 'var(--bg-surface-hover, #F8FAFC)', borderRadius: '8px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer', transition: 'all 0.15s ease' }}
                    onClick={() => onNavigateTab?.('orders', { orderStatus: 'READY_TO_SHIP' })}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        onNavigateTab?.('orders', { orderStatus: 'READY_TO_SHIP' })
                      }
                    }}
                    title="Filter: Ready to Ship Orders"
                  >
                    <span style={{ fontSize: '0.85rem', color: 'var(--seller-text-primary)' }}>Ready To Ship</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                      <span className="status-pill info">{data.ready_to_ship_orders} orders</span>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ color: 'var(--text-muted)' }}>
                        <polyline points="9 18 15 12 9 6" />
                      </svg>
                    </div>
                  </div>
                  <div
                    role="button"
                    tabIndex={0}
                    style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.65rem 0.85rem', backgroundColor: 'var(--bg-surface-hover, #F8FAFC)', borderRadius: '8px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer', transition: 'all 0.15s ease' }}
                    onClick={() => onNavigateTab?.('orders', { orderStatus: 'SHIPPED' })}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        onNavigateTab?.('orders', { orderStatus: 'SHIPPED' })
                      }
                    }}
                    title="Filter: In Transit (Shipped) Orders"
                  >
                    <span style={{ fontSize: '0.85rem', color: 'var(--seller-text-primary)' }}>In Transit (Shipped)</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                      <span className="status-pill info">{data.shipped_orders} orders</span>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ color: 'var(--text-muted)' }}>
                        <polyline points="9 18 15 12 9 6" />
                      </svg>
                    </div>
                  </div>
                  <div
                    role="button"
                    tabIndex={0}
                    style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.65rem 0.85rem', backgroundColor: 'var(--bg-surface-hover, #F8FAFC)', borderRadius: '8px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer', transition: 'all 0.15s ease' }}
                    onClick={() => onNavigateTab?.('orders', { orderStatus: 'DELIVERED' })}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        onNavigateTab?.('orders', { orderStatus: 'DELIVERED' })
                      }
                    }}
                    title="Filter: Delivered Orders"
                  >
                    <span style={{ fontSize: '0.85rem', color: 'var(--seller-text-primary)' }}>Delivered Successfully</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                      <span className="status-pill success">{data.delivered_orders} orders</span>
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ color: 'var(--text-muted)' }}>
                        <polyline points="9 18 15 12 9 6" />
                      </svg>
                    </div>
                  </div>
                  {data.cancelled_orders > 0 && (
                    <div
                      role="button"
                      tabIndex={0}
                      style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.65rem 0.85rem', backgroundColor: 'var(--bg-surface-hover, #F8FAFC)', borderRadius: '8px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer', transition: 'all 0.15s ease' }}
                      onClick={() => onNavigateTab?.('orders', { orderStatus: 'CANCELLED' })}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          onNavigateTab?.('orders', { orderStatus: 'CANCELLED' })
                        }
                      }}
                      title="Filter: Cancelled Orders"
                    >
                      <span style={{ fontSize: '0.85rem', color: 'var(--seller-text-primary)' }}>Cancelled Orders</span>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                        <span className="status-pill danger">{data.cancelled_orders} orders</span>
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{ color: 'var(--text-muted)' }}>
                          <polyline points="9 18 15 12 9 6" />
                        </svg>
                      </div>
                    </div>
                  )}
                </div>

                {/* Return Claims Mini Box */}
                <div
                  role="button"
                  tabIndex={0}
                  style={{
                    marginTop: '1rem',
                    padding: '0.85rem',
                    borderRadius: '8px',
                    backgroundColor: data.pending_returns > 0 ? 'rgba(239, 68, 68, 0.08)' : 'var(--bg-surface-hover, #F8FAFC)',
                    border: `1px solid ${data.pending_returns > 0 ? 'rgba(239, 68, 68, 0.25)' : 'var(--seller-border-subtle, #E2E8F0)'}`,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    cursor: 'pointer',
                  }}
                  onClick={() => onNavigateTab?.('returns', { subTab: 'returns', returnStatus: 'PENDING' })}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      onNavigateTab?.('returns', { subTab: 'returns', returnStatus: 'PENDING' })
                    }
                  }}
                  title="View: Pending Returns & Refunds"
                >
                  <div>
                    <div style={{ fontWeight: 600, fontSize: '0.85rem', color: data.pending_returns > 0 ? '#EF4444' : 'var(--seller-text-primary)' }}>
                      Return Claims ({data.total_returns})
                    </div>
                    <div style={{ fontSize: '0.78rem', color: 'var(--seller-text-muted)', marginTop: '2px' }}>
                      {data.pending_returns} pending merchant inspection
                    </div>
                  </div>
                  <span className={`status-pill ${data.pending_returns > 0 ? 'danger' : 'neutral'}`}>
                    {data.pending_returns > 0 ? `${data.pending_returns} Action Required` : 'Up To Date'}
                  </span>
                </div>
              </div>

              {/* Top Products Performance with Visual Progress Bars */}
              <div className="seller-card" style={{ margin: 0 }}>
                <div className="seller-card-header">
                  <div>
                    <h3 className="seller-card-title">Top Performing Listings</h3>
                    <p className="seller-card-subtitle">Highest grossing items in your store</p>
                  </div>
                  <button
                    type="button"
                    className="seller-btn-secondary seller-btn-sm"
                    onClick={() => onNavigateTab?.('products', { productStatus: 'ALL' })}
                  >
                    View Catalog
                  </button>
                </div>

                {data.top_products.length === 0 ? (
                  <div className="seller-empty-state" style={{ padding: '3rem 1rem' }}>
                    <p>No product sales recorded in this window.</p>
                  </div>
                ) : (
                  <div className="seller-table-container">
                    <table className="seller-perf-table">
                      <thead>
                        <tr style={{ borderBottom: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
                          <th style={{ textAlign: 'left', padding: '0.65rem 0.5rem', fontSize: '0.74rem', textTransform: 'uppercase', color: 'var(--seller-text-muted)' }}>
                            Listing
                          </th>
                          <th style={{ textAlign: 'center', padding: '0.65rem 0.5rem', fontSize: '0.74rem', textTransform: 'uppercase', color: 'var(--seller-text-muted)', width: '60px' }}>
                            Units
                          </th>
                          <th style={{ textAlign: 'right', padding: '0.65rem 0.5rem', fontSize: '0.74rem', textTransform: 'uppercase', color: 'var(--seller-text-muted)', width: '130px' }}>
                            Revenue &amp; Share
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.top_products.map((tp, idx) => {
                          const rankClass = idx === 0 ? 'top-1' : idx === 1 ? 'top-2' : idx === 2 ? 'top-3' : ''
                          const sharePct = maxProductRevenue > 0
                            ? Math.round((tp.revenue / maxProductRevenue) * 100)
                            : 0

                          return (
                            <tr
                              key={tp.product_id}
                              className="seller-perf-row"
                              style={{ borderBottom: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer' }}
                              onClick={() => onNavigateTab?.('orders', { search: tp.name })}
                              title={`Click to view contributing orders for "${tp.name}"`}
                            >
                              <td style={{ padding: '0.65rem 0.5rem' }}>
                                <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                                  <span className={`seller-perf-rank ${rankClass}`}>
                                    {idx + 1}
                                  </span>
                                  {tp.image_url ? (
                                    <img
                                      src={tp.image_url}
                                      alt={tp.name}
                                      className="seller-perf-thumb"
                                      onError={(e) => {
                                        e.currentTarget.style.display = 'none'
                                      }}
                                    />
                                  ) : (
                                    <div className="seller-perf-thumb-placeholder">
                                      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                                        <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
                                      </svg>
                                    </div>
                                  )}
                                  <div style={{ minWidth: 0, flex: 1 }}>
                                    <div
                                      style={{
                                        fontWeight: 600,
                                        fontSize: '0.84rem',
                                        color: 'var(--seller-text-primary)',
                                        whiteSpace: 'nowrap',
                                        overflow: 'hidden',
                                        textOverflow: 'ellipsis',
                                        maxWidth: '220px',
                                      }}
                                      title={tp.name}
                                    >
                                      {tp.name}
                                    </div>
                                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', marginTop: '2px', fontSize: '0.72rem', color: 'var(--seller-text-muted)' }}>
                                      {tp.sku && <span>SKU: {tp.sku}</span>}
                                      {tp.current_stock !== undefined && (
                                        <span>&bull; Stock: {tp.current_stock}</span>
                                      )}
                                    </div>
                                  </div>
                                </div>
                              </td>
                              <td style={{ textAlign: 'center', fontWeight: 600, fontSize: '0.85rem' }}>
                                {tp.units_sold}
                              </td>
                              <td style={{ textAlign: 'right', padding: '0.65rem 0.5rem' }}>
                                <div style={{ fontWeight: 700, color: '#10B981', fontSize: '0.85rem', fontFamily: 'ui-monospace, monospace' }}>
                                  {formatCurrency(tp.revenue)}
                                </div>
                                <div className="seller-perf-bar-track" title={`${sharePct}% of top listing volume`}>
                                  <div className="seller-perf-bar-fill" style={{ width: `${sharePct}%` }} />
                                </div>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </div>

    </div>
  )
}
