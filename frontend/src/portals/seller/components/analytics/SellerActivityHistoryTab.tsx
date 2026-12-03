import React, { useState, useEffect, useRef } from 'react'
import type { SellerAuditLogItem } from '../../types'
import { getSellerAuditLogs } from '../../services/sellerService'
import { formatDateTime } from '../../../../shared/utils/date'
import { SellerPagination } from '../SellerPagination'

const PAGE_SIZE = 10

const CATEGORY_FILTERS = [
  { id: 'ALL', label: 'All Activities' },
  { id: 'PRODUCT', label: 'Product' },
  { id: 'OFFER', label: 'Deals & Offers' },
  { id: 'INVENTORY', label: 'Inventory' },
  { id: 'ORDER', label: 'Order' },
  { id: 'RETURN', label: 'Return' },
  { id: 'INQUIRY', label: 'Inquiry' },
  { id: 'REVIEW', label: 'Review' },
  { id: 'PROFILE', label: 'Shop Profile' },
  { id: 'NOTIFICATION', label: 'Notifications' },
  { id: 'SETTINGS', label: 'Account & Settings' },
] as const

const KNOWN_FIELD_LABELS: Record<string, string> = {
  name: 'Product Name',
  price: 'Selling Price',
  cost_price: 'Cost Price',
  stock: 'Stock Count',
  stock_quantity: 'Stock Count',
  change: 'Stock Adjustment',
  change_quantity: 'Stock Adjustment',
  previous_stock: 'Starting Stock',
  new_stock: 'Ending Stock',
  sku: 'SKU Code',
  is_active: 'Listing Status',
  category_id: 'Category ID',
  category_name: 'Category Name',
  description: 'Description',
  image_url: 'Image URL',
  images: 'Product Images',
  specifications: 'Specifications',
  warranty_duration: 'Warranty Duration',
  warranty_details: 'Warranty Details',
  is_cod_eligible: 'Cash on Delivery Eligible',
  is_returnable: 'Return Eligible',
  return_window_days: 'Return Window (Days)',
  status: 'Status',
  tracking: 'Tracking Number',
  tracking_number: 'Tracking Number',
  carrier: 'Carrier Partner',
  carrier_name: 'Carrier Partner',
  item_count: 'Total Items in Order',
  notes: 'Remarks',
  seller_notes: 'Seller Notes',
  reason: 'Reason Code',
  quantity: 'Quantity',
  shop_name: 'Storefront Name',
  updated_count: 'Updated Items Count',
  pct: 'Percentage Adjustment',
  percentage_change: 'Percentage Adjustment',
  fixed: 'Fixed Price Adjustment',
  fixed_change: 'Fixed Price Adjustment',
  products: 'Affected Products',
  affected_products: 'Affected Products',
  pickup_status: 'Pickup Status',
  courier_name: 'Courier Name',
  tracking_url: 'Tracking URL',
  failure_reason: 'Failure Reason',
  seller_response: 'Merchant Reply',
  reply_message: 'Inquiry Reply',
  rating: 'Rating (Stars)',
  subject: 'Inquiry Subject',
  message: 'Customer Message',
  customer_name: 'Customer Name',
  customer_email: 'Customer Email',
  dispatched_at: 'Dispatch Timestamp',
  scheduled_at: 'Scheduled Pickup Time',
  passed: 'Inspection Passed',
  attributes: 'Variant Attributes',
  title: 'Title',
  logo_url: 'Store Logo URL',
  banner_url: 'Store Banner URL',
  business_description: 'Business Description',
  business_type: 'Business Type',
  city: 'City',
  state: 'State',
  is_read: 'Read Status',
  unread_count: 'Unread Count',
  order_emails_enabled: 'Order Notifications',
  promotional_emails_enabled: 'Marketing Notifications',
  filename: 'File Name',
  size_bytes: 'File Size (Bytes)',
  offer_price: 'Promotional / Deal Price',
  discount_type: 'Discount Type',
  discount_value: 'Discount Value',
  start_date: 'Start Date',
  end_date: 'End Date',
  gender: 'Gender',
  date_of_birth: 'Date of Birth',
  profile_picture_url: 'Profile Picture URL',
}

function formatFieldLabel(key: string): string {
  if (KNOWN_FIELD_LABELS[key]) return KNOWN_FIELD_LABELS[key]
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .replace(/\bId\b/g, 'ID')
    .replace(/\bSku\b/g, 'SKU')
    .replace(/\bUrl\b/g, 'URL')
}

function formatReadableAction(action: string): string {
  return action
    .replace(/_/g, ' ')
    .toLowerCase()
    .replace(/\b\w/g, (c) => c.toUpperCase())
}

