import { useEffect, useState } from 'react'
import { API_BASE_URL } from '../../../../shared/constants/auth'
import { authorizedFetch, getToken } from '../../../../shared/services/authService'
import { formatPrice } from '../../../../shared/utils/currency'
import { formatDateTime } from '../../../../shared/utils/date'
import { updateAdminReturnStatus, updateAdminRefundStatus } from '../../services/adminService'
import { AdminNotification } from '../notifications/AdminNotification'

interface AdminReturnRecord {
  id: number
  order_id: number
  order_number: string | null
  order_item_id: number
  product_name: string
  quantity: number
  request_type: string
  reason: string
  status: string
  seller_notes?: string | null
  buyer_name?: string | null
  buyer_email?: string | null
  seller_id?: number | null
  seller_name?: string | null
  refund_amount?: number | null
  refund_status?: string | null
  pickup_status: string
  tracking_events: { status: string; description: string; location?: string | null; created_at?: string | null }[]
  created_at?: string | null
}

interface AdminRefundRecord {
  id: number
  order_id: number
  order_number: string | null
  order_item_id: number
  product_name: string
  buyer_name?: string | null
  buyer_email?: string | null
  seller_id?: number | null
  seller_name?: string | null
  amount: number
  reason: string
  status: string
  notes?: string | null
  created_at?: string | null
}

const PAGE_SIZE = 10
const RETURN_STATUSES = ['ALL', 'PENDING', 'ACCEPTED', 'REJECTED', 'PICKUP_IN_PROGRESS', 'RECEIVED', 'INSPECTION', 'APPROVED', 'COMPLETED', 'CANCELLED']
const REFUND_STATUSES = ['ALL', 'REQUESTED', 'APPROVED', 'PROCESSED', 'REJECTED']

function formatDate(value?: string | null): string {
  if (!value) return '—'
  return formatDateTime(value)
}

