import { useState, useEffect, useCallback, useMemo } from 'react'
import type { AdminAuditLogItem, AdminAuditLogStats } from '../../types'
import { getAdminAuditLogs } from '../../services/adminService'
import { formatDateTime } from '../../../../shared/utils/date'

const PAGE_SIZE = 10

const SENSITIVE_KEY_PATTERN = /(password|hash|token|secret|credential|key|auth)/i

/**
 * Recursively redacts sensitive keys such as passwords, tokens, or hashes from audit objects.
 */
function sanitizeAuditPayload(data: unknown): unknown {
  if (data === null || data === undefined) return data
  if (typeof data !== 'object') return data

  if (Array.isArray(data)) {
    return data.map((item) => sanitizeAuditPayload(item))
  }

  const sanitized: Record<string, unknown> = {}
  for (const [key, val] of Object.entries(data as Record<string, unknown>)) {
    if (SENSITIVE_KEY_PATTERN.test(key)) {
      sanitized[key] = '[REDACTED]'
    } else if (typeof val === 'object' && val !== null) {
      sanitized[key] = sanitizeAuditPayload(val)
    } else {
      sanitized[key] = val
    }
  }
  return sanitized
}

function formatDate(iso?: string | null): string {
  if (!iso) return '—'
  return formatDateTime(iso)
}

function formatReadableAction(action: string): { label: string; isSecurity: boolean } {
  const isSecurity =
    /suspend|security|lock|block|reactivate/i.test(action) ||
    action === 'seller.suspended' ||
    action === 'seller.reactivated'

  switch (action) {
    case 'seller.suspended':
      return { label: 'Seller Suspended', isSecurity: true }
    case 'seller.reactivated':
      return { label: 'Seller Reactivated', isSecurity: false }
    case 'seller_application.reviewed':
      return { label: 'Application Reviewed', isSecurity: false }
    case 'seller_application.notification_sent':
      return { label: 'Notification Sent', isSecurity: false }
    case 'category.created':
      return { label: 'Category Created', isSecurity: false }
    case 'category.updated':
      return { label: 'Category Updated', isSecurity: false }
    case 'category.deleted':
      return { label: 'Category Deleted', isSecurity: false }
    case 'deal.paused':
    case 'PAUSE_SELLER_DEAL':
      return { label: 'Deal Paused', isSecurity: false }
    case 'deal.resumed':
    case 'RESUME_SELLER_DEAL':
      return { label: 'Deal Resumed', isSecurity: false }
    case 'deal.ended':
    case 'END_SELLER_DEAL':
      return { label: 'Deal Ended', isSecurity: false }
    case 'APPROVE_SELLER_OFFER':
      return { label: 'Offer Approved', isSecurity: false }
    case 'REJECT_SELLER_OFFER':
      return { label: 'Offer Rejected', isSecurity: false }
    case 'platform_setting.updated':
      return { label: 'Setting Updated', isSecurity: false }
    case 'product.moderated':
      return { label: 'Product Moderated', isSecurity: false }
    case 'support_query.updated':
      return { label: 'Support Query Updated', isSecurity: false }
    case 'support_query.replied':
      return { label: 'Support Reply Sent', isSecurity: false }
    default: {
      const formatted = action
        .split('.')
        .map((part) => part.replace(/_/g, ' '))
        .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
        .join(' — ')
      return { label: formatted, isSecurity }
    }
  }
}

function formatEntityType(entityType: string): string {
  switch (entityType) {
    case 'seller':
      return 'Seller'
    case 'seller_application':
      return 'Application'
    case 'category':
      return 'Category'
    case 'seller_offer':
      return 'Seller Deal'
    case 'product':
      return 'Product'
    case 'platform_setting':
      return 'Platform Setting'
    case 'support_query':
      return 'Support Ticket'
    case 'order':
      return 'Order'
    case 'user':
      return 'User'
    default:
      return entityType.replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase())
  }
}

function getFieldLabel(key: string): string {
  const labelMap: Record<string, string> = {
    account_status: 'Account Status',
    status: 'Status',
    rejection_reason: 'Rejection Reason',
    name: 'Name',
    slug: 'URL Slug',
    description: 'Description',
    image_url: 'Image URL',
    value: 'Setting Value',
    product_active_states: 'Product Visibility States',
    moderation_status: 'Moderation Status',
    moderation_reason: 'Moderation Reason',
    notification_status: 'Delivery Status',
    notification_error: 'Notification Error',
    type: 'Notification Type',
    is_active: 'Active State',
    stock_quantity: 'Stock Quantity',
    price: 'Price',
  }

  if (labelMap[key]) return labelMap[key]

  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase())
}

