import { useState, useEffect, useCallback } from 'react'
import type {
  AdminSupportQueryItem,
  SupportTicketStatus,
} from '../../types'
import * as adminService from '../../services/adminService'
import { AdminNotification } from '../notifications/AdminNotification'
import { formatDate, formatDateTime } from '../../../../shared/utils/date'
import { AdminDateFilter } from '../AdminDateFilter'

export interface AdminQueriesTabProps {
  onRefreshOverview?: () => void
  initialStatus?: string
}



/**
 * Helper to get user initials for avatar.
 */
function getInitials(name?: string): string {
  if (!name) return '?'
  const parts = name.trim().split(/\s+/)
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1][0]).toUpperCase()
  }
  return name.slice(0, 2).toUpperCase()
}

const STATUS_OPTIONS: { id: SupportTicketStatus; label: string }[] = [
  { id: 'OPEN', label: 'Open' },
  { id: 'IN_PROGRESS', label: 'In Progress' },
  { id: 'RESOLVED', label: 'Resolved' },
  { id: 'CLOSED', label: 'Closed' },
]

const PAGE_SIZE = 10

export function AdminQueriesTab({ onRefreshOverview, initialStatus = 'ALL' }: AdminQueriesTabProps) {
  // Data State
  const [queries, setQueries] = useState<AdminSupportQueryItem[]>([])
  const [totalRecords, setTotalRecords] = useState(0)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refreshTrigger, setRefreshTrigger] = useState(0)

  // Filter, Search, Sort & Pagination State
  const [statusFilter, setStatusFilter] = useState<string>(initialStatus)
  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [sortOrder, setSortOrder] = useState<'newest' | 'oldest'>('newest')
  const [currentPage, setCurrentPage] = useState(1)

  // Detail Modal State
  const [selectedQuery, setSelectedQuery] = useState<AdminSupportQueryItem | null>(null)
  const [isLoadingDetails, setIsLoadingDetails] = useState(false)
  const [showUnsavedConfirm, setShowUnsavedConfirm] = useState(false)

  // Reply Section State
  const [replyText, setReplyText] = useState('')
  const [isSendingReply, setIsSendingReply] = useState(false)
  const [replyError, setReplyError] = useState<string | null>(null)
  const [replySuccess, setReplySuccess] = useState<string | null>(null)
  const [retryingReplyId, setRetryingReplyId] = useState<number | null>(null)

  // Status State
  const [editStatus, setEditStatus] = useState<SupportTicketStatus>('OPEN')
  const [isUpdatingStatus, setIsUpdatingStatus] = useState(false)
  const [statusError, setStatusError] = useState<string | null>(null)
  const [statusSuccess, setStatusSuccess] = useState<string | null>(null)

  // Debounce search input (300ms)
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchInput.trim())
      setCurrentPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchInput])

  // Reset pagination when filters change
  const handleStatusFilterChange = (status: string) => {
    setStatusFilter(status)
    setCurrentPage(1)
  }

  const handleSortChange = (sort: 'newest' | 'oldest') => {
    setSortOrder(sort)
    setCurrentPage(1)
  }

  const handleClearFilters = () => {
    setStatusFilter('ALL')
    setSearchInput('')
    setDebouncedSearch('')
    setStartDate('')
    setEndDate('')
    setSortOrder('newest')
    setCurrentPage(1)
  }

  const isFiltered =
    statusFilter !== 'ALL' ||
    debouncedSearch !== '' ||
    sortOrder !== 'newest' ||
    Boolean(startDate) ||
    Boolean(endDate)

  // Fetch queries from API
  useEffect(() => {
    let isMounted = true
    const offset = (currentPage - 1) * PAGE_SIZE

    adminService
      .getAdminSupportQueries(
        statusFilter,
        debouncedSearch,
        sortOrder,
        PAGE_SIZE,
        offset,
        startDate || undefined,
        endDate || undefined
      )
      .then((data) => {
        if (isMounted) {
          setQueries(data.queries || [])
          setTotalRecords(data.total || 0)
          setIsLoading(false)
          setError(null)
        }
      })
      .catch((err) => {
        if (isMounted) {
          setIsLoading(false)
          setError(
            err instanceof Error
              ? err.message
              : 'Could not fetch support queries from the database.'
          )
        }
      })

    return () => {
      isMounted = false
    }
  }, [statusFilter, debouncedSearch, sortOrder, currentPage, refreshTrigger, startDate, endDate])

  const handleManualRefresh = () => {
    setIsLoading(true)
    setRefreshTrigger((v) => v + 1)
  }

  // Pagination bounds
  const totalPages = Math.max(1, Math.ceil(totalRecords / PAGE_SIZE))
  const startRecord = queries.length > 0 ? (currentPage - 1) * PAGE_SIZE + 1 : 0
  const endRecord = Math.min(currentPage * PAGE_SIZE, totalRecords)

  // Open & Close Details Modal
  const handleOpenDetail = useCallback(async (query: AdminSupportQueryItem) => {
    setSelectedQuery(query)
    setEditStatus((query.status as SupportTicketStatus) || 'OPEN')
    setReplyText('')
    setStatusError(null)
    setStatusSuccess(null)
    setReplyError(null)
    setReplySuccess(null)
    setIsLoadingDetails(true)

    try {
      const fullQuery = await adminService.getAdminSupportQuery(query.id)
      setSelectedQuery(fullQuery)
      setEditStatus((fullQuery.status as SupportTicketStatus) || 'OPEN')
    } catch {
      // Keep basic info if detail fetch fails
    } finally {
      setIsLoadingDetails(false)
    }
  }, [])

  const handleForceCloseDetail = useCallback(() => {
    setSelectedQuery(null)
    setStatusError(null)
    setStatusSuccess(null)
    setReplyError(null)
    setReplySuccess(null)
    setReplyText('')
    setShowUnsavedConfirm(false)
  }, [])

  const handleCloseDetail = useCallback(() => {
    if (isUpdatingStatus || isSendingReply) return

    const hasUnsavedReply = replyText.trim().length > 0
    const hasUnsavedStatus = editStatus !== selectedQuery?.status

    if (hasUnsavedReply || hasUnsavedStatus) {
      setShowUnsavedConfirm(true)
      return
    }

    handleForceCloseDetail()
  }, [isUpdatingStatus, isSendingReply, replyText, editStatus, selectedQuery, handleForceCloseDetail])

  // Escape key handler for modal and confirmation dialog
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isUpdatingStatus && !isSendingReply) {
        if (showUnsavedConfirm) {
          setShowUnsavedConfirm(false)
        } else if (selectedQuery) {
          handleCloseDetail()
        }
      }
    }
    if (selectedQuery || showUnsavedConfirm) {
      window.addEventListener('keydown', handleKeyDown)
    }
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [selectedQuery, showUnsavedConfirm, isUpdatingStatus, isSendingReply, handleCloseDetail])

  // 1. Submit Customer Reply Handler
  const handleSendReply = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedQuery || isSendingReply) return

    const cleanReply = replyText.trim()
    if (cleanReply.length < 2) {
      setReplyError('Reply message must contain at least 2 characters.')
      return
    }

    setIsSendingReply(true)
    setReplyError(null)
    setReplySuccess(null)

    try {
      const newReply = await adminService.sendAdminSupportQueryReply(
        selectedQuery.id,
        cleanReply
      )

      const updatedReplies = [...(selectedQuery.replies || []), newReply]

      const updatedQuery: AdminSupportQueryItem = {
        ...selectedQuery,
        replies: updatedReplies,
        updated_at: new Date().toISOString(),
      }

      setSelectedQuery(updatedQuery)
      setReplyText('')

      // Update queries list
      setQueries((prev) => prev.map((q) => (q.id === updatedQuery.id ? updatedQuery : q)))

      // Informative feedback
      if (newReply.delivery_status === 'SENT') {
        setReplySuccess(`Customer reply saved and delivered via email to ${selectedQuery.email}.`)
      } else {
        setReplySuccess(
          `Customer reply saved to ticket conversation history. (Note: Email delivery skipped — SMTP unconfigured in backend/.env)`
        )
      }

      if (onRefreshOverview) {
        onRefreshOverview()
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to send customer reply.'
      setReplyError(msg)
    } finally {
      setIsSendingReply(false)
    }
  }

  // 1b. Retry Customer Support Reply Notification Handler
  const handleRetryReplyNotification = async (replyId: number) => {
    if (!selectedQuery || retryingReplyId !== null) return
    setRetryingReplyId(replyId)
    setReplyError(null)
    setReplySuccess(null)

    try {
      const res = await adminService.retrySupportReplyNotification(selectedQuery.id, replyId)
      const updatedReplies = (selectedQuery.replies || []).map((r) =>
        r.id === replyId
          ? {
              ...r,
              delivery_status: res.delivery_status,
              email_sent: res.email_sent,
              delivery_error: res.delivery_error,
            }
          : r
      )
      const updatedQuery = {
        ...selectedQuery,
        replies: updatedReplies,
      }
      setSelectedQuery(updatedQuery)
      setQueries((prev) => prev.map((q) => (q.id === updatedQuery.id ? updatedQuery : q)))

      if (res.delivery_status === 'SENT' || res.email_sent) {
        setReplySuccess(`Notification retry delivered successfully to ${selectedQuery.email}.`)
      } else if (res.delivery_status === 'PENDING') {
        setReplySuccess('Notification retry scheduled for background delivery.')
      } else {
        setReplyError(`Notification retry failed: ${res.message || res.delivery_error || 'SMTP delivery failure'}`)
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to retry reply notification.'
      setReplyError(msg)
    } finally {
      setRetryingReplyId(null)
    }
  }

  // 2. Submit Status Update Handler
  const handleSaveStatusUpdate = async (e?: React.FormEvent) => {
    if (e) e.preventDefault()
    if (!selectedQuery || isUpdatingStatus) return

    setIsUpdatingStatus(true)
    setStatusError(null)
    setStatusSuccess(null)

    try {
      const updated = await adminService.updateAdminSupportQueryStatus(
        selectedQuery.id,
        editStatus
      )

      const fullUpdated: AdminSupportQueryItem = {
        ...updated,
        replies: selectedQuery.replies || updated.replies || [],
      }

      setSelectedQuery(fullUpdated)
      setStatusSuccess(`Ticket status updated to ${updated.status}.`)

      // Update in active queries list
      setQueries((prev) => prev.map((q) => (q.id === fullUpdated.id ? fullUpdated : q)))

      if (onRefreshOverview) {
        onRefreshOverview()
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to update support ticket.'
      setStatusError(msg)
    } finally {
      setIsUpdatingStatus(false)
    }
  }

  return (
    <div className="admin-tab-container">
      <AdminDateFilter
        startDate={startDate}
        endDate={endDate}
        onDateRangeChange={(start, end) => {
          setStartDate(start)
          setEndDate(end)
          setCurrentPage(1)
        }}
        isLoading={isLoading}
        title="Customer Support Queries"
        allowAll={true}
        className="admin-queries-date-filter"
      />

      {/* ---------------------------------------------------------------------- */}
      {/* TOOLBAR: STATUS TABS, SEARCH, SORTING, CLEAR FILTERS                   */}
      {/* ---------------------------------------------------------------------- */}
      <div className="admin-card" style={{ marginBottom: '1.25rem' }}>
        <div className="admin-toolbar" style={{ marginBottom: 0 }}>
          {/* Status Tabs */}
          <div className="admin-filter-tabs" role="tablist" aria-label="Status filter tabs">
            {[
              { id: 'ALL', label: 'All Queries' },
              { id: 'OPEN', label: 'Open' },
              { id: 'IN_PROGRESS', label: 'In Progress' },
              { id: 'RESOLVED', label: 'Resolved' },
              { id: 'CLOSED', label: 'Closed' },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={statusFilter === tab.id}
                className={`admin-tab-btn ${statusFilter === tab.id ? 'is-active' : ''}`}
                onClick={() => handleStatusFilterChange(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {/* Search, Sort and Action Controls */}
          <div style={{ display: 'flex', gap: '0.65rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {/* Search Input */}
            <div className="admin-search-wrapper" style={{ minWidth: '240px' }}>
              <input
                type="text"
                className="admin-search-input"
                placeholder="Search name, email, subject, or ID..."
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                aria-label="Search support queries"
              />
              {searchInput && (
                <button
                  type="button"
                  className="admin-search-clear"
                  onClick={() => setSearchInput('')}
                  title="Clear search"
                  aria-label="Clear search input"
                >
                  ✕
                </button>
              )}
            </div>

            {/* Sort Dropdown */}
            <select
              className="admin-input"
              value={sortOrder}
              onChange={(e) => handleSortChange(e.target.value as 'newest' | 'oldest')}
              aria-label="Sort queries by date"
              style={{
                padding: '0.45rem 0.85rem',
                fontSize: '0.84rem',
                height: '38px',
                width: 'auto',
                cursor: 'pointer',
              }}
            >
              <option value="newest">Sort: Newest First</option>
              <option value="oldest">Sort: Oldest First</option>
            </select>

            {/* Clear Filters Button */}
            {isFiltered && (
              <button
                type="button"
                className="admin-btn-secondary"
                onClick={handleClearFilters}
                style={{ padding: '0.45rem 0.75rem', fontSize: '0.82rem', height: '38px' }}
                title="Reset all search filters"
              >
                Clear Filters
              </button>
            )}
          </div>
        </div>
      </div>

      {/* ---------------------------------------------------------------------- */}
      {/* 3. INTERACTIVE QUERIES TABLE & MOBILE CARDS                            */}
      {/* ---------------------------------------------------------------------- */}
      <div className="admin-card">
        {/* Card Header & Results Counter */}
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginBottom: '1rem',
            flexWrap: 'wrap',
            gap: '0.5rem',
          }}
        >
          <div>
            <h2 className="admin-card-title" style={{ fontSize: '1.15rem' }}>
              Customer Support Queries
            </h2>
            <p className="admin-card-subtitle" style={{ fontSize: '0.82rem' }}>
              Review customer questions, feedback, and merchant support tickets stored in PostgreSQL.
            </p>
          </div>

          <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', fontWeight: 600 }}>
            {totalRecords > 0 ? (
              <span>
                Showing {startRecord} – {endRecord} of {totalRecords} queries
              </span>
            ) : null}
          </div>
        </div>

        {/* State 1: Error State */}
        {error ? (
          <div className="admin-state-box">
            <div
              className="admin-state-icon"
              style={{ backgroundColor: 'var(--status-danger-bg, rgba(239, 68, 68, 0.15))', color: 'var(--status-danger-text)' }}
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="8" x2="12" y2="12" />
                <line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
            </div>
            <div style={{ fontWeight: 700, color: 'var(--text-primary)', fontSize: '1.05rem' }}>
              Failed to Load Support Queries
            </div>
            <div className="admin-state-msg">{error}</div>
            <button
              type="button"
              className="admin-btn-retry"
              onClick={handleManualRefresh}
              style={{ marginTop: '1rem' }}
            >
              Retry Request
            </button>
          </div>
        ) : isLoading ? (
          /* State 2: Skeleton Loading State */
          <div style={{ padding: '0.5rem 0' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
              {[1, 2, 3, 4, 5].map((idx) => (
                <div
                  key={idx}
                  style={{
                    display: 'grid',
                    gridTemplateColumns: '80px 200px 1fr 120px 100px 90px',
                    gap: '1rem',
                    alignItems: 'center',
                    padding: '0.85rem 1rem',
                    borderRadius: '8px',
                    backgroundColor: 'var(--bg-surface-hover, rgba(0, 0, 0, 0.02))',
                  }}
                >
                  <div className="admin-skeleton-box" style={{ width: '50px' }} />
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                    <div className="admin-skeleton-box" style={{ width: '110px' }} />
                    <div className="admin-skeleton-box" style={{ width: '140px', height: '11px' }} />
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                    <div className="admin-skeleton-box" style={{ width: '75%' }} />
                    <div className="admin-skeleton-box" style={{ width: '45%', height: '11px' }} />
                  </div>
                  <div className="admin-skeleton-box" style={{ width: '80px', borderRadius: '9999px' }} />
                  <div className="admin-skeleton-box" style={{ width: '70px' }} />
                  <div className="admin-skeleton-box" style={{ width: '70px', borderRadius: '6px' }} />
                </div>
              ))}
            </div>
          </div>
        ) : queries.length === 0 ? (
          /* State 3: Empty State */
          <div className="admin-state-box">
            <div
              className="admin-state-icon"
              style={{ backgroundColor: 'var(--bg-muted)', color: 'var(--text-muted)' }}
            >
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
              </svg>
            </div>
            <div style={{ fontWeight: 700, color: 'var(--text-primary)', fontSize: '1.05rem' }}>
              No Support Queries Found
            </div>
            <div className="admin-state-msg">
              {isFiltered
                ? 'No support queries match your current filter, search query, or status criteria.'
                : 'No support queries have been submitted to the platform yet.'}
            </div>
            {isFiltered && (
              <button
                type="button"
                className="admin-btn-secondary"
                onClick={handleClearFilters}
                style={{ marginTop: '1rem' }}
              >
                Clear All Filters
              </button>
            )}
          </div>
        ) : (
          /* State 4: Data Available - Desktop Table & Mobile Cards */
          <>
            {/* Desktop / Tablet Table View */}
            <div className="admin-query-desktop-table" style={{ overflowX: 'auto' }}>
              <table className="admin-table">
                <thead>
                  <tr>
                    <th style={{ width: '90px' }}>Query ID</th>
                    <th style={{ width: '220px' }}>Submitter</th>
                    <th>Subject &amp; Message</th>
                    <th style={{ width: '130px' }}>Status</th>
                    <th style={{ width: '130px' }}>Date</th>
                    <th style={{ width: '120px', textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {queries.map((q) => (
                    <tr
                      key={q.id}
                      className="is-query-row"
                      onClick={() => handleOpenDetail(q)}
                      title="Click to view complete ticket details"
                    >
                      <td style={{ fontWeight: 800, color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                        {q.id}
                      </td>

                      <td>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                          <div className="admin-query-avatar">
                            {getInitials(q.name)}
                          </div>
                          <div style={{ minWidth: 0 }}>
                            <div
                              style={{
                                fontWeight: 700,
                                color: 'var(--text-primary)',
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                              }}
                            >
                              {q.name}
                            </div>
                            <div
                              style={{
                                fontSize: '0.74rem',
                                color: 'var(--text-muted)',
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                              }}
                            >
                              {q.email}
                            </div>
                          </div>
                        </div>
                      </td>

                      <td>
                        <div
                          style={{
                            fontWeight: 700,
                            color: 'var(--text-primary)',
                            fontSize: '0.9rem',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                            maxWidth: '360px',
                          }}
                          title={q.subject}
                        >
                          {q.subject}
                        </div>
                        <div
                          style={{
                            fontSize: '0.76rem',
                            color: 'var(--text-muted)',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            whiteSpace: 'nowrap',
                            maxWidth: '360px',
                            marginTop: '0.15rem',
                          }}
                        >
                          {q.message}
                        </div>
                      </td>

                      <td>
                        <span className={`admin-status-pill admin-status-${q.status}`}>
                          {q.status.replace('_', ' ')}
                        </span>
                      </td>

                      <td style={{ fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                        {formatDate(q.created_at)}
                      </td>

                      <td style={{ textAlign: 'right' }}>
                        <button
                          type="button"
                          className="admin-btn-secondary"
                          style={{
                            padding: '0.35rem 0.75rem',
                            fontSize: '0.78rem',
                            borderRadius: '6px',
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '0.35rem',
                          }}
                          onClick={(e) => {
                            e.stopPropagation()
                            handleOpenDetail(q)
                          }}
                        >
                          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                            <path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z" />
                            <circle cx="12" cy="12" r="3" />
                          </svg>
                          <span>View</span>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile Cards View (Below 768px) */}
            <div className="admin-query-mobile-list">
              {queries.map((q) => (
                <div
                  key={q.id}
                  className="admin-query-mobile-card"
                  onClick={() => handleOpenDetail(q)}
                >
                  <div className="admin-query-mobile-top">
                    <span style={{ fontWeight: 800, color: 'var(--text-muted)', fontSize: '0.82rem' }}>
                      {q.id}
                    </span>
                    <span className={`admin-status-pill admin-status-${q.status}`}>
                      {q.status.replace('_', ' ')}
                    </span>
                  </div>

                  <div>
                    <div className="admin-query-mobile-subject">{q.subject}</div>
                    <p className="admin-query-mobile-msg">{q.message}</p>
                  </div>

                  <div className="admin-query-mobile-meta">
                    <div>
                      <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{q.name}</span>
                      <span style={{ color: 'var(--text-muted)' }}> • {q.email}</span>
                    </div>
                    <span>{formatDate(q.created_at)}</span>
                  </div>

                  <button
                    type="button"
                    className="admin-btn-secondary"
                    style={{ width: '100%', padding: '0.5rem', fontSize: '0.82rem', marginTop: '0.2rem' }}
                    onClick={(e) => {
                      e.stopPropagation()
                      handleOpenDetail(q)
                    }}
                  >
                    View &amp; Update Ticket
                  </button>
                </div>
              ))}
            </div>

            {/* ---------------------------------------------------------------- */}
            {/* 4. PAGINATION CONTROLS                                           */}
            {/* ---------------------------------------------------------------- */}
            {totalRecords > PAGE_SIZE && (
              <div className="admin-pagination">
                <div className="admin-pagination-info">
                  Showing {startRecord} – {endRecord} of {totalRecords} queries
                </div>
                <div className="admin-pagination-controls">
                  <button
                    type="button"
                    className="admin-pagination-btn"
                    onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                    disabled={currentPage <= 1 || isLoading}
                    aria-label="Previous page"
                  >
                    ← Previous
                  </button>
                  <span className="admin-pagination-current">
                    {currentPage} / {totalPages}
                  </span>
                  <button
                    type="button"
                    className="admin-pagination-btn"
                    onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                    disabled={currentPage >= totalPages || isLoading}
                    aria-label="Next page"
                  >
                    Next →
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* ---------------------------------------------------------------------- */}
      {/* 5. REDESIGNED QUERY DETAILS & REPLY MODAL                              */}
      {/* ---------------------------------------------------------------------- */}
      {selectedQuery && (
        <div
          className="admin-modal-overlay"
          onClick={(e) => {
            if (e.target === e.currentTarget && !isUpdatingStatus && !isSendingReply) {
              handleCloseDetail()
            }
          }}
          role="dialog"
          aria-modal="true"
          aria-labelledby="query-detail-title"
        >
          <div className="admin-query-modal-card">
            {/* Modal Header */}
            <div className="admin-query-modal-header">
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.4rem', flexWrap: 'wrap' }}>
                  <span className="admin-modal-badge" style={{ margin: 0 }}>
                    Support Ticket {selectedQuery.id}
                  </span>
                  <span className={`admin-status-pill admin-status-${selectedQuery.status}`}>
                    {selectedQuery.status.replace('_', ' ')}
                  </span>
                  {isLoadingDetails && (
                    <span style={{ fontSize: '0.74rem', color: 'var(--text-muted)', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}>
                      <span className="admin-spinner" style={{ width: '12px', height: '12px' }} />
                      Loading history...
                    </span>
                  )}
                </div>
                <h3
                  id="query-detail-title"
                  className="admin-modal-title"
                  style={{
                    fontSize: '1.28rem',
                    lineHeight: '1.3',
                    margin: 0,
                    wordBreak: 'break-word',
                  }}
                >
                  {selectedQuery.subject}
                </h3>
              </div>

              <button
                type="button"
                className="admin-modal-close"
                onClick={handleCloseDetail}
                disabled={isUpdatingStatus || isSendingReply}
                aria-label="Close query details"
                style={{ flexShrink: 0 }}
              >
                ✕
              </button>
            </div>

            {/* Scrollable Modal Content */}
            <div className="admin-query-modal-body">
              {/* SECTION A: Submitter & Ticket Information Cards */}
              <div className="admin-query-meta-grid">
                {/* Submitter Info Card */}
                <div className="admin-query-meta-card">
                  <div className="admin-query-meta-title">Submitter Information</div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem' }}>
                    <div className="admin-query-modal-avatar">
                      {getInitials(selectedQuery.name)}
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 800, color: 'var(--text-primary)', fontSize: '0.92rem' }}>
                        {selectedQuery.name}
                      </div>
                      <div>
                        <a
                          href={`mailto:${selectedQuery.email}?subject=Re:%20[MarketHub%20Support%20${selectedQuery.id}]%20${encodeURIComponent(selectedQuery.subject)}`}
                          style={{
                            color: 'var(--color-lime-text)',
                            textDecoration: 'underline',
                            fontSize: '0.82rem',
                            wordBreak: 'break-all',
                          }}
                          title="Click to email user directly from your client"
                        >
                          {selectedQuery.email}
                        </a>
                      </div>
                    </div>
                  </div>

                  <div style={{ marginTop: '0.4rem' }}>
                    {selectedQuery.user_id ? (
                      <span className="admin-query-member-badge">
                        Registered Member (User ID {selectedQuery.user_id})
                      </span>
                    ) : (
                      <span className="admin-query-guest-badge">
                        Guest Visitor
                      </span>
                    )}
                  </div>
                </div>

                {/* Ticket Timeline Card */}
                <div className="admin-query-meta-card">
                  <div className="admin-query-meta-title">Ticket Timestamps &amp; Activity</div>
                  <div style={{ fontSize: '0.83rem', color: 'var(--text-secondary)' }}>
                    <strong>Submitted:</strong> {formatDateTime(selectedQuery.created_at)}
                  </div>
                  {selectedQuery.updated_at && (
                    <div style={{ fontSize: '0.83rem', color: 'var(--text-secondary)' }}>
                      <strong>Last Updated:</strong> {formatDateTime(selectedQuery.updated_at)}
                    </div>
                  )}
                  <div style={{ fontSize: '0.83rem', color: 'var(--text-secondary)', marginTop: '0.2rem' }}>
                    <strong>Replies Logged:</strong>{' '}
                    <span style={{ fontWeight: 700, color: 'var(--text-primary)' }}>
                      {selectedQuery.replies?.length || 0}
                    </span>
                  </div>
                </div>
              </div>

              {/* SECTION B: Customer Original Inquiry */}
              <div>
                <div className="admin-query-section-heading">
                  <span>Customer Inquiry</span>
                  <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 500 }}>
                    {formatDateTime(selectedQuery.created_at)}
                  </span>
                </div>
                <div className="admin-query-message-card">
                  {selectedQuery.message}
                </div>
              </div>

              {/* SECTION C: Conversation History (Previous Replies) */}
              {selectedQuery.replies && selectedQuery.replies.length > 0 && (
                <div>
                  <div className="admin-query-section-heading">
                    <span style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                      </svg>
                      <span>Conversation History ({selectedQuery.replies.length})</span>
                    </span>
                    <span style={{ fontSize: '0.74rem', color: 'var(--text-muted)', fontWeight: 500 }}>
                      Chronological Order
                    </span>
                  </div>

                  <div className="admin-query-history-list">
                    {selectedQuery.replies.map((reply, idx) => (
                      <div key={reply.id || idx} className="admin-query-reply-bubble">
                        <div className="admin-query-reply-header">
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                            <span className="admin-query-admin-avatar">
                              ✓
                            </span>
                            <span style={{ fontWeight: 800, color: 'var(--text-primary)' }}>
                              {reply.admin_name || 'MarketHub Administrator'}
                            </span>
                          </div>

                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                            {reply.email_sent || reply.delivery_status === 'SENT' ? (
                              <span className="admin-query-badge-delivered">
                                Delivered via Email
                              </span>
                            ) : reply.delivery_status === 'PENDING' ? (
                              <span
                                className="admin-query-badge-pending"
                                style={{
                                  backgroundColor: 'var(--status-warning-bg, rgba(245, 158, 11, 0.12))',
                                  color: 'var(--status-warning-text)',
                                  padding: '0.2rem 0.5rem',
                                  borderRadius: '4px',
                                  fontSize: '0.74rem',
                                  fontWeight: 600,
                                }}
                              >
                                ⏳ Queued for Email
                              </span>
                            ) : reply.delivery_status === 'FAILED' ? (
                              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}>
                                <span
                                  className="admin-query-badge-failed"
                                  style={{
                                    backgroundColor: 'var(--status-danger-bg, rgba(239, 68, 68, 0.12))',
                                    color: 'var(--status-danger-text)',
                                    padding: '0.2rem 0.5rem',
                                    borderRadius: '4px',
                                    fontSize: '0.74rem',
                                    fontWeight: 600,
                                  }}
                                  title={reply.delivery_error || 'Email delivery failed'}
                                >
                                  ⚠️ Email Failed
                                </span>
                                <button
                                  type="button"
                                  onClick={() => handleRetryReplyNotification(reply.id)}
                                  disabled={retryingReplyId === reply.id}
                                  style={{
                                    background: 'none',
                                    border: 'none',
                                    color: 'var(--status-success-text)',
                                    fontSize: '0.72rem',
                                    cursor: 'pointer',
                                    textDecoration: 'underline',
                                    padding: 0,
                                    fontWeight: 600,
                                  }}
                                  title="Retry email notification to customer"
                                >
                                  {retryingReplyId === reply.id ? 'Retrying...' : 'Retry Email'}
                                </button>
                              </span>
                            ) : (
                              <span
                                className="admin-query-badge-history"
                                title={reply.delivery_error || 'Saved to ticket history. SMTP was unconfigured at dispatch time.'}
                              >
                                Saved to History
                              </span>
                            )}
                            <span style={{ color: 'var(--text-muted)', fontSize: '0.74rem' }}>
                              {formatDateTime(reply.created_at)}
                            </span>
                          </div>
                        </div>

                        <div className="admin-query-reply-text">
                          {reply.message}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* SECTION D: Reply to Customer */}
              <div className="admin-query-reply-container">
                <div>
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.45rem',
                      fontWeight: 800,
                      fontSize: '0.92rem',
                      color: 'var(--text-primary)',
                      marginBottom: '0.2rem',
                    }}
                  >
                    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                    </svg>
                    <span>Reply to Customer</span>
                  </div>
                  <p className="admin-query-section-sub" style={{ margin: 0 }}>
                    Write an official response. Your reply is recorded in this ticket&apos;s conversation history and dispatched via email when SMTP is active.
                  </p>
                </div>

                {/* Reply Feedback Notifications with 3s auto-dismiss & manual close */}
                <AdminNotification
                  message={replyError}
                  type="error"
                  onClose={() => setReplyError(null)}
                  style={{ marginBottom: '0.85rem' }}
                />

                <AdminNotification
                  message={replySuccess}
                  type="success"
                  onClose={() => setReplySuccess(null)}
                  style={{ marginBottom: '0.85rem' }}
                />

                <form onSubmit={handleSendReply}>
                  <div style={{ marginBottom: '0.75rem' }}>
                    <textarea
                      className="admin-input"
                      rows={4}
                      placeholder={`Type your reply to ${selectedQuery.name} (${selectedQuery.email})...`}
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      disabled={isSendingReply}
                      style={{
                        resize: 'vertical',
                        minHeight: '105px',
                        fontFamily: 'inherit',
                        lineHeight: '1.5',
                        padding: '0.75rem 0.9rem',
                      }}
                      required
                    />
                  </div>

                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'flex-end',
                      gap: '0.5rem',
                    }}
                  >
                    {replyText && (
                      <button
                        type="button"
                        className="admin-btn-secondary"
                        onClick={() => setReplyText('')}
                        disabled={isSendingReply}
                        style={{ height: '36px', padding: '0.4rem 0.75rem', fontSize: '0.8rem' }}
                      >
                        Clear
                      </button>
                    )}

                    <button
                      type="submit"
                      className="admin-btn-primary"
                      disabled={!replyText.trim() || isSendingReply}
                      style={{
                        height: '36px',
                        padding: '0.4rem 1.1rem',
                        fontSize: '0.84rem',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '0.4rem',
                      }}
                    >
                      {isSendingReply ? (
                        <>
                          <span className="admin-spinner" style={{ width: '13px', height: '13px' }} />
                          <span>Sending Reply...</span>
                        </>
                      ) : (
                        <>
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                            <line x1="22" y1="2" x2="11" y2="13" />
                            <polygon points="22 2 15 22 11 13 2 9 22 2" fill="currentColor" />
                          </svg>
                          <span>Send Customer Reply</span>
                        </>
                      )}
                    </button>
                  </div>
                </form>
              </div>

              {/* SECTION E: Ticket Status Controls */}
              <div className="admin-card" style={{ padding: '1rem 1.25rem', marginTop: '0.5rem', background: 'var(--bg-card)' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.75rem' }}>
                  <div>
                    <div
                      style={{
                        fontSize: '0.76rem',
                        fontWeight: 800,
                        textTransform: 'uppercase',
                        letterSpacing: '0.04em',
                        color: 'var(--text-muted)',
                        marginBottom: '0.4rem',
                      }}
                    >
                      Ticket Status
                    </div>
                    <div className="admin-status-select-grid" style={{ marginBottom: 0 }}>
                      {STATUS_OPTIONS.map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          className={`admin-status-option-btn opt-${opt.id} ${editStatus === opt.id ? 'is-selected' : ''}`}
                          onClick={() => setEditStatus(opt.id)}
                          disabled={isUpdatingStatus}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                    <button
                      type="button"
                      className="admin-btn-primary"
                      onClick={() => handleSaveStatusUpdate()}
                      disabled={isUpdatingStatus || editStatus === selectedQuery.status}
                      style={{
                        minWidth: '150px',
                        height: '38px',
                        padding: '0.45rem 1.2rem',
                        fontSize: '0.84rem',
                        display: 'inline-flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        gap: '0.4rem',
                      }}
                    >
                      {isUpdatingStatus ? (
                        <>
                          <span className="admin-spinner" style={{ width: '13px', height: '13px' }} />
                          <span>Updating...</span>
                        </>
                      ) : (
                        'Update Status'
                      )}
                    </button>
                  </div>
                </div>

                {/* Status Notifications */}
                <AdminNotification
                  message={statusError}
                  type="error"
                  onClose={() => setStatusError(null)}
                  style={{ marginTop: '0.75rem' }}
                />

                <AdminNotification
                  message={statusSuccess}
                  type="success"
                  onClose={() => setStatusSuccess(null)}
                  style={{ marginTop: '0.75rem' }}
                />
              </div>
            </div>

            {/* Modal Footer */}
            <div className="admin-query-modal-footer">
              <button
                type="button"
                className="admin-btn-secondary"
                onClick={handleCloseDetail}
                disabled={isUpdatingStatus || isSendingReply}
                style={{ padding: '0.55rem 1.25rem' }}
              >
                Close Window
              </button>
            </div>
          </div>
        </div>
      )}

      {/* In-App Confirmation Modal: Unsaved Changes */}
      {showUnsavedConfirm && (
        <div
          className="admin-modal-overlay"
          style={{ zIndex: 1200 }}
          role="presentation"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setShowUnsavedConfirm(false)
          }}
        >
          <div
            className="admin-modal-card"
            style={{
              maxWidth: '460px',
              width: '92%',
              margin: 'auto',
              padding: '1.5rem',
              boxShadow: 'var(--admin-shadow-lg, 0 20px 25px -5px rgba(0, 0, 0, 0.2))',
              borderRadius: '12px',
              border: '1px solid var(--border-color)',
              backgroundColor: 'var(--bg-surface, var(--bg-secondary))',
            }}
            role="dialog"
            aria-modal="true"
            aria-labelledby="unsaved-changes-dialog-title"
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
              <h3 id="unsaved-changes-dialog-title" style={{ margin: 0, fontSize: '1.15rem', color: 'var(--status-warning-text)' }}>
                Discard Unsaved Changes?
              </h3>
              <button
                type="button"
                className="admin-icon-btn"
                onClick={() => setShowUnsavedConfirm(false)}
                aria-label="Close dialog"
              >
                ✕
              </button>
            </div>
            <p style={{ fontSize: '0.88rem', color: 'var(--text-secondary)', lineHeight: 1.5, margin: '0 0 1.25rem 0' }}>
              You have an unsaved reply message or status edit in ticket <strong>{selectedQuery?.id}</strong>. Are you sure you want to close without saving?
            </p>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
              <button
                type="button"
                className="admin-btn-secondary"
                onClick={() => setShowUnsavedConfirm(false)}
              >
                Keep Editing
              </button>
              <button
                type="button"
                className="admin-action-btn-reject"
                onClick={handleForceCloseDetail}
              >
                Discard &amp; Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
