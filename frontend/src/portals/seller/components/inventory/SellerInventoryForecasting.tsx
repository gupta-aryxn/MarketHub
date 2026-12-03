import React, { useState, useEffect, useCallback } from 'react'
import type { InventoryForecastItem, InventoryForecastResponse } from '../../types'
import { getInventoryForecast } from '../../services/sellerService'

export const SellerInventoryForecasting: React.FC = () => {
  const [data, setData] = useState<InventoryForecastResponse | null>(null)
  const [statusFilter, setStatusFilter] = useState<string>('ALL')
  const [search, setSearch] = useState<string>('')
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)

  const loadForecast = useCallback(async () => {
    try {
      setIsLoading(true)
      setError(null)
      const res = await getInventoryForecast(
        statusFilter === 'ALL' ? undefined : statusFilter,
        search.trim() || undefined
      )
      setData(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to calculate inventory forecast.')
    } finally {
      setIsLoading(false)
    }
  }, [statusFilter, search])

  useEffect(() => {
    const timer = setTimeout(() => {
      loadForecast()
    }, search ? 300 : 0)
    return () => clearTimeout(timer)
  }, [loadForecast, search])

  const getStatusBadge = (classification: InventoryForecastItem['classification']) => {
    switch (classification) {
      case 'CRITICAL':
        return { label: 'CRITICAL', bg: 'var(--status-danger-bg, rgba(239, 68, 68, 0.12))', color: 'var(--status-danger-text, #DC2626)' }
      case 'WARNING':
        return { label: 'WARNING', bg: 'var(--status-warning-bg, rgba(245, 158, 11, 0.12))', color: 'var(--status-warning-text, #D97706)' }
      case 'HEALTHY':
        return { label: 'HEALTHY', bg: 'var(--status-success-bg, rgba(16, 185, 129, 0.12))', color: 'var(--status-success-text, #059669)' }
      case 'SLOW_MOVING':
      default:
        return { label: 'SLOW MOVING', bg: 'var(--bg-muted, #EDEBE4)', color: 'var(--seller-text-secondary, #475569)' }
    }
  }

  const counts = data?.status_counts || { CRITICAL: 0, WARNING: 0, HEALTHY: 0, SLOW_MOVING: 0 }

  return (
    <div className="seller-forecasting-view" style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      {/* Header Description */}
      <div>
        <h3 style={{ margin: 0, fontSize: '1.15rem', color: 'var(--seller-text-primary, #0F172A)' }}>
          Inventory Velocity &amp; Stockout Forecasting
        </h3>
        <p style={{ margin: '0.25rem 0 0', fontSize: '0.82rem', color: 'var(--seller-text-muted, #64748B)' }}>
          Authoritative run-rate projections based on 7, 30, and 90-day fulfillment velocity and real-time inventory counts.
        </p>
      </div>

      {/* KPI Cards */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: '1rem' }}>
        <div
          onClick={() => setStatusFilter(statusFilter === 'CRITICAL' ? 'ALL' : 'CRITICAL')}
          style={{
            padding: '1rem',
            background: 'var(--seller-surface-bg, #FFFFFF)',
            borderRadius: '10px',
            border: statusFilter === 'CRITICAL' ? '2px solid var(--status-danger-text, #DC2626)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
            cursor: 'pointer',
          }}
        >
          <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-danger-text, #DC2626)', textTransform: 'uppercase' }}>
            Critical (&le; 7 Days)
          </div>
          <div style={{ fontSize: '1.6rem', fontWeight: 800, marginTop: '0.25rem', color: 'var(--seller-text-primary, #0F172A)' }}>
            {counts.CRITICAL}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>
            Immediate restock required
          </div>
        </div>

        <div
          onClick={() => setStatusFilter(statusFilter === 'WARNING' ? 'ALL' : 'WARNING')}
          style={{
            padding: '1rem',
            background: 'var(--seller-surface-bg, #FFFFFF)',
            borderRadius: '10px',
            border: statusFilter === 'WARNING' ? '2px solid var(--status-warning-text, #D97706)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
            cursor: 'pointer',
          }}
        >
          <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-warning-text, #D97706)', textTransform: 'uppercase' }}>
            Warning (7–21 Days)
          </div>
          <div style={{ fontSize: '1.6rem', fontWeight: 800, marginTop: '0.25rem', color: 'var(--seller-text-primary, #0F172A)' }}>
            {counts.WARNING}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>
            Prepare replenishment orders
          </div>
        </div>

        <div
          onClick={() => setStatusFilter(statusFilter === 'HEALTHY' ? 'ALL' : 'HEALTHY')}
          style={{
            padding: '1rem',
            background: 'var(--seller-surface-bg, #FFFFFF)',
            borderRadius: '10px',
            border: statusFilter === 'HEALTHY' ? '2px solid var(--status-success-text, #059669)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
            cursor: 'pointer',
          }}
        >
          <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--status-success-text, #059669)', textTransform: 'uppercase' }}>
            Healthy (21–90 Days)
          </div>
          <div style={{ fontSize: '1.6rem', fontWeight: 800, marginTop: '0.25rem', color: 'var(--seller-text-primary, #0F172A)' }}>
            {counts.HEALTHY}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>
            Sufficient buffer in stock
          </div>
        </div>

        <div
          onClick={() => setStatusFilter(statusFilter === 'SLOW_MOVING' ? 'ALL' : 'SLOW_MOVING')}
          style={{
            padding: '1rem',
            background: 'var(--seller-surface-bg, #FFFFFF)',
            borderRadius: '10px',
            border: statusFilter === 'SLOW_MOVING' ? '2px solid var(--seller-text-secondary, #475569)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
            cursor: 'pointer',
          }}
        >
          <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--seller-text-secondary, #475569)', textTransform: 'uppercase' }}>
            Slow Moving (&gt; 90 Days)
          </div>
          <div style={{ fontSize: '1.6rem', fontWeight: 800, marginTop: '0.25rem', color: 'var(--seller-text-primary, #0F172A)' }}>
            {counts.SLOW_MOVING}
          </div>
          <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>
            Low demand or excess stock
          </div>
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: '0.75rem',
          alignItems: 'center',
          justifyContent: 'space-between',
          background: 'var(--seller-surface-bg, #FFFFFF)',
          padding: '0.75rem 1rem',
          borderRadius: '8px',
          border: '1px solid var(--seller-border-subtle, #E2E8F0)',
        }}
      >
        <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
          {['ALL', 'CRITICAL', 'WARNING', 'HEALTHY', 'SLOW_MOVING'].map((status) => (
            <button
              key={status}
              type="button"
              onClick={() => setStatusFilter(status)}
              style={{
                fontSize: '0.75rem',
                fontWeight: 600,
                padding: '0.3rem 0.75rem',
                borderRadius: '6px',
                border: 'none',
                cursor: 'pointer',
                backgroundColor:
                  statusFilter === status
                    ? 'var(--seller-sidebar-active-bg, #0F172A)'
                    : 'var(--seller-surface-hover, #F1F5F9)',
                color: statusFilter === status ? '#ffffff' : 'var(--seller-text-secondary, #475569)',
                transition: 'all 0.15s ease',
              }}
            >
              {status === 'ALL' ? 'All Forecasts' : status.replace('_', ' ')}
            </button>
          ))}
        </div>

        <input
          type="text"
          id="forecast-search-filter"
          aria-label="Filter products by name or SKU"
          placeholder="Filter by product name or SKU..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="seller-form-input"
          style={{ width: '240px', fontSize: '0.8rem', padding: '0.4rem 0.75rem' }}
        />
      </div>

      {error && (
        <div className="seller-error-banner">
          {error}
        </div>
      )}

      {/* Table */}
      {isLoading ? (
        <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--seller-text-muted, #64748B)' }}>
          <div className="seller-spinner" style={{ margin: '0 auto 1rem' }} />
          Computing sales velocity &amp; stockout models...
        </div>
      ) : !data || data.items.length === 0 ? (
        <div className="seller-empty-card" style={{ padding: '2.5rem', textAlign: 'center' }}>
          <p style={{ margin: 0, color: 'var(--seller-text-secondary, #475569)' }}>
            No products match the selected forecasting filter.
          </p>
        </div>
      ) : (
        <div className="seller-table-wrapper" style={{ overflowX: 'auto', background: 'var(--seller-surface-bg, #FFFFFF)', borderRadius: '10px', border: '1px solid var(--seller-border-subtle, #E2E8F0)' }}>
          <table className="seller-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.85rem' }}>
            <thead>
              <tr style={{ background: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-subtle)', textAlign: 'left' }}>
                <th style={{ padding: '0.85rem 1rem' }}>Product / SKU</th>
                <th style={{ padding: '0.85rem 1rem' }}>Current Stock</th>
                <th style={{ padding: '0.85rem 1rem' }}>Velocity (7d / 30d / 90d)</th>
                <th style={{ padding: '0.85rem 1rem' }}>Daily Burn</th>
                <th style={{ padding: '0.85rem 1rem' }}>Days Left</th>
                <th style={{ padding: '0.85rem 1rem' }}>Est. Stockout</th>
                <th style={{ padding: '0.85rem 1rem' }}>Suggested Reorder</th>
                <th style={{ padding: '0.85rem 1rem' }}>Status</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((item) => {
                const badge = getStatusBadge(item.classification)
                return (
                  <tr key={item.product_id} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                    <td style={{ padding: '0.85rem 1rem' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                        {item.image_url ? (
                          <img
                            src={item.image_url}
                            alt={item.name}
                            style={{ width: '36px', height: '36px', borderRadius: '6px', objectFit: 'cover' }}
                          />
                        ) : (
                          <div
                            style={{
                              width: '36px',
                              height: '36px',
                              borderRadius: '6px',
                              backgroundColor: 'var(--bg-secondary)',
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              fontSize: '0.75rem',
                              color: 'var(--text-muted)',
                            }}
                          >
                            📦
                          </div>
                        )}
                        <div>
                          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{item.name}</div>
                          {item.sku && (
                            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>SKU: {item.sku}</div>
                          )}
                        </div>
                      </div>
                    </td>

                    <td style={{ padding: '0.85rem 1rem' }}>
                      <span
                        style={{
                          fontWeight: 700,
                          color: item.current_stock === 0 ? '#ef4444' : item.current_stock <= 5 ? '#f59e0b' : 'inherit',
                        }}
                      >
                        {item.current_stock} units
                      </span>
                    </td>

                    <td style={{ padding: '0.85rem 1rem', color: 'var(--text-secondary)' }}>
                      <span>{item.units_sold_7d}</span>
                      <span style={{ margin: '0 0.25rem', color: 'var(--text-muted)' }}>/</span>
                      <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{item.units_sold_30d}</span>
                      <span style={{ margin: '0 0.25rem', color: 'var(--text-muted)' }}>/</span>
                      <span>{item.units_sold_90d}</span>
                    </td>

                    <td style={{ padding: '0.85rem 1rem' }}>
                      <span style={{ fontWeight: 600 }}>{item.daily_velocity}</span>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginLeft: '0.2rem' }}>/day</span>
                    </td>

                    <td style={{ padding: '0.85rem 1rem' }}>
                      {item.days_remaining !== null ? (
                        <span
                          style={{
                            fontWeight: 700,
                            color:
                              item.days_remaining <= 7
                                ? '#ef4444'
                                : item.days_remaining <= 21
                                ? '#d97706'
                                : '#059669',
                          }}
                        >
                          {item.days_remaining === 0 ? 'Depleted' : `${item.days_remaining} d`}
                        </span>
                      ) : (
                        <span style={{ color: 'var(--text-muted)' }}>&infin; (No sales)</span>
                      )}
                    </td>

                    <td style={{ padding: '0.85rem 1rem', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                      {item.projected_stockout_date || '—'}
                    </td>

                    <td style={{ padding: '0.85rem 1rem' }}>
                      {item.suggested_reorder_qty > 0 ? (
                        <span style={{ fontWeight: 700, color: 'var(--color-purple-text, #6D28D9)' }}>
                          +{item.suggested_reorder_qty} units
                        </span>
                      ) : (
                        <span style={{ color: 'var(--text-muted)' }}>Adequate</span>
                      )}
                    </td>

                    <td style={{ padding: '0.85rem 1rem' }}>
                      <span
                        style={{
                          padding: '0.2rem 0.55rem',
                          borderRadius: '999px',
                          fontSize: '0.68rem',
                          fontWeight: 700,
                          backgroundColor: badge.bg,
                          color: badge.color,
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {badge.label}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
