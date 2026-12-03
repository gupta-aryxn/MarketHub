import { useState, useEffect } from 'react'
import type { AdminOverviewStats, AdminUserItem, AdminUsersListResponse } from '../../types'
import { AdminSellerDetailsModal } from '../sellers/AdminSellerDetailsModal'
import { AdminNotification } from '../notifications/AdminNotification'
import { updateUserAccountStatus } from '../../services/adminService'
import { formatDate } from '../../../../shared/utils/date'
import { AdminDateFilter } from '../AdminDateFilter'

interface AdminUsersTabProps {
  usersData: AdminUsersListResponse | null
  isLoading: boolean
  error: string | null
  roleFilter: string
  onRoleFilterChange: (role: string) => void
  approvalFilter: string
  onApprovalFilterChange: (status: string) => void
  sortBy: string
  onSortByChange: (sort: string) => void
  stats: AdminOverviewStats | null
  searchTerm: string
  onSearchTermChange: (term: string) => void
  startDate?: string
  endDate?: string
  onDateRangeChange?: (start: string, end: string) => void
  currentPage: number
  pageSize: number
  onPageChange: (page: number) => void
  onReview: (
    applicationId: number,
    decision: 'APPROVED' | 'REJECTED',
    rejectionReason?: string
  ) => Promise<void>
  actionInProgressId: number | null
  onViewSellerProducts: (sellerId: number) => void
  onRetry: () => void
  onSellerStatusChanged?: () => void
}

/**
 * Tab 2: Users & Sellers Management
 * Displays real-time registered platform members with role filtering,
 * name/email search, pagination, account suspension/reactivation, and seller application actions.
 */