function formatFieldValue(key: string, value: unknown): React.ReactNode {
  if (value === null || value === undefined || value === '') {
    return <span style={{ color: 'var(--seller-text-muted, #94A3B8)', fontStyle: 'italic', fontWeight: 400 }}>Not set</span>
  }

  if (typeof value === 'boolean') {
    return (
      <span
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '0.25rem',
          padding: '0.15rem 0.5rem',
          borderRadius: '4px',
          fontSize: '0.75rem',
          fontWeight: 600,
          backgroundColor: value ? '#DCFCE7' : '#FEE2E2',
          color: value ? '#15803D' : '#B91C1C',
        }}
      >
        {value ? 'Active / Enabled' : 'Inactive / Disabled'}
      </span>
    )
  }

  const lowerKey = key.toLowerCase()

  if (
    (lowerKey.includes('price') || lowerKey.includes('amount') || lowerKey.includes('revenue') || lowerKey === 'fixed') &&
    typeof value === 'number'
  ) {
    return (
      <span style={{ fontFamily: 'ui-monospace, monospace', fontWeight: 600, color: 'var(--seller-text-primary, #0F172A)' }}>
        ₹{value.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
      </span>
    )
  }

  if ((lowerKey.includes('pct') || lowerKey.includes('percentage')) && typeof value === 'number') {
    return (
      <span style={{ fontFamily: 'ui-monospace, monospace', fontWeight: 600, color: value >= 0 ? '#15803D' : '#B91C1C' }}>
        {value > 0 ? `+${value}%` : `${value}%`}
      </span>
    )
  }

  if (lowerKey === 'change' || lowerKey === 'change_quantity') {
    const num = Number(value)
    if (!isNaN(num)) {
      return (
        <span
          style={{
            fontFamily: 'ui-monospace, monospace',
            fontWeight: 700,
            color: num > 0 ? '#15803D' : num < 0 ? '#B91C1C' : 'var(--seller-text-primary, #0F172A)',
          }}
        >
          {num > 0 ? `+${num}` : num}
        </span>
      )
    }
  }

  if (Array.isArray(value)) {
    if (value.length === 0) {
      return <span style={{ color: 'var(--seller-text-muted, #94A3B8)', fontStyle: 'italic', fontWeight: 400 }}>Empty List</span>
    }

    if (typeof value[0] !== 'object' || value[0] === null) {
      return (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.35rem' }}>
          {value.map((v, i) => (
            <span
              key={i}
              style={{
                padding: '0.15rem 0.45rem',
                borderRadius: '4px',
                fontSize: '0.75rem',
                backgroundColor: 'var(--seller-surface-hover, #F1F5F9)',
                border: '1px solid var(--seller-border-subtle, #E2E8F0)',
                color: 'var(--seller-text-primary, #0F172A)',
              }}
            >
              {String(v)}
            </span>
          ))}
        </div>
      )
    }

    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem', width: '100%' }}>
        {value.map((item, idx) => (
          <div
            key={idx}
            style={{
              padding: '0.45rem 0.65rem',
              borderRadius: '6px',
              backgroundColor: 'var(--seller-surface-hover, #F8FAFC)',
              border: '1px solid var(--seller-border-subtle, #E2E8F0)',
              fontSize: '0.8rem',
            }}
          >
            {typeof item === 'object' && item !== null ? (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: '0.4rem' }}>
                {Object.entries(item as Record<string, unknown>).map(([k, v]) => (
                  <div key={k}>
                    <div style={{ fontSize: '0.68rem', color: 'var(--seller-text-muted, #64748B)', fontWeight: 600 }}>
                      {formatFieldLabel(k)}
                    </div>
                    <div>{formatFieldValue(k, v)}</div>
                  </div>
                ))}
              </div>
            ) : (
              String(item)
            )}
          </div>
        ))}
      </div>
    )
  }

  if (typeof value === 'object' && value !== null) {
    return (
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))',
          gap: '0.35rem',
          padding: '0.4rem 0.55rem',
          background: 'var(--seller-surface-hover, #F8FAFC)',
          borderRadius: '6px',
          border: '1px solid var(--seller-border-subtle, #E2E8F0)',
        }}
      >
        {Object.entries(value as Record<string, unknown>).map(([k, v]) => (
          <div key={k} style={{ fontSize: '0.78rem' }}>
            <span style={{ fontWeight: 600, color: 'var(--seller-text-secondary, #475569)' }}>{formatFieldLabel(k)}: </span>
            <span>{formatFieldValue(k, v)}</span>
          </div>
        ))}
      </div>
    )
  }

  return <span style={{ color: 'var(--seller-text-primary, #0F172A)' }}>{String(value)}</span>
}

/**
 * Builds a dynamic, human-readable summary of the seller store activity.
 */
