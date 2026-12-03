import { useState, useEffect } from 'react'
import type { AdminApplicationsListResponse, AdminApplicationItem } from '../../types'
import { AdminNotification } from '../notifications/AdminNotification'
import { formatDate, formatDateTime } from '../../../../shared/utils/date'
import { AdminDateFilter } from '../AdminDateFilter'

interface AdminApplicationsTabProps {
  applicationsData: AdminApplicationsListResponse | null
  isLoading: boolean
  error: string | null
  statusFilter: string
  onStatusFilterChange: (status: string) => void
  searchTerm?: string
  onSearchTermChange?: (term: string) => void
  startDate?: string
  endDate?: string
  onDateRangeChange?: (start: string, end: string) => void
  currentPage: number
  pageSize: number
  totalCount: number
  onPageChange: (page: number) => void
  onRetry: () => void
  onReview: (applicationId: number, decision: 'APPROVED' | 'REJECTED', rejectionReason?: string) => Promise<void>
  onRetryNotification?: (applicationId: number) => Promise<void>
  actionInProgressId: number | null
}



/**
 * Tab 3: Seller Applications Review
 * Allows administrators to review all applicant and business details,
 * approve/reject applications with mandatory rejection feedback,
 * inspect 30-day reapplication eligibility dates, and retry notifications.
 */
