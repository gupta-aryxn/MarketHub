import { useState, useId, useEffect, useMemo } from 'react'
import { API_BASE_URL } from '../../../../shared/constants/auth'
import { authorizedFetch, getToken, handleSessionExpired } from '../../../../shared/services/authService'
import type {
  SellerReturnItem,
  ReturnReviewPayload,
  PickupSchedulePayload,
  PickupStatusPayload,
  ReturnInspectionPayload,
  ReplacementDispatchPayload,
} from '../../types'
import { formatPrice } from '../../../../shared/utils/currency'
import { formatDate } from '../../../../shared/utils/date'
import { SellerNotification } from '../notifications/SellerNotification'
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification'

const nextPickupStatus: Record<string, PickupStatusPayload['status']> = {
  SCHEDULED: 'ASSIGNED',
  ASSIGNED: 'PICKED_UP',
  PICKED_UP: 'IN_TRANSIT',
  IN_TRANSIT: 'DELIVERED_TO_SELLER',
}

function ReturnEvidenceLink({ url }: { url: string }) {
  const [objectUrl, setObjectUrl] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const token = getToken()
  const filename = url.substring(url.lastIndexOf('/') + 1)

  useEffect(() => {
    if (!token || !filename) return

    let active = true
    let createdUrl: string | null = null
    authorizedFetch(`${API_BASE_URL}/api/orders/returns/evidence/${encodeURIComponent(filename)}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (response.status === 401) handleSessionExpired()
        if (!response.ok) throw new Error('Evidence could not be loaded.')
        return response.blob()
      })
      .then((blob) => {
        if (!active) return
        createdUrl = URL.createObjectURL(blob)
        setObjectUrl(createdUrl)
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : 'Evidence could not be loaded.')
      })

    return () => {
      active = false
      if (createdUrl) URL.revokeObjectURL(createdUrl)
    }
  }, [url, filename, token])

  if (!token || !filename) return <span>Evidence unavailable</span>
  if (error) return <span title={error}>Evidence unavailable</span>
  if (!objectUrl) return <span>Loading evidence…</span>
  return <a href={objectUrl} target="_blank" rel="noreferrer">View evidence</a>
}

interface SellerReturnsTabProps {
  returns: SellerReturnItem[]
  totalReturns?: number
  isLoading: boolean
  error: string | null
  targetFilter?: string | null
  onReviewReturn: (returnId: number, payload: ReturnReviewPayload) => Promise<void>
  onSchedulePickup: (returnId: number, payload: PickupSchedulePayload) => Promise<void>
  onUpdatePickup: (returnId: number, payload: PickupStatusPayload) => Promise<void>
  onInspectReturn: (returnId: number, payload: ReturnInspectionPayload) => Promise<void>
  onDispatchReplacement: (returnId: number, payload: ReplacementDispatchPayload) => Promise<void>
  onReturnsQuery?: (page: number, status: string, requestType?: string) => Promise<void>
}

export function SellerReturnsTab({
  returns,
  totalReturns,
  isLoading,
  error,
  targetFilter: initialTargetFilter,
  onReviewReturn,
  onSchedulePickup,
  onUpdatePickup,
  onInspectReturn,
  onDispatchReplacement,
  onReturnsQuery,
}: SellerReturnsTabProps) {
  const [statusFilter, setStatusFilter] = useState<string>(initialTargetFilter || 'ALL')
  const [currentPage, setCurrentPage] = useState(1)
  const [prevTargetFilter, setPrevTargetFilter] = useState<string | null>(initialTargetFilter || null)

  // Sync with incoming target filter during render
  const normalizedTargetFilter = initialTargetFilter || null
  if (normalizedTargetFilter !== prevTargetFilter) {
    setPrevTargetFilter(normalizedTargetFilter)
    setStatusFilter(normalizedTargetFilter || 'ALL')
    setCurrentPage(1)
  }
  const pageSize = 10
  const [reviewingItem, setReviewingItem] = useState<SellerReturnItem | null>(null)
  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3000)

  useEffect(() => {
    if (!onReturnsQuery) return
    void onReturnsQuery(currentPage, statusFilter)
  }, [currentPage, statusFilter, onReturnsQuery])

  // Review form states
  const [decision, setDecision] = useState<'ACCEPTED' | 'REJECTED'>('ACCEPTED')
  const [sellerNotes, setSellerNotes] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [modalError, setModalError] = useState<string | null>(null)
  const [schedulingItem, setSchedulingItem] = useState<SellerReturnItem | null>(null)
  const [inspectionItem, setInspectionItem] = useState<SellerReturnItem | null>(null)
  const [dispatchItem, setDispatchItem] = useState<SellerReturnItem | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionSuccess, setActionSuccess] = useState<{ returnId: number; message: string } | null>(null)
  const [actionBusy, setActionBusy] = useState(false)
  const [inspectionNotes, setInspectionNotes] = useState('')

  // Accessible unique IDs for form elements
  const notesTextareaId = useId()
  const pickupDateId = useId()

  // Escape key handler for all returns modals
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isSubmitting && !actionBusy) {
        if (reviewingItem) setReviewingItem(null)
        else if (schedulingItem) setSchedulingItem(null)
        else if (inspectionItem) setInspectionItem(null)
        else if (dispatchItem) setDispatchItem(null)
      }
    }
    if (reviewingItem || schedulingItem || inspectionItem || dispatchItem) {
      window.addEventListener('keydown', handleKeyDown)
    }
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [reviewingItem, schedulingItem, inspectionItem, dispatchItem, isSubmitting, actionBusy])

  const handleOpenReview = (item: SellerReturnItem) => {
    setReviewingItem(item)
    setDecision('ACCEPTED')
    setSellerNotes('')
    setModalError(null)
  }

  const handleSubmitReview = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!reviewingItem) return
    if (decision === 'REJECTED' && !sellerNotes.trim()) {
      setModalError('A note is required when rejecting a request.')
      return
    }
    setModalError(null)
    setIsSubmitting(true)

    try {
      await onReviewReturn(reviewingItem.id, {
        status: decision,
        seller_notes: sellerNotes.trim() || undefined,
      })
      showSuccess(`Return ${reviewingItem.id} marked as ${decision}.`)
      setReviewingItem(null)
      if (onReturnsQuery) {
        await onReturnsQuery(currentPage, statusFilter)
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to submit return review.'
      setModalError(msg)
      showError(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleSchedulePickup = async (event: React.FormEvent<HTMLFormElement>) => {
      event.preventDefault()
      if (!schedulingItem) return
      const form = new FormData(event.currentTarget)
      setActionBusy(true)
      setActionError(null)
      setActionSuccess(null)
      try {
        await onSchedulePickup(schedulingItem.id, {
          scheduled_at: new Date(String(form.get('scheduled_at'))).toISOString(),
          pickup_name: String(form.get('pickup_name') || ''),
          pickup_phone: String(form.get('pickup_phone') || ''),
          pickup_address: String(form.get('pickup_address') || ''),
          pickup_city: String(form.get('pickup_city') || ''),
          pickup_state: String(form.get('pickup_state') || ''),
          pickup_pincode: String(form.get('pickup_pincode') || ''),
          courier_name: String(form.get('courier_name') || '') || undefined,
          tracking_number: String(form.get('tracking_number') || '') || undefined,
          tracking_url: String(form.get('tracking_url') || '') || undefined,
        })
        showSuccess('Pickup scheduled successfully.')
        setSchedulingItem(null)
        setActionSuccess({ returnId: schedulingItem.id, message: 'Pickup scheduled successfully.' })
        if (onReturnsQuery) {
          await onReturnsQuery(currentPage, statusFilter)
        }
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Could not schedule pickup.')
      } finally {
        setActionBusy(false)
      }
    }

  const handlePickupTransition = async (item: SellerReturnItem, status: PickupStatusPayload['status']) => {
      const failureReason = status === 'FAILED' ? window.prompt('Why did the pickup fail?') : undefined
      if (status === 'FAILED' && !failureReason?.trim()) return
      setActionBusy(true)
      setActionError(null)
      try {
        await onUpdatePickup(item.id, {
          status,
          failure_reason: failureReason?.trim(),
        })
        showSuccess(`Pickup updated to ${status}.`)
        if (onReturnsQuery) {
          await onReturnsQuery(currentPage, statusFilter)
        }
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Could not update pickup status.')
      } finally {
        setActionBusy(false)
      }
    }

  const handleInspection = async (passed: boolean) => {
      if (!inspectionItem) return
      if (inspectionNotes.trim().length < 3) {
        setActionError('Add inspection notes before submitting the result.')
        return
      }
      setActionBusy(true)
      setActionError(null)
      try {
        await onInspectReturn(inspectionItem.id, { passed, notes: inspectionNotes.trim() })
        showSuccess(passed ? 'Return inspection passed and approved.' : 'Return inspection marked as failed.')
        setInspectionItem(null)
        setInspectionNotes('')
        if (onReturnsQuery) {
          await onReturnsQuery(currentPage, statusFilter)
        }
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Could not record inspection.')
      } finally {
        setActionBusy(false)
      }
    }

  const handleReplacementDispatch = async (event: React.FormEvent<HTMLFormElement>) => {
      event.preventDefault()
      if (!dispatchItem) return
      const form = new FormData(event.currentTarget)
      setActionBusy(true)
      setActionError(null)
      try {
        await onDispatchReplacement(dispatchItem.id, {
          carrier_name: String(form.get('carrier_name') || ''),
          tracking_number: String(form.get('tracking_number') || ''),
          tracking_url: String(form.get('tracking_url') || '') || undefined,
        })
        showSuccess('Replacement shipment dispatched successfully.')
        setDispatchItem(null)
        if (onReturnsQuery) {
          await onReturnsQuery(currentPage, statusFilter)
        }
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Could not record replacement shipment.')
      } finally {
        setActionBusy(false)
    }
  }

  const filteredReturns = useMemo(() => {
    if (onReturnsQuery) return returns
    return returns.filter((r) => {
      if (statusFilter !== 'ALL' && r.status !== statusFilter) return false
      return true
    })
  }, [returns, statusFilter, onReturnsQuery])

  const isServerPaged = Boolean(onReturnsQuery)
  const totalRecords = isServerPaged ? (totalReturns ?? returns.length) : filteredReturns.length
  const totalPages = Math.ceil(totalRecords / pageSize) || 1
  const displayedReturns = useMemo(() => {
    if (isServerPaged) return returns
    const startIndex = (currentPage - 1) * pageSize
    return filteredReturns.slice(startIndex, startIndex + pageSize)
  }, [isServerPaged, returns, filteredReturns, currentPage, pageSize])

  return (
    <div className="seller-returns">
      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />
      <div className="seller-card">
        {/* Filter Bar */}
        <div className="seller-filter-bar">
          <div className="seller-card-title">
            Product Returns ({totalRecords})
          </div>

          <div className="seller-filter-tabs">
            {['ALL', 'PENDING', 'ACCEPTED', 'PICKUP_IN_PROGRESS', 'RECEIVED', 'INSPECTION', 'APPROVED', 'REJECTED'].map((st) => (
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

        {/* Returns Table */}
        {isLoading ? (
          <div className="seller-loading-state">
            <div className="seller-spinner" />
            <p>Loading return requests...</p>
          </div>
        ) : error ? (
          <div className="seller-empty-state">
            <p style={{ color: 'var(--status-danger-text, #EF4444)' }}>{error}</p>
          </div>
        ) : displayedReturns.length === 0 ? (
          <div className="seller-empty-state">
            <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#8D9088" strokeWidth="1.5">
              <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
              <path d="M3 3v5h5" />
            </svg>
            <h3>No return requests</h3>
            <p>
              {totalRecords === 0 && statusFilter === 'ALL'
                ? 'No return requests have been submitted for your products.'
                : 'No return requests match the selected status.'}
            </p>
          </div>
        ) : (
          <>
            <div className="seller-table-container">
            <table className="seller-table">
              <thead>
                <tr>
                  <th>Return ID</th>
                  <th>Order &amp; Product</th>
                  <th>Quantity</th>
                  <th>Customer Reason</th>
                  <th>Status</th>
                  <th>Merchant Notes</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {displayedReturns.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <div style={{ fontWeight: 700, color: 'var(--text-primary)' }}>Return {item.id}</div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                        {item.created_at ? formatDate(item.created_at) : '—'}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{item.product_name}</div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                        Order {item.order_id} &bull; Customer: {item.customer_name}
                      </div>
                      <div style={{ fontSize: '0.72rem', color: 'var(--status-success-text, #059669)', fontWeight: 600 }}>
                        {item.request_type || 'RETURN'}
                        {item.price_difference_amount !== null && item.price_difference_amount !== undefined
                          ? ` · Price difference ${item.price_difference_amount > 0 ? '+' : ''}${formatPrice(item.price_difference_amount)}`
                          : ''}
                      </div>
                    </td>
                    <td style={{ fontWeight: 700 }}>{item.quantity} unit(s)</td>
                    <td style={{ maxWidth: '240px' }}>
                      <span style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>{item.reason}</span>
                    </td>
                    <td>
                      <span
                        className={`status-pill ${
                          item.status === 'ACCEPTED'
                            ? 'success'
                            : item.status === 'REJECTED'
                            ? 'danger'
                              : item.status === 'APPROVED' || item.status === 'COMPLETED'
                            ? 'info'
                            : 'warning'
                        }`}
                      >
                        {item.status}
                      </span>
                    </td>
                    <td style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                      {item.seller_notes || '—'}
                    </td>
                    <td style={{ textAlign: 'right', minWidth: '220px' }}>
                      {item.evidence_urls?.map((url) => (
                        <div key={url} style={{ display: 'block', fontSize: '0.72rem' }}>
                          <ReturnEvidenceLink url={url} />
                        </div>
                      ))}
                      {item.status === 'PENDING' && (
                        <button
                          type="button"
                          className="seller-btn-primary seller-btn-sm"
                          onClick={() => handleOpenReview(item)}
                        >
                          Review Request
                        </button>
                      )}
                      {(item.status === 'ACCEPTED' || item.pickup_status === 'FAILED') && (
                        <button
                          type="button"
                          className="seller-btn-primary seller-btn-sm"
                          onClick={() => {
                            setActionError(null)
                            setActionSuccess(null)
                            setSchedulingItem(item)
                          }}
                        >
                          {item.pickup_status === 'FAILED' ? 'Reschedule pickup' : 'Schedule pickup'}
                        </button>
                      )}
                      {item.pickup_status && nextPickupStatus[item.pickup_status] && (
                        <button
                          type="button"
                          className="seller-btn-secondary seller-btn-sm"
                          disabled={actionBusy}
                          onClick={() => handlePickupTransition(item, nextPickupStatus[item.pickup_status!])}
                        >
                          Mark {nextPickupStatus[item.pickup_status].replaceAll('_', ' ')}
                        </button>
                      )}
                      {['SCHEDULED', 'ASSIGNED'].includes(item.pickup_status || '') && (
                        <>
                          <button
                            type="button"
                            className="seller-btn-secondary seller-btn-sm"
                            disabled={actionBusy}
                            onClick={() => handlePickupTransition(item, 'FAILED')}
                          >
                            Mark failed
                          </button>
                          <button
                            type="button"
                            className="seller-btn-secondary seller-btn-sm"
                            disabled={actionBusy}
                            onClick={() => handlePickupTransition(item, 'CANCELLED')}
                          >
                            Cancel pickup
                          </button>
                        </>
                      )}
                      {item.pickup_status === 'DELIVERED_TO_SELLER' && item.inspection_passed == null && (
                        <button
                          type="button"
                          className="seller-btn-primary seller-btn-sm"
                          onClick={() => {
                            setInspectionItem(item)
                            setInspectionNotes('')
                            setActionError(null)
                          }}
                        >
                          Inspect item
                        </button>
                      )}
                      {(item.request_type === 'EXCHANGE' || item.request_type === 'REPLACEMENT') &&
                        item.status === 'APPROVED' &&
                        !item.replacement_dispatched_at && (
                          <button
                            type="button"
                            className="seller-btn-primary seller-btn-sm"
                            onClick={() => {
                              setDispatchItem(item)
                              setActionError(null)
                            }}
                          >
                            Dispatch replacement
                          </button>
                        )}
                      {item.pickup?.tracking_number && (
                        <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>
                          Pickup: {item.pickup.courier_name || 'Manual courier'} · {item.pickup.tracking_number}
                        </div>
                      )}
                      {item.replacement_tracking_number && (
                        <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>
                          Replacement tracking: {item.replacement_tracking_number}
                        </div>
                      )}
                      {schedulingItem?.id === item.id && (
                        <form onSubmit={handleSchedulePickup} style={{ textAlign: 'left', marginTop: '0.5rem' }}>
                          <input id={pickupDateId} name="scheduled_at" type="datetime-local" required className="seller-form-input" />
                          {([
                            ['pickup_name', 'Contact name', item.pickup?.pickup_name],
                            ['pickup_phone', 'Contact phone', item.pickup?.pickup_phone],
                            ['pickup_address', 'Pickup address', item.pickup?.pickup_address],
                            ['pickup_city', 'City', item.pickup?.pickup_city],
                            ['pickup_state', 'State', item.pickup?.pickup_state],
                            ['pickup_pincode', 'Pincode', item.pickup?.pickup_pincode],
                            ['courier_name', 'Courier (optional)', item.pickup?.courier_name],
                            ['tracking_number', 'Tracking number (optional)', item.pickup?.tracking_number],
                            ['tracking_url', 'Tracking URL (optional)', item.pickup?.tracking_url],
                          ] as const).map(([name, label, value]) => (
                            <input
                              key={name}
                              name={name}
                              aria-label={label}
                              placeholder={label}
                              defaultValue={value || ''}
                              required={name.startsWith('pickup_')}
                              className="seller-form-input"
                              style={{ width: '100%', marginTop: '0.25rem' }}
                            />
                          ))}
                          <button type="submit" className="seller-btn-primary seller-btn-sm" disabled={actionBusy}>
                            {actionBusy ? 'Saving…' : 'Save pickup'}
                          </button>
                          <button type="button" className="seller-btn-secondary seller-btn-sm" onClick={() => setSchedulingItem(null)}>
                            Cancel
                          </button>
                        </form>
                      )}
                      {inspectionItem?.id === item.id && (
                        <div style={{ textAlign: 'left', marginTop: '0.5rem' }}>
                          <textarea
                            value={inspectionNotes}
                            onChange={(event) => setInspectionNotes(event.target.value)}
                            placeholder="Inspection notes"
                            className="seller-form-textarea"
                            required
                          />
                          <button type="button" className="seller-btn-primary seller-btn-sm" disabled={actionBusy} onClick={() => handleInspection(true)}>
                            Pass &amp; approve
                          </button>
                          <button type="button" className="seller-btn-secondary seller-btn-sm" disabled={actionBusy} onClick={() => handleInspection(false)}>
                            Fail inspection
                          </button>
                        </div>
                      )}
                      {dispatchItem?.id === item.id && (
                        <form onSubmit={handleReplacementDispatch} style={{ textAlign: 'left', marginTop: '0.5rem' }}>
                          <input name="carrier_name" placeholder="Carrier" required className="seller-form-input" />
                          <input name="tracking_number" placeholder="Tracking number" required className="seller-form-input" />
                          <input name="tracking_url" placeholder="Tracking URL (optional)" className="seller-form-input" />
                          <button type="submit" className="seller-btn-primary seller-btn-sm" disabled={actionBusy}>Record dispatch</button>
                          <button type="button" className="seller-btn-secondary seller-btn-sm" onClick={() => setDispatchItem(null)}>Cancel</button>
                        </form>
                      )}
                      {actionError && (schedulingItem?.id === item.id || inspectionItem?.id === item.id || dispatchItem?.id === item.id) && (
                        <div role="alert" style={{ color: 'var(--status-danger-text, #EF4444)', fontSize: '0.72rem' }}>{actionError}</div>
                      )}
                      {actionSuccess?.returnId === item.id && (
                        <div role="status" style={{ color: 'var(--status-success-text, #059669)', fontSize: '0.72rem', fontWeight: 500 }}>
                          {actionSuccess.message}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {totalPages > 1 && (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '1rem',
                marginTop: '1.25rem',
                paddingTop: '1rem',
                borderTop: '1px solid var(--border-subtle, rgba(0,0,0,0.08))',
              }}
            >
              <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                Showing {(currentPage - 1) * pageSize + (totalRecords > 0 ? 1 : 0)} to{' '}
                {Math.min(currentPage * pageSize, totalRecords)} of {totalRecords} return requests
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                <button
                  type="button"
                  className="seller-btn-secondary"
                  disabled={currentPage <= 1 || isLoading}
                  onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  style={{ padding: '0.35rem 0.75rem', fontSize: '0.78rem' }}
                >
                  Previous
                </button>
                <span style={{ fontSize: '0.82rem', fontWeight: 600, padding: '0 0.4rem' }}>
                  Page {currentPage} of {totalPages}
                </span>
                <button
                  type="button"
                  className="seller-btn-secondary"
                  disabled={currentPage >= totalPages || isLoading}
                  onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                  style={{ padding: '0.35rem 0.75rem', fontSize: '0.78rem' }}
                >
                  Next
                </button>
              </div>
            </div>
          )}
          </>
        )}
      </div>

      {/* Review Modal */}
      {reviewingItem && (
        <div className="seller-modal-overlay">
          <div className="seller-modal-dialog">
            <div className="seller-modal-header">
              <h3 className="seller-modal-title">Review {reviewingItem.request_type || 'Return'} {reviewingItem.id}</h3>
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
                  <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Item requested for {reviewingItem.request_type?.toLowerCase() || 'return'}</div>
                  <div style={{ fontWeight: 700, color: 'var(--text-primary)', marginTop: '0.2rem' }}>
                    {reviewingItem.product_name} &bull; Qty: {reviewingItem.quantity}
                  </div>
                  <div style={{ fontSize: '0.8rem', color: '#FBBF24', marginTop: '0.4rem' }}>
                    Reason: &ldquo;{reviewingItem.reason}&rdquo;
                  </div>
                </div>

                {/* Decision Toggle */}
                <div className="seller-form-group">
                  <span className="seller-form-label">Return Decision</span>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
                    <button
                      type="button"
                      className={`seller-filter-tab ${decision === 'ACCEPTED' ? 'is-active' : ''}`}
                      onClick={() => setDecision('ACCEPTED')}
                      style={{ padding: '0.6rem', textAlign: 'center' }}
                    >
                      &check; Accept Return
                    </button>
                    <button
                      type="button"
                      className={`seller-filter-tab ${decision === 'REJECTED' ? 'is-active' : ''}`}
                      onClick={() => setDecision('REJECTED')}
                      style={{ padding: '0.6rem', textAlign: 'center' }}
                    >
                      &times; Decline Return
                    </button>
                  </div>
                </div>

                <div className="seller-form-group">
                  <label htmlFor={notesTextareaId} className="seller-form-label">Merchant Response / Return Instructions</label>
                  <textarea
                    id={notesTextareaId}
                    className="seller-form-textarea"
                    placeholder="Provide instructions for return shipping or explain reason for decline..."
                    value={sellerNotes}
                    onChange={(e) => setSellerNotes(e.target.value)}
                  />
                </div>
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
                  {isSubmitting ? 'Submitting...' : 'Confirm Decision'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