export function AdminUsersTab({
  usersData,
  isLoading,
  error,
  roleFilter,
  onRoleFilterChange,
  approvalFilter,
  onApprovalFilterChange,
  sortBy,
  onSortByChange,
  stats,
  searchTerm,
  onSearchTermChange,
  startDate,
  endDate,
  onDateRangeChange,
  currentPage,
  pageSize,
  onPageChange,
  onReview,
  actionInProgressId,
  onViewSellerProducts,
  onRetry,
  onSellerStatusChanged,
}: AdminUsersTabProps) {
  const [detailSeller, setDetailSeller] = useState<AdminUserItem | null>(null)
  const [rejectingSeller, setRejectingSeller] = useState<AdminUserItem | null>(null)
  const [rejectionReason, setRejectionReason] = useState('')
  const [rejectionError, setRejectionError] = useState<string | null>(null)
  const [isSubmittingRejection, setIsSubmittingRejection] = useState(false)

  // Account Suspension / Reactivation State
  const [statusTargetUser, setStatusTargetUser] = useState<AdminUserItem | null>(null)
  const [statusAction, setStatusAction] = useState<'SUSPEND' | 'REACTIVATE' | null>(null)
  const [statusReason, setStatusReason] = useState('')
  const [statusError, setStatusError] = useState<string | null>(null)
  const [isSubmittingStatus, setIsSubmittingStatus] = useState(false)
  const [statusNotice, setStatusNotice] = useState<{ message: string; type: 'success' | 'error' } | null>(null)

  // Seller Approval Confirmation State
  const [sellerToApprove, setSellerToApprove] = useState<AdminUserItem | null>(null)
  const [isApprovingSeller, setIsApprovingSeller] = useState(false)

  // Escape key handler for all modals in Users Tab
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (sellerToApprove && !isApprovingSeller) {
          setSellerToApprove(null)
        } else if (statusTargetUser && !isSubmittingStatus) {
          setStatusTargetUser(null)
          setStatusAction(null)
          setStatusReason('')
          setStatusError(null)
        } else if (rejectingSeller && !isSubmittingRejection) {
          setRejectingSeller(null)
          setRejectionReason('')
          setRejectionError(null)
        } else if (detailSeller) {
          setDetailSeller(null)
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [sellerToApprove, isApprovingSeller, statusTargetUser, isSubmittingStatus, rejectingSeller, isSubmittingRejection, detailSeller])

  const totalUsers = usersData?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(totalUsers / pageSize))
  const startRecord = usersData && usersData.users.length > 0 ? (currentPage - 1) * pageSize + 1 : 0
  const endRecord = Math.min(currentPage * pageSize, totalUsers)

  const isSellerView = roleFilter === 'SELLER'

  const handleApprove = (seller: AdminUserItem) => {
    if (!seller.application_id) return
    setSellerToApprove(seller)
  }

  const handleConfirmApprove = async () => {
    if (!sellerToApprove?.application_id) return
    setIsApprovingSeller(true)
    try {
      await onReview(sellerToApprove.application_id, 'APPROVED')
      setSellerToApprove(null)
    } catch {
      // The dashboard displays the API error in its action notice.
    } finally {
      setIsApprovingSeller(false)
    }
  }

  const handleReject = async () => {
    if (!rejectingSeller?.application_id) return
    const reason = rejectionReason.trim()
    if (reason.length < 5) {
      setRejectionError('Enter a rejection reason of at least 5 characters.')
      return
    }
    setIsSubmittingRejection(true)
    setRejectionError(null)
    try {
      await onReview(rejectingSeller.application_id, 'REJECTED', reason)
      setRejectingSeller(null)
      setRejectionReason('')
    } catch (error) {
      setRejectionError(error instanceof Error ? error.message : 'Could not reject this application.')
    } finally {
      setIsSubmittingRejection(false)
    }
  }

  const handleConfirmStatusChange = async () => {
    if (!statusTargetUser || !statusAction) return
    const trimmed = statusReason.trim()
    if (trimmed.length < 5) {
      setStatusError('Please provide an administrative reason of at least 5 characters.')
      return
    }
    setIsSubmittingStatus(true)
    setStatusError(null)
    try {
      const targetStatus = statusAction === 'SUSPEND' ? 'SUSPENDED' : 'ACTIVE'
      await updateUserAccountStatus(statusTargetUser.id, targetStatus, trimmed)
      setStatusNotice({
        type: 'success',
        message: `Account for ${statusTargetUser.name} (${statusTargetUser.id}) was successfully ${targetStatus === 'SUSPENDED' ? 'suspended' : 'reactivated'
          }.`,
      })
      setStatusTargetUser(null)
      setStatusAction(null)
      setStatusReason('')
      onSellerStatusChanged?.()
      onRetry()
    } catch (err) {
      setStatusError(err instanceof Error ? err.message : 'Failed to update user account status.')
    } finally {
      setIsSubmittingStatus(false)
    }
  }

  return (
    <>
      {isSellerView && (
        <section className="admin-seller-management">
          <div className="admin-seller-management-heading">
            <div>
              <p className="admin-seller-eyebrow">Marketplace operations</p>
              <h2>Seller management</h2>
              <p>Review seller accounts, applications, and marketplace activity.</p>
            </div>
            <span className="admin-seller-capability-note" style={{ color: 'var(--text-secondary)' }}>
              Administrative account suspension and reactivation enabled.
            </span>
          </div>
          <div className="admin-seller-stats-grid">
            {[
              { label: 'Total sellers', value: stats?.total_sellers },
              { label: 'Active sellers', value: stats?.active_sellers },
              { label: 'Pending applications', value: stats?.pending_applications },
              { label: 'Rejected applications', value: stats?.rejected_applications },
            ].map((stat) => (
              <div className="admin-seller-stat" key={stat.label}>
                <span>{stat.label}</span>
                <strong>{stat.value ?? '—'}</strong>
              </div>
            ))}
          </div>
        </section>
      )}

      {onDateRangeChange && (
        <AdminDateFilter
          startDate={startDate || ''}
          endDate={endDate || ''}
          onDateRangeChange={onDateRangeChange}
          isLoading={isLoading}
          title={isSellerView ? 'Seller Management Directory' : 'Users Management Directory'}
          allowAll={true}
          className="admin-users-date-filter"
        />
      )}

      <div className="admin-card">
        {statusNotice && (
          <div style={{ marginBottom: '1rem' }}>
            <AdminNotification
              type={statusNotice.type}
              message={statusNotice.message}
              onClose={() => setStatusNotice(null)}
            />
          </div>
        )}

        {/* 1. Toolbar: Role Filters, Search Input, and Results Summary */}
        <div className="admin-toolbar">
          <div className="admin-filter-tabs">
            {[
              { id: 'ALL', label: 'All Members' },
              { id: 'BUYER', label: 'Buyers' },
              { id: 'SELLER', label: 'Sellers' },
              { id: 'ADMIN', label: 'Admins' },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                className={`admin-tab-btn ${roleFilter === tab.id ? 'is-active' : ''}`}
                onClick={() => onRoleFilterChange(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="admin-search-wrapper">
            <input
              type="text"
              className="admin-search-input"
              placeholder="Search by ID, name, email, or shop..."
              value={searchTerm}
              onChange={(e) => onSearchTermChange(e.target.value)}
              aria-label="Search users by ID, name, email, or shop"
            />
            {searchTerm && (
              <button
                type="button"
                className="admin-search-clear"
                onClick={() => onSearchTermChange('')}
                aria-label="Clear search input"
              >
                ✕
              </button>
            )}
          </div>

          {isSellerView && (
            <div className="admin-seller-list-filters">
              <label>
                <span className="admin-seller-visually-hidden">Application status</span>
                <select
                  className="admin-search-input admin-seller-select"
                  value={approvalFilter}
                  onChange={(event) => onApprovalFilterChange(event.target.value)}
                  aria-label="Filter sellers by application status"
                >
                  <option value="ALL">All application statuses</option>
                  <option value="APPROVED">Approved</option>
                  <option value="PENDING">Pending</option>
                  <option value="REJECTED">Rejected</option>
                  <option value="DRAFT">Draft</option>
                  <option value="NO_APPLICATION">No application</option>
                </select>
              </label>
              <label>
                <span className="admin-seller-visually-hidden">Sort sellers</span>
                <select
                  className="admin-search-input admin-seller-select"
                  value={sortBy}
                  onChange={(event) => onSortByChange(event.target.value)}
                  aria-label="Sort sellers"
                >
                  <option value="registered_desc">Newest registration</option>
                  <option value="registered_asc">Oldest registration</option>
                  <option value="name_asc">Seller name A–Z</option>
                  <option value="name_desc">Seller name Z–A</option>
                </select>
              </label>
            </div>
          )}

          <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
            {usersData ? (
              <span>
                Showing {startRecord} – {endRecord} of {totalUsers} {isSellerView ? 'sellers' : 'members'}
              </span>
            ) : null}
          </div>
        </div>

        {/* 2. Content Area: Error, Loading, Empty, or Data Table */}
        <div className="admin-table-container">
          {error ? (
            <div className="admin-state-box">
              <div
                className="admin-state-icon"
                style={{ backgroundColor: 'var(--status-danger-bg, rgba(239, 68, 68, 0.15))', color: 'var(--status-danger-text, #EF4444)' }}
              >
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="12" cy="10" r="10" />
                  <line x1="12" y1="8" x2="12" y2="12" />
                  <line x1="12" y1="16" x2="12.01" y2="16" />
                </svg>
              </div>
              <div className="admin-error-title">Failed to Retrieve Users</div>
              <div className="admin-state-msg">{error}</div>
              <button type="button" className="admin-btn-retry" onClick={onRetry}>
                Retry Request
              </button>
            </div>
          ) : isLoading ? (
            <div className="admin-state-box">
              <div className="admin-spinner" style={{ marginBottom: '0.5rem' }} />
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>Loading Users Directory...</div>
              <div className="admin-state-msg">
                Retrieving registered buyers, sellers, and administrators from PostgreSQL database.
              </div>
            </div>
          ) : !usersData?.users || usersData.users.length === 0 ? (
            <div className="admin-state-box">
              <div
                className="admin-state-icon"
                style={{ backgroundColor: 'var(--bg-muted)', color: 'var(--text-muted)' }}
              >
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
                  <circle cx="9" cy="7" r="4" />
                  <line x1="17" y1="11" x2="23" y2="11" />
                </svg>
              </div>
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>No Users Found</div>
              <div className="admin-state-msg">
                {searchTerm || roleFilter !== 'ALL'
                  ? 'No user records match the selected role filter or search keywords.'
                  : 'No user accounts currently exist in the database.'}
              </div>
              {(searchTerm || roleFilter !== 'ALL') && (
                <button
                  type="button"
                  className="admin-btn-retry"
                  onClick={() => {
                    onRoleFilterChange('ALL')
                    onSearchTermChange('')
                  }}
                >
                  Reset Search &amp; Filters
                </button>
              )}
            </div>
          ) : (
            <>
              {/* Desktop / Laptop / Tablet Table View */}
              <div className="admin-users-desktop-table">
                <table className="admin-table admin-users-table">
                  <thead>
                    <tr>
                      <th style={{ width: isSellerView ? '6%' : '7%' }}>ID</th>
                      <th style={{ width: isSellerView ? '16%' : '18%' }}>{isSellerView ? 'Seller' : 'User Name'}</th>
                      <th style={{ width: isSellerView ? '20%' : '24%' }}>Email Address</th>
                      <th style={{ width: isSellerView ? '9%' : '10%' }}>Role</th>
                      <th style={{ width: isSellerView ? '16%' : '17%' }}>{isSellerView ? 'Shop / Status' : 'Account & Shop Status'}</th>
                      <th style={{ width: isSellerView ? '11%' : '11%' }}>{isSellerView ? 'Registered / Applied' : 'Registered Date'}</th>
                      {isSellerView && (
                        <>
                          <th style={{ width: '6%' }}>Products</th>
                          <th style={{ width: '6%' }}>Orders</th>
                        </>
                      )}
                      <th style={{ width: isSellerView ? '10%' : '13%' }}>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {usersData.users.map((u) => (
                      <tr key={u.id}>
                        <td style={{ fontWeight: 700, color: 'var(--text-muted)' }}>{u.id}</td>
                        <td>
                          <div className="admin-cell-truncate" title={u.name} style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                            {u.name}
                          </div>
                        </td>
                        <td>
                          <div className="admin-cell-truncate" title={u.email}>
                            {u.email}
                          </div>
                        </td>
                        <td>
                          <span className={`admin-role-pill admin-role-${u.role}`}>{u.role}</span>
                        </td>
                        <td>
                          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', flexWrap: 'wrap' }}>
                            {u.shop_name && (
                              <span style={{ fontWeight: 600, color: 'var(--text-primary)' }} title={u.shop_name}>
                                {u.shop_name}
                              </span>
                            )}
                            {u.application_status && (
                              <span className={`admin-status-pill admin-status-${u.application_status}`}>
                                {u.application_status}
                              </span>
                            )}
                            {u.account_status === 'SUSPENDED' ? (
                              <span className="admin-status-pill admin-status-REJECTED" title="Account suspended">
                                SUSPENDED
                              </span>
                            ) : (
                              <span className="admin-status-pill admin-status-APPROVED" title="Account active">
                                ACTIVE
                              </span>
                            )}
                          </div>
                        </td>
                        <td>
                          <div>{formatDate(u.created_at)}</div>
                          {isSellerView && u.application_created_at && (
                            <div className="admin-seller-row-subtitle">Applied {formatDate(u.application_created_at)}</div>
                          )}
                        </td>
                        {isSellerView && (
                          <>
                            <td>{u.product_count ?? 0}</td>
                            <td>{u.order_count ?? 0}</td>
                          </>
                        )}
                        <td>
                          <div className="admin-seller-row-actions">
                            {(isSellerView || u.role === 'SELLER' || Boolean(u.shop_name) || Boolean(u.application_status)) && (
                              <button
                                type="button"
                                className="admin-seller-action-btn"
                                onClick={() => setDetailSeller(u)}
                              >
                                Details
                              </button>
                            )}
                            {u.application_status === 'PENDING' && u.application_id && (
                              <>
                                <button
                                  type="button"
                                  className="admin-action-btn-approve"
                                  disabled={actionInProgressId === u.application_id || isApprovingSeller}
                                  onClick={() => handleApprove(u)}
                                >
                                  {actionInProgressId === u.application_id ? '…' : 'Approve'}
                                </button>
                                <button
                                  type="button"
                                  className="admin-action-btn-reject"
                                  disabled={actionInProgressId === u.application_id}
                                  onClick={() => {
                                    setRejectingSeller(u)
                                    setRejectionReason('')
                                    setRejectionError(null)
                                  }}
                                >
                                  Reject
                                </button>
                              </>
                            )}
                            {u.account_status === 'SUSPENDED' ? (
                              <button
                                type="button"
                                className="admin-action-btn-approve"
                                style={{ padding: '0.28rem 0.65rem', fontSize: '0.78rem' }}
                                onClick={() => {
                                  setStatusTargetUser(u)
                                  setStatusAction('REACTIVATE')
                                  setStatusReason('')
                                  setStatusError(null)
                                }}
                              >
                                Reactivate
                              </button>
                            ) : (
                              <button
                                type="button"
                                className="admin-action-btn-reject"
                                style={{ padding: '0.28rem 0.65rem', fontSize: '0.78rem' }}
                                onClick={() => {
                                  setStatusTargetUser(u)
                                  setStatusAction('SUSPEND')
                                  setStatusReason('')
                                  setStatusError(null)
                                }}
                              >
                                Suspend
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Mobile Card List View (Strictly avoids horizontal overflow on smaller screens) */}
              <div className="admin-users-mobile-list">
                {usersData.users.map((u) => (
                  <div key={u.id} className="admin-users-mobile-card">
                    <div className="admin-users-mobile-header">
                      <div className="admin-users-mobile-identity">
                        <span className="admin-users-mobile-id">{u.id}</span>
                        <strong className="admin-users-mobile-name">{u.name}</strong>
                        <span className={`admin-role-pill admin-role-${u.role}`}>{u.role}</span>
                      </div>
                      <div className="admin-users-mobile-date">{formatDate(u.created_at)}</div>
                    </div>
                    <div className="admin-users-mobile-body">
                      <div className="admin-users-mobile-email" title={u.email}>{u.email}</div>
                      <div className="admin-users-mobile-statuses">
                        {u.shop_name && <span className="admin-users-mobile-shop">{u.shop_name}</span>}
                        {u.application_status && (
                          <span className={`admin-status-pill admin-status-${u.application_status}`}>
                            {u.application_status}
                          </span>
                        )}
                        {u.account_status === 'SUSPENDED' ? (
                          <span className="admin-status-pill admin-status-REJECTED" title="Account suspended">
                            SUSPENDED
                          </span>
                        ) : (
                          <span className="admin-status-pill admin-status-APPROVED" title="Account active">
                            ACTIVE
                          </span>
                        )}
                      </div>
                      {isSellerView && (
                        <div className="admin-users-mobile-metrics">
                          <span><strong>Products:</strong> {u.product_count ?? 0}</span>
                          <span><strong>Orders:</strong> {u.order_count ?? 0}</span>
                          {u.application_created_at && (
                            <span><strong>Applied:</strong> {formatDate(u.application_created_at)}</span>
                          )}
                        </div>
                      )}
                    </div>
                    <div className="admin-seller-row-actions admin-users-mobile-actions">
                      {(isSellerView || u.role === 'SELLER' || Boolean(u.shop_name) || Boolean(u.application_status)) && (
                        <button
                          type="button"
                          className="admin-seller-action-btn"
                          onClick={() => setDetailSeller(u)}
                        >
                          Details
                        </button>
                      )}
                      {u.application_status === 'PENDING' && u.application_id && (
                        <>
                          <button
                            type="button"
                            className="admin-action-btn-approve"
                            disabled={actionInProgressId === u.application_id || isApprovingSeller}
                            onClick={() => handleApprove(u)}
                          >
                            {actionInProgressId === u.application_id ? '…' : 'Approve'}
                          </button>
                          <button
                            type="button"
                            className="admin-action-btn-reject"
                            disabled={actionInProgressId === u.application_id}
                            onClick={() => {
                              setRejectingSeller(u)
                              setRejectionReason('')
                              setRejectionError(null)
                            }}
                          >
                            Reject
                          </button>
                        </>
                      )}
                      {u.account_status === 'SUSPENDED' ? (
                        <button
                          type="button"
                          className="admin-action-btn-approve"
                          style={{ padding: '0.28rem 0.65rem', fontSize: '0.78rem' }}
                          onClick={() => {
                            setStatusTargetUser(u)
                            setStatusAction('REACTIVATE')
                            setStatusReason('')
                            setStatusError(null)
                          }}
                        >
                          Reactivate
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="admin-action-btn-reject"
                          style={{ padding: '0.28rem 0.65rem', fontSize: '0.78rem' }}
                          onClick={() => {
                            setStatusTargetUser(u)
                            setStatusAction('SUSPEND')
                            setStatusReason('')
                            setStatusError(null)
                          }}
                        >
                          Suspend
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {/* 3. Pagination Controls */}
              {totalUsers > pageSize && (
                <div className="admin-pagination">
                  <div className="admin-pagination-info">
                    Page {currentPage} of {totalPages} ({totalUsers} total records)
                  </div>
                  <div className="admin-pagination-controls">
                    <button
                      type="button"
                      className="admin-pagination-btn"
                      onClick={() => onPageChange(Math.max(1, currentPage - 1))}
                      disabled={currentPage <= 1 || isLoading}
                    >
                      ← Previous
                    </button>
                    <span className="admin-pagination-current">{currentPage}</span>
                    <button
                      type="button"
                      className="admin-pagination-btn"
                      onClick={() => onPageChange(Math.min(totalPages, currentPage + 1))}
                      disabled={currentPage >= totalPages || isLoading}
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

      {detailSeller && (
        <AdminSellerDetailsModal
          seller={detailSeller}
          onClose={() => setDetailSeller(null)}
          onViewProducts={onViewSellerProducts}
          onStatusChanged={() => {
            onSellerStatusChanged?.()
            onRetry()
          }}
        />
      )}

      {/* Seller Application Rejection Modal */}
      {rejectingSeller && (
        <div className="admin-seller-modal-backdrop" role="presentation">
          <section
            className="admin-seller-rejection-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="seller-rejection-title"
          >
            <h2 id="seller-rejection-title">Reject seller application</h2>
            <p>
              Provide a clear reason for {rejectingSeller.shop_name || rejectingSeller.name}. The applicant will receive the existing rejection workflow notification.
            </p>
            <label htmlFor="seller-rejection-reason">Rejection reason</label>
            <textarea
              id="seller-rejection-reason"
              value={rejectionReason}
              onChange={(event) => {
                setRejectionReason(event.target.value)
                setRejectionError(null)
              }}
              maxLength={500}
              rows={4}
              disabled={isSubmittingRejection}
            />
            {rejectionError && (
              <AdminNotification
                message={rejectionError}
                type="error"
                onClose={() => setRejectionError(null)}
                style={{ marginTop: '0.5rem', marginBottom: '0.5rem', padding: '0.5rem 0.75rem', fontSize: '0.8rem' }}
              />
            )}
            <div className="admin-seller-modal-footer">
              <button
                type="button"
                className="admin-pagination-btn"
                onClick={() => setRejectingSeller(null)}
                disabled={isSubmittingRejection}
              >
                Cancel
              </button>
              <button
                type="button"
                className="admin-action-btn-reject"
                onClick={() => void handleReject()}
                disabled={isSubmittingRejection || rejectionReason.trim().length < 5}
              >
                {isSubmittingRejection ? 'Rejecting…' : 'Confirm rejection'}
              </button>
            </div>
          </section>
        </div>
      )}

      {/* User Account Suspension / Reactivation Modal */}
      {statusTargetUser && statusAction && (
        <div className="admin-seller-modal-backdrop" role="presentation">
          <section
            className="admin-seller-rejection-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="user-status-modal-title"
          >
            <h2 id="user-status-modal-title">
              {statusAction === 'SUSPEND' ? 'Suspend User Account' : 'Reactivate User Account'}
            </h2>
            <p>
              {statusAction === 'SUSPEND'
                ? `Are you sure you want to suspend ${statusTargetUser.name} (${statusTargetUser.email})? A suspended account cannot sign in or conduct transactions on MarketHub.`
                : `Are you sure you want to reactivate ${statusTargetUser.name} (${statusTargetUser.email})? This restores full platform access.`}
            </p>
            <label htmlFor="user-status-reason" style={{ fontWeight: 600, fontSize: '0.82rem', marginTop: '0.75rem', display: 'block' }}>
              Reason for {statusAction === 'SUSPEND' ? 'suspension' : 'reactivation'} (required)
            </label>
            <textarea
              id="user-status-reason"
              value={statusReason}
              onChange={(event) => {
                setStatusReason(event.target.value)
                setStatusError(null)
              }}
              placeholder="Enter an administrative audit reason (min 5 characters)..."
              maxLength={500}
              rows={3}
              disabled={isSubmittingStatus}
              style={{
                width: '100%',
                padding: '0.5rem 0.75rem',
                borderRadius: '6px',
                border: '1px solid var(--border-subtle)',
                background: 'var(--bg-surface)',
                color: 'var(--text-primary)',
                fontFamily: 'inherit',
                fontSize: '0.85rem',
                marginTop: '0.25rem',
                boxSizing: 'border-box',
              }}
            />
            {statusError && (
              <AdminNotification
                message={statusError}
                type="error"
                onClose={() => setStatusError(null)}
                style={{ marginTop: '0.5rem', marginBottom: '0.5rem', padding: '0.5rem 0.75rem', fontSize: '0.8rem' }}
              />
            )}
            <div className="admin-seller-modal-footer">
              <button
                type="button"
                className="admin-pagination-btn"
                onClick={() => {
                  setStatusTargetUser(null)
                  setStatusAction(null)
                  setStatusReason('')
                  setStatusError(null)
                }}
                disabled={isSubmittingStatus}
              >
                Cancel
              </button>
              <button
                type="button"
                className={statusAction === 'SUSPEND' ? 'admin-action-btn-reject' : 'admin-action-btn-approve'}
                onClick={() => void handleConfirmStatusChange()}
                disabled={isSubmittingStatus || statusReason.trim().length < 5}
              >
                {isSubmittingStatus
                  ? 'Processing…'
                  : statusAction === 'SUSPEND'
                    ? 'Confirm Suspension'
                    : 'Confirm Reactivation'}
              </button>
            </div>
          </section>
        </div>
      )}

      {/* Seller Approval Confirmation Modal */}
      {sellerToApprove && (
        <div
          className="admin-seller-modal-backdrop"
          role="presentation"
          onClick={() => {
            if (!isApprovingSeller) setSellerToApprove(null)
          }}
        >
          <section
            className="admin-seller-rejection-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="seller-approval-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 id="seller-approval-title">Approve seller application</h2>
            <p>
              Are you sure you want to approve the seller application for <strong>{sellerToApprove.shop_name || sellerToApprove.name}</strong> ({sellerToApprove.email})? This grants full seller capabilities on MarketHub.
            </p>
            <div className="admin-seller-modal-footer">
              <button
                type="button"
                className="admin-pagination-btn"
                onClick={() => setSellerToApprove(null)}
                disabled={isApprovingSeller}
              >
                Cancel
              </button>
              <button
                type="button"
                className="admin-action-btn-approve"
                onClick={() => void handleConfirmApprove()}
                disabled={isApprovingSeller}
              >
                {isApprovingSeller ? 'Approving…' : 'Confirm Approval'}
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  )
}
