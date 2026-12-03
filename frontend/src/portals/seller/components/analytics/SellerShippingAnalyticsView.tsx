import React, { useState, useEffect, useRef } from 'react'
import type { ShippingAnalyticsResponse, SellerActiveTab, SellerNavigateOptions } from '../../types'
import { getShippingAnalytics } from '../../services/sellerService'

interface SellerShippingAnalyticsViewProps {
  period?: string
  startDate?: string
  endDate?: string
  refreshTrigger?: number
  isActive?: boolean
  onNavigateTab?: (tab: SellerActiveTab, options?: SellerNavigateOptions) => void
}

export const SellerShippingAnalyticsView: React.FC<SellerShippingAnalyticsViewProps> = ({
  period = '30d',
  startDate,
  endDate,
  refreshTrigger = 0,
  isActive = true,
  onNavigateTab,
}) => {
  const [data, setData] = useState<ShippingAnalyticsResponse | null>(null)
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

    getShippingAnalytics(period, startDate, endDate)
      .then((res) => {
        if (currentReqId === requestIdRef.current) {
          setData(res)
          setFetchedKey(fetchKey)
          setIsLoading(false)
        }
      })
      .catch((err) => {
        if (currentReqId === requestIdRef.current) {
          setError(err instanceof Error ? err.message : 'Failed to load shipping metrics.')
          setIsLoading(false)
        }
      })
  }, [period, startDate, endDate, refreshTrigger, isActive, fetchKey, fetchedKey, data])

  if (isLoading && (!data || fetchedKey !== fetchKey)) {
    return (
      <div className="seller-loading-state" style={{ minHeight: '35vh' }}>
        <div className="seller-spinner" />
        <p>Loading carrier logistics and fulfillment dispatch analytics...</p>
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem' }}>
        <div>
          <h3 style={{ margin: 0, fontSize: '1.15rem', color: 'var(--text-primary)' }}>
            Logistics &amp; Shipping Performance
          </h3>
          <p style={{ margin: '0.2rem 0 0', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
            Track dispatch speed, transit duration, fulfillment reliability, and package delivery rates.
          </p>
        </div>
      </div>

      {error && (
        <div className="seller-error-banner">
          {error}
        </div>
      )}

      {/* KPI Cards */}
      {data && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem' }}>
          <div
            style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer' }}
            onClick={() => onNavigateTab?.('orders', { orderStatus: 'ALL' })}
            title="Click to view all store orders"
          >
            <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--seller-text-muted, #64748B)', textTransform: 'uppercase' }}>
              Total Shipments
            </div>
            <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
              {data.total_packages}
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
              Order line items processed
            </div>
          </div>

          <div
            style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer' }}
            onClick={() => onNavigateTab?.('orders', { orderStatus: 'DELIVERED' })}
            title="Click to view delivered orders"
          >
            <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-success-text, #059669)', textTransform: 'uppercase' }}>
              Delivery Success Rate
            </div>
            <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--status-success-text, #059669)', marginTop: '0.25rem' }}>
              {data.delivery_success_rate}%
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
              Delivered vs total resolved packages
            </div>
          </div>

          <div style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
            <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--color-purple, #7C3AED)', textTransform: 'uppercase' }}>
              Avg Dispatch Latency
            </div>
            <div style={{ fontSize: '1.5rem', fontWeight: 800, color: 'var(--color-purple, #7C3AED)', marginTop: '0.25rem' }}>
              {data.average_dispatch_latency_hours} hrs
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>
              From placement to carrier pickup
            </div>
          </div>

          <div
            style={{ padding: '1rem', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)', cursor: 'pointer' }}
            onClick={() => onNavigateTab?.('orders', { orderStatus: 'CANCELLED' })}
            title="Click to view cancelled orders"
          >
            <div style={{ fontSize: '0.75rem', fontWeight: 600, color: data.cancellation_rate > 5 ? 'var(--status-danger-text, #DC2626)' : 'var(--seller-text-muted, #64748B)', textTransform: 'uppercase' }}>
              Cancellation Rate
            </div>
            <div style={{ fontSize: '1.5rem', fontWeight: 800, color: data.cancellation_rate > 5 ? 'var(--status-danger-text, #DC2626)' : 'var(--seller-text-primary, #0F172A)', marginTop: '0.25rem' }}>
              {data.cancellation_rate}%
            </div>
            <div style={{ fontSize: '0.72rem', color: 'var(--text-secondary)', marginTop: '0.2rem' }}>
              Unfulfilled order rate
            </div>
          </div>
        </div>
      )}

      {/* Status Breakdown & Geographic Cards */}
      {data && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '1rem' }}>
          {/* Fulfillment Status Breakdown */}
          <div style={{ padding: '1.25rem', background: 'var(--bg-primary)', borderRadius: '10px', border: '1px solid var(--border-subtle)' }}>
            <h4 style={{ margin: '0 0 1rem', fontSize: '0.95rem', color: 'var(--text-primary)' }}>
              Fulfillment Pipeline Breakdown
            </h4>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
              {Object.entries(data.status_breakdown).map(([status, count]) => {
                const pct = data.total_packages > 0 ? Math.round((count / data.total_packages) * 100) : 0
                return (
                  <div
                    key={status}
                    style={{ cursor: 'pointer', padding: '0.2rem 0' }}
                    onClick={() => onNavigateTab?.('orders', { orderStatus: status })}
                    title={`Click to filter orders by ${status.replace('_', ' ')}`}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', marginBottom: '0.25rem' }}>
                      <span style={{ fontWeight: 600, color: 'var(--text-secondary)' }}>
                        {status.replace('_', ' ')}
                      </span>
                      <span style={{ fontWeight: 700, color: 'var(--text-primary)' }}>
                        {count} ({pct}%)
                      </span>
                    </div>
                    <div style={{ width: '100%', height: '6px', backgroundColor: 'var(--bg-secondary)', borderRadius: '999px', overflow: 'hidden' }}>
                      <div
                        style={{
                          width: `${pct}%`,
                          height: '100%',
                          backgroundColor:
                            status === 'DELIVERED'
                              ? '#10b981'
                              : status === 'SHIPPED'
                                ? '#3b82f6'
                                : status === 'CANCELLED'
                                  ? '#ef4444'
                                  : '#f59e0b',
                        }}
                      />
                    </div>
                  </div>
                )
              })}
            </div>
          </div>

          {/* Top Shipping Destinations */}
          <div style={{ padding: '1.25rem', background: 'var(--bg-primary)', borderRadius: '10px', border: '1px solid var(--border-subtle)' }}>
            <h4 style={{ margin: '0 0 1rem', fontSize: '0.95rem', color: 'var(--text-primary)' }}>
              Top Delivery Regions
            </h4>
            {data.top_regions.length === 0 ? (
              <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                No regional dispatch data yet.
              </p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
                {data.top_regions.map((reg) => (
                  <div
                    key={reg.state}
                    style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.82rem', cursor: 'pointer', padding: '0.2rem 0' }}
                    onClick={() => onNavigateTab?.('orders', { search: reg.state })}
                    title={`Click to view orders from ${reg.state}`}
                  >
                    <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                      📍 {reg.state}
                    </span>
                    <span style={{ color: 'var(--text-secondary)' }}>
                      <strong>{reg.orders_count}</strong> packages ({reg.share_percent}%)
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