function generateActivitySummary(entry: SellerAuditLogItem): string {
  const actor = entry.actor_name || 'Merchant'
  const entityName = entry.entity_name || entry.entity_type || 'item'
  const prev = (entry.previous_values || {}) as Record<string, unknown>
  const curr = (entry.new_values || {}) as Record<string, unknown>

  switch (entry.action) {
    case 'CREATE_PRODUCT':
      return `${actor} created and listed new product "${entityName}" in the storefront catalog.`

    case 'UPDATE_PRODUCT': {
      const parts: string[] = []
      if (curr.price !== undefined) parts.push(`price to ₹${Number(curr.price).toFixed(2)}`)
      if (curr.stock !== undefined) parts.push(`stock count to ${curr.stock}`)
      if (curr.is_active !== undefined) parts.push(curr.is_active ? 'activated listing' : 'deactivated listing')
      const details = parts.length > 0 ? ` (${parts.join(', ')})` : ''
      return `${actor} updated product details for "${entityName}"${details}.`
    }

    case 'DELETE_PRODUCT':
      return `${actor} deleted product "${entityName}" from storefront catalog.`

    case 'DEACTIVATE_PRODUCT':
      return `${actor} deactivated product listing for "${entityName}" due to active order history.`

    case 'BULK_PRICE_UPDATE': {
      const count = curr.updated_count || 'multiple'
      const adj = curr.pct ? `${Number(curr.pct) > 0 ? '+' : ''}${curr.pct}%` : curr.fixed ? `₹${curr.fixed}` : ''
      return `${actor} executed bulk price update across ${count} products${adj ? ` (${adj})` : ''}.`
    }

    case 'ADJUST_STOCK': {
      const change = curr.change !== undefined ? Number(curr.change) : null
      const prevStock = prev.stock !== undefined ? prev.stock : 'previous'
      const newStock = curr.stock !== undefined ? curr.stock : 'updated'
      const sign = change !== null && change > 0 ? `+${change}` : change
      return `${actor} adjusted inventory for "${entityName}" from ${prevStock} to ${newStock} (${sign} units).`
    }

    case 'UPDATE_FULFILLMENT': {
      const status = curr.status || 'updated'
      return `${actor} updated fulfillment status for ${entityName} to ${status}.`
    }

    case 'ORDER_RECEIVED': {
      const count = curr.item_count ? ` containing ${curr.item_count} item(s)` : ''
      return `New customer order ${entityName}${count} was received.`
    }

    case 'REVIEW_RETURN': {
      const status = curr.status || 'reviewed'
      return `${actor} reviewed return request ${entityName} and updated status to ${status}.`
    }

    case 'RETURN_REQUESTED': {
      return `Customer submitted return request for order ${entityName}.`
    }

    case 'UPDATE_PROFILE': {
      return `${actor} updated merchant store profile information.`
    }

    case 'UPDATE_STORE_BRANDING': {
      return `${actor} updated store branding and profile settings.`
    }

    case 'CREATE_VARIANT': {
      const stock = curr.stock_quantity !== undefined ? ` with ${curr.stock_quantity} units stock` : ''
      return `${actor} added new variant "${entityName}"${stock}.`
    }

    case 'UPDATE_VARIANT': {
      return `${actor} updated SKU variant details for "${entityName}".`
    }

    case 'DELETE_VARIANT': {
      return `${actor} deleted SKU variant "${entityName}".`
    }

    case 'SCHEDULE_RETURN_PICKUP': {
      const courier = curr.courier_name ? ` via ${curr.courier_name}` : ''
      return `${actor} scheduled return pickup for ${entityName}${courier}.`
    }

    case 'UPDATE_PICKUP_STATUS': {
      const pStatus = curr.pickup_status || 'updated'
      return `${actor} updated return pickup status for ${entityName} to ${pStatus}.`
    }

    case 'INSPECT_RETURN': {
      const passed = curr.passed ? 'passed' : 'failed'
      return `${actor} completed return inspection for ${entityName} (result: ${passed}).`
    }

    case 'DISPATCH_REPLACEMENT': {
      const carrier = curr.carrier_name ? ` via ${curr.carrier_name}` : ''
      return `${actor} dispatched replacement item for ${entityName}${carrier}.`
    }

    case 'UPDATE_REFUND_NOTES': {
      return `${actor} updated inspection notes for refund request ${entityName}.`
    }

    case 'REPLY_REVIEW': {
      return `${actor} posted an official response to customer review on ${entityName}.`
    }

    case 'UPDATE_REVIEW_REPLY': {
      return `${actor} edited official response to customer review on ${entityName}.`
    }

    case 'DELETE_REVIEW_REPLY': {
      return `${actor} deleted response to customer review on ${entityName}.`
    }

    case 'INQUIRY_RECEIVED': {
      return `New customer inquiry "${entityName}" was received.`
    }

    case 'REPLY_INQUIRY': {
      return `${actor} posted a response to customer inquiry "${entityName}".`
    }

    case 'UPDATE_INQUIRY_REPLY': {
      return `${actor} edited response to customer inquiry "${entityName}".`
    }

    case 'RESOLVE_INQUIRY': {
      return `${actor} marked customer inquiry "${entityName}" as resolved.`
    }

    case 'REOPEN_INQUIRY': {
      return `${actor} reopened customer inquiry "${entityName}".`
    }

    case 'UPDATE_INQUIRY_STATUS': {
      const iStatus = curr.status || 'updated'
      return `${actor} updated inquiry status for "${entityName}" to ${iStatus}.`
    }

    case 'CREATE_OFFER': {
      const price = curr.offer_price ? ` at ₹${Number(curr.offer_price).toFixed(2)}` : ''
      return `${actor} created deal/promotional offer "${entityName}"${price}.`
    }

    case 'UPDATE_OFFER': {
      return `${actor} updated deal/promotional offer "${entityName}".`
    }

    case 'PUBLISH_OFFER': {
      return `${actor} published deal/promotional offer "${entityName}".`
    }

    case 'PAUSE_OFFER': {
      return `${actor} paused promotional offer "${entityName}".`
    }

    case 'RESUME_OFFER': {
      return `${actor} resumed promotional offer "${entityName}".`
    }

    case 'END_OFFER': {
      return `${actor} permanently ended promotional offer "${entityName}".`
    }

    case 'DELETE_OFFER': {
      return `${actor} deleted promotional offer "${entityName}".`
    }

    case 'UPLOAD_IMAGE': {
      return `${actor} uploaded product image file "${entityName}".`
    }

    case 'MARK_NOTIFICATION_READ': {
      return `${actor} marked notification "${entityName}" as read.`
    }

    case 'MARK_ALL_NOTIFICATIONS_READ': {
      const updated = curr.updated_count !== undefined ? `${curr.updated_count} notifications` : 'all unread notifications'
      return `${actor} marked ${updated} as read.`
    }

    case 'SUBMIT_APPLICATION': {
      return `${actor} submitted merchant storefront onboarding application for "${entityName}".`
    }

    case 'UPDATE_USER_PROFILE': {
      return `${actor} updated seller user profile information.`
    }

    case 'UPDATE_NOTIFICATION_PREFERENCES': {
      return `${actor} updated merchant notification & alert preferences.`
    }

    case 'CHANGE_PASSWORD': {
      return `${actor} successfully updated merchant account security credentials.`
    }

    case 'UPDATE_PROFILE_PICTURE': {
      return `${actor} updated merchant profile avatar picture.`
    }

    case 'DELETE_PROFILE_PICTURE': {
      return `${actor} removed merchant profile avatar picture.`
    }

    case 'SUBMIT_SUPPORT_TICKET': {
      return `${actor} submitted customer support inquiry ticket "${entityName}".`
    }

    default:
      return `${actor} executed ${formatReadableAction(entry.action)} on ${entityName}.`
  }
}