async function fetchAdminList<T>(path: string): Promise<{ total: number; records: T[] }> {
  const token = getToken()
  if (!token) throw new Error('Administrator session is required.')
  const response = await authorizedFetch(`${API_BASE_URL}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  const data = await response.json().catch(() => null) as {
    detail?: string
    total?: number
    returns?: T[]
    refunds?: T[]
  } | null
  if (!response.ok) throw new Error(data?.detail || `Request failed (${response.status})`)
  return {
    total: data?.total ?? 0,
    records: (data?.returns || data?.refunds || []) as T[],
  }
}

export interface AdminReturnsTabProps {
  initialView?: 'returns' | 'refunds'
  initialStatus?: string
  initialStartDate?: string
  initialEndDate?: string
}

export function AdminReturnsTab({
  initialView = 'returns',
  initialStatus = 'ALL',
  initialStartDate = '',
  initialEndDate = '',
}: AdminReturnsTabProps = {}) {
  const [view, setView] = useState<'returns' | 'refunds'>(initialView)
  const [status, setStatus] = useState(initialStatus)
  const [search, setSearch] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [startDate, setStartDate] = useState(initialStartDate)
  const [endDate, setEndDate] = useState(initialEndDate)
  const [page, setPage] = useState(1)
  const [returns, setReturns] = useState<AdminReturnRecord[]>([])
  const [refunds, setRefunds] = useState<AdminRefundRecord[]>([])
  const [total, setTotal] = useState(0)
  const [selectedReturn, setSelectedReturn] = useState<AdminReturnRecord | null>(null)
  const [selectedRefund, setSelectedRefund] = useState<AdminRefundRecord | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refreshVersion, setRefreshVersion] = useState(0)

  // Interactive decision action state
  const [isUpdatingAction, setIsUpdatingAction] = useState(false)
  const [returnNotes, setReturnNotes] = useState('')
  const [targetRefundStatus, setTargetRefundStatus] = useState<'APPROVED' | 'PROCESSED' | 'REJECTED'>('APPROVED')
  const [refundNotes, setRefundNotes] = useState('')
  const [gatewayTransactionId, setGatewayTransactionId] = useState('')
  const [actionNotice, setActionNotice] = useState<{ message: string; type: 'success' | 'error' } | null>(null)

  // Escape key support for return and refund modals
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (selectedReturn && !isUpdatingAction) {
          setSelectedReturn(null)
        } else if (selectedRefund && !isUpdatingAction) {
          setSelectedRefund(null)
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [selectedReturn, selectedRefund, isUpdatingAction])

  const handleReturnDecision = async (returnId: number, decisionStatus: 'ACCEPTED' | 'REJECTED') => {
    setIsUpdatingAction(true)
    setActionNotice(null)
    try {
      await updateAdminReturnStatus(returnId, {
        status: decisionStatus,
        seller_notes: returnNotes.trim() || undefined,
      })
      setActionNotice({
        type: 'success',
        message: `Return request ${returnId} marked as ${decisionStatus}.`,
      })
      setRefreshVersion((v) => v + 1)
      if (selectedReturn) {
        setSelectedReturn({ ...selectedReturn, status: decisionStatus, seller_notes: returnNotes.trim() || selectedReturn.seller_notes })
      }
    } catch (err) {
      setActionNotice({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to update return request.',
      })
    } finally {
      setIsUpdatingAction(false)
    }
  }

  const handleRefundDecision = async () => {
    if (!selectedRefund) return
    const trimmedTxId = gatewayTransactionId.trim()
    if (targetRefundStatus === 'PROCESSED') {
      if (!/^[A-Za-z0-9_.\-]{6,128}$/.test(trimmedTxId)) {
        setActionNotice({
          type: 'error',
          message: 'A valid Gateway Transaction ID (6-128 chars: letters, numbers, _, ., -) is required to mark a refund as PROCESSED.',
        })
        return
      }
    }
    setIsUpdatingAction(true)
    setActionNotice(null)
    try {
      await updateAdminRefundStatus(selectedRefund.id, {
        status: targetRefundStatus,
        notes: refundNotes.trim() || undefined,
        ...(targetRefundStatus === 'PROCESSED' ? { gateway_transaction_id: trimmedTxId } : {}),
      })
      setActionNotice({
        type: 'success',
        message: `Refund ${selectedRefund.id} updated to ${targetRefundStatus}.`,
      })
      setGatewayTransactionId('')
      setRefreshVersion((v) => v + 1)
      setSelectedRefund(null)
    } catch (err) {
      setActionNotice({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to update refund status.',
      })
    } finally {
      setIsUpdatingAction(false)
    }
  }

  useEffect(() => {
    if (search.trim() === debouncedSearch) return
    const timer = setTimeout(() => {
      setDebouncedSearch(search.trim())
      setPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [search, debouncedSearch])

  useEffect(() => {
    let active = true
    const params = new URLSearchParams({
      status,
      search: debouncedSearch,
      limit: String(PAGE_SIZE),
      offset: String((page - 1) * PAGE_SIZE),
    })
    if (startDate) params.set('start_date', startDate)
    if (endDate) params.set('end_date', endDate)
    const resource = view === 'returns' ? 'returns' : 'refunds'
    fetchAdminList<AdminReturnRecord | AdminRefundRecord>(`/api/admin/${resource}?${params.toString()}`)
      .then((result) => {
        if (!active) return
        setTotal(result.total)
        if (view === 'returns') setReturns(result.records as AdminReturnRecord[])
        else setRefunds(result.records as AdminRefundRecord[])
        setError(null)
        setIsLoading(false)
      })
      .catch((cause: unknown) => {
        if (!active) return
        setError(cause instanceof Error ? cause.message : `Could not load ${resource}.`)
        setIsLoading(false)
      })
    return () => {
      active = false
    }
  }, [view, status, debouncedSearch, startDate, endDate, page, refreshVersion])

  const changeFilter = (update: () => void) => {
    setPage(1)
    setIsLoading(true)
    update()
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <>
      <section className="admin-card">
        <div className="admin-filter-tabs" role="tablist" aria-label="Return and refund records">
          <button type="button" className={`admin-tab-btn ${view === 'returns' ? 'is-active' : ''}`} onClick={() => changeFilter(() => { setView('returns'); setStatus('ALL') })}>Returns &amp; Exchanges</button>
          <button type="button" className={`admin-tab-btn ${view === 'refunds' ? 'is-active' : ''}`} onClick={() => changeFilter(() => { setView('refunds'); setStatus('ALL') })}>Refund Requests</button>
        </div>
        <p className="admin-card-subtitle">
          Read-only oversight. Refund request statuses do not prove money was transferred; no payment gateway is connected.
        </p>
        <div className="admin-seller-list-filters">
          <label>
            <span className="admin-seller-visually-hidden">Search records</span>
            <input className="admin-search-input" value={search} onChange={(event) => changeFilter(() => setSearch(event.target.value))} placeholder="Search ID, order, product, buyer" aria-label="Search return and refund records" />
          </label>
          <label>
            <span className="admin-seller-visually-hidden">Filter by status</span>
            <select className="admin-search-input" value={status} onChange={(event) => changeFilter(() => setStatus(event.target.value))} aria-label="Filter by status">
              {(view === 'returns' ? RETURN_STATUSES : REFUND_STATUSES).map((value) => <option key={value} value={value}>{value.replaceAll('_', ' ')}</option>)}
            </select>
          </label>
          <label>
            <span className="admin-seller-visually-hidden">From date</span>
            <input className="admin-search-input" type="date" value={startDate} max={endDate || undefined} onChange={(event) => changeFilter(() => setStartDate(event.target.value))} aria-label="From date" />
          </label>
          <label>
            <span className="admin-seller-visually-hidden">Through date</span>
            <input className="admin-search-input" type="date" value={endDate} min={startDate || undefined} onChange={(event) => changeFilter(() => setEndDate(event.target.value))} aria-label="Through date" />
          </label>
          <span className="admin-pagination-info">{total} records</span>
        </div>
        {isLoading ? (
          <div className="admin-state-box">Loading {view} records…</div>
        ) : error ? (
          <div className="admin-state-box" role="alert">
            <div className="admin-error-title">Could not load {view}</div>
            <div className="admin-state-msg">{error}</div>
            <button type="button" className="admin-btn-retry" onClick={() => { setIsLoading(true); setRefreshVersion((v) => v + 1) }}>Retry</button>
          </div>
        ) : view === 'returns' ? returns.length === 0 ? (
          <div className="admin-state-box">No return or exchange requests match these filters.</div>
        ) : (
          <div className="admin-table-container">
            <table className="admin-table">
              <thead><tr><th>Request</th><th>Order / product</th><th>Buyer</th><th>Seller</th><th>Reason</th><th>Status</th><th>Refund</th><th>Date</th><th>Details</th></tr></thead>
              <tbody>{returns.map((item) => (
                <tr key={item.id}>
                  <td>{item.id} · {item.request_type}</td>
                  <td>{item.order_number || item.order_id}<br />{item.product_name} × {item.quantity}</td>
                  <td>{item.buyer_name}<br /><small>{item.buyer_email}</small></td>
                  <td>{item.seller_name || `Seller ${item.seller_id}`}</td>
                  <td>{item.reason}</td>
                  <td><span className={`admin-status-pill admin-status-${item.status}`}>{item.status}</span></td>
                  <td>{item.refund_status ? `${item.refund_status}${item.refund_amount == null ? '' : ` · ${formatPrice(item.refund_amount)}`}` : '—'}</td>
                  <td>{formatDate(item.created_at)}</td>
                  <td><button type="button" className="admin-seller-action-btn" onClick={() => setSelectedReturn(item)}>View</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : refunds.length === 0 ? (
          <div className="admin-state-box">No refund requests match these filters.</div>
        ) : (
          <div className="admin-table-container">
            <table className="admin-table">
              <thead><tr><th>Refund</th><th>Order / product</th><th>Buyer</th><th>Seller</th><th>Reason</th><th>Amount</th><th>Status</th><th>Date</th><th>Action</th></tr></thead>
              <tbody>{refunds.map((item) => (
                <tr key={item.id}>
                  <td>{item.id}</td>
                  <td>{item.order_number || item.order_id}<br />{item.product_name}</td>
                  <td>{item.buyer_name}<br /><small>{item.buyer_email}</small></td>
                  <td>{item.seller_name || `Seller ${item.seller_id}`}</td>
                  <td>{item.reason}</td>
                  <td>{formatPrice(item.amount)}</td>
                  <td><span className={`admin-status-pill admin-status-${item.status}`}>{item.status}</span></td>
                  <td>{formatDate(item.created_at)}</td>
                  <td><button type="button" className="admin-seller-action-btn" onClick={() => { setSelectedRefund(item); setTargetRefundStatus(item.status === 'PROCESSED' || item.status === 'REJECTED' ? item.status : 'APPROVED'); setRefundNotes(item.notes || ''); }}>Review</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        {!isLoading && !error && total > PAGE_SIZE && (
          <div className="admin-pagination">
            <div className="admin-pagination-info">Page {page} of {totalPages}</div>
            <div className="admin-pagination-controls">
              <button type="button" className="admin-pagination-btn" disabled={page <= 1} onClick={() => { setPage(page - 1); setIsLoading(true) }}>Previous</button>
              <button type="button" className="admin-pagination-btn" disabled={page >= totalPages} onClick={() => { setPage(page + 1); setIsLoading(true) }}>Next</button>
            </div>
          </div>
        )}
      </section>

      {/* MODAL 1: Return Case Review & Decision */}
      {selectedReturn && (
        <div className="admin-seller-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectedReturn(null) }}>
          <section className="admin-seller-modal" role="dialog" aria-modal="true" aria-labelledby="admin-return-title">
            <header className="admin-seller-modal-header">
              <div><p className="admin-seller-modal-eyebrow">Return Management</p><h2 id="admin-return-title">Return {selectedReturn.id} · {selectedReturn.request_type}</h2><p>{selectedReturn.order_number || `Order ${selectedReturn.order_id}`} · {formatDate(selectedReturn.created_at)}</p></div>
              <button type="button" className="admin-seller-modal-close" onClick={() => setSelectedReturn(null)} aria-label="Close return details">×</button>
            </header>

            {actionNotice && (
              <div style={{ padding: '0 1.5rem', marginTop: '1rem' }}>
                <AdminNotification type={actionNotice.type} message={actionNotice.message} onClose={() => setActionNotice(null)} />
              </div>
            )}

            <div className="admin-seller-details-grid">
              <div className="admin-seller-detail"><span>Product / quantity</span><strong>{selectedReturn.product_name} × {selectedReturn.quantity}</strong></div>
              <div className="admin-seller-detail"><span>Status / pickup</span><strong>{selectedReturn.status} / {selectedReturn.pickup_status}</strong></div>
              <div className="admin-seller-detail"><span>Buyer</span><strong>{selectedReturn.buyer_name} · {selectedReturn.buyer_email}</strong></div>
              <div className="admin-seller-detail"><span>Seller</span><strong>{selectedReturn.seller_name || `Seller ${selectedReturn.seller_id}`}</strong></div>
              <div className="admin-seller-detail admin-seller-detail-wide"><span>Reason</span><strong>{selectedReturn.reason}</strong></div>
              {selectedReturn.seller_notes && <div className="admin-seller-detail admin-seller-detail-wide"><span>Seller notes</span><strong>{selectedReturn.seller_notes}</strong></div>}
            </div>

            {/* Admin Return Status Decision Controls */}
            {selectedReturn.status === 'PENDING' && (
              <div style={{
                margin: '1.25rem 1.5rem',
                padding: '1.25rem',
                borderRadius: '8px',
                border: '1px solid var(--border-subtle)',
                backgroundColor: 'var(--bg-surface-hover)',
              }}>
                <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.92rem', color: 'var(--text-primary)' }}>
                  Admin Return Decision
                </h4>
                <p style={{ margin: '0 0 0.75rem 0', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                  Accepting authorizes buyer reverse pickup; rejecting declines the return case.
                </p>
                <div style={{ marginBottom: '0.75rem' }}>
                  <label htmlFor="admin-return-decision-notes" style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '0.35rem' }}>
                    Decision Notes (Optional)
                  </label>
                  <input
                    id="admin-return-decision-notes"
                    type="text"
                    className="admin-search-input"
                    placeholder="Optional notes or instructions for buyer and seller"
                    value={returnNotes}
                    onChange={(e) => setReturnNotes(e.target.value)}
                    disabled={isUpdatingAction}
                    style={{ width: '100%', height: '36px' }}
                  />
                </div>
                <div style={{ display: 'flex', gap: '0.75rem' }}>
                  <button
                    type="button"
                    className="admin-action-btn-approve"
                    onClick={() => handleReturnDecision(selectedReturn.id, 'ACCEPTED')}
                    disabled={isUpdatingAction}
                    style={{ padding: '0.5rem 1.25rem' }}
                  >
                    {isUpdatingAction ? 'Saving…' : 'Accept Return'}
                  </button>
                  <button
                    type="button"
                    className="admin-action-btn-reject"
                    onClick={() => handleReturnDecision(selectedReturn.id, 'REJECTED')}
                    disabled={isUpdatingAction}
                    style={{ padding: '0.5rem 1.25rem' }}
                  >
                    {isUpdatingAction ? 'Saving…' : 'Reject Return'}
                  </button>
                </div>
              </div>
            )}

            <h3>Tracking history</h3>
            {selectedReturn.tracking_events.length ? selectedReturn.tracking_events.map((event, index) => (
              <div className="admin-dashboard-distribution-row" key={`${event.created_at}-${index}`}>
                <span>{event.status} · {event.description}{event.location ? ` · ${event.location}` : ''}</span><small>{formatDate(event.created_at)}</small>
              </div>
            )) : <p className="admin-state-msg">No tracking events recorded.</p>}
            <footer className="admin-seller-modal-footer"><button type="button" className="admin-pagination-btn" onClick={() => setSelectedReturn(null)}>Close</button></footer>
          </section>
        </div>
      )}

      {/* MODAL 2: Refund Review & Processing */}
      {selectedRefund && (
        <div className="admin-seller-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectedRefund(null) }}>
          <section className="admin-seller-modal" role="dialog" aria-modal="true" aria-labelledby="admin-refund-title">
            <header className="admin-seller-modal-header">
              <div>
                <p className="admin-seller-modal-eyebrow">Refund Management</p>
                <h2 id="admin-refund-title">Refund Request {selectedRefund.id}</h2>
                <p>{selectedRefund.order_number || `Order ${selectedRefund.order_id}`} · {formatDate(selectedRefund.created_at)}</p>
              </div>
              <button type="button" className="admin-seller-modal-close" onClick={() => setSelectedRefund(null)} aria-label="Close refund details">×</button>
            </header>

            {actionNotice && (
              <div style={{ padding: '0 1.5rem', marginTop: '1rem' }}>
                <AdminNotification type={actionNotice.type} message={actionNotice.message} onClose={() => setActionNotice(null)} />
              </div>
            )}

            <div className="admin-seller-details-grid">
              <div className="admin-seller-detail"><span>Refund Amount</span><strong style={{ color: 'var(--color-purple)' }}>{formatPrice(selectedRefund.amount)}</strong></div>
              <div className="admin-seller-detail"><span>Current Status</span><strong>{selectedRefund.status}</strong></div>
              <div className="admin-seller-detail"><span>Buyer</span><strong>{selectedRefund.buyer_name} · {selectedRefund.buyer_email}</strong></div>
              <div className="admin-seller-detail"><span>Seller</span><strong>{selectedRefund.seller_name || `Seller ${selectedRefund.seller_id}`}</strong></div>
              <div className="admin-seller-detail admin-seller-detail-wide"><span>Product</span><strong>{selectedRefund.product_name}</strong></div>
              <div className="admin-seller-detail admin-seller-detail-wide"><span>Refund Reason</span><strong>{selectedRefund.reason}</strong></div>
              {selectedRefund.notes && <div className="admin-seller-detail admin-seller-detail-wide"><span>Admin / Internal Notes</span><strong>{selectedRefund.notes}</strong></div>}
            </div>

            {/* Admin Refund Processing Controls */}
            <div style={{
              margin: '1.25rem 1.5rem',
              padding: '1.25rem',
              borderRadius: '8px',
              border: '1px solid var(--border-subtle)',
              backgroundColor: 'var(--bg-surface-hover)',
            }}>
              <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.92rem', color: 'var(--text-primary)' }}>
                Process Refund Status
              </h4>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.75rem', marginBottom: '0.75rem' }}>
                <div>
                  <label htmlFor="admin-refund-status-decision" style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '0.35rem' }}>
                    Status Decision
                  </label>
                  <select
                    id="admin-refund-status-decision"
                    className="admin-search-input"
                    value={targetRefundStatus}
                    onChange={(e) => setTargetRefundStatus(e.target.value as 'APPROVED' | 'PROCESSED' | 'REJECTED')}
                    disabled={isUpdatingAction}
                    style={{ width: '100%', height: '36px' }}
                  >
                    <option value="APPROVED">APPROVED (Authorized for disbursement)</option>
                    <option value="PROCESSED">PROCESSED (Completed / credited to buyer)</option>
                    <option value="REJECTED">REJECTED (Declined after inspection)</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="admin-refund-disbursement-notes" style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '0.35rem' }}>
                    Disbursement Notes
                  </label>
                  <input
                    id="admin-refund-disbursement-notes"
                    type="text"
                    className="admin-search-input"
                    placeholder="e.g. Disbursed via payment gateway"
                    value={refundNotes}
                    onChange={(e) => setRefundNotes(e.target.value)}
                    disabled={isUpdatingAction}
                    style={{ width: '100%', height: '36px' }}
                  />
                </div>
                {targetRefundStatus === 'PROCESSED' && (
                  <div>
                    <label htmlFor="admin-refund-gateway-tx-id" style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '0.35rem' }}>
                      Gateway Transaction ID *
                    </label>
                    <input
                      id="admin-refund-gateway-tx-id"
                      type="text"
                      className="admin-search-input"
                      placeholder="e.g. txn_stripe_9928172"
                      value={gatewayTransactionId}
                      onChange={(e) => setGatewayTransactionId(e.target.value)}
                      disabled={isUpdatingAction}
                      required
                      style={{ width: '100%', height: '36px' }}
                    />
                  </div>
                )}
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
                <button
                  type="button"
                  className="admin-pagination-btn"
                  onClick={() => setSelectedRefund(null)}
                  disabled={isUpdatingAction}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="admin-action-btn-approve"
                  onClick={handleRefundDecision}
                  disabled={isUpdatingAction}
                  style={{ padding: '0.5rem 1.25rem' }}
                >
                  {isUpdatingAction ? 'Saving…' : 'Update Refund'}
                </button>
              </div>
            </div>

            <footer className="admin-seller-modal-footer">
              <button type="button" className="admin-pagination-btn" onClick={() => setSelectedRefund(null)}>Close</button>
            </footer>
          </section>
        </div>
      )}
    </>
  )
}
