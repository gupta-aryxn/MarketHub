import { useState, useEffect, useId, useMemo } from 'react'
import type { SellerRefundItem, RefundReviewPayload } from '../../types'
import { SellerNotification } from '../notifications/SellerNotification'
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification'
import { SellerPagination } from '../SellerPagination'
import { formatPrice } from '../../../../shared/utils/currency'
import { formatDate } from '../../../../shared/utils/date'

interface SellerRefundsTabProps {
  refunds: SellerRefundItem[]
  totalRefunds?: number
  isLoading: boolean
  error: string | null
  targetStatus?: string | null
  onReviewRefund: (refundId: number, payload: RefundReviewPayload) => Promise<void>
  onRefundsQuery?: (page: number, pageSize: number, status?: string) => Promise<void>
}

export function SellerRefundsTab({
  refunds,
  totalRefunds,
  isLoading,
  error,
  targetStatus: initialTargetStatus,
  onReviewRefund,
  onRefundsQuery,
}: SellerRefundsTabProps) {
  const [statusFilter, setStatusFilter] = useState<string>(initialTargetStatus || 'ALL')
  const [currentPage, setCurrentPage] = useState(1)
  const pageSize = 10
  const [reviewingItem, setReviewingItem] = useState<SellerRefundItem | null>(null)
  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3000)

  // Sync with incoming target status navigation during render
  const normalizedTargetStatus = initialTargetStatus || null
  const [prevTargetStatus, setPrevTargetStatus] = useState<string | null>(normalizedTargetStatus)
  if (normalizedTargetStatus !== prevTargetStatus) {
    setPrevTargetStatus(normalizedTargetStatus)
    setStatusFilter(normalizedTargetStatus || 'ALL')
    setCurrentPage(1)
  }

  // Trigger server-side query when statusFilter, currentPage, or pageSize changes
  useEffect(() => {
    if (onRefundsQuery) {
      void onRefundsQuery(currentPage, pageSize, statusFilter)
    }
  }, [onRefundsQuery, currentPage, pageSize, statusFilter])

  // Review form states
  const [targetStatus, setTargetStatus] = useState<'APPROVED' | 'REJECTED'>('APPROVED')
  const [notes, setNotes] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [modalError, setModalError] = useState<string | null>(null)

  // Accessible unique IDs for form elements
  const statusSelectId = useId()
  const notesTextareaId = useId()

  // Escape key handler for refund modal
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && reviewingItem && !isSubmitting) {
        setReviewingItem(null)
      }
    }
    if (reviewingItem) {
      window.addEventListener('keydown', handleKeyDown)
    }
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [reviewingItem, isSubmitting])

  const handleOpenReview = (item: SellerRefundItem) => {
    setReviewingItem(item)
    setTargetStatus('APPROVED')

    setNotes(item.notes || '')
    setModalError(null)
  }

  const handleSubmitReview = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!reviewingItem) return
    setModalError(null)
    setIsSubmitting(true)

    try {
      const recNote = `[Recommendation: ${targetStatus}] ${notes.trim()}`.trim()
      await onReviewRefund(reviewingItem.id, {
        notes: recNote,
      })
      showSuccess(`Refund recommendation recorded for claim ${reviewingItem.id}.`)
      setReviewingItem(null)
      if (onRefundsQuery) {
        await onRefundsQuery(currentPage, pageSize, statusFilter)
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to record refund recommendation.'
      setModalError(msg)
      showError(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  const filteredRefunds = useMemo(() => {
    if (onRefundsQuery) return refunds
    return refunds.filter((r) => {
      if (statusFilter !== 'ALL' && r.status !== statusFilter) return false
      return true
    })
  }, [onRefundsQuery, refunds, statusFilter])

  const totalCount = onRefundsQuery ? (totalRefunds ?? refunds.length) : filteredRefunds.length
  const pagedRefunds = useMemo(() => {
    if (onRefundsQuery) return refunds
    const startIndex = (currentPage - 1) * pageSize
    return filteredRefunds.slice(startIndex, startIndex + pageSize)
  }, [onRefundsQuery, refunds, filteredRefunds, currentPage, pageSize])

  return (
    <div className="seller-refunds">
      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />
      <div className="seller-card">
        {/* Filter Bar */}
        <div className="seller-filter-bar">
          <div className="seller-card-title">
            Refund Requests ({totalCount})
          </div>

          <div className="seller-filter-tabs">
            {['ALL', 'REQUESTED', 'APPROVED', 'PROCESSED', 'REJECTED'].map((st) => (
              <button
                key={st}
                type="button"
                className={`seller-filter-tab ${statusFilter === st ? 'is-active' : ''}`}
                onClick={() => {
                  setStatusFilter(st)
                  setCurrentPage(1)
                }}
              >
                {st}
              </button>
            ))}
          </div>
        </div>

        {/* Refunds Table */}
        {isLoading ? (
          <div className="seller-loading-state">
            <div className="seller-spinner" />
            <p>Loading refund requests...</p>
          </div>
        ) : error ? (
          <div className="seller-empty-state">
            <p style={{ color: 'var(--status-danger-text, #EF4444)' }}>{error}</p>
          </div>
        ) : filteredRefunds.length === 0 ? (
          <div className="seller-empty-state">
            <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#8D9088" strokeWidth="1.5">
              <line x1="12" x2="12" y1="2" y2="22" />
              <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
            </svg>
            <h3>No refund claims</h3>
            <p>
              {refunds.length === 0
                ? 'No customer refund requests have been submitted.'
                : 'No refund claims match the selected status filter.'}
            </p>
          </div>
        ) : (
          <>
            <div className="seller-table-container">
            <table className="seller-table">
              <thead>
                <tr>
                  <th>Refund ID</th>
                  <th>Order &amp; Product</th>
                  <th>Refund Amount</th>
                  <th>Customer Reason</th>
                  <th>Status</th>
                  <th>Notes</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {pagedRefunds.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <div style={{ fontWeight: 700, color: 'var(--text-primary)' }}>Refund {item.id}</div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                        {item.created_at ? formatDate(item.created_at) : '—'}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{item.product_name}</div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                        Order {item.order_id} &bull; Customer: {item.customer_name}
                      </div>
                    </td>
                    <td style={{ fontWeight: 800, color: 'var(--status-warning-text, #FBBF24)', fontSize: '0.92rem' }}>
                      {formatPrice(item.amount)}
                    </td>
                    <td style={{ maxWidth: '220px' }}>
                      <span style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>{item.reason}</span>
                    </td>
                    <td>
                      <span
                        className={`status-pill ${
                          item.status === 'PROCESSED'
                            ? 'success'
                            : item.status === 'APPROVED'
                            ? 'info'
                            : item.status === 'REJECTED'
                            ? 'danger'
                            : 'warning'
                        }`}
                      >
                        {item.status}
                      </span>
                    </td>
                    <td style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                      {item.notes || '—'}
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      {item.status === 'REQUESTED' ? (
                        <button
                          type="button"
                          className="seller-btn-primary seller-btn-sm"
                          onClick={() => handleOpenReview(item)}
                        >
                          Review Refund
                        </button>
                      ) : item.status === 'APPROVED' ? (
                        <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                          Awaiting payment provider confirmation
                        </span>
                      ) : (
                        <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Finalized</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {totalCount > 0 && (
            <SellerPagination
              currentPage={currentPage}
              totalCount={totalCount}
              pageSize={pageSize}
              onPageChange={(page) => setCurrentPage(page)}
              itemLabel="refund claims"
            />
          )}
          </>
        )}
      </div>

      {/* Review Refund Modal */}
      {reviewingItem && (
        <div className="seller-modal-overlay">
          <div className="seller-modal-dialog">
            <div className="seller-modal-header">
              <h3 className="seller-modal-title">Refund Decision: Claim {reviewingItem.id}</h3>
              <button
                type="button"
                className="seller-modal-close"
                onClick={() => setReviewingItem(null)}
              >
                &times;
              </button>
            </div>

            <form onSubmit={handleSubmitReview}>
              <div className="seller-modal-body">
                {modalError && (
                  <div style={{ padding: '0.6rem 0.8rem', backgroundColor: 'var(--status-danger-bg, rgba(239, 68, 68, 0.15))', color: 'var(--status-danger-text, #F87171)', borderRadius: '6px', fontSize: '0.8rem' }}>
                    {modalError}
                  </div>
                )}

                <div style={{ padding: '0.85rem', backgroundColor: 'var(--bg-muted)', borderRadius: '8px', border: '1px solid var(--border-subtle)' }}>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Claim Details</div>
                  <div style={{ fontWeight: 700, color: 'var(--text-primary)', marginTop: '0.2rem' }}>
                    Order {reviewingItem.order_id} &bull; {reviewingItem.product_name}
                  </div>
                  <div style={{ fontSize: '1.1rem', fontWeight: 800, color: 'var(--color-primary-dark)', marginTop: '0.3rem' }}>
                    Claim Amount: {formatPrice(reviewingItem.amount)}
                  </div>
                  <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
                    Customer Reason: &ldquo;{reviewingItem.reason}&rdquo;
                  </div>
                </div>

                <div className="seller-form-group">
                  <label htmlFor={statusSelectId} className="seller-form-label">Merchant Recommendation *</label>
                  <select
                    id={statusSelectId}
                    className="seller-form-select"
                    value={targetStatus}
                    onChange={(e) => setTargetStatus(e.target.value as 'APPROVED' | 'REJECTED')}
                  >
                    <option value="APPROVED">Recommend Approval (Awaiting Admin Transfer)</option>
                    <option value="REJECTED">Recommend Rejection</option>
                  </select>
                </div>

                <div className="seller-form-group">
                  <label htmlFor={notesTextareaId} className="seller-form-label">Internal &amp; Audit Notes</label>
                  <textarea
                    id={notesTextareaId}
                    className="seller-form-textarea"
                    placeholder="Enter approval details or reason for decline..."
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                  />
                </div>

                <p style={{ fontSize: '0.74rem', color: 'var(--text-muted)', lineHeight: 1.4 }}>
                  Approval records a decision only. A payment gateway must confirm settlement before the refund can be marked processed.
                </p>
              </div>

              <div className="seller-modal-footer">
                <button
                  type="button"
                  className="seller-btn-secondary"
                  onClick={() => setReviewingItem(null)}
                  disabled={isSubmitting}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="seller-btn-primary"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? 'Saving...' : 'Update Refund'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