interface DiffCardItem {
  id: string
  label: string
  prevValue: unknown
  currValue: unknown
  hasPrevious: boolean
  hasCurrent: boolean
}

function extractDiffCards(log: SellerAuditLogItem): DiffCardItem[] {
  const prev = (log.previous_values || {}) as Record<string, unknown>
  const curr = (log.new_values || {}) as Record<string, unknown>

  // Check for bulk product arrays (e.g. products: [...])
  const bulkProducts = curr.products || curr.items || curr.affected_products
  if (Array.isArray(bulkProducts) && bulkProducts.length > 0) {
    return bulkProducts.map((p, idx) => {
      const prodName = String(p.name || p.product_name || `Product ${p.id || idx + 1}`)
      return {
        id: `bulk_prod_${idx}`,
        label: prodName,
        prevValue: p.previous_price ?? p.old_price ?? null,
        currValue: p.new_price ?? p.price ?? null,
        hasPrevious: p.previous_price !== undefined || p.old_price !== undefined,
        hasCurrent: p.new_price !== undefined || p.price !== undefined,
      }
    })
  }

  const allKeys = Array.from(new Set([...Object.keys(prev), ...Object.keys(curr)]))

  return allKeys.map((key) => {
    const hasPrevious = Object.prototype.hasOwnProperty.call(prev, key) && prev[key] !== undefined
    const hasCurrent = Object.prototype.hasOwnProperty.call(curr, key) && curr[key] !== undefined

    return {
      id: key,
      label: formatFieldLabel(key),
      prevValue: hasPrevious ? prev[key] : null,
      currValue: hasCurrent ? curr[key] : null,
      hasPrevious,
      hasCurrent,
    }
  })
}

