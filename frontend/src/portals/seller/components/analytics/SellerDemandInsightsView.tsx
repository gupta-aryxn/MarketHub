import React, { useState, useEffect, useRef } from 'react'
import type { ProductDemandResponse, SellerActiveTab, SellerNavigateOptions } from '../../types'
import { getProductDemandInsights } from '../../services/sellerService'
import { formatPrice } from '../../../../shared/utils/currency'

interface SellerDemandInsightsViewProps {
  period?: string
  startDate?: string
  endDate?: string
  refreshTrigger?: number
  isActive?: boolean
  onNavigateTab?: (tab: SellerActiveTab, options?: SellerNavigateOptions) => void
}

export const SellerDemandInsightsView: React.FC<SellerDemandInsightsViewProps> = ({
  period = '30d',
  startDate,
  endDate,
  refreshTrigger = 0,
  isActive = true,
  onNavigateTab,
}) => {
  const [data, setData] = useState<ProductDemandResponse | null>(null)
  const [fetchedKey, setFetchedKey] = useState<string>('')
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)
  const [activeFilter, setActiveFilter] = useState<'ALL' | 'HIGH_DEMAND_LOW_STOCK' | 'HIGH_WISHLIST_LOW_SALES'>('ALL')
  const requestIdRef = useRef<number>(0)

  const fetchKey = `${period}_${startDate || ''}_${endDate || ''}_${refreshTrigger}`

  useEffect(() => {
    if (!isActive) return
    if (period === 'custom' && (!startDate || !endDate)) return
    if (fetchedKey === fetchKey && data) return

    const currentReqId = ++requestIdRef.current
    Promise.resolve().then(() => {
      if (currentReqId === requestIdRef.current) {
        setIsLoading(true)
        setError(null)
      }
    })

    getProductDemandInsights(period, startDate, endDate)
      .then((res) => {
        if (currentReqId === requestIdRef.current) {
          setData(res)
          setFetchedKey(fetchKey)
          setIsLoading(false)
        }
      })
      .catch((err) => {
        if (currentReqId === requestIdRef.current) {
          setError(err instanceof Error ? err.message : 'Failed to load consumer demand insights.')
          setIsLoading(false)
        }
      })
  }, [period, startDate, endDate, refreshTrigger, isActive, fetchKey, fetchedKey, data])

  const salesPeriodLabel =
    period === 'today'
      ? 'Today'
      : period === '7d'
        ? '7d'
        : period === '30d'
          ? '30d'
          : period === '90d'
            ? '90d'
            : period === 'year'
              ? 'This Year'
              : period === 'all'
                ? 'All Time'
                : 'Period'

  const filteredItems = (data?.items || []).filter((item) => {
    if (activeFilter === 'HIGH_DEMAND_LOW_STOCK') return item.is_high_interest_low_stock
    if (activeFilter === 'HIGH_WISHLIST_LOW_SALES') return item.is_high_wishlist_low_sales
    return true
  })

  const showLoading = isLoading && (!data || fetchedKey !== fetchKey)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      <div>
        <h3 style={{ margin: 0, fontSize: '1.15rem', color: 'var(--text-primary)' }}>
          Product Demand &amp; Consumer Intent Insights
        </h3>
        <p style={{ margin: '0.2rem 0 0', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
          Correlate wishlist saves, active cart additions, and customer inquiries to uncover demand trends and revenue bottlenecks.
        </p>
      </div>

      {error && (
        <div className="seller-error-banner" style={{ padding: '0.75rem 1rem', background: 'rgba(239, 68, 68, 0.1)', color: '#DC2626', borderRadius: '8px' }}>
          {error}
        </div>
      )}

      {showLoading ? (
        <div className="seller-loading-state" style={{ minHeight: '35vh' }}>
          <div className="seller-spinner" />
          <p>Analyzing product demand and buyer interest signals...</p>
        </div>
      ) : (
        <>
          {/* KPI Cards */}
          {data && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem' }}>
              <div
                onClick={() => setActiveFilter(activeFilter === 'HIGH_DEMAND_LOW_STOCK' ? 'ALL' : 'HIGH_DEMAND_LOW_STOCK')}
                style={{
                  padding: '1rem',
                  background: 'var(--seller-surface-bg, #FFFFFF)',
                  borderRadius: '10px',
                  border: activeFilter === 'HIGH_DEMAND_LOW_STOCK' ? '2px solid var(--status-danger-text, #DC2626)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
                  cursor: 'pointer',
                }}
              >
                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-danger-text, #DC2626)', textTransform: 'uppercase' }}>
                  High Demand / Low Stock
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
                  {data.high_interest_low_stock_count}
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>
                  Heavy carts/wishlists but &le; 5 units remaining
                </div>
              </div>

              <div
                onClick={() => setActiveFilter(activeFilter === 'HIGH_WISHLIST_LOW_SALES' ? 'ALL' : 'HIGH_WISHLIST_LOW_SALES')}
                style={{
                  padding: '1rem',
                  background: 'var(--seller-surface-bg, #FFFFFF)',
                  borderRadius: '10px',
                  border: activeFilter === 'HIGH_WISHLIST_LOW_SALES' ? '2px solid var(--status-warning-text, #D97706)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
                  cursor: 'pointer',
                }}
              >
                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-warning-text, #D97706)', textTransform: 'uppercase' }}>
                  High Wishlist / Low Sales
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
                  {data.high_wishlist_low_sales_count}
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>
                  Customer interest exists, but price or promotion needed
                </div>
              </div>

              <div
                onClick={() => setActiveFilter('ALL')}
                style={{
                  padding: '1rem',
                  background: 'var(--seller-surface-bg, #FFFFFF)',
                  borderRadius: '10px',
                  border: activeFilter === 'ALL' ? '2px solid var(--seller-sidebar-active-bg, #0F172A)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
                  cursor: 'pointer',
                }}
              >
                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--seller-text-primary, #0F172A)', textTransform: 'uppercase' }}>
                  Catalog Products Analyzed
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
                  {data.total_products}
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>
                  Full merchant inventory tracked
                </div>
              </div>
            </div>
          )}

          {error && (
            <div className="seller-error-banner">
              {error}
            </div>
          )}

          {/* Demand Table */}
          {isLoading && !data ? (
            <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
              <div className="seller-spinner" style={{ margin: '0 auto 1rem' }} />
              Aggregating buyer interest and carts...
            </div>
          ) : filteredItems.length === 0 ? (
            <div className="seller-empty-card" style={{ padding: '2.5rem', textAlign: 'center' }}>
              <p style={{ margin: 0, color: 'var(--text-secondary)' }}>
                No products match this demand filter.
              </p>
            </div>
          ) : (
            <div className="seller-table-wrapper" style={{ overflowX: 'auto', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
              <table className="seller-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.85rem' }}>
                <thead>
                  <tr style={{ background: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-subtle)', textAlign: 'left' }}>
                    <th style={{ padding: '0.85rem 1rem' }}>Rank &amp; Product</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Price</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Stock</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Wishlists</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Active Carts</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Sales ({salesPeriodLabel})</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Inquiries</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Demand Score</th>
                    <th style={{ padding: '0.85rem 1rem', textAlign: 'right' }}>Insight Signal</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredItems.map((item, idx) => (
                    <tr
                      key={item.product_id}
                      style={{ borderBottom: '1px solid var(--border-subtle)', cursor: 'pointer' }}
                      onClick={() => onNavigateTab?.('inventory', { stockFilter: item.stock_quantity <= 5 ? 'LOW_STOCK' : 'ALL', search: item.name })}
                      title={`Click to inspect inventory and stock levels for "${item.name}"`}
                    >
                      <td style={{ padding: '0.85rem 1rem' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                          <span style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', width: '20px' }}>
                            {idx + 1}
                          </span>
                          <div>
                            <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{item.name}</div>
                            {item.sku && <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>SKU: {item.sku}</div>}
                          </div>
                        </div>
                      </td>

                      <td style={{ padding: '0.85rem 1rem', fontWeight: 600 }}>
                        {formatPrice(item.price)}
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        <span style={{ fontWeight: 600, color: item.stock_quantity <= 5 ? '#ef4444' : 'inherit' }}>
                          {item.stock_quantity}
                        </span>
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        ❤️ {item.wishlist_count}
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        🛒 {item.cart_quantity}
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        📦 {item.units_sold ?? item.sales_30d}
                      </td>

                      <td
                        style={{ padding: '0.85rem 1rem', cursor: item.inquiries_count > 0 ? 'pointer' : 'default' }}
                        onClick={(e) => {
                          if (item.inquiries_count > 0) {
                            e.stopPropagation()
                            onNavigateTab?.('inquiries', { inquiryFilter: 'UNANSWERED' })
                          }
                        }}
                        title={item.inquiries_count > 0 ? `Click to view inquiries for "${item.name}"` : undefined}
                      >
                        💬 {item.inquiries_count}
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        <span
                          style={{
                            padding: '0.2rem 0.55rem',
                            borderRadius: '6px',
                            fontWeight: 700,
                            backgroundColor: item.demand_score >= 10 ? 'var(--color-purple-light, rgba(124, 58, 237, 0.12))' : 'var(--bg-muted, rgba(156, 163, 175, 0.15))',
                            color: item.demand_score >= 10 ? 'var(--color-purple-text, #6D28D9)' : 'var(--seller-text-secondary, #475569)',
                          }}
                        >
                          {item.demand_score}
                        </span>
                      </td>

                      <td style={{ padding: '0.85rem 1rem', textAlign: 'right' }}>
                        {item.is_high_interest_low_stock ? (
                          <span
                            style={{ fontSize: '0.72rem', fontWeight: 700, color: '#ef4444', backgroundColor: 'rgba(239, 68, 68, 0.12)', padding: '0.2rem 0.5rem', borderRadius: '4px', cursor: 'pointer' }}
                            onClick={(e) => {
                              e.stopPropagation()
                              onNavigateTab?.('inventory', { stockFilter: 'LOW_STOCK', search: item.name })
                            }}
                            title={`Click to restock "${item.name}"`}
                          >
                            Restock Alert
                          </span>
                        ) : item.is_high_wishlist_low_sales ? (
                          <span
                            style={{ fontSize: '0.72rem', fontWeight: 700, color: '#d97706', backgroundColor: 'rgba(245, 158, 11, 0.12)', padding: '0.2rem 0.5rem', borderRadius: '4px', cursor: 'pointer' }}
                            onClick={(e) => {
                              e.stopPropagation()
                              onNavigateTab?.('products', { search: item.name })
                            }}
                            title={`Click to review pricing or promotions for "${item.name}"`}
                          >
                            Price Barrier
                          </span>
                        ) : (
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Balanced</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  )
}
