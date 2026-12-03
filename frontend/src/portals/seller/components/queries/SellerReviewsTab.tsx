import { useState, useMemo, useEffect } from 'react'
import type { CustomerReviewItem, SellerReviewsSummary } from '../../types'
import { replyToSellerReview } from '../../services/sellerService'
import { SellerNotification } from '../notifications/SellerNotification'
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification'
import { formatDate } from '../../../../shared/utils/date'
import { AIReplyCopilotBar } from './AIReplyCopilotBar'

interface SellerReviewsTabProps {
  reviews?: CustomerReviewItem[]
  totalReviews?: number
  summary?: SellerReviewsSummary
  shopName?: string
  isLoading?: boolean
  onReplyReview?: (reviewId: number, response: string) => Promise<boolean>
  onReviewsQuery?: (page: number, rating?: number | 'ALL', search?: string) => Promise<void>
}

export function SellerReviewsTab({
  reviews = [],
  totalReviews,
  summary: serverSummary,
  shopName,
  isLoading = false,
  onReplyReview,
  onReviewsQuery,
}: SellerReviewsTabProps) {
  const [ratingFilter, setRatingFilter] = useState<number | 'ALL'>('ALL')
  const [onlyNeedsResponse, setOnlyNeedsResponse] = useState(false)
  const [sortBy, setSortBy] = useState<'NEWEST' | 'HIGHEST' | 'LOWEST'>('NEWEST')
  const [searchTerm, setSearchTerm] = useState('')
  const [currentPage, setCurrentPage] = useState(1)
  const pageSize = 10

  const needsResponseCount = useMemo(
    () => reviews.filter((r) => !r.seller_response || !r.seller_response.trim()).length,
    [reviews]
  )

  // Trigger server-side query on page, rating filter, or search changes
  useEffect(() => {
    if (!onReviewsQuery) return
    const timer = window.setTimeout(() => {
      void onReviewsQuery(currentPage, ratingFilter, searchTerm)
    }, searchTerm ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [currentPage, ratingFilter, searchTerm, onReviewsQuery])

  // Reply modal state
  const [replyingReview, setReplyingReview] = useState<CustomerReviewItem | null>(null)
  const [replyText, setReplyText] = useState('')
  const [isSubmittingReply, setIsSubmittingReply] = useState(false)
  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3000)

  // Compute metrics from server summary across all seller reviews, or fallback to review list
  const summary = useMemo(() => {
    if (serverSummary && serverSummary.total_reviews !== undefined) {
      return {
        average: serverSummary.average_rating,
        total: serverSummary.total_reviews,
        distribution: serverSummary.rating_distribution.map((d) => ({
          stars: d.stars,
          count: d.count,
          pct: d.percentage,
        })),
      }
    }
    const total = reviews.length
    if (total === 0) {
      return {
        average: 0,
        total: 0,
        distribution: [5, 4, 3, 2, 1].map((stars) => ({
          stars,
          count: 0,
          pct: 0,
        })),
      }
    }

    const sum = reviews.reduce((acc, r) => acc + (r.rating || 0), 0)
    const average = Number((sum / total).toFixed(1))

    const distribution = [5, 4, 3, 2, 1].map((stars) => {
      const count = reviews.filter((r) => Math.round(r.rating) === stars).length
      return {
        stars,
        count,
        pct: total > 0 ? Math.round((count / total) * 100) : 0,
      }
    })

    return { average, total, distribution }
  }, [reviews, serverSummary])

  // Filter and sort reviews
  const filteredReviews = useMemo(() => {
    if (onReviewsQuery) return reviews
    return reviews
      .filter((review) => {
        if (onlyNeedsResponse && (review.seller_response && review.seller_response.trim())) {
          return false
        }
        if (ratingFilter !== 'ALL' && Math.round(review.rating) !== ratingFilter) {
          return false
        }
        if (searchTerm.trim()) {
          const q = searchTerm.toLowerCase()
          const nameMatch = review.customer_name?.toLowerCase().includes(q)
          const prodMatch = review.product_name?.toLowerCase().includes(q)
          const textMatch = review.review_text?.toLowerCase().includes(q)
          const titleMatch = review.review_title?.toLowerCase().includes(q)
          if (!nameMatch && !prodMatch && !textMatch && !titleMatch) {
            return false
          }
        }
        return true
      })
      .sort((a, b) => {
        if (sortBy === 'HIGHEST') return b.rating - a.rating
        if (sortBy === 'LOWEST') return a.rating - b.rating
        // NEWEST
        const dateA = new Date(a.created_at).getTime() || 0
        const dateB = new Date(b.created_at).getTime() || 0
        return dateB - dateA
      })
  }, [reviews, ratingFilter, onlyNeedsResponse, sortBy, searchTerm, onReviewsQuery])

  const isServerPaged = Boolean(onReviewsQuery)
  const totalRecords = isServerPaged ? (totalReviews ?? reviews.length) : filteredReviews.length
  const totalPages = Math.ceil(totalRecords / pageSize) || 1
  const displayedReviews = useMemo(() => {
    if (isServerPaged) return reviews
    const startIndex = (currentPage - 1) * pageSize
    return filteredReviews.slice(startIndex, startIndex + pageSize)
  }, [isServerPaged, reviews, filteredReviews, currentPage, pageSize])

  const handleOpenReplyModal = (review: CustomerReviewItem) => {
    setReplyingReview(review)
    setReplyText(review.seller_response || '')
  }

  const handleCloseReplyModal = () => {
    if (isSubmittingReply) return
    setReplyingReview(null)
    setReplyText('')
  }

  const handleSubmitReply = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!replyingReview || !replyText.trim()) return

    setIsSubmittingReply(true)
    try {
      if (onReplyReview) {
        const ok = await onReplyReview(replyingReview.id, replyText.trim())
        if (!ok) throw new Error('Failed to post reply')
      } else {
        await replyToSellerReview(replyingReview.id, replyText.trim())
      }
      showSuccess('Your merchant response has been published successfully.')
      handleCloseReplyModal()
      if (onReviewsQuery) {
        await onReviewsQuery(currentPage, ratingFilter, searchTerm)
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to publish response'
      showError(msg)
    } finally {
      setIsSubmittingReply(false)
    }
  }

  return (
    <div className="seller-reviews-tab">
      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />

      {/* Overview / Rating Summary Card */}
      <div className="seller-card" style={{ marginBottom: '1.5rem' }}>
        <div className="seller-card-header">
          <div>
            <h2 className="seller-card-title">Customer Reviews & Ratings</h2>
            <p className="seller-card-subtitle">
              Authentic feedback from verified customers for {shopName ? <strong>{shopName}</strong> : 'your shop'}.
            </p>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
            <span className="status-pill info">
              Scope: Authorized Seller Products
            </span>
          </div>
        </div>

        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
            gap: '1.5rem',
            alignItems: 'center',
            paddingTop: '0.5rem',
          }}
        >
          {/* Average Rating Block */}
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '1.5rem',
              backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
              borderRadius: '12px',
              border: '1px solid var(--border-subtle, rgba(0,0,0,0.06))',
              textAlign: 'center',
            }}
          >
            <div
              style={{
                fontSize: '2rem',
                fontWeight: 700,
                color: 'var(--text-primary, #1A1D1F)',
                lineHeight: 1.1,
              }}
            >
              {summary.average > 0 ? summary.average.toFixed(1) : '—'}
            </div>
            <div style={{ display: 'flex', gap: '3px', margin: '0.4rem 0', color: 'var(--status-warning-text, #F59E0B)' }}>
              {[1, 2, 3, 4, 5].map((star) => (
                <span
                  key={star}
                  style={{
                    fontSize: '1.25rem',
                    color: star <= Math.round(summary.average) ? 'var(--status-warning-text, #F59E0B)' : 'var(--border-medium, #D1D5DB)',
                  }}
                >
                  ★
                </span>
              ))}
            </div>
            <div style={{ fontSize: '0.85rem', color: 'var(--text-muted, #6C727A)' }}>
              {summary.total} {summary.total === 1 ? 'customer review' : 'customer reviews'}
            </div>
          </div>

          {/* Rating Distribution Breakdown */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}>
            {summary.distribution.map(({ stars, count, pct }) => (
              <div
                key={stars}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.75rem',
                  fontSize: '0.82rem',
                }}
              >
                <button
                  type="button"
                  onClick={() => {
                    setRatingFilter(ratingFilter === stars ? 'ALL' : stars)
                    setCurrentPage(1)
                  }}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '0.25rem',
                    width: '65px',
                    background: 'none',
                    border: 'none',
                    color: ratingFilter === stars ? 'var(--text-primary)' : 'var(--text-muted)',
                    fontWeight: ratingFilter === stars ? 700 : 500,
                    cursor: 'pointer',
                    textAlign: 'left',
                    padding: 0,
                  }}
                >
                  <span>{stars}</span>
                  <span style={{ color: 'var(--status-warning-text, #F59E0B)' }}>★</span>
                </button>

                <div
                  style={{
                    flex: 1,
                    height: '8px',
                    backgroundColor: 'var(--bg-surface-hover, #E5E7EB)',
                    borderRadius: '999px',
                    overflow: 'hidden',
                  }}
                >
                  <div
                    style={{
                      height: '100%',
                      width: `${pct}%`,
                      backgroundColor: '#059669',
                      borderRadius: '999px',
                      transition: 'width 0.3s ease',
                    }}
                  />
                </div>

                <div
                  style={{
                    width: '45px',
                    textAlign: 'right',
                    color: 'var(--text-muted, #6C727A)',
                    fontSize: '0.78rem',
                  }}
                >
                  {count}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div className="seller-card">
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '1rem',
            marginBottom: '1.25rem',
          }}
        >
          {/* Search Box */}
          <div className="seller-search-box" style={{ maxWidth: '380px', flex: 1 }}>
            <svg
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="#8D9088"
              strokeWidth="2"
            >
              <circle cx="11" cy="11" r="8" />
              <path d="m21 21-4.3-4.3" />
            </svg>
            <input
              type="text"
              placeholder="Search reviews by product, customer, or keyword..."
              value={searchTerm}
              onChange={(e) => {
                setSearchTerm(e.target.value)
                setCurrentPage(1)
              }}
            />
          </div>

          {/* Controls: Rating Filter Tabs & Sort Dropdown */}
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0.75rem' }}>
            <div className="seller-filter-tabs">
              <button
                type="button"
                className={`seller-tab-btn ${ratingFilter === 'ALL' && !onlyNeedsResponse ? 'is-active' : ''}`}
                onClick={() => {
                  setRatingFilter('ALL')
                  setOnlyNeedsResponse(false)
                  setCurrentPage(1)
                }}
              >
                All
              </button>
              <button
                type="button"
                className={`seller-tab-btn ${onlyNeedsResponse ? 'is-active' : ''}`}
                onClick={() => {
                  setOnlyNeedsResponse(!onlyNeedsResponse)
                  setCurrentPage(1)
                }}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '0.35rem',
                  fontWeight: 600,
                  ...(needsResponseCount > 0 && !onlyNeedsResponse
                    ? { color: 'var(--status-warning-text, #D97706)' }
                    : {}),
                }}
              >
                <span>⚡ Needs Response</span>
                {needsResponseCount > 0 && (
                  <span
                    style={{
                      backgroundColor: onlyNeedsResponse ? 'var(--text-primary)' : 'var(--status-warning-bg, #FEF3C7)',
                      color: onlyNeedsResponse ? 'var(--bg-surface)' : 'var(--status-warning-text, #B45309)',
                      padding: '0.1rem 0.45rem',
                      borderRadius: '999px',
                      fontSize: '0.72rem',
                      fontWeight: 700,
                    }}
                  >
                    {needsResponseCount}
                  </span>
                )}
              </button>
              {[5, 4, 3, 2, 1].map((r) => (
                <button
                  key={r}
                  type="button"
                  className={`seller-tab-btn ${ratingFilter === r && !onlyNeedsResponse ? 'is-active' : ''}`}
                  onClick={() => {
                    setRatingFilter(r)
                    setCurrentPage(1)
                  }}
                >
                  {r} ★
                </button>
              ))}
            </div>

            <select
              value={sortBy}
              onChange={(e) => {
                setSortBy(e.target.value as 'NEWEST' | 'HIGHEST' | 'LOWEST')
                setCurrentPage(1)
              }}
              style={{
                padding: '0.45rem 0.85rem',
                borderRadius: '8px',
                border: '1px solid var(--border-medium, rgba(0,0,0,0.15))',
                backgroundColor: 'var(--bg-surface, #FFFFFF)',
                color: 'var(--text-primary, #1A1D1F)',
                fontSize: '0.82rem',
                cursor: 'pointer',
              }}
            >
              <option value="NEWEST">Sort: Most Recent</option>
              <option value="HIGHEST">Sort: Highest Rating</option>
              <option value="LOWEST">Sort: Lowest Rating</option>
            </select>
          </div>
        </div>

        {/* Content State: Loading, Empty, or Reviews List */}
        {isLoading ? (
          <div style={{ textAlign: 'center', padding: '3rem 1rem' }}>
            <div className="seller-spinner" style={{ margin: '0 auto 1rem' }} />
            <p style={{ color: 'var(--text-muted)' }}>Loading reviews...</p>
          </div>
        ) : displayedReviews.length === 0 ? (
          <div
            style={{
              padding: '3.5rem 1.5rem',
              textAlign: 'center',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
              borderRadius: '12px',
              border: '1px dashed var(--border-medium, rgba(0,0,0,0.15))',
            }}
          >
            <div
              style={{
                width: '48px',
                height: '48px',
                borderRadius: '50%',
                backgroundColor: 'var(--bg-surface-hover, #F1F5F9)',
                color: 'var(--text-muted, #64748B)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: '1.5rem',
                marginBottom: '0.85rem',
              }}
            >
              ⭐
            </div>
            <h3
              style={{
                fontSize: '1.1rem',
                fontWeight: 700,
                color: 'var(--text-primary, #1A1D1F)',
                margin: '0 0 0.5rem',
              }}
            >
              {totalRecords === 0 && ratingFilter === 'ALL' && !searchTerm
                ? 'No Customer Reviews Yet'
                : 'No reviews match your filter criteria'}
            </h3>
            <p
              style={{
                fontSize: '0.86rem',
                color: 'var(--text-muted, #6C727A)',
                maxWidth: '460px',
                lineHeight: 1.5,
                margin: '0 0 1.25rem',
              }}
            >
              {totalRecords === 0 && ratingFilter === 'ALL' && !searchTerm
                ? 'Once verified customers complete purchases and leave feedback on your boutique products, their verified reviews, ratings, and customer comments will appear here.'
                : 'Try adjusting your search keyword or clearing rating filters to see more customer reviews.'}
            </p>

            {ratingFilter !== 'ALL' || searchTerm.trim() ? (
              <button
                type="button"
                className="seller-btn-secondary"
                onClick={() => {
                  setRatingFilter('ALL')
                  setSearchTerm('')
                }}
              >
                Clear Filters
              </button>
            ) : (
              <div
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '0.5rem',
                  padding: '0.4rem 0.85rem',
                  borderRadius: '6px',
                  backgroundColor: 'var(--bg-surface, #FFFFFF)',
                  border: '1px solid var(--border-subtle, rgba(0,0,0,0.08))',
                  fontSize: '0.78rem',
                  color: 'var(--text-muted, #6C727A)',
                }}
              >
                <span>
                  Customer reviews are strictly isolated to products listed by your merchant account.
                </span>
              </div>
            )}
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
            {displayedReviews.map((review) => (
              <div
                key={review.id}
                style={{
                  padding: '1.25rem',
                  borderRadius: '10px',
                  border: '1px solid var(--border-subtle, rgba(0,0,0,0.08))',
                  backgroundColor: 'var(--bg-surface, #FFFFFF)',
                  transition: 'box-shadow 0.15s ease',
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    flexWrap: 'wrap',
                    gap: '0.5rem',
                    marginBottom: '0.5rem',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                    <div
                      style={{
                        width: '32px',
                        height: '32px',
                        borderRadius: '4px',
                        backgroundColor: 'var(--bg-surface-hover, #F1F5F9)',
                        color: 'var(--text-secondary, #374151)',
                        border: '1px solid var(--border-subtle, rgba(0,0,0,0.08))',
                        fontWeight: 600,
                        fontSize: '0.8rem',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                      }}
                    >
                      {review.customer_name ? review.customer_name.charAt(0).toUpperCase() : 'C'}
                    </div>
                    <div>
                      <div
                        style={{
                          fontWeight: 700,
                          fontSize: '0.9rem',
                          color: 'var(--text-primary)',
                        }}
                      >
                        {review.customer_name || 'Verified Buyer'}
                      </div>
                      {review.product_name && (
                        <div
                          style={{
                            fontSize: '0.78rem',
                            color: 'var(--text-muted)',
                          }}
                        >
                          Reviewed: <em>{review.product_name}</em>
                        </div>
                      )}
                    </div>
                  </div>

                  <div style={{ textAlign: 'right' }}>
                    <div style={{ display: 'flex', gap: '2px', color: 'var(--status-warning-text, #F59E0B)' }}>
                      {[1, 2, 3, 4, 5].map((s) => (
                        <span key={s} style={{ fontSize: '1rem', color: s <= review.rating ? 'var(--status-warning-text, #F59E0B)' : 'var(--border-medium, #D1D5DB)' }}>
                          ★
                        </span>
                      ))}
                    </div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
                      {review.created_at ? formatDate(review.created_at) : 'Recent'}
                    </div>
                  </div>
                </div>

                {review.review_title && (
                  <h4
                    style={{
                      fontSize: '0.92rem',
                      fontWeight: 700,
                      margin: '0.5rem 0 0.25rem',
                      color: 'var(--text-primary)',
                    }}
                  >
                    {review.review_title}
                  </h4>
                )}

                <p
                  style={{
                    fontSize: '0.86rem',
                    lineHeight: 1.5,
                    color: 'var(--text-primary)',
                    margin: '0.4rem 0',
                  }}
                >
                  {review.review_text}
                </p>

                {review.seller_response && (
                  <div
                    style={{
                      marginTop: '0.75rem',
                      padding: '0.75rem 1rem',
                      borderRadius: '6px',
                      backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
                      borderLeft: '3px solid #059669',
                      fontSize: '0.82rem',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        fontWeight: 700,
                        color: 'var(--text-primary)',
                        marginBottom: '0.2rem',
                      }}
                    >
                      <span>Seller Response:</span>
                      {review.seller_response_at && (
                        <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)', fontWeight: 400 }}>
                          {formatDate(review.seller_response_at)}
                        </span>
                      )}
                    </div>
                    <div style={{ color: 'var(--text-muted)' }}>{review.seller_response}</div>
                  </div>
                )}

                <div style={{ marginTop: '0.75rem', display: 'flex', justifyContent: 'flex-end' }}>
                  <button
                    type="button"
                    className="seller-btn-secondary"
                    style={{
                      padding: '0.35rem 0.75rem',
                      fontSize: '0.78rem',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '0.35rem',
                    }}
                    onClick={() => handleOpenReplyModal(review)}
                  >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                    </svg>
                    <span>{review.seller_response ? 'Edit Response' : 'Reply as Merchant'}</span>
                  </button>
                </div>
              </div>
            ))}

            {/* Pagination Controls */}
            {totalPages > 1 && (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: '1rem',
                  marginTop: '1rem',
                  paddingTop: '1rem',
                  borderTop: '1px solid var(--border-subtle, rgba(0,0,0,0.08))',
                }}
              >
                <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                  Showing {(currentPage - 1) * pageSize + (totalRecords > 0 ? 1 : 0)} to{' '}
                  {Math.min(currentPage * pageSize, totalRecords)} of {totalRecords} reviews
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
          </div>
        )}
      </div>

      {/* Reply Modal */}
      {replyingReview && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(0, 0, 0, 0.65)',
            backdropFilter: 'blur(3px)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 9999,
            padding: '1rem',
          }}
          onClick={handleCloseReplyModal}
        >
          <div
            style={{
              backgroundColor: 'var(--bg-surface, #FFFFFF)',
              color: 'var(--text-primary, #1A1D1F)',
              borderRadius: '14px',
              border: '1px solid var(--border-medium, rgba(0,0,0,0.12))',
              maxWidth: '540px',
              width: '100%',
              padding: '1.75rem',
              boxShadow: '0 20px 40px rgba(0,0,0,0.25)',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1rem' }}>
              <div>
                <h3 style={{ fontSize: '1.1rem', fontWeight: 800, margin: 0 }}>
                  {replyingReview.seller_response ? 'Edit Merchant Response' : 'Reply to Customer Review'}
                </h3>
                <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '0.2rem 0 0' }}>
                  Response will be displayed publicly under this verified customer review.
                </p>
              </div>
              <button
                type="button"
                onClick={handleCloseReplyModal}
                disabled={isSubmittingReply}
                style={{
                  background: 'none',
                  border: 'none',
                  fontSize: '1.25rem',
                  cursor: 'pointer',
                  color: 'var(--text-muted)',
                  padding: '0.25rem',
                }}
              >
                ✕
              </button>
            </div>

            {/* Customer Review Summary Card */}
            <div
              style={{
                backgroundColor: 'var(--bg-surface-hover, #F8F9FA)',
                borderRadius: '8px',
                padding: '0.85rem 1rem',
                marginBottom: '1.25rem',
                border: '1px solid var(--border-subtle, rgba(0,0,0,0.06))',
                fontSize: '0.82rem',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.25rem' }}>
                <span style={{ fontWeight: 700 }}>{replyingReview.customer_name || 'Buyer'}</span>
                <span style={{ color: 'var(--status-warning-text, #F59E0B)' }}>{'★'.repeat(Math.round(replyingReview.rating))}</span>
              </div>
              {replyingReview.product_name && (
                <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginBottom: '0.35rem' }}>
                  Product: {replyingReview.product_name}
                </div>
              )}
              <div style={{ fontStyle: 'italic', color: 'var(--text-primary)' }}>
                "{replyingReview.review_text.length > 140
                  ? replyingReview.review_text.substring(0, 140) + '...'
                  : replyingReview.review_text}"
              </div>
            </div>

            <form onSubmit={handleSubmitReply}>
              <label
                htmlFor="seller-review-reply-text"
                style={{
                  display: 'block',
                  fontSize: '0.82rem',
                  fontWeight: 700,
                  marginBottom: '0.4rem',
                }}
              >
                Your Public Reply:
              </label>
              <AIReplyCopilotBar
                key={replyingReview.id}
                targetType="review"
                targetId={replyingReview.id}
                defaultTone={Math.round(replyingReview.rating) <= 3 ? 'apologetic' : 'friendly'}
                existingDraft={replyText}
                disabled={isSubmittingReply}
                onDraftReady={(draft) => setReplyText(draft)}
              />
              <textarea
                id="seller-review-reply-text"
                rows={4}
                value={replyText}
                onChange={(e) => setReplyText(e.target.value)}
                placeholder="Thank the customer, provide helpful context, or address any concerns..."
                required
                maxLength={1000}
                style={{
                  width: '100%',
                  padding: '0.75rem',
                  borderRadius: '8px',
                  border: '1px solid var(--border-medium, rgba(0,0,0,0.15))',
                  backgroundColor: 'var(--bg-surface, #FFFFFF)',
                  color: 'var(--text-primary)',
                  fontSize: '0.85rem',
                  resize: 'vertical',
                  boxSizing: 'border-box',
                  fontFamily: 'inherit',
                  outline: 'none',
                }}
              />
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  fontSize: '0.72rem',
                  color: 'var(--text-muted)',
                  marginTop: '0.3rem',
                  marginBottom: '1.25rem',
                }}
              >
                <span>Keep responses professional, courteous, and transparent.</span>
                <span>{replyText.length}/1000</span>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
                <button
                  type="button"
                  className="seller-btn-secondary"
                  onClick={handleCloseReplyModal}
                  disabled={isSubmittingReply}
                  style={{ padding: '0.5rem 1rem', fontSize: '0.85rem' }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="seller-btn-primary"
                  disabled={isSubmittingReply || !replyText.trim()}
                  style={{ padding: '0.5rem 1.25rem', fontSize: '0.85rem' }}
                >
                  {isSubmittingReply ? 'Publishing...' : 'Publish Response'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