/**
 * Slide-over drawer component displaying structured change history and event metadata.
 */
interface SellerActivityDrawerProps {
  log: SellerAuditLogItem
  onClose: () => void
}

const SellerActivityDrawer: React.FC<SellerActivityDrawerProps> = ({ log, onClose }) => {
  const diffCards = extractDiffCards(log)
  const summaryText = generateActivitySummary(log)

  // Escape key closes drawer
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [onClose])

  const getCategoryBadgeColor = (cat: string) => {
    switch (cat.toUpperCase()) {
      case 'PRODUCT':
        return '#3b82f6'
      case 'INVENTORY':
        return '#f59e0b'
      case 'ORDER':
        return '#10b981'
      case 'RETURN':
        return '#8b5cf6'
      case 'INQUIRY':
      case 'SUPPORT':
        return '#06b6d4'
      case 'REVIEW':
        return '#ec4899'
      case 'PROFILE':
      case 'SETTINGS':
        return '#6366f1'
      default:
        return '#64748b'
    }
  }

  return (
    <div
      className="seller-activity-drawer-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
      role="presentation"
    >
      <aside
        className="seller-activity-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="activity-drawer-title"
      >
        {/* Drawer Header */}
        <div className="seller-activity-drawer-header">
          <div>
            <div className="seller-activity-drawer-eyebrow">
              <span>Activity {log.id}</span>
              <span
                style={{
                  display: 'inline-block',
                  padding: '0.15rem 0.5rem',
                  borderRadius: '4px',
                  fontSize: '0.72rem',
                  fontWeight: 700,
                  backgroundColor: log.status === 'SUCCESS' ? '#DCFCE7' : '#EFF6FF',
                  color: log.status === 'SUCCESS' ? '#15803D' : '#1D4ED8',
                }}
              >
                {log.status || 'SUCCESS'}
              </span>
            </div>
            <h3 id="activity-drawer-title" className="seller-activity-drawer-title">
              {formatReadableAction(log.action)}
            </h3>
          </div>
          <button
            type="button"
            className="seller-activity-drawer-close"
            onClick={onClose}
            aria-label="Close drawer"
          >
            ✕
          </button>
        </div>

        {/* Drawer Body */}
        <div className="seller-activity-drawer-body">
          {/* Summary Card */}
          <div className="seller-activity-summary-card">
            <span className="seller-activity-summary-title">Summary</span>
            <p className="seller-activity-summary-text">{summaryText}</p>
          </div>

          {/* Activity Information */}
          <div className="seller-activity-meta-grid">
            <div className="seller-activity-meta-item">
              <span className="seller-activity-meta-label">Timestamp</span>
              <span className="seller-activity-meta-value">
                {log.created_at ? formatDateTime(log.created_at) : '—'}
              </span>
            </div>
            <div className="seller-activity-meta-item">
              <span className="seller-activity-meta-label">Category</span>
              <span className="seller-activity-meta-value">
                <span
                  style={{
                    display: 'inline-block',
                    padding: '0.15rem 0.5rem',
                    borderRadius: '4px',
                    fontSize: '0.72rem',
                    fontWeight: 700,
                    backgroundColor: `${getCategoryBadgeColor(log.category)}18`,
                    color: getCategoryBadgeColor(log.category),
                  }}
                >
                  {log.category}
                </span>
              </span>
            </div>
            <div className="seller-activity-meta-item">
              <span className="seller-activity-meta-label">Target Entity</span>
              <span className="seller-activity-meta-value">
                {log.entity_name || log.entity_type || '—'}{' '}
                {log.entity_id ? `(${log.entity_id})` : ''}
              </span>
            </div>
            <div className="seller-activity-meta-item">
              <span className="seller-activity-meta-label">Actor</span>
              <span className="seller-activity-meta-value">{log.actor_name || 'System'}</span>
            </div>
          </div>

          {/* Operational Context / Reason (if provided) */}
          {log.reason && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
              <span className="seller-activity-meta-label">Operational Context / Reason</span>
              <div className="seller-activity-reason-box">{log.reason}</div>
            </div>
          )}

          {/* Change History Section */}
          <div className="seller-activity-changes-section">
            <div className="seller-activity-changes-header">
              <span className="seller-activity-changes-title">Change History</span>
              <span className="seller-activity-changes-count">
                {diffCards.length === 0
                  ? 'No attribute changes'
                  : diffCards.length === 1
                  ? '1 attribute modified'
                  : `${diffCards.length} attributes modified`}
              </span>
            </div>

            {diffCards.length === 0 ? (
              <div className="seller-activity-empty-diff">
                No attribute modifications recorded for this transaction.
              </div>
            ) : (
              <div className="seller-activity-diff-list">
                {diffCards.map((diff) => (
                  <div key={diff.id} className="seller-activity-diff-card">
                    <div className="seller-activity-diff-header">
                      <span className="seller-activity-diff-label">{diff.label}</span>
                    </div>

                    <div className="seller-activity-diff-flow">
                      {/* Previous Value */}
                      <div className="seller-activity-diff-side prev-side">
                        <span className="seller-activity-diff-stage prev-stage">Previous</span>
                        <div className="seller-activity-diff-content">
                          {diff.hasPrevious ? (
                            formatFieldValue(diff.id, diff.prevValue)
                          ) : (
                            <span style={{ color: 'var(--seller-text-muted, #94A3B8)', fontStyle: 'italic', fontWeight: 400 }}>
                              Not set
                            </span>
                          )}
                        </div>
                      </div>

                      {/* Directional Arrow */}
                      <div className="seller-activity-diff-arrow" aria-hidden="true">
                        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                          <path d="M5 12h14M12 5l7 7-7 7" />
                        </svg>
                      </div>

                      {/* Updated Value */}
                      <div className="seller-activity-diff-side next-side">
                        <span className="seller-activity-diff-stage next-stage">Updated</span>
                        <div className="seller-activity-diff-content">
                          {diff.hasCurrent ? (
                            formatFieldValue(diff.id, diff.currValue)
                          ) : (
                            <span style={{ color: 'var(--seller-text-muted, #94A3B8)', fontStyle: 'italic', fontWeight: 400 }}>
                              Not set
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Drawer Footer */}
        <div className="seller-activity-drawer-footer">
          <button
            type="button"
            className="seller-btn-secondary"
            onClick={onClose}
            style={{ padding: '0.45rem 1.25rem', fontSize: '0.85rem' }}
          >
            Close
          </button>
        </div>
      </aside>
    </div>
  )
}

export const SellerActivityHistoryTab: React.FC = () => {
  const [logs, setLogs] = useState<SellerAuditLogItem[]>([])
  const [total, setTotal] = useState<number>(0)
  const [totalPages, setTotalPages] = useState<number>(1)
  const [page, setPage] = useState<number>(1)
  const [selectedCategory, setSelectedCategory] = useState<string>('ALL')
  const [search, setSearch] = useState<string>('')
  const [debouncedSearch, setDebouncedSearch] = useState<string>('')
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)

  // Drawer state for the selected activity
  const [selectedLog, setSelectedLog] = useState<SellerAuditLogItem | null>(null)

  // Race condition guard
  const activeReqIdRef = useRef<number>(0)

  // Debounce search input (300ms) and reset page to 1
  useEffect(() => {
    const timer = setTimeout(() => {
      const clean = search.trim()
      if (clean !== debouncedSearch) {
        setDebouncedSearch(clean)
        setPage(1)
      }
    }, 300)
    return () => clearTimeout(timer)
  }, [search, debouncedSearch])

  // Fetch activity logs strictly scoped to authenticated seller
  useEffect(() => {
    const currentReqId = ++activeReqIdRef.current
    Promise.resolve().then(() => {
      if (currentReqId === activeReqIdRef.current) {
        setIsLoading(true)
        setError(null)
      }
    })

    getSellerAuditLogs(
      selectedCategory === 'ALL' ? undefined : selectedCategory,
      undefined,
      debouncedSearch || undefined,
      page,
      PAGE_SIZE
    )
      .then((res) => {
        if (currentReqId === activeReqIdRef.current) {
          const items = res.items || []
          const fetchedTotal = res.total ?? 0
          const calcPages = res.total_pages || Math.max(1, Math.ceil(fetchedTotal / PAGE_SIZE))

          setLogs(items)
          setTotal(fetchedTotal)
          setTotalPages(calcPages)
          setIsLoading(false)
        }
      })
      .catch((err: unknown) => {
        if (currentReqId === activeReqIdRef.current) {
          setError(err instanceof Error ? err.message : 'Failed to load activity logs')
          setIsLoading(false)
        }
      })
  }, [selectedCategory, debouncedSearch, page])

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const clean = search.trim()
    if (clean !== debouncedSearch) {
      setDebouncedSearch(clean)
      setPage(1)
    }
  }

  const handleClearSearch = () => {
    setSearch('')
    setDebouncedSearch('')
    setPage(1)
  }

  const handleCategorySelect = (cat: string) => {
    if (cat !== selectedCategory) {
      setSelectedCategory(cat)
      setPage(1)
    }
  }

  const getCategoryColor = (cat: string): string => {
    switch (cat.toUpperCase()) {
      case 'PRODUCT':
        return '#3b82f6'
      case 'INVENTORY':
        return '#f59e0b'
      case 'ORDER':
        return '#10b981'
      case 'RETURN':
        return '#8b5cf6'
      case 'INQUIRY':
      case 'SUPPORT':
        return '#06b6d4'
      case 'REVIEW':
        return '#ec4899'
      case 'PROFILE':
      case 'SETTINGS':
        return '#6366f1'
      default:
        return '#64748b'
    }
  }

  return (
    <div className="seller-tab-container seller-activity-tab">
      <div className="seller-tab-header" style={{ marginBottom: '1.5rem' }}>
        <h2 style={{ fontSize: '1.25rem', fontWeight: 700, margin: 0, color: 'var(--seller-text-primary, #0F172A)' }}>
          Store Audit &amp; Activity History
        </h2>
        <p style={{ margin: '0.25rem 0 0', fontSize: '0.85rem', color: 'var(--seller-text-secondary, #64748B)' }}>
          Complete, immutable chronological log of product revisions, catalog edits, stock adjustments, and customer orders.
        </p>
      </div>

      {/* Filter and Search Bar */}
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: '1rem',
          alignItems: 'center',
          justifyContent: 'space-between',
          marginBottom: '1.25rem',
          padding: '1rem',
          backgroundColor: 'var(--seller-surface-bg, #FFFFFF)',
          borderRadius: '10px',
          border: '1px solid var(--seller-border-subtle, #E2E8F0)',
        }}
      >
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          {CATEGORY_FILTERS.map((cat) => (
            <button
              key={cat.id}
              type="button"
              onClick={() => handleCategorySelect(cat.id)}
              style={{
                padding: '0.35rem 0.85rem',
                fontSize: '0.8rem',
                fontWeight: 600,
                borderRadius: '6px',
                border: '1px solid var(--seller-border-subtle, #E2E8F0)',
                backgroundColor:
                  selectedCategory === cat.id
                    ? 'var(--seller-sidebar-active-bg, #0F172A)'
                    : 'var(--seller-surface-hover, #F1F5F9)',
                color: selectedCategory === cat.id ? '#ffffff' : 'var(--seller-text-secondary, #475569)',
                cursor: 'pointer',
                transition: 'all 0.15s ease',
              }}
            >
              {cat.label}
            </button>
          ))}
        </div>

        <form onSubmit={handleSearchSubmit} style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
          <div style={{ position: 'relative', display: 'inline-flex', alignItems: 'center' }}>
            <input
              type="text"
              id="activity-search-input"
              aria-label="Search action or entity"
              placeholder="Search action or entity..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="seller-form-input"
              style={{ width: '220px', fontSize: '0.82rem', padding: '0.35rem 1.75rem 0.35rem 0.65rem' }}
            />
            {search.length > 0 && (
              <button
                type="button"
                onClick={handleClearSearch}
                aria-label="Clear search query"
                title="Clear search"
                style={{
                  position: 'absolute',
                  right: '0.4rem',
                  background: 'none',
                  border: 'none',
                  cursor: 'pointer',
                  color: 'var(--seller-text-muted, #94A3B8)',
                  fontSize: '0.9rem',
                  padding: 0,
                  display: 'flex',
                  alignItems: 'center',
                }}
              >
                &times;
              </button>
            )}
          </div>
          <button
            type="submit"
            className="seller-btn-primary"
            style={{ padding: '0.35rem 0.85rem', fontSize: '0.82rem' }}
          >
            Search
          </button>
        </form>
      </div>

      {error && (
        <div
          className="seller-error-banner"
          style={{
            marginBottom: '1rem',
            padding: '0.75rem 1rem',
            backgroundColor: '#FEF2F2',
            border: '1px solid #FECACA',
            color: '#B91C1C',
            borderRadius: '8px',
            fontSize: '0.85rem',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setPage(1)}
            style={{
              background: 'none',
              border: 'none',
              color: '#B91C1C',
              fontWeight: 700,
              cursor: 'pointer',
              textDecoration: 'underline',
              fontSize: '0.8rem',
            }}
          >
            Try Again
          </button>
        </div>
      )}

      {isLoading ? (
        <div style={{ textAlign: 'center', padding: '3.5rem', color: 'var(--seller-text-muted, #64748B)' }}>
          <div className="seller-spinner" style={{ margin: '0 auto 1rem' }} />
          Loading audit trails...
        </div>
      ) : logs.length === 0 ? (
        <div
          className="seller-empty-card"
          style={{
            textAlign: 'center',
            padding: '3rem',
            border: '1px dashed var(--seller-border-subtle, #E2E8F0)',
            borderRadius: '12px',
            backgroundColor: 'var(--seller-surface-bg, #FFFFFF)',
          }}
        >
          <p style={{ margin: 0, fontSize: '0.92rem', color: 'var(--seller-text-secondary, #475569)' }}>
            No activity logs found matching the selected criteria.
          </p>
          {(selectedCategory !== 'ALL' || debouncedSearch) && (
            <button
              type="button"
              className="seller-btn-secondary"
              onClick={() => {
                setSelectedCategory('ALL')
                handleClearSearch()
              }}
              style={{ marginTop: '0.85rem', fontSize: '0.8rem', padding: '0.35rem 0.85rem' }}
            >
              Reset Filters
            </button>
          )}
        </div>
      ) : (
        <div
          className="seller-table-wrapper"
          style={{
            overflowX: 'auto',
            background: 'var(--seller-surface-bg, #FFFFFF)',
            borderRadius: '12px',
            border: '1px solid var(--seller-border-subtle, #E2E8F0)',
          }}
        >
          <table className="seller-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.86rem' }}>
            <thead>
              <tr style={{ background: 'var(--seller-surface-hover, #F1F5F9)', borderBottom: '1px solid var(--seller-border-subtle, #E2E8F0)', textAlign: 'left' }}>
                <th style={{ padding: '0.85rem 1rem' }}>Timestamp</th>
                <th style={{ padding: '0.85rem 1rem' }}>Category</th>
                <th style={{ padding: '0.85rem 1rem' }}>Action</th>
                <th style={{ padding: '0.85rem 1rem' }}>Entity</th>
                <th style={{ padding: '0.85rem 1rem' }}>Actor</th>
                <th style={{ padding: '0.85rem 1rem', textAlign: 'right' }}>Details</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((log) => {
                const hasChanges = Boolean(
                  (log.previous_values && Object.keys(log.previous_values).length > 0) ||
                  (log.new_values && Object.keys(log.new_values).length > 0)
                )

                return (
                  <tr
                    key={log.id}
                    style={{
                      borderBottom: '1px solid var(--seller-border-subtle, #E2E8F0)',
                      backgroundColor: selectedLog?.id === log.id ? 'var(--seller-surface-hover, #F8FAFC)' : 'transparent',
                      transition: 'background-color 0.15s ease',
                    }}
                  >
                    <td style={{ padding: '0.85rem 1rem', color: 'var(--seller-text-secondary, #475569)', whiteSpace: 'nowrap' }}>
                      {log.created_at ? formatDateTime(log.created_at) : '—'}
                    </td>
                    <td style={{ padding: '0.85rem 1rem' }}>
                      <span
                        style={{
                          padding: '0.18rem 0.55rem',
                          borderRadius: '4px',
                          fontSize: '0.72rem',
                          fontWeight: 700,
                          backgroundColor: `${getCategoryColor(log.category)}18`,
                          color: getCategoryColor(log.category),
                        }}
                      >
                        {log.category}
                      </span>
                    </td>
                    <td style={{ padding: '0.85rem 1rem', fontWeight: 600, color: 'var(--seller-text-primary, #0F172A)' }}>
                      {log.action}
                    </td>
                    <td style={{ padding: '0.85rem 1rem' }}>
                      <span style={{ fontWeight: 600, color: 'var(--seller-text-primary, #0F172A)' }}>
                        {log.entity_name || log.entity_type || '—'}
                      </span>
                      {log.entity_id && (
                        <span style={{ fontSize: '0.75rem', color: 'var(--seller-text-muted, #64748B)', marginLeft: '0.35rem' }}>
                          ({log.entity_id})
                        </span>
                      )}
                    </td>
                    <td style={{ padding: '0.85rem 1rem', color: 'var(--seller-text-secondary, #475569)' }}>
                      {log.actor_name || 'System'}
                    </td>
                    <td style={{ padding: '0.85rem 1rem', textAlign: 'right' }}>
                      {hasChanges ? (
                        <button
                          type="button"
                          className="seller-btn-secondary"
                          onClick={() => setSelectedLog(log)}
                          style={{
                            fontSize: '0.78rem',
                            padding: '0.28rem 0.65rem',
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '0.35rem',
                          }}
                        >
                          View Changes &rarr;
                        </button>
                      ) : (
                        <span style={{ fontSize: '0.75rem', color: 'var(--seller-text-muted, #64748B)' }}>—</span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>

          {/* Standardized Server-Side Pagination (10 records per page) */}
          <div style={{ padding: '0.5rem 1rem 1rem' }}>
            <SellerPagination
              currentPage={page}
              totalPages={totalPages}
              totalRecords={total}
              pageSize={PAGE_SIZE}
              displayedCount={logs.length}
              onPageChange={(newPage) => setPage(newPage)}
              recordLabel="activities"
              isLoading={isLoading}
            />
          </div>
        </div>
      )}

      {/* Right-Side Slide-Over Detail Drawer */}
      {selectedLog && (
        <SellerActivityDrawer
          log={selectedLog}
          onClose={() => setSelectedLog(null)}
        />
      )}
    </div>
  )
}