const STATUS_KEYWORDS = new Set([
  'ACTIVE',
  'SUSPENDED',
  'PENDING',
  'APPROVED',
  'REJECTED',
  'RESOLVED',
  'CLOSED',
  'IN_PROGRESS',
  'SENT',
  'FAILED',
  'REQUESTED',
])

function isStatusValue(val: unknown): boolean {
  if (typeof val === 'string' && STATUS_KEYWORDS.has(val.trim().toUpperCase())) {
    return true
  }
  return false
}

function getStatusBadgeClass(val: string): 'success' | 'security' | 'warning' | 'neutral' {
  const upper = val.trim().toUpperCase()
  if (['ACTIVE', 'APPROVED', 'RESOLVED', 'SENT', 'SUCCESS', 'TRUE'].includes(upper)) {
    return 'success'
  }
  if (['SUSPENDED', 'REJECTED', 'CLOSED', 'FAILED', 'SECURITY', 'FALSE'].includes(upper)) {
    return 'security'
  }
  if (['PENDING', 'IN_PROGRESS', 'UNDER_REVIEW', 'REQUESTED'].includes(upper)) {
    return 'warning'
  }
  return 'neutral'
}

function isDeepEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (a === null || a === undefined || b === null || b === undefined) {
    return a === b
  }
  if (typeof a !== 'object' || typeof b !== 'object') {
    return a === b
  }
  if (Array.isArray(a) !== Array.isArray(b)) {
    return false
  }
  if (Array.isArray(a) && Array.isArray(b)) {
    if (a.length !== b.length) return false
    for (let i = 0; i < a.length; i++) {
      if (!isDeepEqual(a[i], b[i])) return false
    }
    return true
  }
  const objA = a as Record<string, unknown>
  const objB = b as Record<string, unknown>
  const keysA = Object.keys(objA)
  const keysB = Object.keys(objB)
  if (keysA.length !== keysB.length) return false
  for (const key of keysA) {
    if (!Object.prototype.hasOwnProperty.call(objB, key)) return false
    if (!isDeepEqual(objA[key], objB[key])) return false
  }
  return true
}

interface FieldDiff {
  key: string
  label: string
  prevVal: unknown
  currVal: unknown
}

function computeFieldDiffs(
  prev: Record<string, unknown> | null,
  curr: Record<string, unknown> | null
): FieldDiff[] {
  const prevObj = prev && typeof prev === 'object' ? prev : {}
  const currObj = curr && typeof curr === 'object' ? curr : {}

  const allKeys = Array.from(new Set([...Object.keys(prevObj), ...Object.keys(currObj)]))
  const diffs: FieldDiff[] = []

  for (const key of allKeys) {
    const valBefore = prevObj[key]
    const valAfter = currObj[key]

    if (isDeepEqual(valBefore, valAfter)) {
      continue
    }

    diffs.push({
      key,
      label: getFieldLabel(key),
      prevVal: valBefore,
      currVal: valAfter,
    })
  }

  return diffs
}

/**
 * Builds a dynamic, human-readable summary of the administrative action.
 */
