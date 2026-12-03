import React, { useState, useEffect, useCallback } from 'react'
import type { SellerOfferItem } from '../../seller/types'
import type { AdminOfferReviewPayload } from '../types'
import {
  getAdminOffers,
  getAdminOfferDetail,
  reviewAdminOffer,
  pauseAdminOffer,
  resumeAdminOffer,
  endAdminOffer,
} from '../services/adminService'

export function AdminOffersTab() {
  const [offers, setOffers] = useState<SellerOfferItem[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [statusFilter, setStatusFilter] = useState<string>('ALL')
  const [searchTerm, setSearchTerm] = useState<string>('')
  const [page, setPage] = useState<number>(1)
  const [totalCount, setTotalCount] = useState<number>(0)
  const pageSize = 10

  // Reject Modal State
  const [rejectModalOffer, setRejectModalOffer] = useState<SellerOfferItem | null>(null)
  const [rejectionReason, setRejectionReason] = useState('')

  // Pause Modal State
  const [pauseModalOffer, setPauseModalOffer] = useState<SellerOfferItem | null>(null)
  const [pauseReason, setPauseReason] = useState('')

  // End Modal State
  const [endModalOffer, setEndModalOffer] = useState<SellerOfferItem | null>(null)
  const [endReason, setEndReason] = useState('')

  const [isSubmitting, setIsSubmitting] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  // Details Modal State
  const [detailsOffer, setDetailsOffer] = useState<SellerOfferItem | null>(null)
  const [isLoadingDetails, setIsLoadingDetails] = useState(false)

  const loadOffers = useCallback(async () => {
    try {
      setIsLoading(true)
      setError(null)
      const res = await getAdminOffers(
        statusFilter === 'ALL' ? undefined : statusFilter,
        undefined,
        searchTerm,
        pageSize,
        (page - 1) * pageSize
      )
      setOffers(res.items || [])
      setTotalCount(res.total || 0)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load promotional offers.')
    } finally {
      setIsLoading(false)
    }
  }, [statusFilter, searchTerm, page, pageSize])

  useEffect(() => {
    let active = true
    getAdminOffers(
      statusFilter === 'ALL' ? undefined : statusFilter,
      undefined,
      searchTerm,
      pageSize,
      (page - 1) * pageSize
    )
      .then((res) => {
        if (active) {
          setOffers(res.items || [])
          setTotalCount(res.total || 0)
          setIsLoading(false)
          setError(null)
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : 'Failed to load promotional offers.')
          setIsLoading(false)
        }
      })
    return () => {
      active = false
    }
  }, [statusFilter, searchTerm, page, pageSize])

  const handleOpenDetails = async (off: SellerOfferItem) => {
    try {
      setIsLoadingDetails(true)
      setDetailsOffer(off) // Show initial data immediately
      const full = await getAdminOfferDetail(off.id)
      setDetailsOffer(full)
    } catch {
      // Keep initial data if detailed fetch fails
    } finally {
      setIsLoadingDetails(false)
    }
  }

  const handleApprove = async (off: SellerOfferItem) => {
    if (!window.confirm(`Approve promotional offer #${off.id} for "${off.product_name}" at ₹${off.offer_price.toFixed(2)}?`)) {
      return
    }
    try {
      setIsSubmitting(true)
      const payload: AdminOfferReviewPayload = { action: 'APPROVE' }
      const updated = await reviewAdminOffer(off.id, payload)
      if (detailsOffer?.id === off.id) {
        setDetailsOffer(updated)
      }
      void loadOffers()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to approve offer.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleOpenRejectModal = (off: SellerOfferItem) => {
    setRejectModalOffer(off)
    setRejectionReason('')
    setActionError(null)
  }

  const handleConfirmReject = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!rejectModalOffer) return

    const reason = rejectionReason.trim()
    if (!reason || reason.length < 3) {
      setActionError('A clear explanation reason of at least 3 characters is mandatory.')
      return
    }

    try {
      setIsSubmitting(true)
      const payload: AdminOfferReviewPayload = {
        action: 'REJECT',
        rejection_reason: reason,
      }
      const updated = await reviewAdminOffer(rejectModalOffer.id, payload)
      if (detailsOffer?.id === rejectModalOffer.id) {
        setDetailsOffer(updated)
      }
      setRejectModalOffer(null)
      void loadOffers()
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : 'Failed to reject offer.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleOpenPauseModal = (off: SellerOfferItem) => {
    setPauseModalOffer(off)
    setPauseReason('')
    setActionError(null)
  }

  const handleConfirmPause = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!pauseModalOffer) return

    const reason = pauseReason.trim()
    if (!reason || reason.length < 3) {
      setActionError('A mandatory explanation reason of at least 3 characters is required to pause this deal.')
      return
    }

    try {
      setIsSubmitting(true)
      const updated = await pauseAdminOffer(pauseModalOffer.id, reason)
      if (detailsOffer?.id === pauseModalOffer.id) {
        setDetailsOffer(updated)
      }
      setPauseModalOffer(null)
      void loadOffers()
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : 'Failed to pause deal.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleResume = async (off: SellerOfferItem) => {
    if (!window.confirm(`Resume promotional deal #${off.id} for "${off.product_name}"? Promotional pricing will be restored.`)) {
      return
    }
    try {
      setIsSubmitting(true)
      const updated = await resumeAdminOffer(off.id)
      if (detailsOffer?.id === off.id) {
        setDetailsOffer(updated)
      }
      void loadOffers()
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to resume deal.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleOpenEndModal = (off: SellerOfferItem) => {
    setEndModalOffer(off)
    setEndReason('')
    setActionError(null)
  }

  const handleConfirmEnd = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!endModalOffer) return

    const reason = endReason.trim()
    if (!reason || reason.length < 3) {
      setActionError('A mandatory explanation reason of at least 3 characters is required to terminate this deal.')
      return
    }

    try {
      setIsSubmitting(true)
      const updated = await endAdminOffer(endModalOffer.id, reason)
      if (detailsOffer?.id === endModalOffer.id) {
        setDetailsOffer(updated)
      }
      setEndModalOffer(null)
      void loadOffers()
    } catch (err: unknown) {
      setActionError(err instanceof Error ? err.message : 'Failed to end deal.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const getStatusBadgeClass = (status: string) => {
    switch (status) {
      case 'ACTIVE':
        return 'seller-badge-active'
      case 'SCHEDULED':
      case 'APPROVED':
        return 'seller-badge-approved'
      case 'PENDING':
        return 'seller-badge-pending'
      case 'DRAFT':
        return 'seller-badge-draft'
      case 'PAUSED':
        return 'seller-badge-paused'
      case 'ENDED':
        return 'seller-badge-rejected'
      case 'REJECTED':
        return 'seller-badge-rejected'
      case 'EXPIRED':
        return 'seller-badge-expired'
      default:
        return 'seller-badge-neutral'
    }
  }

  return (
    <div className="admin-tab-content">
      <div className="admin-tab-header" style={{ marginBottom: '1.25rem' }}>
        <h2 className="admin-tab-title" style={{ fontSize: '1.35rem', fontWeight: 600 }}>Promotional Deals Monitoring &amp; Management</h2>
        <p className="admin-tab-subtitle" style={{ fontSize: '0.88rem', color: '#718096' }}>
          Inspect complete deal details across all merchants. Active and scheduled deals are published automatically by sellers.
          Admin can pause or terminate deals with mandatory reason and audit logging.
        </p>
      </div>

      {/* Filter and Search Bar */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.75rem', marginBottom: '1.25rem' }}>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          {['ALL', 'PENDING', 'ACTIVE', 'SCHEDULED', 'PAUSED', 'ENDED', 'EXPIRED', 'DRAFT'].map((st) => (
            <button
              key={st}
              type="button"
              className={`admin-filter-pill ${statusFilter === st ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(st)
                setPage(1)
              }}
              style={{
                padding: '0.4rem 0.85rem',
                fontSize: '0.82rem',
                borderRadius: '20px',
                border: '1px solid var(--admin-border-subtle, #CBD5E0)',
                background: statusFilter === st ? 'var(--admin-primary, #3182CE)' : 'var(--admin-surface-bg, transparent)',
                color: statusFilter === st ? '#FFFFFF' : 'var(--admin-text-primary, inherit)',
                cursor: 'pointer',
              }}
            >
              {st}
            </button>
          ))}
        </div>

        <div style={{ position: 'relative', minWidth: '260px' }}>
          <input
            type="text"
            className="admin-search-input"
            placeholder="Search by title, product, merchant..."
            value={searchTerm}
            onChange={(e) => {
              setSearchTerm(e.target.value)
              setPage(1)
            }}
            style={{
              width: '100%',
              padding: '0.45rem 0.75rem',
              borderRadius: '6px',
              border: '1px solid var(--admin-border-subtle, #CBD5E0)',
              background: 'var(--admin-surface-bg, #FFFFFF)',
              color: 'var(--admin-text-primary, inherit)',
            }}
          />
        </div>
      </div>

      {error && (
        <div style={{ padding: '1rem', background: '#FFF5F5', border: '1px solid #FEB2B2', color: '#C53030', borderRadius: '8px', marginBottom: '1rem' }}>
          {error}
        </div>
      )}

      {/* Offers Table */}
      {isLoading ? (
        <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--admin-text-muted, #718096)' }}>Loading promotional offers for moderation...</div>
      ) : offers.length === 0 ? (
        <div style={{ padding: '3rem', textAlign: 'center', background: 'var(--admin-surface-bg, #FFFFFF)', border: '1px dashed var(--admin-border-subtle, #CBD5E0)', borderRadius: '12px', color: 'var(--admin-text-muted, #718096)' }}>
          <p style={{ fontSize: '1rem', fontWeight: 500, marginBottom: '0.25rem' }}>No offers matching &quot;{statusFilter}&quot;.</p>
          <p style={{ fontSize: '0.85rem' }}>Promotional offers and deals will appear here for review and management.</p>
        </div>
      ) : (
        <>
          <div className="admin-table-container" style={{ background: 'var(--admin-surface-bg, #FFFFFF)', borderRadius: '12px', border: '1px solid var(--admin-border-subtle, #E2E8F0)', overflow: 'hidden' }}>
            <table className="admin-table" style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '0.88rem' }}>
              <thead>
                <tr style={{ background: 'var(--admin-bg-subtle, #F8FAFC)', borderBottom: '1px solid var(--admin-border-subtle, #E2E8F0)' }}>
                  <th style={{ padding: '0.75rem 1rem' }}>Offer / Product</th>
                  <th style={{ padding: '0.75rem 1rem' }}>Merchant Shop</th>
                  <th style={{ padding: '0.75rem 1rem' }}>Original vs Offer Price</th>
                  <th style={{ padding: '0.75rem 1rem' }}>Stock</th>
                  <th style={{ padding: '0.75rem 1rem' }}>Validity Window</th>
                  <th style={{ padding: '0.75rem 1rem' }}>Status</th>
                  <th style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {offers.map((off) => (
                  <tr key={off.id} style={{ borderBottom: '1px solid var(--admin-border-subtle, #E2E8F0)' }}>
                    <td style={{ padding: '0.75rem 1rem' }}>
                      <div style={{ fontWeight: 600 }}>{off.product_name}</div>
                      {off.variant_title && (
                        <div style={{ fontSize: '0.78rem', color: 'var(--admin-text-secondary, #4A5568)' }}>
                          Variant: <span style={{ fontWeight: 500 }}>{off.variant_title}</span>
                        </div>
                      )}
                      <div style={{ fontSize: '0.74rem', color: 'var(--admin-text-muted, #A0AEC0)' }}>
                        Offer #{off.id} {off.title ? `• "${off.title}"` : ''}
                      </div>
                    </td>
                    <td style={{ padding: '0.75rem 1rem' }}>
                      <div style={{ fontWeight: 500 }}>{off.seller_shop_name || `Merchant #${off.seller_id}`}</div>
                      <div style={{ fontSize: '0.74rem', color: 'var(--admin-text-muted, #A0AEC0)' }}>{off.seller_name}</div>
                    </td>
                    <td style={{ padding: '0.75rem 1rem' }}>
                      <div style={{ display: 'flex', alignItems: 'baseline', gap: '0.5rem' }}>
                        <span style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--admin-primary, #2B6CB0)' }}>₹{off.offer_price.toFixed(2)}</span>
                        <span style={{ textDecoration: 'line-through', color: 'var(--admin-text-muted, #A0AEC0)', fontSize: '0.82rem' }}>
                          ₹{off.original_price.toFixed(2)}
                        </span>
                      </div>
                      <span style={{ display: 'inline-block', marginTop: '2px', padding: '1px 6px', fontSize: '0.72rem', background: 'rgba(59, 130, 246, 0.12)', color: 'var(--admin-primary, #2B6CB0)', borderRadius: '4px', fontWeight: 600 }}>
                        {off.discount_percentage}% OFF
                      </span>
                    </td>
                    <td style={{ padding: '0.75rem 1rem' }}>
                      {off.available_stock !== undefined && off.available_stock !== null ? (
                        <span style={{ fontSize: '0.82rem', fontWeight: 500, color: off.available_stock > 0 ? '#276749' : '#C53030' }}>
                          {off.available_stock} units
                        </span>
                      ) : (
                        <span style={{ fontSize: '0.78rem', color: 'var(--admin-text-muted, #A0AEC0)' }}>—</span>
                      )}
                    </td>
                    <td style={{ padding: '0.75rem 1rem', fontSize: '0.8rem', color: 'var(--admin-text-secondary, #4A5568)' }}>
                      <div>{new Date(off.start_date).toLocaleDateString()} &rarr; {new Date(off.end_date).toLocaleDateString()}</div>
                      <div style={{ fontSize: '0.74rem', color: '#A0AEC0' }}>
                        Submitted: {new Date(off.created_at).toLocaleDateString()}
                      </div>
                    </td>
                    <td style={{ padding: '0.75rem 1rem' }}>
                      <span className={`admin-status-badge ${getStatusBadgeClass(off.status)}`} style={{ padding: '3px 8px', borderRadius: '12px', fontSize: '0.75rem', fontWeight: 600 }}>
                        {off.status === 'ENDED' ? 'ENDED' : off.status}
                      </span>
                      {off.paused_by_admin && off.status === 'PAUSED' && (
                        <div style={{ marginTop: '2px', fontSize: '0.72rem', color: '#DD6B20', fontWeight: 600 }}>
                          (Admin Hold)
                        </div>
                      )}
                      {off.status === 'REJECTED' && off.rejection_reason && (
                        <div style={{ marginTop: '4px', fontSize: '0.74rem', color: '#E53E3E', maxWidth: '200px' }}>
                          Reason: {off.rejection_reason}
                        </div>
                      )}
                      {off.admin_action_reason && (off.status === 'ENDED' || off.status === 'PAUSED') && (
                        <div style={{ marginTop: '4px', fontSize: '0.74rem', color: '#C53030', maxWidth: '200px' }}>
                          Admin Note: {off.admin_action_reason}
                        </div>
                      )}
                    </td>
                    <td style={{ padding: '0.75rem 1rem', textAlign: 'right' }}>
                      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.4rem', flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          className="admin-btn-secondary"
                          onClick={() => handleOpenDetails(off)}
                          style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px' }}
                        >
                          Inspect
                        </button>

                        {off.status === 'PENDING' && (
                          <>
                            <button
                              type="button"
                              className="admin-btn-primary"
                              onClick={() => handleApprove(off)}
                              disabled={isSubmitting}
                              style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px', background: '#38A169', color: '#FFF' }}
                            >
                              Approve
                            </button>
                            <button
                              type="button"
                              className="admin-btn-danger"
                              onClick={() => handleOpenRejectModal(off)}
                              disabled={isSubmitting}
                              style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px', color: '#E53E3E' }}
                            >
                              Reject
                            </button>
                          </>
                        )}

                        {(off.status === 'ACTIVE' || off.status === 'APPROVED') && (
                          <>
                            <button
                              type="button"
                              className="admin-btn-secondary"
                              onClick={() => handleOpenPauseModal(off)}
                              disabled={isSubmitting}
                              style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px', color: '#D69E2E' }}
                            >
                              Pause Deal
                            </button>
                            <button
                              type="button"
                              className="admin-btn-danger"
                              onClick={() => handleOpenEndModal(off)}
                              disabled={isSubmitting}
                              style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px', color: '#E53E3E' }}
                            >
                              End Deal
                            </button>
                          </>
                        )}

                        {off.status === 'PAUSED' && (
                          <>
                            <button
                              type="button"
                              className="admin-btn-primary"
                              onClick={() => handleResume(off)}
                              disabled={isSubmitting}
                              style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px', background: '#38A169', color: '#FFF' }}
                            >
                              Resume Deal
                            </button>
                            <button
                              type="button"
                              className="admin-btn-danger"
                              onClick={() => handleOpenEndModal(off)}
                              disabled={isSubmitting}
                              style={{ padding: '0.3rem 0.6rem', fontSize: '0.78rem', borderRadius: '4px', color: '#E53E3E' }}
                            >
                              End Deal
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Pagination Bar */}
          {totalCount > 0 && (
            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: '1rem',
                marginTop: '1rem',
                padding: '0.75rem 1rem',
                background: 'var(--admin-surface-bg, #FFFFFF)',
                borderRadius: '8px',
                border: '1px solid var(--admin-border-subtle, #E2E8F0)',
                fontSize: '0.85rem',
                color: 'var(--admin-text-secondary, #4A5568)',
              }}
            >
              <div>
                Showing {Math.min((page - 1) * pageSize + 1, totalCount)} –{' '}
                {Math.min(page * pageSize, totalCount)} of {totalCount} promotional offers
              </div>
              <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                <button
                  type="button"
                  className="admin-btn-secondary"
                  disabled={page <= 1 || isLoading}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  style={{
                    padding: '0.35rem 0.75rem',
                    fontSize: '0.82rem',
                    borderRadius: '6px',
                    cursor: page <= 1 ? 'not-allowed' : 'pointer',
                    opacity: page <= 1 ? 0.6 : 1,
                  }}
                >
                  Previous
                </button>
                <span style={{ fontWeight: 600, padding: '0 0.5rem' }}>
                  Page {page} of {Math.max(1, Math.ceil(totalCount / pageSize))}
                </span>
                <button
                  type="button"
                  className="admin-btn-secondary"
                  disabled={page * pageSize >= totalCount || isLoading}
                  onClick={() => setPage((p) => p + 1)}
                  style={{
                    padding: '0.35rem 0.75rem',
                    fontSize: '0.82rem',
                    borderRadius: '6px',
                    cursor: page * pageSize >= totalCount ? 'not-allowed' : 'pointer',
                    opacity: page * pageSize >= totalCount ? 0.6 : 1,
                  }}
                >
                  Next
                </button>
              </div>
            </div>
          )}
        </>
      )}

      {/* Reject Offer Modal */}
      {rejectModalOffer && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '1rem',
          }}
        >
          <div
            style={{
              background: 'var(--admin-surface-bg, #FFFFFF)',
              borderRadius: '12px',
              maxWidth: '480px',
              width: '100%',
              padding: '1.5rem',
              boxShadow: 'var(--shadow-lg)',
              border: '1px solid var(--admin-border-subtle, #E2E8F0)',
            }}
          >
            <h3 style={{ fontSize: '1.15rem', fontWeight: 600, marginBottom: '0.5rem', color: '#C53030' }}>
              Reject Offer #{rejectModalOffer.id}
            </h3>
            <p style={{ fontSize: '0.85rem', color: 'var(--admin-text-secondary, #4A5568)', marginBottom: '1rem' }}>
              Product: <strong>{rejectModalOffer.product_name}</strong>
              {rejectModalOffer.variant_title ? ` (${rejectModalOffer.variant_title})` : ''}
              <br />
              Proposed Price: <strong>₹{rejectModalOffer.offer_price.toFixed(2)}</strong> (Base: ₹{rejectModalOffer.original_price.toFixed(2)})
            </p>

            {actionError && (
              <div style={{ padding: '0.75rem', background: '#FFF5F5', border: '1px solid #FEB2B2', color: '#C53030', borderRadius: '6px', fontSize: '0.82rem', marginBottom: '1rem' }}>
                {actionError}
              </div>
            )}

            <form onSubmit={handleConfirmReject}>
              <div style={{ marginBottom: '1.25rem' }}>
                <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.35rem' }}>
                  Explanation Reason for Merchant *
                </label>
                <textarea
                  rows={4}
                  required
                  placeholder="Explain why this promotional offer was rejected (e.g. price reduction exceeds promotional margins, invalid duration, duplicate offer)..."
                  value={rejectionReason}
                  onChange={(e) => setRejectionReason(e.target.value)}
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--admin-border-subtle, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)', fontSize: '0.85rem' }}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
                <button
                  type="button"
                  className="admin-btn-secondary"
                  onClick={() => setRejectModalOffer(null)}
                  disabled={isSubmitting}
                  style={{ padding: '0.5rem 1rem', borderRadius: '6px' }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="admin-btn-danger"
                  disabled={isSubmitting}
                  style={{ padding: '0.5rem 1.25rem', borderRadius: '6px', background: '#E53E3E', color: '#FFF' }}
                >
                  {isSubmitting ? 'Rejecting...' : 'Confirm Rejection'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Pause Deal Modal */}
      {pauseModalOffer && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '1rem',
          }}
        >
          <div
            style={{
              background: 'var(--admin-surface-bg, #FFFFFF)',
              borderRadius: '12px',
              maxWidth: '480px',
              width: '100%',
              padding: '1.5rem',
              boxShadow: 'var(--shadow-lg)',
              border: '1px solid var(--admin-border-subtle, #E2E8F0)',
            }}
          >
            <h3 style={{ fontSize: '1.15rem', fontWeight: 600, marginBottom: '0.5rem', color: '#D69E2E' }}>
              Pause Deal #{pauseModalOffer.id}
            </h3>
            <p style={{ fontSize: '0.85rem', color: 'var(--admin-text-secondary, #4A5568)', marginBottom: '1rem' }}>
              Product: <strong>{pauseModalOffer.product_name}</strong>
              <br />
              Pausing will immediately suspend promotional pricing across storefront search and checkout. The base catalog price (₹{pauseModalOffer.original_price.toFixed(2)}) will apply until resumed.
            </p>

            {actionError && (
              <div style={{ padding: '0.75rem', background: '#FFF5F5', border: '1px solid #FEB2B2', color: '#C53030', borderRadius: '6px', fontSize: '0.82rem', marginBottom: '1rem' }}>
                {actionError}
              </div>
            )}

            <form onSubmit={handleConfirmPause}>
              <div style={{ marginBottom: '1.25rem' }}>
                <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.35rem' }}>
                  Mandatory Administrative Reason *
                </label>
                <textarea
                  rows={4}
                  required
                  placeholder="Explain why this deal is being temporarily paused (e.g. inventory verification, pricing review, merchant inquiry)..."
                  value={pauseReason}
                  onChange={(e) => setPauseReason(e.target.value)}
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--admin-border-subtle, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)', fontSize: '0.85rem' }}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
                <button
                  type="button"
                  className="admin-btn-secondary"
                  onClick={() => setPauseModalOffer(null)}
                  disabled={isSubmitting}
                  style={{ padding: '0.5rem 1rem', borderRadius: '6px' }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="admin-btn-secondary"
                  disabled={isSubmitting}
                  style={{ padding: '0.5rem 1.25rem', borderRadius: '6px', background: '#D69E2E', color: '#FFF' }}
                >
                  {isSubmitting ? 'Pausing...' : 'Confirm Pause'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* End Deal Modal */}
      {endModalOffer && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '1rem',
          }}
        >
          <div
            style={{
              background: 'var(--admin-surface-bg, #FFFFFF)',
              borderRadius: '12px',
              maxWidth: '480px',
              width: '100%',
              padding: '1.5rem',
              boxShadow: 'var(--shadow-lg)',
              border: '1px solid var(--admin-border-subtle, #E2E8F0)',
            }}
          >
            <h3 style={{ fontSize: '1.15rem', fontWeight: 600, marginBottom: '0.5rem', color: '#C53030' }}>
              Terminate Deal #{endModalOffer.id} (Permanent)
            </h3>
            <p style={{ fontSize: '0.85rem', color: 'var(--admin-text-secondary, #4A5568)', marginBottom: '1rem', lineHeight: 1.4 }}>
              Product: <strong>{endModalOffer.product_name}</strong>
              <br />
              <span style={{ color: '#C53030', fontWeight: 600 }}>Warning:</span> Ending a deal immediately and permanently revokes promotional pricing.
              An ended deal <strong>cannot be resumed</strong> by either the merchant or an administrator.
            </p>

            {actionError && (
              <div style={{ padding: '0.75rem', background: '#FFF5F5', border: '1px solid #FEB2B2', color: '#C53030', borderRadius: '6px', fontSize: '0.82rem', marginBottom: '1rem' }}>
                {actionError}
              </div>
            )}

            <form onSubmit={handleConfirmEnd}>
              <div style={{ marginBottom: '1.25rem' }}>
                <label style={{ display: 'block', fontSize: '0.82rem', fontWeight: 600, marginBottom: '0.35rem' }}>
                  Mandatory Termination Reason *
                </label>
                <textarea
                  rows={4}
                  required
                  placeholder="Provide an explicit reason for permanently terminating this promotional deal..."
                  value={endReason}
                  onChange={(e) => setEndReason(e.target.value)}
                  style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid var(--admin-border-subtle, #CBD5E0)', background: 'var(--input-bg, #FFFFFF)', color: 'var(--input-text, #1A1D1F)', fontSize: '0.85rem' }}
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
                <button
                  type="button"
                  className="admin-btn-secondary"
                  onClick={() => setEndModalOffer(null)}
                  disabled={isSubmitting}
                  style={{ padding: '0.5rem 1rem', borderRadius: '6px' }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="admin-btn-danger"
                  disabled={isSubmitting}
                  style={{ padding: '0.5rem 1.25rem', borderRadius: '6px', background: '#C53030', color: '#FFF' }}
                >
                  {isSubmitting ? 'Terminating...' : 'Confirm Termination'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Comprehensive Details & Review History Inspection Modal */}
      {detailsOffer && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: '1rem',
          }}
        >
          <div
            style={{
              background: 'var(--admin-surface-bg, #FFFFFF)',
              color: 'var(--admin-text-primary, #0F172A)',
              borderRadius: '12px',
              maxWidth: '680px',
              width: '100%',
              maxHeight: '90vh',
              overflowY: 'auto',
              padding: '1.75rem',
              boxShadow: 'var(--shadow-lg)',
              border: '1px solid var(--admin-border-subtle, #E2E8F0)',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem', borderBottom: '1px solid var(--border-color, #E2E8F0)', paddingBottom: '0.75rem' }}>
              <div>
                <h3 style={{ fontSize: '1.25rem', fontWeight: 600, margin: 0 }}>Deal Inspection: Offer #{detailsOffer.id}</h3>
                <span style={{ fontSize: '0.8rem', color: '#718096' }}>
                  {isLoadingDetails ? 'Refreshing details...' : `Target: ${detailsOffer.product_name}`}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setDetailsOffer(null)}
                style={{ background: 'transparent', border: 'none', cursor: 'pointer', fontSize: '1.5rem', color: '#A0AEC0' }}
              >
                &times;
              </button>
            </div>

            <div style={{ fontSize: '0.88rem', display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {/* Product and Variant Section */}
              <div style={{ padding: '0.85rem', background: '#F7FAFC', borderRadius: '8px', border: '1px solid #E2E8F0' }}>
                <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.92rem', fontWeight: 600, color: '#2D3748' }}>Product &amp; Inventory Details</h4>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.5rem' }}>
                  <div><strong>Product Name:</strong> {detailsOffer.product_name}</div>
                  <div><strong>Product ID:</strong> #{detailsOffer.product_id}</div>
                  <div><strong>Product SKU:</strong> {detailsOffer.product_sku || 'N/A'}</div>
                  <div><strong>Category:</strong> {detailsOffer.product_category || 'N/A'}</div>
                  <div>
                    <strong>Target:</strong>{' '}
                    {detailsOffer.variant_title ? (
                      <span>Variant: {detailsOffer.variant_title} (ID #{detailsOffer.variant_id}, SKU: {detailsOffer.variant_sku})</span>
                    ) : (
                      <span style={{ color: '#2B6CB0', fontWeight: 500 }}>All Variants / Whole Product</span>
                    )}
                  </div>
                  <div>
                    <strong>Available Stock:</strong>{' '}
                    <span style={{ fontWeight: 600, color: (detailsOffer.available_stock ?? 0) > 0 ? '#276749' : '#C53030' }}>
                      {detailsOffer.available_stock !== undefined && detailsOffer.available_stock !== null
                        ? `${detailsOffer.available_stock} units available`
                        : 'N/A'}
                    </span>
                  </div>
                </div>
              </div>

              {/* Pricing & Discount Card */}
              <div style={{ padding: '0.85rem', background: '#EBF8FF', borderRadius: '8px', border: '1px solid #BEE3F8' }}>
                <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.92rem', fontWeight: 600, color: '#2B6CB0' }}>Pricing &amp; Margins</h4>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.5rem' }}>
                  <div>
                    <span style={{ fontSize: '0.8rem', color: '#4A5568' }}>Original Base Price:</span>
                    <div style={{ fontSize: '1.1rem', fontWeight: 600 }}>₹{detailsOffer.original_price.toFixed(2)}</div>
                  </div>
                  <div>
                    <span style={{ fontSize: '0.8rem', color: '#4A5568' }}>Seller Offer Price:</span>
                    <div style={{ fontSize: '1.1rem', fontWeight: 700, color: '#2B6CB0' }}>₹{detailsOffer.offer_price.toFixed(2)}</div>
                  </div>
                  <div>
                    <span style={{ fontSize: '0.8rem', color: '#4A5568' }}>Buyer Discount:</span>
                    <div style={{ fontSize: '1.1rem', fontWeight: 700, color: '#38A169' }}>
                      {detailsOffer.discount_percentage}% OFF (₹{(detailsOffer.original_price - detailsOffer.offer_price).toFixed(2)})
                    </div>
                  </div>
                </div>
              </div>

              {/* Seller Information */}
              <div style={{ padding: '0.85rem', background: 'var(--admin-bg-subtle, #F7FAFC)', borderRadius: '8px', border: '1px solid var(--admin-border-subtle, #E2E8F0)' }}>
                <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.92rem', fontWeight: 600, color: 'var(--admin-text-primary, #2D3748)' }}>Seller / Merchant Account</h4>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.5rem' }}>
                  <div><strong>Shop Name:</strong> {detailsOffer.seller_shop_name || 'Boutique Merchant'}</div>
                  <div><strong>Seller Name:</strong> {detailsOffer.seller_name || 'N/A'}</div>
                  <div><strong>Seller Email:</strong> {detailsOffer.seller_email || 'N/A'}</div>
                  <div><strong>Seller ID:</strong> #{detailsOffer.seller_id}</div>
                </div>
              </div>

              {/* Validity & Status */}
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem' }}>
                <div style={{ padding: '0.75rem', border: '1px solid var(--admin-border-subtle, #E2E8F0)', borderRadius: '8px' }}>
                  <span style={{ fontSize: '0.8rem', color: 'var(--admin-text-muted, #718096)', display: 'block' }}>Validity Window</span>
                  <div style={{ fontSize: '0.84rem', marginTop: '4px' }}>
                    <strong>Start:</strong> {new Date(detailsOffer.start_date).toLocaleString()}
                    <br />
                    <strong>Expiry:</strong> {new Date(detailsOffer.end_date).toLocaleString()}
                  </div>
                </div>
                <div style={{ padding: '0.75rem', border: '1px solid var(--admin-border-subtle, #E2E8F0)', borderRadius: '8px' }}>
                  <span style={{ fontSize: '0.8rem', color: 'var(--admin-text-muted, #718096)', display: 'block' }}>Current Status</span>
                  <div style={{ marginTop: '4px' }}>
                    <span className={`admin-status-badge ${getStatusBadgeClass(detailsOffer.status)}`} style={{ padding: '3px 10px', borderRadius: '12px', fontSize: '0.8rem', fontWeight: 700 }}>
                      {detailsOffer.status}
                    </span>
                    {detailsOffer.paused_by_admin && detailsOffer.status === 'PAUSED' && (
                      <span style={{ marginLeft: '6px', fontSize: '0.78rem', color: '#DD6B20', fontWeight: 600 }}>
                        (Admin Paused)
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Reasons Alerts */}
              {detailsOffer.rejection_reason && (
                <div style={{ padding: '0.75rem', background: '#FFF5F5', border: '1px solid #FEB2B2', color: '#C53030', borderRadius: '6px', fontSize: '0.84rem' }}>
                  <strong>Rejection Explanation:</strong> {detailsOffer.rejection_reason}
                </div>
              )}

              {detailsOffer.admin_action_reason && (
                <div style={{ padding: '0.75rem', background: '#FFFAF0', border: '1px solid #FBD38D', color: '#C05621', borderRadius: '6px', fontSize: '0.84rem' }}>
                  <strong>Admin Action Reason ({detailsOffer.status}):</strong> {detailsOffer.admin_action_reason}
                </div>
              )}

              {/* Audit Trail & Review History */}
              <div style={{ border: '1px solid var(--admin-border-subtle, #E2E8F0)', borderRadius: '8px', padding: '0.85rem' }}>
                <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.92rem', fontWeight: 600 }}>Administrative Audit Trail &amp; History</h4>
                <div style={{ fontSize: '0.8rem', color: 'var(--admin-text-secondary, #4A5568)', display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                  <div>• <strong>Created:</strong> {new Date(detailsOffer.created_at).toLocaleString()}</div>
                  {detailsOffer.reviewed_at && (
                    <div>• <strong>Reviewed:</strong> {new Date(detailsOffer.reviewed_at).toLocaleString()} by Admin #{detailsOffer.reviewed_by} ({detailsOffer.reviewer_name || 'Admin'})</div>
                  )}
                  {detailsOffer.ended_at && (
                    <div>• <strong>Terminated:</strong> {new Date(detailsOffer.ended_at).toLocaleString()} by Admin #{detailsOffer.ended_by} ({detailsOffer.ended_by_name || 'Admin'})</div>
                  )}
                </div>

                {detailsOffer.audit_logs && detailsOffer.audit_logs.length > 0 && (
                  <div style={{ marginTop: '0.75rem', borderTop: '1px dashed var(--admin-border-subtle, #CBD5E0)', paddingTop: '0.5rem' }}>
                    <div style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--admin-text-secondary, #4A5568)', marginBottom: '0.4rem' }}>Recorded Admin Audit Events:</div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem', maxHeight: '160px', overflowY: 'auto' }}>
                      {detailsOffer.audit_logs.map((log) => (
                        <div key={log.id} style={{ padding: '0.4rem 0.6rem', background: 'var(--admin-bg-subtle, #F7FAFC)', borderRadius: '4px', fontSize: '0.76rem' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontWeight: 600 }}>
                            <span>{log.action}</span>
                            <span style={{ color: 'var(--admin-text-muted, #718096)' }}>{new Date(log.created_at).toLocaleString()}</span>
                          </div>
                          <div style={{ color: 'var(--admin-text-secondary, #4A5568)' }}>By: {log.admin_name} (ID #{log.admin_id})</div>
                          {log.reason && <div style={{ color: 'var(--admin-text-primary, #2D3748)', marginTop: '2px' }}>Reason: &quot;{log.reason}&quot;</div>}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Quick Actions Footer inside Modal */}
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '1.5rem', borderTop: '1px solid var(--border-color, #E2E8F0)', paddingTop: '1rem', flexWrap: 'wrap', gap: '0.5rem' }}>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                {detailsOffer.status === 'PENDING' && (
                  <>
                    <button
                      type="button"
                      className="admin-btn-primary"
                      onClick={() => handleApprove(detailsOffer)}
                      disabled={isSubmitting}
                      style={{ padding: '0.45rem 0.85rem', fontSize: '0.82rem', borderRadius: '6px', background: '#38A169', color: '#FFF' }}
                    >
                      Approve Offer
                    </button>
                    <button
                      type="button"
                      className="admin-btn-danger"
                      onClick={() => handleOpenRejectModal(detailsOffer)}
                      disabled={isSubmitting}
                      style={{ padding: '0.45rem 0.85rem', fontSize: '0.82rem', borderRadius: '6px', color: '#E53E3E' }}
                    >
                      Reject Offer
                    </button>
                  </>
                )}

                {(detailsOffer.status === 'ACTIVE' || detailsOffer.status === 'APPROVED') && (
                  <>
                    <button
                      type="button"
                      className="admin-btn-secondary"
                      onClick={() => handleOpenPauseModal(detailsOffer)}
                      disabled={isSubmitting}
                      style={{ padding: '0.45rem 0.85rem', fontSize: '0.82rem', borderRadius: '6px', color: '#D69E2E' }}
                    >
                      Pause Deal
                    </button>
                    <button
                      type="button"
                      className="admin-btn-danger"
                      onClick={() => handleOpenEndModal(detailsOffer)}
                      disabled={isSubmitting}
                      style={{ padding: '0.45rem 0.85rem', fontSize: '0.82rem', borderRadius: '6px', background: '#C53030', color: '#FFF' }}
                    >
                      End Deal
                    </button>
                  </>
                )}

                {detailsOffer.status === 'PAUSED' && (
                  <>
                    <button
                      type="button"
                      className="admin-btn-primary"
                      onClick={() => handleResume(detailsOffer)}
                      disabled={isSubmitting}
                      style={{ padding: '0.45rem 0.85rem', fontSize: '0.82rem', borderRadius: '6px', background: '#38A169', color: '#FFF' }}
                    >
                      Resume Deal
                    </button>
                    <button
                      type="button"
                      className="admin-btn-danger"
                      onClick={() => handleOpenEndModal(detailsOffer)}
                      disabled={isSubmitting}
                      style={{ padding: '0.45rem 0.85rem', fontSize: '0.82rem', borderRadius: '6px', background: '#C53030', color: '#FFF' }}
                    >
                      End Deal
                    </button>
                  </>
                )}
              </div>

              <button
                type="button"
                className="admin-btn-secondary"
                onClick={() => setDetailsOffer(null)}
                style={{ padding: '0.45rem 1rem', borderRadius: '6px' }}
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
