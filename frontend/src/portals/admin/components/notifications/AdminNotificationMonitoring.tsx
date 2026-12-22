import { useState, useEffect, useCallback } from 'react'
import * as adminService from '../../services/adminService'
import { AdminNotification } from './AdminNotification'

interface SellerNotificationItem {
  application_id: number
  user_id: number
  applicant_name: string
  applicant_email: string
  shop_name: string | null
  notification_type: string
  delivery_status: string
  delivery_error: string | null
  last_attempt_at: string | null
  notification_sent_at?: string | null
  attempt_count: number
  can_retry: boolean
}

interface SupportNotificationItem {
  reply_id: number
  query_id: number
  recipient_name: string
  recipient_email: string
  ticket_subject: string
  message_snippet: string
  delivery_status: string
  delivery_error: string | null
  last_attempt_at: string | null
  attempt_count: number
  can_retry: boolean
}

interface FailedNotificationsData {
  summary: {
    total_failed_seller: number
    total_pending_seller: number
    total_failed_support: number
    total_pending_support: number
    total_issues: number
  }
  pagination?: {
    seller_total: number
    seller_page: number
    seller_page_size: number
    support_total: number
    support_page: number
    support_page_size: number
  }
  seller_notifications: SellerNotificationItem[]
  support_notifications: SupportNotificationItem[]
}

interface AdminNotificationMonitoringProps {
  onRefreshParent?: () => void
}