function generateWhatHappenedSummary(entry: AdminAuditLogItem): string {
  const admin = entry.admin_name || `Admin ${entry.admin_user_id || 'System'}`
  const entityType = formatEntityType(entry.entity_type)
  const entityId = entry.entity_id ? `${entry.entity_id}` : ''
  const prev = (entry.previous_value || {}) as Record<string, unknown>
  const curr = (entry.new_value || {}) as Record<string, unknown>

  switch (entry.action) {
    case 'seller.suspended':
      return `${admin} suspended seller ${entityId}. Storefront listings were archived from the marketplace catalog.`

    case 'seller.reactivated':
      return `${admin} reactivated seller ${entityId}, restoring merchant storefront and listing privileges.`

    case 'seller_application.reviewed': {
      const newStatus = String(curr.status || 'reviewed').toUpperCase()
      if (newStatus === 'APPROVED') {
        return `${admin} approved seller application ${entityId}, granting merchant onboarding access.`
      }
      if (newStatus === 'REJECTED') {
        const reason = curr.rejection_reason ? `: "${curr.rejection_reason}"` : '.'
        return `${admin} rejected seller application ${entityId}${reason}`
      }
      return `${admin} reviewed seller application ${entityId} and set status to ${newStatus}.`
    }

    case 'seller_application.notification_sent': {
      const notifType = String(curr.type || 'status').toLowerCase()
      const success = curr.success !== false
      return `${admin} ${success ? 'dispatched' : 'attempted to dispatch'} ${notifType} notification to applicant ${entityId}.`
    }

    case 'category.created': {
      const name = curr.name ? `"${curr.name}"` : entityId
      return `${admin} created new category ${name} in the product catalog.`
    }

    case 'category.updated': {
      const name = curr.name || prev.name ? `"${curr.name || prev.name}"` : entityId
      return `${admin} updated configuration for category ${name}.`
    }

    case 'platform_setting.updated': {
      const key = entry.entity_id || 'setting'
      const prevVal = prev.value !== undefined ? `"${prev.value}"` : null
      const newVal = curr.value !== undefined ? `"${curr.value}"` : null
      if (prevVal && newVal) {
        return `${admin} updated platform setting '${key}' from ${prevVal} to ${newVal}.`
      }
      return `${admin} updated platform setting '${key}' to ${newVal || 'new value'}.`
    }

    case 'product.moderated': {
      const status = curr.moderation_status || 'moderated'
      return `${admin} updated moderation status of product ${entityId} to ${status}.`
    }

    case 'support_query.updated':
    case 'support_query.replied': {
      return `${admin} updated support ticket ${entityId}.`
    }

    case 'deal.paused':
    case 'PAUSE_SELLER_DEAL': {
      const reason = entry.reason ? `: "${entry.reason}"` : '.'
      return `${admin} paused seller deal ${entityId}${reason}`
    }

    case 'deal.resumed':
    case 'RESUME_SELLER_DEAL': {
      return `${admin} resumed seller deal ${entityId}.`
    }

    case 'deal.ended':
    case 'END_SELLER_DEAL': {
      return `${admin} ended seller deal ${entityId}.`
    }

    case 'APPROVE_SELLER_OFFER': {
      return `${admin} approved seller offer ${entityId}.`
    }

    case 'REJECT_SELLER_OFFER': {
      const reason = entry.reason ? `: "${entry.reason}"` : '.'
      return `${admin} rejected seller offer ${entityId}${reason}`
    }

    default: {
      const readable = formatReadableAction(entry.action).label
      return `${admin} executed ${readable} on ${entityType} ${entityId}.`
    }
  }
}

/**
 * Clean human-readable value formatter for change diffs.
 */
function FormattedValueView({ value, fieldKey }: { value: unknown; fieldKey: string }) {
  if (value === null || value === undefined) {
    return <span className="admin-audit-null-val">— None —</span>
  }

  if (typeof value === 'boolean') {
    return (
      <span className={`admin-audit-status-badge ${value ? 'success' : 'neutral'}`}>
        {value ? 'Active' : 'Inactive'}
      </span>
    )
  }

  if (isStatusValue(value)) {
    const str = String(value)
    return (
      <span className={`admin-audit-status-badge ${getStatusBadgeClass(str)}`}>
        {str}
      </span>
    )
  }

  if (typeof value === 'string' && (value.startsWith('http://') || value.startsWith('https://'))) {
    return (
      <a
        href={value}
        target="_blank"
        rel="noopener noreferrer"
        className="admin-audit-link-val"
        title="Open link in new tab"
      >
        {value}
      </a>
    )
  }

  if (Array.isArray(value)) {
    if (value.length === 0) {
      return <span className="admin-audit-null-val">— Empty list —</span>
    }
    return (
      <ul className="admin-audit-val-list">
        {value.map((item, idx) => (
          <li key={idx}>
            {typeof item === 'object' && item !== null ? JSON.stringify(item) : String(item)}
          </li>
        ))}
      </ul>
    )
  }

  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
    if (entries.length === 0) {
      return <span className="admin-audit-null-val">— Empty —</span>
    }

    if (fieldKey === 'product_active_states') {
      return (
        <div className="admin-audit-nested-dict">
          {entries.map(([prodId, isActive]) => (
            <div key={prodId} className="admin-audit-subitem">
              <span className="admin-audit-subitem-key">Product {prodId}</span>
              <span className={`admin-audit-status-badge ${isActive ? 'success' : 'neutral'}`}>
                {isActive ? 'Active' : 'Archived'}
              </span>
            </div>
          ))}
        </div>
      )
    }

    return (
      <div className="admin-audit-nested-dict">
        {entries.map(([subKey, subVal]) => (
          <div key={subKey} className="admin-audit-subitem">
            <span className="admin-audit-subitem-key">{getFieldLabel(subKey)}:</span>
            <span className="admin-audit-subitem-val">
              {typeof subVal === 'boolean' ? (
                <span className={`admin-audit-status-badge ${subVal ? 'success' : 'neutral'}`}>
                  {subVal ? 'True' : 'False'}
                </span>
              ) : isStatusValue(subVal) ? (
                <span className={`admin-audit-status-badge ${getStatusBadgeClass(String(subVal))}`}>
                  {String(subVal)}
                </span>
              ) : subVal === null || subVal === undefined ? (
                <span className="admin-audit-null-val">—</span>
              ) : (
                String(subVal)
              )}
            </span>
          </div>
        ))}
      </div>
    )
  }

  return <span className="admin-audit-text-val">{String(value)}</span>
}

