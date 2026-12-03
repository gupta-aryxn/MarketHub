import { useState, useEffect } from 'react'
import type { AdminReviewItem } from '../types'
import { getAdminReviews, moderateAdminReview } from '../services/adminService'
import { AdminNotification } from './notifications/AdminNotification'
import { formatDate } from '../../../shared/utils/date'

const PAGE_SIZE = 10

export function AdminReviewsTab() {
  const [reviews, setReviews] = useState<AdminReviewItem[]>([])
  const [total, setTotal] = useState<number>(0)
  const [page, setPage] = useState<number>(1)
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)

  // Filters
  const [search, setSearch] = useState<string>('')
  const [debouncedSearch, setDebouncedSearch] = useState<string>('')
  const [ratingFilter, setRatingFilter] = useState<number | undefined>(undefined)

  // Moderation state
  const [actionLoadingId, setActionLoadingId] = useState<number | null>(null)
  const [notice, setNotice] = useState<{ message: string; type: 'success' | 'error' } | null>(null)
  const [refreshTrigger, setRefreshTrigger] = useState(0)

  // In-app Confirmation Modal for Permanent Review Deletion
  const [reviewToDelete, setReviewToDelete] = useState<AdminReviewItem | null>(null)
  const [isDeletingReview, setIsDeletingReview] = useState(false)

  // Universal Escape key listener for delete confirmation modal
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && reviewToDelete && !isDeletingReview) {
        setReviewToDelete(null)
      }
    }
    if (reviewToDelete) {
      window.addEventListener('keydown', handleKeyDown)
    }
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [reviewToDelete, isDeletingReview])

  useEffect(() => {
    let isMounted = true
    getAdminReviews(undefined, ratingFilter, debouncedSearch, page, PAGE_SIZE)
      .then((res) => {
        if (isMounted) {
          setReviews(res.reviews || [])
          setTotal(res.total || 0)
          setIsLoading(false)
          setError(null)
        }
      })
      .catch((err) => {
        if (isMounted) {
          setError(err instanceof Error ? err.message : 'Failed to retrieve reviews.')
          setReviews([])
          setIsLoading(false)
        }
      })

    return () => {
      isMounted = false
    }
  }, [debouncedSearch, ratingFilter, page, refreshTrigger])

  // Debounce search input (300ms)
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search.trim())
      setPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [search])

  const handleModerate = async (review: AdminReviewItem, action: 'APPROVE' | 'HIDE') => {
    setActionLoadingId(review.id)
    setNotice(null)
    try {
      const res = await moderateAdminReview(review.id, {
        action,
        reason: action === 'HIDE' ? 'Content violated marketplace review policies' : undefined,
      })

      const returnedComment = res && typeof res === 'object' && 'comment' in res ? (res.comment as string) : undefined

      if (action === 'HIDE') {
        const newComment = returnedComment || '[This review has been removed by platform moderation for violating guidelines.]'
        setReviews((prev) =>
          prev.map((r) =>
            r.id === review.id
              ? { ...r, comment: newComment }
              : r
          )
        )
        setNotice({
          type: 'success',
          message: `Review ${review.id} has been hidden from the storefront.`,
        })
      } else {
        const newComment = returnedComment || 'Review approved by platform administrator.'
        setReviews((prev) =>
          prev.map((r) =>
            r.id === review.id
              ? { ...r, comment: newComment }
              : r
          )
        )
        setNotice({
          type: 'success',
          message: `Review ${review.id} approved and restored.`,
        })
      }
      setRefreshTrigger((v) => v + 1)
    } catch (err) {
      setNotice({
        type: 'error',
        message: err instanceof Error ? err.message : 'Action failed.',
      })
    } finally {
      setActionLoadingId(null)
    }
  }

  const handleConfirmDelete = async () => {
    if (!reviewToDelete) return
    setIsDeletingReview(true)
    setActionLoadingId(reviewToDelete.id)
    setNotice(null)
    try {
      await moderateAdminReview(reviewToDelete.id, { action: 'DELETE' })
      setReviews((prev) => prev.filter((r) => r.id !== reviewToDelete.id))
      setTotal((prev) => Math.max(0, prev - 1))
      setNotice({
        type: 'success',
        message: `Review ${reviewToDelete.id} deleted successfully.`,
      })
      setReviewToDelete(null)
      setRefreshTrigger((v) => v + 1)
    } catch (err) {
      setNotice({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to delete review.',
      })
    } finally {
      setIsDeletingReview(false)
      setActionLoadingId(null)
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

return (
  <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
    {notice && (
      <AdminNotification
        type={notice.type}
        message={notice.message}
        onClose={() => setNotice(null)}
      />
    )}

    <section className="admin-card">
      {/* Toolbar & Filters */}
      <div className="admin-toolbar">
        <div className="admin-seller-list-filters">
          <input
            type="text"
            className="admin-search-input"
            placeholder="Search by ID, product, reviewer, or text…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ minWidth: '260px' }}
          />

          <select
            className="admin-search-input"
            value={ratingFilter ?? 'ALL'}
            onChange={(e) => {
              const val = e.target.value
              setRatingFilter(val === 'ALL' ? undefined : parseInt(val, 10))
              setPage(1)
            }}
          >
            <option value="ALL">All Star Ratings</option>
            <option value="5">5 Stars Only</option>
            <option value="4">4 Stars Only</option>
            <option value="3">3 Stars Only</option>
            <option value="2">2 Stars Only</option>
            <option value="1">1 Star Only</option>
          </select>

          {(search || ratingFilter !== undefined) && (
            <button
              type="button"
              className="admin-pagination-btn"
              onClick={() => {
                setSearch('')
                setDebouncedSearch('')
                setRatingFilter(undefined)
                setPage(1)
              }}
            >
              Clear filters
            </button>
          )}
        </div>
        <span className="admin-pagination-info">{total} reviews</span>
      </div>

      {/* Reviews Table */}
      {isLoading ? (
        <div className="admin-state-box">Loading product reviews…</div>
      ) : error ? (
        <div className="admin-state-box" role="alert">
          <div className="admin-error-title">Failed to load reviews</div>
          <div className="admin-state-msg">{error}</div>
          <button type="button" className="admin-btn-retry" onClick={() => { setIsLoading(true); setRefreshTrigger((v) => v + 1); }}>
            Retry
          </button>
        </div>
      ) : reviews.length === 0 ? (
        <div className="admin-state-box">No customer reviews match your active filters.</div>
      ) : (
        <div className="admin-table-container">
          <table className="admin-table">
            <thead>
              <tr>
                <th>Product</th>
                <th>Reviewer</th>
                <th>Rating</th>
                <th style={{ width: '40%' }}>Review Content</th>
                <th>Date</th>
                <th style={{ textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {reviews.map((rev) => {
                const isHidden = rev.comment.startsWith('[This review has been removed')
                return (
                  <tr key={rev.id}>
                    <td>
                      <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                        {rev.product_name}
                      </span>
                      <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                        ID: {rev.product_id}
                      </div>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{rev.user_name}</div>
                      <small style={{ color: 'var(--text-muted)' }}>{rev.user_email}</small>
                      {rev.verified_purchase && (
                        <div>
                          <span className="admin-status-pill admin-status-APPROVED" style={{ fontSize: '0.65rem', padding: '0.1rem 0.35rem' }}>
                            Verified Purchase
                          </span>
                        </div>
                      )}
                    </td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.2rem', color: 'var(--status-warning-text)' }}>
                        {'★'.repeat(rev.rating)}
                        {'☆'.repeat(Math.max(0, 5 - rev.rating))}
                      </div>
                    </td>
                    <td>
                      <div style={{
                        fontSize: '0.86rem',
                        lineHeight: 1.45,
                        fontStyle: isHidden ? 'italic' : 'normal',
                        color: isHidden ? 'var(--text-muted)' : 'var(--text-primary)',
                      }}>
                        {rev.comment}
                      </div>
                      {rev.seller_response && (
                        <div style={{
                          marginTop: '0.4rem',
                          padding: '0.35rem 0.6rem',
                          backgroundColor: 'var(--bg-surface-hover)',
                          borderLeft: '2px solid var(--color-purple)',
                          fontSize: '0.78rem',
                          color: 'var(--text-secondary)',
                        }}>
                          <strong>Seller Response:</strong> {rev.seller_response}
                        </div>
                      )}
                    </td>
                    <td>{formatDate(rev.created_at)}</td>
                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                      {!isHidden ? (
                        <button
                          type="button"
                          className="admin-tab-btn"
                          onClick={() => handleModerate(rev, 'HIDE')}
                          disabled={actionLoadingId === rev.id}
                          style={{
                            fontSize: '0.75rem',
                            padding: '0.25rem 0.55rem',
                            marginRight: '0.35rem',
                            color: 'var(--status-danger-text)',
                          }}
                          title="Hide review content for guideline violation"
                        >
                          {actionLoadingId === rev.id ? '…' : 'Hide'}
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="admin-tab-btn is-active"
                          onClick={() => handleModerate(rev, 'APPROVE')}
                          disabled={actionLoadingId === rev.id}
                          style={{ fontSize: '0.75rem', padding: '0.25rem 0.55rem', marginRight: '0.35rem' }}
                          title="Approve review"
                        >
                          Approve
                        </button>
                      )}
                      <button
                        type="button"
                        className="admin-action-btn-reject"
                        onClick={() => setReviewToDelete(rev)}
                        disabled={actionLoadingId === rev.id}
                        style={{ fontSize: '0.75rem', padding: '0.25rem 0.55rem' }}
                        title="Permanently delete review"
                      >
                        Delete
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      {!isLoading && !error && total > PAGE_SIZE && (
        <div className="admin-pagination">
          <div className="admin-pagination-info">
            Page {page} of {totalPages}
          </div>
          <div className="admin-pagination-controls">
            <button
              type="button"
              className="admin-pagination-btn"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              Previous
            </button>
            <button
              type="button"
              className="admin-pagination-btn"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            >
              Next
            </button>
          </div>
        </div>
      )}
    </section>

    {/* Delete Review In-App Confirmation Modal */}
    {reviewToDelete && (
      <div
        className="admin-modal-overlay"
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-review-title"
        onClick={() => {
          if (actionLoadingId !== reviewToDelete.id) setReviewToDelete(null)
        }}
      >
        <div
          className="admin-card"
          style={{ maxWidth: 440, width: '100%', margin: 'auto', padding: '1.5rem' }}
          onClick={(e) => e.stopPropagation()}
        >
          <h3 id="delete-review-title" style={{ margin: 0, fontSize: '1.15rem' }}>
            Delete Review
          </h3>
          <p style={{ marginTop: '0.75rem', fontSize: '0.875rem', color: 'var(--text-secondary)' }}>
            Are you sure you want to permanently delete this review for <strong>{reviewToDelete.product_name}</strong> by <strong>{reviewToDelete.user_name}</strong>? This action cannot be undone.
          </p>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem', marginTop: '1.25rem' }}>
            <button
              type="button"
              className="admin-tab-btn"
              onClick={() => setReviewToDelete(null)}
              disabled={actionLoadingId === reviewToDelete.id}
            >
              Cancel
            </button>
            <button
              type="button"
              className="admin-action-btn-reject"
              onClick={handleConfirmDelete}
              disabled={actionLoadingId === reviewToDelete.id}
            >
              {actionLoadingId === reviewToDelete.id ? 'Deleting...' : 'Permanently Delete'}
            </button>
          </div>
        </div>
      </div>
    )}
  </div>
)
}