export function AdminNotificationMonitoring({ onRefreshParent }: AdminNotificationMonitoringProps) {
  const [data, setData] = useState<FailedNotificationsData | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [fetchError, setFetchError] = useState<string | null>(null)
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'FAILED' | 'PENDING'>('ALL')
  const [sellerPage, setSellerPage] = useState(1)
  const [supportPage, setSupportPage] = useState(1)
  const pageSize = 10
  const [retryingKey, setRetryingKey] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ message: string; type: 'success' | 'error' } | null>(null)

  // Search Sync Outbox DLQ State
  const [dlqData, setDlqData] = useState<adminService.SearchSyncDlqResponse | null>(null)
  const [dlqLoading, setDlqLoading] = useState(true)
  const [dlqError, setDlqError] = useState<string | null>(null)
  const [dlqPage, setDlqPage] = useState(1)
  const [dlqNotice, setDlqNotice] = useState<{ message: string; type: 'success' | 'error' } | null>(null)
  const [replayingId, setReplayingId] = useState<number | 'ALL' | null>(null)

  const refreshDlq = useCallback(async (pageNum = dlqPage) => {
    setDlqLoading(true)
    setDlqError(null)
    try {
      const res = await adminService.getSearchSyncDlq(pageNum, 10)
      setDlqData(res)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load Search Sync DLQ.'
      setDlqError(msg)
    } finally {
      setDlqLoading(false)
    }
  }, [dlqPage])

  useEffect(() => {
    let ignore = false
    const loadDlq = async () => {
      try {
        const res = await adminService.getSearchSyncDlq(dlqPage, 10)
        if (!ignore) {
          setDlqData(res)
          setDlqError(null)
        }
      } catch (err) {
        if (!ignore) {
          setDlqError(err instanceof Error ? err.message : 'Failed to load Search Sync DLQ.')
        }
      } finally {
        if (!ignore) {
          setDlqLoading(false)
        }
      }
    }
    void loadDlq()
    return () => {
      ignore = true
    }
  }, [dlqPage])

  const handleReplayDlqEvent = async (eventId: number) => {
    if (replayingId !== null) return
    setReplayingId(eventId)
    setDlqNotice(null)
    try {
      const res = await adminService.replaySearchSyncDlqEvent(eventId)
      setDlqNotice({ type: 'success', message: res.message })
      await refreshDlq(dlqPage)
    } catch (err) {
      setDlqNotice({ type: 'error', message: err instanceof Error ? err.message : 'Replay failed.' })
    } finally {
      setReplayingId(null)
    }
  }

  const handleReplayAllDlq = async () => {
    if (replayingId !== null) return
    setReplayingId('ALL')
    setDlqNotice(null)
    try {
      const res = await adminService.replayAllSearchSyncDlq()
      setDlqNotice({ type: 'success', message: res.message })
      await refreshDlq(1)
      setDlqPage(1)
    } catch (err) {
      setDlqNotice({ type: 'error', message: err instanceof Error ? err.message : 'Bulk replay failed.' })
    } finally {
      setReplayingId(null)
    }
  }

  const refresh = useCallback(async (filter: 'ALL' | 'FAILED' | 'PENDING', sPage = sellerPage, supPage = supportPage) => {
    setIsLoading(true)
    setFetchError(null)
    try {
      const res = await adminService.getFailedNotifications(filter, pageSize, 0, sPage, supPage, pageSize)
      setData(res as unknown as FailedNotificationsData)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to retrieve notification records.'
      setFetchError(msg)
    } finally {
      setIsLoading(false)
    }
  }, [sellerPage, supportPage, pageSize])

  useEffect(() => {
    let ignore = false
    const load = async () => {
      try {
        const res = await adminService.getFailedNotifications(statusFilter, pageSize, 0, sellerPage, supportPage, pageSize)
        if (!ignore) {
          setData(res as unknown as FailedNotificationsData)
        }
      } catch (err) {
        if (!ignore) {
          const msg = err instanceof Error ? err.message : 'Failed to retrieve notification records.'
          setFetchError(msg)
        }
      } finally {
        if (!ignore) {
          setIsLoading(false)
        }
      }
    }
    load()
    return () => {
      ignore = true
    }
  }, [statusFilter, sellerPage, supportPage, pageSize])

  const handleStatusFilterChange = (newFilter: 'ALL' | 'FAILED' | 'PENDING') => {
    setStatusFilter(newFilter)
    setSellerPage(1)
    setSupportPage(1)
  }

  const handleRetrySeller = async (appId: number) => {
    const key = `seller-${appId}`
    if (retryingKey !== null) return
    setRetryingKey(key)
    setNotice(null)

    try {
      const res = await adminService.retryApplicationNotification(appId)
      if (res.success || res.notification_status === 'SENT' || res.notification_status === 'PENDING') {
        setNotice({
          type: 'success',
          message: res.message || `Application ${appId} notification retry dispatched successfully.`,
        })
      } else {
        setNotice({
          type: 'error',
          message: res.message || res.notification_error || `Application ${appId} notification retry failed.`,
        })
      }
      await refresh(statusFilter)
      if (onRefreshParent) onRefreshParent()
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Retry request failed.'
      setNotice({ type: 'error', message: msg })
    } finally {
      setRetryingKey(null)
    }
  }

  const handleRetrySupport = async (queryId: number, replyId: number) => {
    const key = `support-${replyId}`
    if (retryingKey !== null) return
    setRetryingKey(key)
    setNotice(null)

    try {
      const res = await adminService.retrySupportReplyNotification(queryId, replyId)
      if (res.success || res.email_sent || res.delivery_status === 'SENT' || res.delivery_status === 'PENDING') {
        setNotice({
          type: 'success',
          message: res.message || `Support reply ${replyId} notification retry dispatched successfully.`,
        })
      } else {
        setNotice({
          type: 'error',
          message: res.message || res.delivery_error || `Support reply ${replyId} notification retry failed.`,
        })
      }
      await refresh(statusFilter)
      if (onRefreshParent) onRefreshParent()
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Retry request failed.'
      setNotice({ type: 'error', message: msg })
    } finally {
      setRetryingKey(null)
    }
  }

  const summary = data?.summary || {
    total_failed_seller: 0,
    total_pending_seller: 0,
    total_failed_support: 0,
    total_pending_support: 0,
    total_issues: 0,
  }

  return (
    <div className="admin-card" style={{ marginTop: '1.5rem', marginBottom: '1.5rem' }}>
      {/* Header with Title and Summary Counts */}
      <div className="admin-card-header" style={{ alignItems: 'flex-start' }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
            <h3 className="admin-card-title" style={{ margin: 0 }}>
              Email Notification Health &amp; Recovery
            </h3>
            {summary.total_issues > 0 ? (
              <span
                style={{
                  backgroundColor: 'rgba(239, 68, 68, 0.15)',
                  color: 'var(--status-danger-text)',
                  padding: '0.2rem 0.6rem',
                  borderRadius: '12px',
                  fontSize: '0.74rem',
                  fontWeight: 700,
                }}
              >
                {summary.total_issues} Action{summary.total_issues > 1 ? 's' : ''} Needed
              </span>
            ) : (
              <span
                style={{
                  backgroundColor: 'rgba(16, 185, 129, 0.15)',
                  color: 'var(--status-success-text)',
                  padding: '0.2rem 0.6rem',
                  borderRadius: '12px',
                  fontSize: '0.74rem',
                  fontWeight: 700,
                }}
              >
                ✓ Healthy
              </span>
            )}
          </div>
          <p className="admin-card-subtitle" style={{ marginTop: '0.25rem' }}>
            Centralized monitoring of platform transactional emails, Brevo delivery status, and retry controls.
          </p>
        </div>

        {/* Action Controls: Status Tabs & Refresh */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
          <div className="admin-filter-tabs" style={{ marginBottom: 0 }}>
            {(['ALL', 'FAILED', 'PENDING'] as const).map((filter) => (
              <button
                key={filter}
                type="button"
                className={`admin-tab-btn ${statusFilter === filter ? 'is-active' : ''}`}
                onClick={() => handleStatusFilterChange(filter)}
                style={{ fontSize: '0.78rem', padding: '0.35rem 0.75rem' }}
              >
                {filter === 'ALL' ? 'All Issues' : filter === 'FAILED' ? 'Failed' : 'Queued'}
              </button>
            ))}
          </div>

          <button
            type="button"
            className="admin-btn-secondary"
            onClick={() => refresh(statusFilter)}
            disabled={isLoading}
            style={{ fontSize: '0.78rem', padding: '0.35rem 0.75rem', height: '32px' }}
            title="Refresh notification health"
          >
            {isLoading ? 'Refreshing...' : '↻ Refresh'}
          </button>
        </div>
      </div>

      {/* Toast Notice */}
      {notice && (
        <AdminNotification
          message={notice.message}
          type={notice.type}
          onClose={() => setNotice(null)}
          style={{ marginBottom: '1rem' }}
        />
      )}

      {/* KPI Overview Pills */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
          gap: '0.75rem',
          padding: '0.75rem 0 1.25rem 0',
        }}
      >
        <div style={{ padding: '0.65rem 0.85rem', backgroundColor: 'var(--surface-sunken)', borderRadius: '8px' }}>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)', fontWeight: 600 }}>FAILED SELLER EMAILS</div>
          <div style={{ fontSize: '1.25rem', fontWeight: 800, color: summary.total_failed_seller > 0 ? 'var(--status-danger-text)' : 'var(--text-primary)' }}>
            {summary.total_failed_seller}
          </div>
        </div>

        <div style={{ padding: '0.65rem 0.85rem', backgroundColor: 'var(--surface-sunken)', borderRadius: '8px' }}>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)', fontWeight: 600 }}>FAILED SUPPORT REPLIES</div>
          <div style={{ fontSize: '1.25rem', fontWeight: 800, color: summary.total_failed_support > 0 ? 'var(--status-danger-text)' : 'var(--text-primary)' }}>
            {summary.total_failed_support}
          </div>
        </div>

        <div style={{ padding: '0.65rem 0.85rem', backgroundColor: 'var(--surface-sunken)', borderRadius: '8px' }}>
          <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)', fontWeight: 600 }}>QUEUED (IN-FLIGHT)</div>
          <div style={{ fontSize: '1.25rem', fontWeight: 800, color: summary.total_pending_seller + summary.total_pending_support > 0 ? 'var(--status-warning-text)' : 'var(--text-primary)' }}>
            {summary.total_pending_seller + summary.total_pending_support}
          </div>
        </div>
      </div>

      {/* State Render: Loading, Error, Empty, or Tables */}
      {isLoading && !data ? (
        <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--text-muted)' }}>
          <div style={{ fontWeight: 600 }}>Loading notification records...</div>
        </div>
      ) : fetchError ? (
        <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--status-danger-text)' }}>
          <div style={{ fontWeight: 700 }}>Unable to load notification health</div>
          <p style={{ fontSize: '0.82rem', marginTop: '0.25rem' }}>{fetchError}</p>
          <button
            type="button"
            className="admin-btn-secondary"
            onClick={() => refresh(statusFilter)}
            style={{ marginTop: '0.5rem', fontSize: '0.8rem' }}
          >
            Retry Loading
          </button>
        </div>
      ) : summary.total_issues === 0 ? (
        <div style={{ textAlign: 'center', padding: '2.5rem 1rem', color: 'var(--text-muted)' }}>
          <div style={{ fontSize: '1.5rem', marginBottom: '0.5rem' }}>✓</div>
          <div style={{ fontWeight: 700, color: 'var(--text-primary)', fontSize: '0.95rem' }}>
            All platform emails are in good standing
          </div>
          <p style={{ fontSize: '0.82rem', maxWidth: '420px', margin: '0.25rem auto 0 auto' }}>
            No failed deliveries or pending dispatches recorded. Transactional emails are flowing normally through Brevo SMTP.
          </p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          {/* 1. Seller Notifications Section */}
          {data?.seller_notifications && data.seller_notifications.length > 0 && (() => {
            const totalSeller = data.pagination?.seller_total ?? data.seller_notifications.length
            const totalPages = Math.max(1, Math.ceil(totalSeller / pageSize))
            const startItem = (sellerPage - 1) * pageSize + 1
            const endItem = Math.min(sellerPage * pageSize, totalSeller)

            return (
              <div>
                <div style={{ fontWeight: 700, fontSize: '0.88rem', color: 'var(--text-primary)', marginBottom: '0.5rem' }}>
                  Seller Application Notifications ({totalSeller})
                </div>
                <div className="admin-table-container">
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Storefront / Applicant</th>
                        <th>Type</th>
                        <th>Delivery Status</th>
                        <th>Attempts</th>
                        <th>Last Error</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.seller_notifications.map((item) => {
                        const isPending = item.delivery_status === 'PENDING'
                        const isRetrying = retryingKey === `seller-${item.application_id}`
                        return (
                          <tr key={item.application_id}>
                            <td>
                              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                                {item.shop_name || 'Boutique Merchant'}
                              </div>
                              <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                                {item.applicant_name} ({item.applicant_email})
                              </div>
                            </td>
                            <td>
                              <span style={{ fontSize: '0.78rem', fontWeight: 600 }}>
                                {item.notification_type}
                              </span>
                            </td>
                            <td>
                              {item.delivery_status === 'SENT' ? (
                                <span style={{ color: 'var(--status-success-text)', fontWeight: 600, fontSize: '0.78rem' }}>✓ Sent</span>
                              ) : isPending ? (
                                <span style={{ color: 'var(--status-warning-text)', fontWeight: 600, fontSize: '0.78rem' }}>⏳ Queued</span>
                              ) : (
                                <span style={{ color: 'var(--status-danger-text)', fontWeight: 600, fontSize: '0.78rem' }}>⚠️ Failed</span>
                              )}
                            </td>
                            <td style={{ fontSize: '0.8rem', fontWeight: 600 }}>
                              {item.attempt_count > 0 ? `${item.attempt_count}/5` : '1/5'}
                            </td>
                            <td>
                              <div
                                style={{
                                  fontSize: '0.76rem',
                                  color: 'var(--text-secondary)',
                                  maxWidth: '300px',
                                  overflow: 'hidden',
                                  textOverflow: 'ellipsis',
                                  whiteSpace: 'nowrap',
                                }}
                                title={item.delivery_error || 'No error details recorded'}
                              >
                                {item.delivery_error || '—'}
                              </div>
                            </td>
                            <td>
                              {item.can_retry && !isPending && (
                                <button
                                  type="button"
                                  className="admin-btn-secondary"
                                  onClick={() => handleRetrySeller(item.application_id)}
                                  disabled={isRetrying || retryingKey !== null}
                                  style={{ fontSize: '0.75rem', padding: '0.25rem 0.6rem', height: '28px' }}
                                >
                                  {isRetrying ? 'Retrying...' : 'Retry'}
                                </button>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>

                {totalSeller > 0 && (
                  <div className="admin-pagination" style={{ marginTop: '0.75rem', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <div className="admin-pagination-info">
                      Showing {startItem}–{endItem} of {totalSeller} notifications
                    </div>
                    <div className="admin-pagination-controls" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <button
                        type="button"
                        className="admin-pagination-btn"
                        onClick={() => setSellerPage((p) => Math.max(1, p - 1))}
                        disabled={sellerPage <= 1 || isLoading}
                        style={{ opacity: sellerPage <= 1 ? 0.5 : 1 }}
                      >
                        ← Previous
                      </button>
                      <span className="admin-pagination-current" style={{ fontWeight: 600, fontSize: '0.82rem' }}>
                        Page {sellerPage} of {totalPages}
                      </span>
                      <button
                        type="button"
                        className="admin-pagination-btn"
                        onClick={() => setSellerPage((p) => Math.min(totalPages, p + 1))}
                        disabled={sellerPage >= totalPages || isLoading}
                        style={{ opacity: sellerPage >= totalPages ? 0.5 : 1 }}
                      >
                        Next →
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )
          })()}

          {/* 2. Support Query Replies Section */}
          {data?.support_notifications && data.support_notifications.length > 0 && (() => {
            const totalSupport = data.pagination?.support_total ?? data.support_notifications.length
            const totalPages = Math.max(1, Math.ceil(totalSupport / pageSize))
            const startItem = (supportPage - 1) * pageSize + 1
            const endItem = Math.min(supportPage * pageSize, totalSupport)

            return (
              <div>
                <div style={{ fontWeight: 700, fontSize: '0.88rem', color: 'var(--text-primary)', marginBottom: '0.5rem' }}>
                  Customer Support Ticket Replies ({totalSupport})
                </div>
                <div className="admin-table-container">
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Ticket / Recipient</th>
                        <th>Message Snippet</th>
                        <th>Delivery Status</th>
                        <th>Attempts</th>
                        <th>Last Error</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.support_notifications.map((item) => {
                        const isPending = item.delivery_status === 'PENDING'
                        const isRetrying = retryingKey === `support-${item.reply_id}`
                        return (
                          <tr key={item.reply_id}>
                            <td>
                              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                                {item.query_id}: {item.ticket_subject}
                              </div>
                              <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                                {item.recipient_name} ({item.recipient_email})
                              </div>
                            </td>
                            <td>
                              <div
                                style={{
                                  fontSize: '0.76rem',
                                  color: 'var(--text-secondary)',
                                  maxWidth: '240px',
                                  overflow: 'hidden',
                                  textOverflow: 'ellipsis',
                                  whiteSpace: 'nowrap',
                                }}
                                title={item.message_snippet}
                              >
                                {item.message_snippet}
                              </div>
                            </td>
                            <td>
                              {item.delivery_status === 'SENT' ? (
                                <span style={{ color: 'var(--status-success-text)', fontWeight: 600, fontSize: '0.78rem' }}>✓ Sent</span>
                              ) : isPending ? (
                                <span style={{ color: 'var(--status-warning-text)', fontWeight: 600, fontSize: '0.78rem' }}>⏳ Queued</span>
                              ) : item.delivery_status === 'SAVED_TO_HISTORY' ? (
                                <span style={{ color: 'var(--text-muted)', fontSize: '0.78rem' }}>Saved Offline</span>
                              ) : (
                                <span style={{ color: 'var(--status-danger-text)', fontWeight: 600, fontSize: '0.78rem' }}>⚠️ Failed</span>
                              )}
                            </td>
                            <td style={{ fontSize: '0.8rem', fontWeight: 600 }}>
                              {item.attempt_count > 0 ? `${item.attempt_count}/5` : '1/5'}
                            </td>
                            <td>
                              <div
                                style={{
                                  fontSize: '0.76rem',
                                  color: 'var(--text-secondary)',
                                  maxWidth: '280px',
                                  overflow: 'hidden',
                                  textOverflow: 'ellipsis',
                                  whiteSpace: 'nowrap',
                                }}
                                title={item.delivery_error || 'No error details recorded'}
                              >
                                {item.delivery_error || '—'}
                              </div>
                            </td>
                            <td>
                              {item.can_retry && !isPending && (
                                <button
                                  type="button"
                                  className="admin-btn-secondary"
                                  onClick={() => handleRetrySupport(item.query_id, item.reply_id)}
                                  disabled={isRetrying || retryingKey !== null}
                                  style={{ fontSize: '0.75rem', padding: '0.25rem 0.6rem', height: '28px' }}
                                >
                                  {isRetrying ? 'Retrying...' : 'Retry Email'}
                                </button>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>

                {totalSupport > 0 && (
                  <div className="admin-pagination" style={{ marginTop: '0.75rem', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <div className="admin-pagination-info">
                      Showing {startItem}–{endItem} of {totalSupport} notifications
                    </div>
                    <div className="admin-pagination-controls" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <button
                        type="button"
                        className="admin-pagination-btn"
                        onClick={() => setSupportPage((p) => Math.max(1, p - 1))}
                        disabled={supportPage <= 1 || isLoading}
                        style={{ opacity: supportPage <= 1 ? 0.5 : 1 }}
                      >
                        ← Previous
                      </button>
                      <span className="admin-pagination-current" style={{ fontWeight: 600, fontSize: '0.82rem' }}>
                        Page {supportPage} of {totalPages}
                      </span>
                      <button
                        type="button"
                        className="admin-pagination-btn"
                        onClick={() => setSupportPage((p) => Math.min(totalPages, p + 1))}
                        disabled={supportPage >= totalPages || isLoading}
                        style={{ opacity: supportPage >= totalPages ? 0.5 : 1 }}
                      >
                        Next →
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )
          })()}
        </div>
      )}

      {/* Search Sync Outbox Dead Letter Queue (DLQ) Panel */}
      <div style={{ marginTop: '2rem', paddingTop: '1.5rem', borderTop: '1px solid var(--border-color)' }}>
        <div className="admin-card-header" style={{ alignItems: 'flex-start', paddingLeft: 0, paddingRight: 0 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', flexWrap: 'wrap' }}>
              <h3 className="admin-card-title" style={{ margin: 0 }}>
                Search Sync Outbox DLQ
              </h3>
              {(dlqData?.summary.dead_count ?? 0) > 0 ? (
                <span
                  style={{
                    backgroundColor: 'rgba(239, 68, 68, 0.15)',
                    color: 'var(--status-danger-text)',
                    padding: '0.2rem 0.6rem',
                    borderRadius: '12px',
                    fontSize: '0.74rem',
                    fontWeight: 700,
                  }}
                >
                  {dlqData?.summary.dead_count} Dead Event{(dlqData?.summary.dead_count ?? 0) > 1 ? 's' : ''}
                </span>
              ) : (
                <span
                  style={{
                    backgroundColor: 'rgba(16, 185, 129, 0.15)',
                    color: 'var(--status-success-text)',
                    padding: '0.2rem 0.6rem',
                    borderRadius: '12px',
                    fontSize: '0.74rem',
                    fontWeight: 700,
                  }}
                >
                  ✓ Queue Clear
                </span>
              )}
              {dlqData && (
                <span style={{ fontSize: '0.76rem', color: 'var(--text-secondary)' }}>
                  Pending: {dlqData.summary.pending_count} · Processing: {dlqData.summary.processing_count} · Succeeded: {dlqData.summary.succeeded_count}
                </span>
              )}
            </div>
            <p className="admin-card-subtitle" style={{ marginTop: '0.25rem' }}>
              Dead-lettered Meilisearch synchronization jobs that exceeded max retries. Replay individual jobs or all dead events.
            </p>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <button
              type="button"
              className="admin-btn-secondary"
              onClick={() => void refreshDlq(dlqPage)}
              disabled={dlqLoading}
              style={{ fontSize: '0.78rem', padding: '0.35rem 0.75rem', height: '32px' }}
            >
              {dlqLoading ? 'Refreshing...' : '↻ Refresh DLQ'}
            </button>
            <button
              type="button"
              className="admin-btn-primary"
              onClick={() => void handleReplayAllDlq()}
              disabled={replayingId !== null || (dlqData?.summary.dead_count ?? 0) === 0}
              style={{ fontSize: '0.78rem', padding: '0.35rem 0.85rem', height: '32px' }}
            >
              {replayingId === 'ALL' ? 'Replaying All...' : 'Replay All'}
            </button>
          </div>
        </div>

        {dlqNotice && (
          <AdminNotification
            message={dlqNotice.message}
            type={dlqNotice.type}
            onClose={() => setDlqNotice(null)}
          />
        )}

        {dlqError ? (
          <div style={{ color: 'var(--status-danger-text)', fontSize: '0.84rem', padding: '0.75rem 0' }}>
            {dlqError}
          </div>
        ) : dlqLoading && !dlqData ? (
          <div style={{ color: 'var(--text-secondary)', fontSize: '0.84rem', padding: '0.75rem 0' }}>
            Loading Search Sync DLQ...
          </div>
        ) : !dlqData || dlqData.items.length === 0 ? (
          <div style={{ color: 'var(--text-secondary)', fontSize: '0.84rem', padding: '0.75rem 0' }}>
            No dead search sync events in the DLQ.
          </div>
        ) : (
          <>
            <div className="admin-table-wrapper">
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Action</th>
                    <th>Entity / Product ID</th>
                    <th>Retries</th>
                    <th>Last Error</th>
                    <th>Failed At</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {dlqData.items.map((item) => (
                    <tr key={item.id}>
                      <td style={{ fontWeight: 600 }}>#{item.id}</td>
                      <td>
                        <span className="admin-badge admin-badge-neutral">{item.action}</span>
                      </td>
                      <td>{item.product_id ?? '—'}</td>
                      <td>
                        {item.retry_count}/{item.max_retries}
                      </td>
                      <td>
                        <div
                          style={{
                            fontSize: '0.76rem',
                            color: 'var(--text-secondary)',
                            maxWidth: '280px',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                          }}
                          title={item.last_error || 'No error recorded'}
                        >
                          {item.last_error || '—'}
                        </div>
                      </td>
                      <td style={{ fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
                        {item.failed_at ? new Date(item.failed_at).toLocaleString() : '—'}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="admin-btn-secondary"
                          onClick={() => void handleReplayDlqEvent(item.id)}
                          disabled={replayingId !== null}
                          style={{ fontSize: '0.75rem', padding: '0.25rem 0.6rem', height: '28px' }}
                        >
                          {replayingId === item.id ? 'Replaying...' : 'Replay'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {dlqData.total_pages > 1 && (
              <div className="admin-pagination" style={{ marginTop: '0.75rem', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <div className="admin-pagination-info">
                  Total {dlqData.total} dead events
                </div>
                <div className="admin-pagination-controls" style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <button
                    type="button"
                    className="admin-pagination-btn"
                    onClick={() => setDlqPage((p) => Math.max(1, p - 1))}
                    disabled={dlqPage <= 1 || dlqLoading}
                  >
                    ← Previous
                  </button>
                  <span className="admin-pagination-current" style={{ fontWeight: 600, fontSize: '0.82rem' }}>
                    Page {dlqPage} of {dlqData.total_pages}
                  </span>
                  <button
                    type="button"
                    className="admin-pagination-btn"
                    onClick={() => setDlqPage((p) => Math.min(dlqData.total_pages, p + 1))}
                    disabled={dlqPage >= dlqData.total_pages || dlqLoading}
                  >
                    Next →
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
