import React, { useState, useEffect, useRef } from 'react'
import type { ProductProfitabilityResponse, SellerActiveTab, SellerNavigateOptions } from '../../types'
import { getProductProfitability } from '../../services/sellerService'
import { formatPrice } from '../../../../shared/utils/currency'

interface SellerProfitabilityViewProps {
  period?: string
  startDate?: string
  endDate?: string
  refreshTrigger?: number
  isActive?: boolean
  onNavigateTab?: (tab: SellerActiveTab, options?: SellerNavigateOptions) => void
}

export const SellerProfitabilityView: React.FC<SellerProfitabilityViewProps> = ({
  period = '30d',
  startDate,
  endDate,
  refreshTrigger = 0,
  isActive = true,
  onNavigateTab,
}) => {
  const [data, setData] = useState<ProductProfitabilityResponse | null>(null)
  const [fetchedKey, setFetchedKey] = useState<string>('')
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)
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

    getProductProfitability(period, startDate, endDate)
      .then((res) => {
        if (currentReqId === requestIdRef.current) {
          setData(res)
          setFetchedKey(fetchKey)
          setIsLoading(false)
        }
      })
      .catch((err) => {
        if (currentReqId === requestIdRef.current) {
          setError(err instanceof Error ? err.message : 'Failed to load profitability metrics.')
          setIsLoading(false)
        }
      })
  }, [period, startDate, endDate, refreshTrigger, isActive, fetchKey, fetchedKey, data])

  const showLoading = isLoading && (!data || fetchedKey !== fetchKey)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
        <div>
          <h3 style={{ margin: 0, fontSize: '1.15rem', color: 'var(--text-primary)' }}>
            Product Profitability &amp; Margins
          </h3>
          <p style={{ margin: '0.2rem 0 0', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
            Real gross profits calculated from selling prices and authentic merchant cost prices. Click a listing to view or edit in Products catalog.
          </p>
        </div>
      </div>

      {error && (
        <div className="seller-error-banner" style={{ padding: '0.75rem 1rem', background: 'rgba(239, 68, 68, 0.1)', color: '#DC2626', borderRadius: '8px' }}>
          {error}
        </div>
      )}

      {showLoading ? (
        <div className="seller-loading-state" style={{ minHeight: '35vh' }}>
          <div className="seller-spinner" />
          <p>Calculating product cost prices and profit margins...</p>
        </div>
      ) : (
        <>
          {/* Unconfigured Alert Notice */}
          {data && data.unconfigured_count > 0 && (
            <div
              onClick={() => onNavigateTab?.('products', { productStatus: 'ALL' })}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateTab?.('products', { productStatus: 'ALL' })}
              title="Click to manage and configure product cost prices"
              style={{
                padding: '0.75rem 1rem',
                backgroundColor: 'var(--status-warning-bg, rgba(245, 158, 11, 0.12))',
                border: '1px solid rgba(245, 158, 11, 0.3)',
                borderRadius: '8px',
                fontSize: '0.82rem',
                color: 'var(--status-warning-text, #D97706)',
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem',
                cursor: 'pointer',
              }}
            >
              <span>⚠️</span>
              <span>
                <strong>{data.unconfigured_count} product(s)</strong> do not have a unit cost price configured. Click here to edit your products in the Products catalog.
              </span>
            </div>
          )}

          {/* KPI Cards */}
          {data && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: '1rem' }}>
              <div style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--seller-text-muted, #64748B)', textTransform: 'uppercase' }}>
                  Total Revenue
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
                  {formatPrice(data.total_revenue)}
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
                  Gross sales in period
                </div>
              </div>

              <div style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--seller-text-muted, #64748B)', textTransform: 'uppercase' }}>
                  Cost of Goods (COGS)
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
                  {formatPrice(data.total_cogs)}
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
                  Authentic acquisition costs
                </div>
              </div>

              <div style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-success-text, #059669)', textTransform: 'uppercase' }}>
                  Gross Profit
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--status-success-text, #059669)', marginTop: '0.25rem' }}>
                  {formatPrice(data.total_gross_profit)}
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
                  Revenue minus COGS
                </div>
              </div>

              <div style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--seller-text-muted, #64748B)', textTransform: 'uppercase' }}>
                  Average Gross Margin
                </div>
                <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
                  {data.average_margin_percent}%
                </div>
                <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
                  Across configured products
                </div>
              </div>
            </div>
          )}

          {error && (
            <div className="seller-error-banner">
              {error}
            </div>
          )}

          {/* Products Profitability Table */}
          {isLoading && !data ? (
            <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
              <div className="seller-spinner" style={{ margin: '0 auto 1rem' }} />
              Calculating product unit economics and profitability...
            </div>
          ) : !data || data.products.length === 0 ? (
            <div className="seller-empty-card" style={{ padding: '2.5rem', textAlign: 'center' }}>
              <p style={{ margin: 0, color: 'var(--text-secondary)' }}>
                No products found in catalog. Add products with cost prices to start tracking unit margins.
              </p>
            </div>
          ) : (
            <div className="seller-table-wrapper" style={{ overflowX: 'auto', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
              <table className="seller-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.85rem' }}>
                <thead>
                  <tr style={{ background: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-subtle)', textAlign: 'left' }}>
                    <th style={{ padding: '0.85rem 1rem' }}>Product &amp; SKU</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Selling Price</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Cost Price</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Unit Profit</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Gross Margin</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Units Sold</th>
                    <th style={{ padding: '0.85rem 1rem' }}>Total Revenue</th>
                    <th style={{ padding: '0.85rem 1rem', textAlign: 'right' }}>Total Gross Profit</th>
                  </tr>
                </thead>
                <tbody>
                  {data.products.map((p) => (
                    <tr
                      key={p.product_id}
                      style={{ borderBottom: '1px solid var(--border-subtle)', cursor: 'pointer' }}
                      onClick={() => onNavigateTab?.('products', { search: p.name })}
                      title={`Click to view or edit "${p.name}" in Products catalog`}
                    >
                      <td style={{ padding: '0.85rem 1rem' }}>
                        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{p.name}</div>
                        {p.sku && <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>SKU: {p.sku}</div>}
                      </td>

                      <td style={{ padding: '0.85rem 1rem', fontWeight: 600 }}>
                        {formatPrice(p.selling_price)}
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        {p.cost_price !== null ? (
                          formatPrice(p.cost_price)
                        ) : (
                          <span style={{ fontSize: '0.72rem', color: '#f59e0b', background: 'rgba(245, 158, 11, 0.1)', padding: '0.15rem 0.45rem', borderRadius: '4px', fontWeight: 600 }}>
                            Not Set
                          </span>
                        )}
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        {p.unit_profit !== null ? (
                          <span style={{ color: p.unit_profit >= 0 ? '#059669' : '#ef4444', fontWeight: 600 }}>
                            {formatPrice(p.unit_profit)}
                          </span>
                        ) : (
                          <span style={{ color: 'var(--text-muted)' }}>—</span>
                        )}
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        {p.gross_margin_percent !== null ? (
                          <span
                            style={{
                              fontWeight: 700,
                              color: p.gross_margin_percent >= 30 ? '#059669' : p.gross_margin_percent >= 10 ? '#f59e0b' : '#ef4444',
                            }}
                          >
                            {p.gross_margin_percent}%
                          </span>
                        ) : (
                          <span style={{ color: 'var(--text-muted)' }}>—</span>
                        )}
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        {p.units_sold} units
                      </td>

                      <td style={{ padding: '0.85rem 1rem' }}>
                        {formatPrice(p.revenue)}
                      </td>

                      <td style={{ padding: '0.85rem 1rem', textAlign: 'right' }}>
                        {p.gross_profit !== null ? (
                          <span style={{ fontWeight: 700, color: p.gross_profit >= 0 ? '#059669' : '#ef4444' }}>
                            {formatPrice(p.gross_profit)}
                          </span>
                        ) : (
                          <span style={{ color: 'var(--text-muted)' }}>—</span>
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