export function AdminAuditLogsTab() {
  const [logs, setLogs] = useState<AdminAuditLogItem[]>([])
  const [stats, setStats] = useState<AdminAuditLogStats | null>(null)
  const [total, setTotal] = useState(0)
  const [currentPage, setCurrentPage] = useState(1)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  // Filters
  const [searchInput, setSearchInput] = useState('')
  const [activeSearch, setActiveSearch] = useState('')
  const [actionFilter, setActionFilter] = useState('')
  const [entityTypeFilter, setEntityTypeFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')

  // Debounce search input (300ms)
  useEffect(() => {
    const timer = setTimeout(() => {
      setActiveSearch(searchInput.trim())
      setCurrentPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchInput])

  // Detail Drawer State
  const [selectedLog, setSelectedLog] = useState<AdminAuditLogItem | null>(null)

  const fetchLogs = useCallback(
    async (
      page: number,
      search: string,
      action: string,
      entityType: string,
      status: string
    ) => {
      setIsLoading(true)
      setError(null)
      const offset = (page - 1) * PAGE_SIZE
      try {
        const data = await getAdminAuditLogs(
          action || undefined,
          entityType || undefined,
          search || undefined,
          PAGE_SIZE,
          offset,
          status || undefined
        )
        setLogs(data.logs)
        setTotal(data.total)
        if (data.stats) {
          setStats(data.stats)
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load audit logs.')
        setLogs([])
      } finally {
        setIsLoading(false)
      }
    },
    []
  )

  useEffect(() => {
    let active = true
    const offset = (currentPage - 1) * PAGE_SIZE
    getAdminAuditLogs(
      actionFilter || undefined,
      entityTypeFilter || undefined,
      activeSearch || undefined,
      PAGE_SIZE,
      offset,
      statusFilter || undefined
    )
      .then((data) => {
        if (!active) return
        setLogs(data.logs)
        setTotal(data.total)
        if (data.stats) {
          setStats(data.stats)
        }
        setIsLoading(false)
        setError(null)
      })
      .catch((err) => {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Failed to load audit logs.')
        setLogs([])
        setIsLoading(false)
      })
    return () => {
      active = false
    }
  }, [currentPage, activeSearch, actionFilter, entityTypeFilter, statusFilter])

  // Close drawer on Escape
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && selectedLog) {
        setSelectedLog(null)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [selectedLog])

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    setActiveSearch(searchInput.trim())
    setCurrentPage(1)
  }

  const handleResetFilters = () => {
    setSearchInput('')
    setActiveSearch('')
    setActionFilter('')
    setEntityTypeFilter('')
    setStatusFilter('')
    setCurrentPage(1)
  }

  // Pre-calculate diffs for selected log
  const activeDiffs = useMemo(() => {
    if (!selectedLog) return []
    return computeFieldDiffs(selectedLog.previous_value, selectedLog.new_value)
  }, [selectedLog])

  const hasActiveFilters = Boolean(activeSearch || actionFilter || entityTypeFilter || statusFilter)
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const startRecord = logs.length > 0 ? (currentPage - 1) * PAGE_SIZE + 1 : 0
  const endRecord = Math.min(currentPage * PAGE_SIZE, total)

  return (
    <div className="admin-audit-logs-tab">
      {/* 1. Page Header (Clean, minimal, no decorative pulse badges) */}
      <section className="admin-audit-header">
        <div>
          <h2 className="admin-audit-title">Audit Logs</h2>
          <p className="admin-audit-subtitle">
            Comprehensive audit trail of administrator actions, seller controls, and platform modifications.
          </p>
        </div>
      </section>

      {/* 2. Overview Metrics Cards (Minimalist, mature SaaS proportion) */}
      <div className="admin-audit-stats-grid">
        <div className="admin-audit-stat-card">
          <span className="admin-audit-stat-label">Total Events</span>
          <strong className="admin-audit-stat-value">
            {stats ? stats.total_events.toLocaleString() : total.toLocaleString()}
          </strong>
          <span className="admin-audit-stat-sub">All-time recorded</span>
        </div>

        <div className="admin-audit-stat-card">
          <span className="admin-audit-stat-label">Today&apos;s Events</span>
          <strong className="admin-audit-stat-value">
            {stats ? stats.today_events.toLocaleString() : '0'}
          </strong>
          <span className="admin-audit-stat-sub">Past 24 hours</span>
        </div>

        <div className="admin-audit-stat-card">
          <span className="admin-audit-stat-label">Admin Actions</span>
          <strong className="admin-audit-stat-value">
            {stats ? stats.admin_actions.toLocaleString() : '0'}
          </strong>
          <span className="admin-audit-stat-sub">Catalog &amp; settings</span>
        </div>

        <div className="admin-audit-stat-card security-card">
          <span className="admin-audit-stat-label">Security Events</span>
          <strong className="admin-audit-stat-value security-val">
            {stats ? stats.security_events.toLocaleString() : '0'}
          </strong>
          <span className="admin-audit-stat-sub">Account suspensions</span>
        </div>
      </div>

      {/* 3. Main Data Card */}
      <div className="admin-card admin-audit-main-card">
        {/* Unified Enterprise Filter Toolbar */}
        <div className="admin-audit-toolbar">
          <div className="admin-audit-toolbar-left">
            <form onSubmit={handleSearchSubmit} className="admin-audit-search-form">
              <div className="admin-audit-search-wrap">
                <svg
                  className="admin-audit-search-icon"
                  width="16"
                  height="16"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                >
                  <circle cx="11" cy="11" r="8" />
                  <line x1="21" y1="21" x2="16.65" y2="16.65" />
                </svg>
                <input
                  type="text"
                  className="admin-audit-search-input"
                  placeholder="Search by ID, admin, entity, reason, IP…"
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                />
                {searchInput && (
                  <button
                    type="button"
                    className="admin-audit-search-clear"
                    onClick={() => {
                      setSearchInput('')
                      if (activeSearch) {
                        setActiveSearch('')
                        setCurrentPage(1)
                      }
                    }}
                    aria-label="Clear search"
                  >
                    ✕
                  </button>
                )}
              </div>
            </form>

            <div className="admin-audit-filter-group">
              <select
                value={actionFilter}
                onChange={(e) => {
                  setActionFilter(e.target.value)
                  setCurrentPage(1)
                }}
                className="admin-audit-select"
                aria-label="Filter by Action"
              >
                <option value="">All Actions</option>
                <option value="seller.suspended">Seller Suspended</option>
                <option value="seller.reactivated">Seller Reactivated</option>
                <option value="seller_application.reviewed">Application Reviewed</option>
                <option value="seller_application.notification_sent">Notification Sent</option>
                <option value="category.created">Category Created</option>
                <option value="category.updated">Category Updated</option>
                <option value="category.deleted">Category Deleted</option>
                <option value="platform_setting.updated">Setting Updated</option>
                <option value="product.moderated">Product Moderated</option>
                <option value="support_query.updated">Query Updated</option>
                <option value="support_query.replied">Query Replied</option>
              </select>

              <select
                value={entityTypeFilter}
                onChange={(e) => {
                  setEntityTypeFilter(e.target.value)
                  setCurrentPage(1)
                }}
                className="admin-audit-select"
                aria-label="Filter by Entity"
              >
                <option value="">All Entities</option>
                <option value="seller">Seller</option>
                <option value="seller_application">Application</option>
                <option value="category">Category</option>
                <option value="platform_setting">Platform Setting</option>
                <option value="product">Product</option>
                <option value="support_query">Support Ticket</option>
              </select>

              <select
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value)
                  setCurrentPage(1)
                }}
                className="admin-audit-select"
                aria-label="Filter by Status"
              >
                <option value="">All Statuses</option>
                <option value="SUCCESS">Standard Actions</option>
                <option value="SECURITY">Security Events</option>
              </select>

              {hasActiveFilters && (
                <button
                  type="button"
                  className="admin-audit-reset-btn"
                  onClick={handleResetFilters}
                >
                  Clear filters
                </button>
              )}
            </div>
          </div>

          <div className="admin-audit-toolbar-right">
            <span className="admin-audit-count">
              {total} {total === 1 ? 'event' : 'events'}
            </span>
          </div>
        </div>

        {/* 4. Responsive Activity Table (Zero Horizontal Scrollbar on Desktop) */}
        <div className="admin-audit-table-wrapper">
          {error ? (
            <div className="admin-state-box">
              <div className="admin-error-title">Failed to Load Audit Logs</div>
              <div className="admin-state-msg">{error}</div>
              <button
                type="button"
                className="admin-btn-retry"
                onClick={() => fetchLogs(currentPage, activeSearch, actionFilter, entityTypeFilter, statusFilter)}
              >
                Retry
              </button>
            </div>
          ) : isLoading ? (
            <div className="admin-state-box">
              <div className="admin-audit-spinner" />
              <div className="admin-state-msg">Loading audit events…</div>
            </div>
          ) : logs.length === 0 ? (
            <div className="admin-state-box">
              <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>No Audit Events Found</div>
              <div className="admin-state-msg">
                {hasActiveFilters
                  ? 'No events match the active search and filter criteria.'
                  : 'No administrative actions have been recorded yet.'}
              </div>
              {hasActiveFilters && (
                <button type="button" className="admin-btn-retry" onClick={handleResetFilters}>
                  Clear Filters
                </button>
              )}
            </div>
          ) : (
            <>
              {/* Desktop View */}
              <div className="admin-audit-desktop-table">
                <table className="admin-audit-table">
                  <thead>
                    <tr>
                      <th style={{ width: '20%' }}>Event</th>
                      <th style={{ width: '15%' }}>Target Entity</th>
                      <th style={{ width: '15%' }}>Administrator</th>
                      <th style={{ width: '27%' }}>Summary / Reason</th>
                      <th style={{ width: '14%' }}>Date &amp; Time</th>
                      <th style={{ width: '9%', minWidth: '76px', textAlign: 'right' }}><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {logs.map((entry) => {
                      const { label, isSecurity } = formatReadableAction(entry.action)
                      const entityLabel = formatEntityType(entry.entity_type)
                      const entityRef = entry.entity_id ? `${entry.entity_id}` : ''
                      const fallbackSummary = generateWhatHappenedSummary(entry)

                      return (
                        <tr
                          key={entry.id}
                          className="admin-audit-row"
                          onClick={() => setSelectedLog(entry)}
                        >
                          {/* Event Column */}
                          <td>
                            <div className="admin-audit-action-wrap">
                              <span className={`admin-audit-dot ${isSecurity ? 'security' : 'standard'}`} />
                              <div className="admin-audit-action-text">
                                <span className="admin-audit-action-name">{label}</span>
                                <span className="admin-audit-event-id">{entry.id}</span>
                              </div>
                            </div>
                          </td>

                          {/* Entity Column */}
                          <td>
                            <div className="admin-audit-entity-wrap">
                              <span className="admin-audit-entity-name">{entityLabel}</span>
                              {entityRef && <span className="admin-audit-entity-ref">{entityRef}</span>}
                            </div>
                          </td>

                          {/* Administrator Column */}
                          <td>
                            <div className="admin-audit-admin-wrap">
                              <span className="admin-audit-admin-name">{entry.admin_name}</span>
                              {entry.admin_user_id && (
                                <span className="admin-audit-admin-id">ID {entry.admin_user_id}</span>
                              )}
                            </div>
                          </td>

                          {/* Summary / Reason Column */}
                          <td>
                            <div
                              className="admin-audit-summary-cell"
                              title={entry.reason || fallbackSummary}
                            >
                              {entry.reason ? (
                                <span className="admin-audit-reason-text">{entry.reason}</span>
                              ) : (
                                <span className="admin-audit-fallback-summary">{fallbackSummary}</span>
                              )}
                            </div>
                          </td>

                          {/* Date & Time Column */}
                          <td>
                            <span className="admin-audit-date-text">
                              {formatDate(entry.created_at)}
                            </span>
                          </td>

                          {/* Action Column */}
                          <td style={{ textAlign: 'right' }} onClick={(e) => e.stopPropagation()}>
                            <button
                              type="button"
                              className="admin-audit-inspect-btn"
                              onClick={() => setSelectedLog(entry)}
                              aria-label={`Inspect audit log event ${entry.id}`}
                            >
                              Inspect
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              {/* Mobile Card List (<= 768px) */}
              <div className="admin-audit-mobile-list">
                {logs.map((entry) => {
                  const { label, isSecurity } = formatReadableAction(entry.action)
                  const entityLabel = formatEntityType(entry.entity_type)
                  const entityRef = entry.entity_id ? `${entry.entity_id}` : ''
                  const fallbackSummary = generateWhatHappenedSummary(entry)

                  return (
                    <div
                      key={entry.id}
                      className="admin-audit-mobile-card"
                      onClick={() => setSelectedLog(entry)}
                      role="button"
                      tabIndex={0}
                    >
                      <div className="admin-audit-mobile-header">
                        <div className="admin-audit-action-wrap">
                          <span className={`admin-audit-dot ${isSecurity ? 'security' : 'standard'}`} />
                          <span className="admin-audit-action-name">{label}</span>
                          <span className="admin-audit-event-id">{entry.id}</span>
                        </div>
                        <span className="admin-audit-date-text">
                          {formatDate(entry.created_at)}
                        </span>
                      </div>

                      <div className="admin-audit-mobile-meta">
                        <div className="admin-audit-entity-wrap">
                          <span className="admin-audit-entity-name">{entityLabel}</span>
                          {entityRef && <span className="admin-audit-entity-ref">{entityRef}</span>}
                        </div>
                        <div className="admin-audit-admin-wrap">
                          <span className="admin-audit-admin-name">{entry.admin_name}</span>
                          {entry.admin_user_id && (
                            <span className="admin-audit-admin-id">ID {entry.admin_user_id}</span>
                          )}
                        </div>
                      </div>

                      <div className="admin-audit-mobile-summary">
                        {entry.reason ? (
                          <span className="admin-audit-reason-text">{entry.reason}</span>
                        ) : (
                          <span className="admin-audit-fallback-summary">{fallbackSummary}</span>
                        )}
                      </div>

                      <div className="admin-audit-mobile-actions" onClick={(e) => e.stopPropagation()}>
                        <button
                          type="button"
                          className="admin-audit-inspect-btn"
                          onClick={() => setSelectedLog(entry)}
                          aria-label={`Inspect audit log event ${entry.id}`}
                        >
                          Inspect Details
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>
            </>
          )}
        </div>

        {/* 5. Minimalist Server-Side Pagination Bar */}
        {totalPages > 1 && (
          <div className="admin-audit-pagination">
            <span className="admin-audit-pagination-info">
              Showing <strong>{startRecord}</strong>–<strong>{endRecord}</strong> of <strong>{total}</strong>
            </span>
            <div className="admin-audit-pagination-btns">
              <button
                type="button"
                className="admin-pagination-btn"
                disabled={currentPage <= 1 || isLoading}
                onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
              >
                Previous
              </button>
              <span className="admin-audit-pagination-page">
                Page {currentPage} of {totalPages}
              </span>
              <button
                type="button"
                className="admin-pagination-btn"
                disabled={currentPage >= totalPages || isLoading}
                onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      {/* 6. Enterprise Slide-Over Details Drawer */}
      {selectedLog && (
        <div
          className="admin-audit-drawer-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) setSelectedLog(null)
          }}
          role="presentation"
        >
          <aside
            className="admin-audit-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="audit-drawer-title"
          >
            {/* Drawer Header */}
            <div className="admin-audit-drawer-header">
              <div>
                <div className="admin-audit-drawer-eyebrow">
                  <span>Event {selectedLog.id}</span>
                  <span
                    className={`admin-audit-status-badge ${
                      formatReadableAction(selectedLog.action).isSecurity ? 'security' : 'success'
                    }`}
                  >
                    {formatReadableAction(selectedLog.action).isSecurity ? 'Security Alert' : 'Success'}
                  </span>
                </div>
                <h3 id="audit-drawer-title" className="admin-audit-drawer-title">
                  {formatReadableAction(selectedLog.action).label}
                </h3>
              </div>
              <button
                type="button"
                className="admin-audit-drawer-close"
                onClick={() => setSelectedLog(null)}
                aria-label="Close drawer"
              >
                ✕
              </button>
            </div>

            {/* Drawer Body */}
            <div className="admin-audit-drawer-body">
              {/* Dynamic Narrative Summary */}
              <div className="admin-audit-summary-card">
                <span className="admin-audit-summary-title">Summary</span>
                <p className="admin-audit-summary-text">
                  {generateWhatHappenedSummary(selectedLog)}
                </p>
              </div>

              {/* Event Metadata Grid */}
              <div className="admin-audit-meta-grid">
                <div className="admin-audit-meta-item">
                  <span className="admin-audit-meta-label">Timestamp</span>
                  <span className="admin-audit-meta-value">{formatDate(selectedLog.created_at)}</span>
                </div>
                <div className="admin-audit-meta-item">
                  <span className="admin-audit-meta-label">Administrator</span>
                  <span className="admin-audit-meta-value">
                    {selectedLog.admin_name} {selectedLog.admin_user_id ? `(ID ${selectedLog.admin_user_id})` : ''}
                  </span>
                </div>
                <div className="admin-audit-meta-item">
                  <span className="admin-audit-meta-label">Target Entity</span>
                  <span className="admin-audit-meta-value">
                    {formatEntityType(selectedLog.entity_type)} {selectedLog.entity_id ? `${selectedLog.entity_id}` : ''}
                  </span>
                </div>
                <div className="admin-audit-meta-item">
                  <span className="admin-audit-meta-label">Client IP</span>
                  <span className="admin-audit-meta-value mono">{selectedLog.request_ip || '—'}</span>
                </div>
              </div>

              {/* Operational Reason (if provided) */}
              {selectedLog.reason && (
                <div className="admin-audit-reason-section">
                  <span className="admin-audit-meta-label">Operational Context / Reason</span>
                  <div className="admin-audit-reason-box">{selectedLog.reason}</div>
                </div>
              )}

              {/* Human-Readable Change History */}
              <div className="admin-audit-changes-section">
                <div className="admin-audit-changes-header">
                  <span className="admin-audit-changes-title">Change History</span>
                  <span className="admin-audit-changes-count">
                    {activeDiffs.length === 0
                      ? 'No attribute changes'
                      : activeDiffs.length === 1
                      ? '1 attribute modified'
                      : `${activeDiffs.length} attributes modified`}
                  </span>
                </div>

                {activeDiffs.length === 0 ? (
                  <div className="admin-audit-empty-diff">
                    No field modifications recorded for this transaction.
                  </div>
                ) : (
                  <div className="admin-audit-diff-list">
                    {activeDiffs.map((diff) => (
                      <div key={diff.key} className="admin-audit-diff-card">
                        <div className="admin-audit-diff-header">
                          <span className="admin-audit-diff-label">{diff.label}</span>
                        </div>

                        <div className="admin-audit-diff-flow">
                          <div className="admin-audit-diff-side prev-side">
                            <span className="admin-audit-diff-stage">Previous</span>
                            <div className="admin-audit-diff-content">
                              <FormattedValueView value={diff.prevVal} fieldKey={diff.key} />
                            </div>
                          </div>

                          <div className="admin-audit-diff-arrow">
                            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                              <path d="M5 12h14M12 5l7 7-7 7" />
                            </svg>
                          </div>

                          <div className="admin-audit-diff-side next-side">
                            <span className="admin-audit-diff-stage next-stage">Updated</span>
                            <div className="admin-audit-diff-content">
                              <FormattedValueView value={diff.currVal} fieldKey={diff.key} />
                            </div>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Collapsible Technical Details (Developer Payloads) */}
              <details className="admin-audit-tech-details">
                <summary className="admin-audit-tech-summary">
                  <span>Technical Payloads &amp; Headers</span>
                  <span className="admin-audit-tech-hint">Click to expand</span>
                </summary>
                <div className="admin-audit-tech-body">
                  {selectedLog.user_agent && (
                    <div style={{ marginBottom: '0.75rem' }}>
                      <span className="admin-audit-meta-label">User Agent</span>
                      <div className="admin-audit-ua-box">{selectedLog.user_agent}</div>
                    </div>
                  )}

                  <div className="admin-audit-diff-grid">
                    <div className="admin-audit-diff-col">
                      <div className="admin-audit-diff-title prev">Raw Previous State</div>
                      <pre className="admin-audit-pre">
                        {selectedLog.previous_value
                          ? JSON.stringify(sanitizeAuditPayload(selectedLog.previous_value), null, 2)
                          : '// null'}
                      </pre>
                    </div>
                    <div className="admin-audit-diff-col">
                      <div className="admin-audit-diff-title next">Raw New State</div>
                      <pre className="admin-audit-pre next-pre">
                        {selectedLog.new_value
                          ? JSON.stringify(sanitizeAuditPayload(selectedLog.new_value), null, 2)
                          : '// null'}
                      </pre>
                    </div>
                  </div>
                </div>
              </details>
            </div>

            {/* Drawer Footer */}
            <div className="admin-audit-drawer-footer">
              <button
                type="button"
                className="admin-pagination-btn admin-audit-btn-primary"
                onClick={() => setSelectedLog(null)}
              >
                Close Drawer
              </button>
            </div>
          </aside>
        </div>
      )}
    </div>
  )
}