export function AdminApplicationsTab({
  applicationsData,
  isLoading,
  error,
  statusFilter,
  onStatusFilterChange,
  searchTerm,
  onSearchTermChange,
  startDate,
  endDate,
  onDateRangeChange,
  currentPage,
  pageSize,
  totalCount,
  onPageChange,
  onRetry,
  onReview,
  onRetryNotification,
  actionInProgressId,
}: AdminApplicationsTabProps) {
  const [rejectingApp, setRejectingApp] = useState<AdminApplicationItem | null>(null)
  const [rejectionReasonInput, setRejectionReasonInput] = useState('')
  const [isSubmittingRejection, setIsSubmittingRejection] = useState(false)
  const [rejectionError, setRejectionError] = useState<string | null>(null)

  // Details drawer/modal state
  const [detailApp, setDetailApp] = useState<AdminApplicationItem | null>(null)

  // Escape key support for rejection and detail modals
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (rejectingApp && !isSubmittingRejection) {
          setRejectingApp(null)
          setRejectionReasonInput('')
          setRejectionError(null)
        } else if (detailApp) {
          setDetailApp(null)
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [rejectingApp, isSubmittingRejection, detailApp])

  const handleOpenRejectModal = (app: AdminApplicationItem) => {
    setRejectingApp(app)
    setRejectionReasonInput('')
    setRejectionError(null)
  }

  const handleCloseRejectModal = () => {
    if (!isSubmittingRejection) {
      setRejectingApp(null)
      setRejectionReasonInput('')
      setRejectionError(null)
    }
  }

  const handleConfirmRejection = async () => {
    if (!rejectingApp) return
    const cleanReason = rejectionReasonInput.trim()
    if (!cleanReason || cleanReason.length < 5) {
      setRejectionError('A clear rejection reason of at least 5 characters is mandatory.')
      return
    }

    setIsSubmittingRejection(true)
    setRejectionError(null)
    try {
      await onReview(rejectingApp.id, 'REJECTED', cleanReason)
      setRejectingApp(null)
      setRejectionReasonInput('')
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Rejection failed'
      setRejectionError(msg)
    } finally {
      setIsSubmittingRejection(false)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      {onDateRangeChange && (
        <AdminDateFilter
          startDate={startDate || ''}
          endDate={endDate || ''}
          onDateRangeChange={onDateRangeChange}
          isLoading={isLoading}
          title="Seller Applications"
          allowAll={true}
        />
      )}

      <div className="admin-card">
        {/* 1. Status Filter Tabs & Summary */}
      <div className="admin-toolbar">
        <div className="admin-filter-tabs">
          {[
            { id: 'ALL', label: 'All Applications' },
            { id: 'PENDING', label: 'Pending Review' },
            { id: 'APPROVED', label: 'Approved' },
            { id: 'REJECTED', label: 'Rejected' },
            { id: 'DRAFT', label: 'Drafts' },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={`admin-tab-btn ${statusFilter === tab.id ? 'is-active' : ''}`}
              onClick={() => onStatusFilterChange(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {onSearchTermChange && (
          <div className="admin-search-wrapper" style={{ minWidth: '260px' }}>
            <input
              type="text"
              className="admin-search-input"
              placeholder="Search by ID, applicant, email, or shop..."
              value={searchTerm || ''}
              onChange={(e) => onSearchTermChange(e.target.value)}
              aria-label="Search seller applications by ID, applicant, email, or shop"
            />
            {searchTerm && (
              <button
                type="button"
                className="admin-search-clear"
                onClick={() => onSearchTermChange('')}
                aria-label="Clear search"
              >
                ✕
              </button>
            )}
          </div>
        )}

        <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
          Showing {applicationsData?.count ?? 0} application records
        </div>
      </div>

      {/* 2. Content Area: Loading, Empty, or Applications Table */}
      <div className="admin-table-container">
        {isLoading ? (
          <div className="admin-state-box">
            <div
              style={{
                width: '36px',
                height: '36px',
                border: '3px solid var(--border-subtle)',
                borderTopColor: 'var(--color-purple)',
                borderRadius: '50%',
                animation: 'spin 0.8s linear infinite',
                marginBottom: '0.5rem',
              }}
            />
            <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>Loading Seller Applications...</div>
            <div className="admin-state-msg">
              Retrieving merchant submissions and curation requests from PostgreSQL.
            </div>
          </div>
        ) : error ? (
          <div className="admin-state-box">
            <div className="admin-error-title">Failed to load seller applications</div>
            <div className="admin-state-msg">{error}</div>
            <button type="button" className="admin-btn-retry" onClick={onRetry}>Retry request</button>
          </div>
        ) : !applicationsData?.applications || applicationsData.applications.length === 0 ? (
          <div className="admin-state-box">
            <div
              className="admin-state-icon"
              style={{ backgroundColor: 'var(--bg-muted)', color: 'var(--text-muted)' }}
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="m2 7 4.41-4.41A2 2 0 0 1 7.83 2h8.34a2 2 0 0 1 1.42.59L22 7" />
                <path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8" />
              </svg>
            </div>
            <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>No Seller Applications Found</div>
            <div className="admin-state-msg">
              {searchTerm
                ? 'No seller applications match your search query.'
                : statusFilter !== 'ALL'
                ? `No merchant applications currently match the "${statusFilter}" status filter.`
                : 'No merchant applications exist in the platform database.'}
            </div>
            {searchTerm && onSearchTermChange && (
              <button
                type="button"
                className="admin-btn-retry"
                style={{ marginTop: '0.75rem' }}
                onClick={() => onSearchTermChange('')}
              >
                Clear Search
              </button>
            )}
          </div>
        ) : (
          <table className="admin-table">
            <thead>
              <tr>
                <th>App ID</th>
                <th>Shop &amp; Business</th>
                <th>Applicant</th>
                <th>Status &amp; Notification</th>
                <th>Submitted</th>
                <th>Details</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {applicationsData.applications.map((app) => (
                <tr key={app.id}>
                  <td style={{ fontWeight: 700, color: 'var(--text-muted)' }}>{app.id}</td>
                  <td>
                    <div style={{ fontWeight: 700, color: 'var(--text-primary)' }}>{app.shop_name || 'Untitled Store Draft'}</div>
                    <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                      Type: {app.business_type || 'Not specified'}
                      {app.gstin && ` • GST: ${app.gstin}`}
                    </div>
                  </td>
                  <td>
                    <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{app.applicant_name || '—'}</div>
                    <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>{app.applicant_email || '—'}</div>
                    {app.phone && (
                      <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>{app.phone}</div>
                    )}
                  </td>
                  <td>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem', alignItems: 'flex-start' }}>
                      <span className={`admin-status-pill admin-status-${app.status}`}>
                        {app.status}
                      </span>

                      {/* Notification Delivery Badge */}
                      {app.status !== 'PENDING' && app.status !== 'DRAFT' && (
                        <div style={{ fontSize: '0.72rem', display: 'flex', alignItems: 'center', gap: '0.3rem' }}>
                          {app.notification_status === 'SENT' ? (
                            <span style={{ color: 'var(--status-success-text, #10B981)', fontWeight: 600 }}>Notified</span>
                          ) : app.notification_status === 'FAILED' ? (
                            <span style={{ color: 'var(--status-danger-text, #EF4444)', fontWeight: 600 }} title={app.notification_error || 'Delivery failed'}>
                              Failed
                            </span>
                          ) : app.notification_status === 'PENDING' ? (
                            <span style={{ color: 'var(--status-warning-text, #F59E0B)', fontWeight: 600 }}>⏳ Queued</span>
                          ) : (
                            <span style={{ color: 'var(--text-muted)' }}>—</span>
                          )}

                          {onRetryNotification &&
                            (app.status === 'APPROVED' || app.status === 'REJECTED') &&
                            app.notification_status !== 'SENT' && (
                            <button
                              type="button"
                              onClick={() => onRetryNotification(app.id)}
                              disabled={actionInProgressId === app.id || app.notification_status === 'PENDING'}
                              style={{
                                background: 'none',
                                border: 'none',
                                color: 'var(--color-lime-text)',
                                fontSize: '0.7rem',
                                cursor: 'pointer',
                                textDecoration: 'underline',
                                padding: 0,
                              }}
                              title="Resend or retry notification"
                            >
                              Retry
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </td>
                  <td>{formatDate(app.created_at)}</td>
                  <td>
                    <button
                      type="button"
                      onClick={() => setDetailApp(app)}
                      style={{
                        padding: '0.35rem 0.65rem',
                        background: 'var(--bg-muted)',
                        border: '1px solid var(--border-subtle)',
                        borderRadius: '6px',
                        color: 'var(--text-primary)',
                        fontSize: '0.78rem',
                        fontWeight: 600,
                        cursor: 'pointer',
                      }}
                    >
                      View Details
                    </button>
                  </td>
                  <td>
                    {app.status === 'PENDING' ? (
                      <div style={{ display: 'flex', gap: '0.4rem', alignItems: 'center' }}>
                        <button
                          type="button"
                          className="admin-action-btn-approve"
                          onClick={() => {
                            void onReview(app.id, 'APPROVED').catch(() => undefined)
                          }}
                          disabled={actionInProgressId === app.id}
                        >
                          {actionInProgressId === app.id ? '...' : 'Approve'}
                        </button>
                        <button
                          type="button"
                          className="admin-action-btn-reject"
                          onClick={() => handleOpenRejectModal(app)}
                          disabled={actionInProgressId === app.id}
                        >
                          {actionInProgressId === app.id ? '...' : 'Reject'}
                        </button>
                      </div>
                    ) : app.status === 'REJECTED' ? (
                      <div>
                        <div style={{ fontSize: '0.76rem', color: 'var(--text-muted)' }}>
                          Rejected: {formatDate(app.reviewed_at || app.created_at)}
                        </div>
                        {app.reapplication_eligible_at && (
                          <div style={{ fontSize: '0.72rem', color: 'var(--status-warning-text, #F59E0B)', marginTop: '0.15rem' }}>
                            Eligible: {formatDate(app.reapplication_eligible_at)}
                          </div>
                        )}
                      </div>
                    ) : app.status === 'APPROVED' ? (
                      <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                        Approved: {formatDate(app.reviewed_at || app.created_at)}
                      </span>
                    ) : (
                      <span style={{ fontSize: '0.78rem', color: 'var(--status-info-text, #818CF8)', fontWeight: 600 }}>
                        Incomplete Draft
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {!isLoading && !error && totalCount > pageSize && (
        <div className="admin-pagination">
          <div className="admin-pagination-info">
            Page {currentPage} of {Math.ceil(totalCount / pageSize)} ({totalCount} applications)
          </div>
          <div className="admin-pagination-controls">
            <button
              type="button"
              className="admin-pagination-btn"
              onClick={() => onPageChange(Math.max(1, currentPage - 1))}
              disabled={currentPage <= 1}
            >
              ← Previous
            </button>
            <span className="admin-pagination-current">{currentPage}</span>
            <button
              type="button"
              className="admin-pagination-btn"
              onClick={() => onPageChange(Math.min(Math.ceil(totalCount / pageSize), currentPage + 1))}
              disabled={currentPage >= Math.ceil(totalCount / pageSize)}
            >
              Next →
            </button>
          </div>
        </div>
      )}

      {/* 3. Rejection Reason Modal (Strictly Mandatory Reason) */}
      {rejectingApp && (
        <div
          className="admin-modal-overlay"
          role="dialog"
          aria-modal="true"
          aria-labelledby="admin-rejection-modal-title"
          onClick={handleCloseRejectModal}
        >
          <div
            className="admin-seller-rejection-modal"
            style={{ maxWidth: '520px', width: '100%' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
              <div>
                <span
                  style={{
                    display: 'inline-block',
                    padding: '0.2rem 0.55rem',
                    backgroundColor: 'rgba(239, 68, 68, 0.15)',
                    color: 'var(--status-danger-text)',
                    borderRadius: '9999px',
                    fontSize: '0.72rem',
                    fontWeight: 700,
                    textTransform: 'uppercase',
                    marginBottom: '0.35rem',
                  }}
                >
                  Application Review
                </span>
                <h3 id="admin-rejection-modal-title" style={{ fontSize: '1.2rem', fontWeight: 800, margin: 0, color: 'var(--text-primary)' }}>
                  Reject Seller Application
                </h3>
              </div>
              <button
                type="button"
                aria-label="Close rejection modal"
                onClick={handleCloseRejectModal}
                disabled={isSubmittingRejection}
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--text-muted)',
                  fontSize: '1.2rem',
                  cursor: 'pointer',
                  padding: '0.25rem',
                }}
              >
                ✕
              </button>
            </div>

            <div
              style={{
                backgroundColor: 'var(--bg-surface-hover)',
                border: '1px solid var(--border-subtle)',
                borderRadius: '10px',
                padding: '0.85rem 1rem',
                marginBottom: '1.25rem',
                fontSize: '0.86rem',
                color: 'var(--text-primary)',
              }}
            >
              <div><strong>Shop Name:</strong> {rejectingApp.shop_name}</div>
              <div style={{ marginTop: '0.25rem', color: 'var(--text-muted)' }}>
                <strong>Applicant:</strong> {rejectingApp.applicant_name} ({rejectingApp.applicant_email})
              </div>
            </div>

            <div style={{ marginBottom: '1.25rem' }}>
              <label
                htmlFor="admin-rejection-reason"
                style={{
                  display: 'block',
                  fontSize: '0.85rem',
                  fontWeight: 600,
                  marginBottom: '0.45rem',
                  color: 'var(--text-secondary)',
                }}
              >
                Rejection Reason <span style={{ color: 'var(--status-danger-text)' }}>* (Mandatory)</span>
              </label>
              <textarea
                id="admin-rejection-reason"
                rows={4}
                maxLength={500}
                value={rejectionReasonInput}
                onChange={(e) => {
                  setRejectionReasonInput(e.target.value)
                  if (rejectionError) setRejectionError(null)
                }}
                placeholder="Specify the exact reason for rejecting this application (e.g., incomplete documentation, invalid tax ID, or unauthorized product category)..."
                disabled={isSubmittingRejection}
                style={{
                  width: '100%',
                  backgroundColor: 'var(--bg-surface)',
                  border: `1px solid ${rejectionError ? 'var(--status-danger-text)' : 'var(--border-subtle)'}`,
                  borderRadius: '10px',
                  padding: '0.75rem',
                  color: 'var(--text-primary)',
                  fontSize: '0.88rem',
                  fontFamily: 'inherit',
                  resize: 'vertical',
                  outline: 'none',
                  boxSizing: 'border-box',
                }}
              />
              <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: '0.35rem', fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                <span>Rejection reason must be supplied by Admin.</span>
                <span>{rejectionReasonInput.length}/500</span>
              </div>
              <AdminNotification
                message={rejectionError}
                type="error"
                onClose={() => setRejectionError(null)}
                style={{ marginTop: '0.5rem', marginBottom: '0.5rem', padding: '0.5rem 0.75rem', fontSize: '0.8rem' }}
              />
            </div>

            <div
              style={{
                fontSize: '0.78rem',
                color: 'var(--text-muted)',
                backgroundColor: 'rgba(245, 158, 11, 0.08)',
                border: '1px solid rgba(245, 158, 11, 0.2)',
                borderRadius: '8px',
                padding: '0.65rem 0.85rem',
                marginBottom: '1.5rem',
                lineHeight: 1.4,
              }}
            >
              The applicant will remain a <strong>BUYER</strong>. An official notification with your reason and 30-day reapplication eligibility date will be delivered to their registered email or phone.
            </div>

            <div className="admin-rejection-modal-actions">
              <button
                type="button"
                onClick={handleCloseRejectModal}
                disabled={isSubmittingRejection}
                style={{
                  padding: '0.65rem 1.15rem',
                  borderRadius: '10px',
                  backgroundColor: 'transparent',
                  border: '1px solid var(--border-medium)',
                  color: 'var(--text-secondary)',
                  fontWeight: 600,
                  fontSize: '0.86rem',
                  cursor: isSubmittingRejection ? 'not-allowed' : 'pointer',
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="admin-action-btn-reject"
                onClick={handleConfirmRejection}
                disabled={isSubmittingRejection || rejectionReasonInput.trim().length < 5}
                style={{
                  padding: '0.65rem 1.35rem',
                  borderRadius: '10px',
                  fontWeight: 700,
                  fontSize: '0.86rem',
                  cursor: (isSubmittingRejection || rejectionReasonInput.trim().length < 5) ? 'not-allowed' : 'pointer',
                  opacity: rejectionReasonInput.trim().length < 5 ? 0.6 : 1,
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.4rem',
                }}
              >
                {isSubmittingRejection ? 'Rejecting...' : 'Confirm Rejection'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 4. Complete Application Details Modal */}
      {detailApp && (
        <div
          className="admin-modal-overlay"
          role="dialog"
          aria-modal="true"
          aria-labelledby="admin-detail-app-title"
          onClick={() => setDetailApp(null)}
        >
          <div
            className="admin-seller-modal"
            style={{ maxWidth: '680px', width: '100%' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.25rem' }}>
              <div>
                <span className={`admin-status-pill admin-status-${detailApp.status}`} style={{ marginBottom: '0.35rem', display: 'inline-block' }}>
                  {detailApp.status}
                </span>
                <h3 id="admin-detail-app-title" style={{ fontSize: '1.35rem', fontWeight: 800, margin: 0, color: 'var(--text-primary)' }}>
                  {detailApp.shop_name || 'Untitled Store Draft'}
                </h3>
                <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                  Application {detailApp.id} • {detailApp.status === 'DRAFT' ? 'Draft Saved' : 'Submitted'} {formatDateTime(detailApp.created_at)}
                </span>
              </div>
              <button
                type="button"
                aria-label="Close application details"
                onClick={() => setDetailApp(null)}
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--text-muted)',
                  fontSize: '1.35rem',
                  cursor: 'pointer',
                }}
              >
                ✕
              </button>
            </div>

            {/* Applicant Details */}
            <div style={{ backgroundColor: 'var(--bg-primary)', padding: '1rem', borderRadius: '10px', marginBottom: '1rem' }}>
              <div style={{ fontWeight: 700, fontSize: '0.84rem', color: 'var(--text-primary)', textTransform: 'uppercase', marginBottom: '0.5rem' }}>
                Applicant Information
              </div>
              <div className="admin-modal-two-col-grid">
                <div><strong>Full Name:</strong> {detailApp.applicant_name}</div>
                <div><strong>Email:</strong> {detailApp.applicant_email}</div>
                <div><strong>User ID:</strong> {detailApp.user_id}</div>
                <div><strong>Contact Phone:</strong> {detailApp.phone || '—'}</div>
              </div>
            </div>

            {/* Business Details */}
            <div style={{ backgroundColor: 'var(--bg-primary)', padding: '1rem', borderRadius: '10px', marginBottom: '1rem' }}>
              <div style={{ fontWeight: 700, fontSize: '0.84rem', color: 'var(--text-primary)', textTransform: 'uppercase', marginBottom: '0.5rem' }}>
                Business &amp; Tax Identification
              </div>
              <div className="admin-modal-two-col-grid">
                <div><strong>Business Type:</strong> {detailApp.business_type || 'Individual'}</div>
                <div><strong>GSTIN:</strong> {detailApp.gstin || 'Not Applicable / Not Required'}</div>
                <div><strong>PAN Number:</strong> {detailApp.pan_number || 'Not Provided'}</div>
                <div><strong>Business Email:</strong> {detailApp.business_email || '—'}</div>
                <div><strong>Business Phone:</strong> {detailApp.business_phone || '—'}</div>
              </div>
            </div>

            {/* Addresses */}
            <div style={{ backgroundColor: 'var(--bg-primary)', padding: '1rem', borderRadius: '10px', marginBottom: '1rem' }}>
              <div style={{ fontWeight: 700, fontSize: '0.84rem', color: 'var(--text-primary)', textTransform: 'uppercase', marginBottom: '0.5rem' }}>
                Operating &amp; Fulfillment Addresses
              </div>
              <div style={{ fontSize: '0.86rem', lineHeight: 1.5 }}>
                <div style={{ marginBottom: '0.4rem' }}>
                  <strong>Office / Business Address:</strong><br />
                  {detailApp.business_address || '—'}
                  {detailApp.city && `, ${detailApp.city}`}
                  {detailApp.state && `, ${detailApp.state}`}
                  {detailApp.pincode && ` - ${detailApp.pincode}`}
                  {detailApp.country && `, ${detailApp.country}`}
                </div>
                <div>
                  <strong>Pickup / Warehouse Address:</strong><br />
                  {detailApp.pickup_address || 'Same as Business Address'}
                </div>
              </div>
            </div>

            {/* Categories & Description */}
            <div style={{ backgroundColor: 'var(--bg-primary)', padding: '1rem', borderRadius: '10px', marginBottom: '1rem' }}>
              <div style={{ fontWeight: 700, fontSize: '0.84rem', color: 'var(--text-primary)', textTransform: 'uppercase', marginBottom: '0.5rem' }}>
                Storefront Profile
              </div>
              <div style={{ fontSize: '0.86rem', marginBottom: '0.6rem' }}>
                <strong>Product Categories:</strong>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem', marginTop: '0.35rem' }}>
                  {(() => {
                    let catList: string[] = []
                    if (Array.isArray(detailApp.categories)) {
                      catList = detailApp.categories
                    } else if (typeof detailApp.categories === 'string' && detailApp.categories.trim()) {
                      try {
                        const parsed = JSON.parse(detailApp.categories)
                        catList = Array.isArray(parsed) ? parsed : [detailApp.categories]
                      } catch {
                        catList = detailApp.categories.split(',').map((c) => c.trim()).filter(Boolean)
                      }
                    }
                    return catList.length > 0 ? (
                      catList.map((c) => (
                        <span
                          key={c}
                          style={{
                            fontSize: '0.74rem',
                            padding: '0.15rem 0.5rem',
                            borderRadius: '4px',
                            backgroundColor: 'var(--bg-surface-hover)',
                            color: 'var(--text-secondary)',
                            border: '1px solid var(--border-subtle)',
                            fontWeight: 500,
                          }}
                        >
                          {c}
                        </span>
                      ))
                    ) : (
                      <span style={{ color: 'var(--text-muted)' }}>No categories specified</span>
                    )
                  })()}
                </div>
              </div>
              {detailApp.business_description && (
                <div style={{ fontSize: '0.86rem', marginTop: '0.5rem' }}>
                  <strong>Business Description:</strong>
                  <p style={{ margin: '0.25rem 0 0', color: 'var(--text-secondary)', lineHeight: 1.45 }}>
                    {detailApp.business_description}
                  </p>
                </div>
              )}
            </div>

            {/* Review & Notification Information */}
            <div style={{ backgroundColor: 'var(--bg-primary)', padding: '1rem', borderRadius: '10px', marginBottom: '1.25rem' }}>
              <div style={{ fontWeight: 700, fontSize: '0.84rem', color: 'var(--text-primary)', textTransform: 'uppercase', marginBottom: '0.5rem' }}>
                Audit &amp; Notification Status
              </div>
              <div style={{ fontSize: '0.86rem', lineHeight: 1.5 }}>
                <div><strong>Submission Date:</strong> {formatDateTime(detailApp.created_at)}</div>
                {detailApp.reviewed_at && (
                  <div><strong>Review Date:</strong> {formatDateTime(detailApp.reviewed_at)}</div>
                )}
                {detailApp.rejection_reason && (
                  <div style={{ marginTop: '0.35rem', color: 'var(--status-danger-text, #EF4444)' }}>
                    <strong>Rejection Reason:</strong> {detailApp.rejection_reason}
                  </div>
                )}
                {detailApp.reapplication_eligible_at && (
                  <div style={{ marginTop: '0.25rem', color: 'var(--status-warning-text, #F59E0B)' }}>
                    <strong>Next Eligible Reapplication Date:</strong> {formatDateTime(detailApp.reapplication_eligible_at)}
                  </div>
                )}
                <div style={{ marginTop: '0.45rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <strong>Notification Status:</strong>
                  <span>{detailApp.status === 'DRAFT' ? 'Not Applicable (Draft)' : (detailApp.notification_status || 'NOT_TRIGGERED')}</span>
                  {detailApp.notification_sent_at && (
                    <span style={{ color: 'var(--text-muted)', fontSize: '0.78rem' }}>
                      ({formatDateTime(detailApp.notification_sent_at)})
                    </span>
                  )}
                </div>
                {detailApp.notification_error && (
                  <div style={{ color: 'var(--status-danger-text, #EF4444)', fontSize: '0.78rem', marginTop: '0.2rem' }}>
                    Error: {detailApp.notification_error}
                  </div>
                )}
              </div>
            </div>

            {/* Modal Actions */}
            <div className="admin-app-modal-footer">
              <div className="admin-app-modal-footer-left">
                {onRetryNotification &&
                  (detailApp.status === 'APPROVED' || detailApp.status === 'REJECTED') &&
                  detailApp.notification_status !== 'SENT' && (
                  <button
                    type="button"
                    onClick={async () => {
                      await onRetryNotification(detailApp.id)
                      setDetailApp(null)
                    }}
                    disabled={actionInProgressId === detailApp.id || detailApp.notification_status === 'PENDING'}
                    style={{
                      padding: '0.55rem 0.95rem',
                      borderRadius: '8px',
                      backgroundColor: 'transparent',
                      border: '1px solid var(--border-medium)',
                      color: 'var(--text-primary)',
                      fontSize: '0.84rem',
                      fontWeight: 600,
                      cursor: 'pointer',
                    }}
                  >
                    Resend Notification
                  </button>
                )}
              </div>

              <div className="admin-app-modal-footer-right">
                {detailApp.status === 'PENDING' && (
                  <>
                    <button
                      type="button"
                      className="admin-action-btn-approve"
                      onClick={async () => {
                        await onReview(detailApp.id, 'APPROVED')
                        setDetailApp(null)
                      }}
                      disabled={actionInProgressId === detailApp.id}
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      className="admin-action-btn-reject"
                      onClick={() => {
                        const target = detailApp
                        setDetailApp(null)
                        handleOpenRejectModal(target)
                      }}
                      disabled={actionInProgressId === detailApp.id}
                    >
                      Reject
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => setDetailApp(null)}
                  style={{
                    padding: '0.55rem 1.15rem',
                    borderRadius: '8px',
                    backgroundColor: 'var(--bg-muted)',
                    border: 'none',
                    color: 'var(--text-primary)',
                    fontWeight: 600,
                    fontSize: '0.84rem',
                    cursor: 'pointer',
                  }}
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
      </div>
    </div>
  )
}
