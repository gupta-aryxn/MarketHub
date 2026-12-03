import { useMemo } from 'react'
import type { AdminDashboardStatsResponse } from '../../types'
import { formatPrice } from '../../../../shared/utils/currency'
import { AdminDateFilter } from '../AdminDateFilter'

interface AdminProductAnalyticsTabProps {
  stats: AdminDashboardStatsResponse | null
  isLoading: boolean
  selectedProductId?: number | null
  onClearSelectedProduct?: () => void
  dateRangeStart?: string
  dateRangeEnd?: string
  onDateRangeChange?: (start: string, end: string) => void
  onNavigateToProducts?: () => void
  onNavigateToCategories?: () => void
}

export function AdminProductAnalyticsTab({
  stats,
  isLoading,
  selectedProductId,
  onClearSelectedProduct,
  dateRangeStart,
  dateRangeEnd,
  onDateRangeChange,
  onNavigateToProducts,
  onNavigateToCategories,
}: AdminProductAnalyticsTabProps) {
  const topProducts = useMemo(() => stats?.top_products || [], [stats?.top_products])
  const categoryDistribution = useMemo(() => stats?.product_category_distribution || [], [stats?.product_category_distribution])

  const selectedProduct = useMemo(() => {
    if (!selectedProductId) return null
    return topProducts.find((p) => p.product_id === selectedProductId) || null
  }, [topProducts, selectedProductId])

  if (isLoading && !stats) {
    return (
      <div className="admin-card" style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
        Loading product analytics data…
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
          title="Product Analytics"
        />
      )}

      {/* Selected Product Performance Spotlight */}
      {selectedProductId && (
        <div
          className="admin-card"
          style={{
            borderLeft: '4px solid #3B82F6',
            backgroundColor: 'var(--admin-surface-bg, #FFFFFF)',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '1rem' }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
                <span
                  style={{
                    backgroundColor: 'rgba(59, 130, 246, 0.12)',
                    color: '#2563EB',
                    fontWeight: 700,
                    fontSize: '0.75rem',
                    padding: '0.2rem 0.55rem',
                    borderRadius: '4px',
                  }}
                >
                  Active Product Spotlight
                </span>
                <span style={{ fontSize: '0.82rem', color: 'var(--admin-text-muted, #64748B)' }}>
                  Product ID: {selectedProductId}
                </span>
              </div>
              <h3 style={{ margin: '0 0 0.35rem 0', fontSize: '1.15rem', color: 'var(--admin-text-primary, #0F172A)' }}>
                {selectedProduct?.product_name || `Product ${selectedProductId}`}
              </h3>
              <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--admin-text-muted, #64748B)' }}>
                Merchant: <strong>{selectedProduct?.seller_name || 'Marketplace Seller'}</strong>
              </p>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '1.5rem', flexWrap: 'wrap' }}>
              <div>
                <div style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--admin-text-muted, #64748B)' }}>
                  Units Sold
                </div>
                <div style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--admin-text-primary, #0F172A)' }}>
                  {selectedProduct ? `${selectedProduct.units_sold} units` : '—'}
                </div>
              </div>

              <div>
                <div style={{ fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--admin-text-muted, #64748B)' }}>
                  Gross Revenue
                </div>
                <div style={{ fontSize: '1.25rem', fontWeight: 700, color: '#10B981' }}>
                  {selectedProduct ? formatPrice(selectedProduct.gross_sales) : '—'}
                </div>
              </div>

              {onClearSelectedProduct && (
                <button
                  type="button"
                  className="admin-tab-btn"
                  onClick={onClearSelectedProduct}
                  style={{ alignSelf: 'center', borderColor: 'var(--admin-border, #E2E8F0)' }}
                  title="Clear product spotlight and view all products"
                >
                  Clear Spotlight ✕
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Product Catalog KPI Summary */}
      <div className="admin-stats-grid">
        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Total Catalog Products</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value">{stats?.overview?.total_products ?? 0}</div>
          <div className="admin-stat-sub">
            <span>Overall marketplace SKU catalog records</span>
          </div>
        </div>

        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Active Published Listings</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="20 6 9 17 4 12" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value" style={{ color: '#10B981' }}>
            {stats?.overview?.active_products ?? 0}
          </div>
          <div className="admin-stat-sub">
            <span>Live products discoverable on buyer storefront</span>
          </div>
        </div>

        <div className="admin-stat-card">
          <div className="admin-stat-card-header">
            <span className="admin-stat-label">Inactive / Suspended Listings</span>
            <div className="admin-stat-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="10" />
                <line x1="4.93" y1="4.93" x2="19.07" y2="19.07" />
              </svg>
            </div>
          </div>
          <div className="admin-stat-value" style={{ color: '#EF4444' }}>
            {stats?.overview?.inactive_products ?? 0}
          </div>
          <div className="admin-stat-sub">
            <span>Draft, out-of-stock, or policy-suspended listings</span>
          </div>
        </div>
      </div>

      {/* Top Products Leaderboard Table */}
      <div className="admin-card">
        <div className="admin-card-header">
          <div>
            <h3 className="admin-card-title">Top Selling Products</h3>
            <p className="admin-card-subtitle">Highest volume merchandise by units sold and gross customer revenue</p>
          </div>
          {onNavigateToProducts && (
            <button type="button" className="admin-tab-btn" onClick={onNavigateToProducts}>
              View All Products →
            </button>
          )}
        </div>

        <div className="admin-table-container">
          <table className="admin-table">
            <thead>
              <tr>
                <th>Rank</th>
                <th>Product Name</th>
                <th>Merchant</th>
                <th>Units Sold</th>
                <th style={{ textAlign: 'right' }}>Gross Sales</th>
              </tr>
            </thead>
            <tbody>
              {topProducts.length === 0 ? (
                <tr>
                  <td colSpan={5} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
                    No paid product orders recorded for the selected period.
                  </td>
                </tr>
              ) : (
                topProducts.map((p, idx) => {
                  const isSelected = p.product_id === selectedProductId
                  return (
                    <tr
                      key={p.product_id}
                      style={
                        isSelected
                          ? {
                              backgroundColor: 'rgba(59, 130, 246, 0.08)',
                              boxShadow: 'inset 3px 0 0 #3B82F6',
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
                          {p.product_name}
                          {isSelected && (
                            <span
                              style={{
                                marginLeft: '0.5rem',
                                fontSize: '0.7rem',
                                fontWeight: 700,
                                backgroundColor: '#2563EB',
                                color: '#FFFFFF',
                                padding: '0.15rem 0.4rem',
                                borderRadius: '3px',
                              }}
                            >
                              Spotlight
                            </span>
                          )}
                        </div>
                        <small style={{ color: 'var(--text-muted)' }}>Product ID: {p.product_id}</small>
                      </td>
                      <td>{p.seller_name}</td>
                      <td>
                        <strong>{p.units_sold}</strong> units
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <strong style={{ color: '#10B981' }}>{formatPrice(p.gross_sales)}</strong>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Product Category Distribution */}
      <div className="admin-card">
        <div className="admin-card-header">
          <div>
            <h3 className="admin-card-title">Product Category Distribution</h3>
            <p className="admin-card-subtitle">Current catalog density across marketplace departments</p>
          </div>
          {onNavigateToCategories && (
            <button type="button" className="admin-tab-btn" onClick={onNavigateToCategories}>
              Manage Categories →
            </button>
          )}
        </div>

        <div className="admin-dashboard-category-list">
          {categoryDistribution.map((item) => (
            <div
              className={`admin-dashboard-distribution-row ${onNavigateToCategories ? 'is-clickable' : ''}`}
              key={item.label}
              onClick={onNavigateToCategories}
              role={onNavigateToCategories ? 'button' : undefined}
              tabIndex={onNavigateToCategories ? 0 : undefined}
              title="Click to view categories"
            >
              <span style={{ fontWeight: 500 }}>{item.label}</span>
              <strong>{item.count} items</strong>
            </div>
          ))}
          {!categoryDistribution.length && (
            <div className="admin-state-msg">No product categories found.</div>
          )}
        </div>
      </div>
    </div>
  )
}
