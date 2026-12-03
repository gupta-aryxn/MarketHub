import React, { useState, useEffect, useRef } from 'react'
import type { CustomerInsightsResponse, SellerActiveTab, SellerNavigateOptions } from '../../types'
import { getCustomerInsights } from '../../services/sellerService'
import { formatPrice } from '../../../../shared/utils/currency'

interface SellerCustomerInsightsViewProps {
  period?: string
  startDate?: string
  endDate?: string
  refreshTrigger?: number
  isActive?: boolean
  onNavigateTab?: (tab: SellerActiveTab, options?: SellerNavigateOptions) => void
}

export const SellerCustomerInsightsView: React.FC<SellerCustomerInsightsViewProps> = ({
  period = '30d',
  startDate,
  endDate,
  refreshTrigger = 0,
  isActive = true,
  onNavigateTab,
}) => {
  const [data, setData] = useState<CustomerInsightsResponse | null>(null)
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

    getCustomerInsights(period, startDate, endDate)
      .then((res) => {
        if (currentReqId === requestIdRef.current) {
          setData(res)
          setFetchedKey(fetchKey)
          setIsLoading(false)
        }
      })
      .catch((err) => {
        if (currentReqId === requestIdRef.current) {
          setError(err instanceof Error ? err.message : 'Failed to load customer insights.')
          setIsLoading(false)
        }
      })
  }, [period, startDate, endDate, refreshTrigger, isActive, fetchKey, fetchedKey, data])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      <div>
        <h3 style={{ margin: 0, fontSize: '1.15rem', color: 'var(--text-primary)' }}>
          Merchant Customer Demographics &amp; Retention
        </h3>
        <p style={{ margin: '0.2rem 0 0', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
          Customer lifetime value, repeat order rates, and geographic footprint isolated strictly to your shop.
        </p>
      </div>

      {error && (
        <div className="seller-error-banner">
          {error}
        </div>
      )}

      {/* KPI Cards */}
      {isLoading && (!data || fetchedKey !== fetchKey) ? (
        <div className="seller-loading-state" style={{ minHeight: '35vh' }}>
          <div className="seller-spinner" />
          <p>Analyzing customer cohorts and repeat purchase metrics...</p>
        </div>
      ) : data && (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem' }}>
            <div
              style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer' }}
              onClick={() => onNavigateTab?.('orders', { orderStatus: 'ALL' })}
              title="Click to view all orders"
            >
              <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--seller-text-muted, #64748B)', textTransform: 'uppercase' }}>
                Unique Customers
              </div>
              <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
                {data.total_unique_customers}
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
                Distinct buyers for your store
              </div>
            </div>

            <div style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
              <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-success-text, #059669)', textTransform: 'uppercase' }}>
                Repeat Customer Rate
              </div>
              <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--status-success-text, #059669)', marginTop: '0.25rem' }}>
                {data.repeat_customer_rate}%
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
                {data.repeat_customers} returning vs {data.first_time_customers} first-time
              </div>
            </div>

            <div style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
              <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--color-purple, #7C3AED)', textTransform: 'uppercase' }}>
                Average Customer LTV
              </div>
              <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--color-purple, #7C3AED)', marginTop: '0.25rem' }}>
                {formatPrice(data.average_customer_ltv)}
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
                Average cumulative spend per buyer
              </div>
            </div>

            <div
              style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer' }}
              onClick={() => onNavigateTab?.('orders', { orderStatus: 'ALL' })}
              title="Click to view orders contributing to customer spend"
            >
              <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--seller-text-muted, #64748B)', textTransform: 'uppercase' }}>
                Total Customer Spend
              </div>
              <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
                {formatPrice(data.total_customer_spend)}
              </div>
              <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
                Fulfilled order total in period
              </div>
            </div>
          </div>

          {/* Tables Grid: Top Customers & Geography */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '1.25rem' }}>
            {/* Top Customers by Spend */}
            <div style={{ padding: '1.25rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
              <h4 style={{ margin: '0 0 1rem', fontSize: '0.95rem', color: 'var(--seller-text-primary, #0F172A)' }}>
                Top Store Customers by Spend
              </h4>
              {data.top_customers.length === 0 ? (
                <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                  No customer purchase history in this period.
                </p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                  {data.top_customers.map((c, idx) => (
                    <div
                      key={c.customer_email || idx}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        paddingBottom: '0.6rem',
                        borderBottom: idx !== data.top_customers.length - 1 ? '1px solid var(--seller-border-subtle, #E2E8F0)' : 'none',
                        cursor: 'pointer',
                      }}
                      onClick={() => onNavigateTab?.('orders', { search: c.customer_email || c.customer_name })}
                      title={`Click to view orders placed by ${c.customer_name}`}
                    >
                      <div>
                        <div style={{ fontWeight: 600, fontSize: '0.85rem', color: 'var(--seller-text-primary, #0F172A)' }}>
                          {c.customer_name}
                        </div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)' }}>
                          {c.city || 'Unknown'}, {c.state || 'Unknown'} &bull; {c.orders_count} order(s)
                        </div>
                      </div>
                      <div style={{ textAlign: 'right' }}>
                        <div style={{ fontWeight: 700, fontSize: '0.85rem', color: 'var(--status-success-text, #059669)' }}>
                          {formatPrice(c.total_spend)}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Geographic Distribution */}
            <div style={{ padding: '1.25rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
              <h4 style={{ margin: '0 0 1rem', fontSize: '0.95rem', color: 'var(--seller-text-primary, #0F172A)' }}>
                Customer Regional Distribution
              </h4>
              {data.geographic_distribution.length === 0 ? (
                <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                  No regional customer data in this period.
                </p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                  {data.geographic_distribution.map((geo) => (
                    <div
                      key={geo.location}
                      style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.82rem', cursor: 'pointer', padding: '0.2rem 0' }}
                      onClick={() => onNavigateTab?.('orders', { search: geo.location })}
                      title={`Click to view orders from ${geo.location}`}
                    >
                      <span style={{ fontWeight: 600, color: 'var(--seller-text-primary, #0F172A)' }}>
                        📍 {geo.location}
                      </span>
                      <span style={{ color: 'var(--seller-text-secondary, #475569)' }}>
                        <strong>{geo.customer_count}</strong> customer(s)
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  )
}
