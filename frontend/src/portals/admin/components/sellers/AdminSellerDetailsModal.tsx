import { useState, useEffect } from 'react'
import type { AdminUserItem } from '../../types'
import type { OrderResponse } from '../../../storefront/types/order'
import { getAdminOrders, updateSellerAccountStatus } from '../../services/adminService'
import { formatPrice } from '../../../../shared/utils/currency'
import { formatDate } from '../../../../shared/utils/date'
import { AdminNotification } from '../notifications/AdminNotification'

interface AdminSellerDetailsModalProps {
  seller: AdminUserItem
  onClose: () => void
  onViewProducts: (sellerId: number) => void
  onStatusChanged?: () => void
}

const ORDER_PAGE_SIZE = 10

function Detail({ label, value }: { label: string; value?: string | null }) {
  return (
    <div className="admin-seller-detail">
      <span>{label}</span>
      <strong>{value?.trim() || '—'}</strong>
    </div>
  )
}

export function AdminSellerDetailsModal({
  seller,
  onClose,
  onViewProducts,
  onStatusChanged,
}: AdminSellerDetailsModalProps) {
  const [orders, setOrders] = useState<OrderResponse[]>([])
  const [orderTotal, setOrderTotal] = useState(0)
  const [orderPage, setOrderPage] = useState(1)
  const [isLoadingOrders, setIsLoadingOrders] = useState(false)
  const [ordersError, setOrdersError] = useState<string | null>(null)
  const [showOrders, setShowOrders] = useState(false)

  // Seller account status management state
  const [currentStatus, setCurrentStatus] = useState<string>(seller.account_status || 'ACTIVE')
  const [showConfirmModal, setShowConfirmModal] = useState<'SUSPEND' | 'REACTIVATE' | null>(null)
  const [actionReason, setActionReason] = useState('')
  const [isSubmittingStatus, setIsSubmittingStatus] = useState(false)
  const [statusActionError, setStatusActionError] = useState<string | null>(null)
  const [statusSuccessMessage, setStatusSuccessMessage] = useState<string | null>(null)

  // Escape key support for confirmation modal or details modal
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (showConfirmModal && !isSubmittingStatus) {
          setShowConfirmModal(null)
          setActionReason('')
          setStatusActionError(null)
        } else if (!showConfirmModal) {
          onClose()
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [showConfirmModal, isSubmittingStatus, onClose])

  const loadOrders = async (page: number) => {
    setShowOrders(true)
    setIsLoadingOrders(true)
    setOrdersError(null)
    try {
      const response = await getAdminOrders(
        ORDER_PAGE_SIZE,
        (page - 1) * ORDER_PAGE_SIZE,
        seller.id
      )
      setOrders(response.orders)
      setOrderTotal(response.total)
      setOrderPage(page)
    } catch (error) {
      setOrdersError(error instanceof Error ? error.message : 'Could not load seller orders.')
      setOrders([])
    } finally {
      setIsLoadingOrders(false)
    }
  }

  const handleConfirmStatusChange = async () => {
    if (!showConfirmModal) return
    const targetStatus = showConfirmModal === 'SUSPEND' ? 'SUSPENDED' : 'ACTIVE'
    const trimmedReason = actionReason.trim()
    if (trimmedReason.length < 5) {
      setStatusActionError('Reason must be at least 5 characters long.')
      return
    }

    setIsSubmittingStatus(true)
    setStatusActionError(null)
    setStatusSuccessMessage(null)

    try {
      const result = await updateSellerAccountStatus(seller.id, targetStatus, trimmedReason)
      setCurrentStatus(result.account_status)
      setStatusSuccessMessage(
        targetStatus === 'SUSPENDED'
          ? `Seller "${seller.shop_name || seller.name}" has been suspended. Listings are deactivated.`
          : `Seller "${seller.shop_name || seller.name}" has been reactivated successfully.`
      )
      setShowConfirmModal(null)
      setActionReason('')
      onStatusChanged?.()
    } catch (err) {
      setStatusActionError(err instanceof Error ? err.message : 'Failed to update account status.')
    } finally {
      setIsSubmittingStatus(false)
    }
  }

  const isSuspended = currentStatus === 'SUSPENDED'

  return (
    <>
      <div
        className="admin-seller-modal-backdrop"
        role="presentation"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) onClose()
        }}
      >
        <section
          className="admin-seller-modal"
          role="dialog"
          aria-modal="true"
          aria-labelledby="admin-seller-details-title"
        >
          <header className="admin-seller-modal-header">
            <div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.65rem', marginBottom: '0.35rem' }}>
                <p className="admin-seller-modal-eyebrow" style={{ margin: 0 }}>Seller profile</p>
                <span
                  className={`admin-status-pill ${isSuspended ? 'admin-status-REJECTED' : 'admin-status-APPROVED'}`}
                  style={{ fontSize: '0.72rem', padding: '0.15rem 0.55rem' }}
                >
                  {isSuspended ? 'SUSPENDED' : 'ACTIVE'}
                </span>
              </div>
              <h2 id="admin-seller-details-title">{seller.shop_name || seller.name}</h2>
              <p>{seller.name} · {seller.email}</p>
            </div>
            <button type="button" className="admin-seller-modal-close" onClick={onClose} aria-label="Close seller details">
              ×
            </button>
          </header>

          {/* Success Notification with 3s auto-dismiss & manual close */}
          <AdminNotification
            message={statusSuccessMessage}
            type="success"
            onClose={() => setStatusSuccessMessage(null)}
            style={{ margin: '0.75rem 1.5rem', padding: '0.65rem 1rem' }}
          />

          <div className="admin-seller-modal-actions" style={{ flexWrap: 'wrap', gap: '0.5rem' }}>
            <button type="button" className="admin-pagination-btn" onClick={() => onViewProducts(seller.id)}>
              View products ({seller.product_count ?? 0})
            </button>
            <button
              type="button"
              className="admin-pagination-btn"
              onClick={() => loadOrders(1)}
              disabled={isLoadingOrders}
            >
              View orders ({seller.order_count ?? 0})
            </button>

            {isSuspended ? (
              <button
                type="button"
                className="admin-pagination-btn"
                style={{
                  backgroundColor: 'rgba(16, 185, 129, 0.15)',
                  color: 'var(--status-success-text)',
                  border: '1px solid rgba(16, 185, 129, 0.4)',
                  fontWeight: 600,
                  marginLeft: 'auto',
                }}
                onClick={() => {
                  setShowConfirmModal('REACTIVATE')
                  setStatusActionError(null)
                  setActionReason('')
                }}
              >
                Reactivate Seller Account
              </button>
            ) : (
              <button
                type="button"
                className="admin-pagination-btn"
                style={{
                  backgroundColor: 'rgba(239, 68, 68, 0.15)',
                  color: 'var(--status-danger-text)',
                  border: '1px solid rgba(239, 68, 68, 0.4)',
                  fontWeight: 600,
                  marginLeft: 'auto',
                }}
                onClick={() => {
                  setShowConfirmModal('SUSPEND')
                  setStatusActionError(null)
                  setActionReason('')
                }}
              >
                Suspend Seller Account
              </button>
            )}
          </div>

          {showOrders ? (
            <section className="admin-seller-orders" aria-label="Seller orders">
              <div className="admin-seller-orders-heading">
                <h3>Seller orders</h3>
                <button type="button" className="admin-seller-text-button" onClick={() => setShowOrders(false)}>
                  Seller details
                </button>
              </div>
              {isLoadingOrders ? (
                <p className="admin-seller-inline-state">Loading seller orders…</p>
              ) : ordersError ? (
                <div className="admin-seller-inline-state admin-seller-inline-error">
                  <span>{ordersError}</span>
                  <button type="button" className="admin-seller-text-button" onClick={() => loadOrders(orderPage)}>
                    Retry
                  </button>
                </div>
              ) : orders.length === 0 ? (
                <p className="admin-seller-inline-state">No orders are associated with this seller.</p>
              ) : (
                <>
                  <div className="admin-table-container admin-seller-modal-orders-container">
                    <table className="admin-table admin-seller-modal-orders-table">
                      <thead>
                        <tr><th>Order</th><th>Date</th><th>Status</th><th>Total</th></tr>
                      </thead>
                      <tbody>
                        {orders.map((order) => (
                          <tr key={order.id}>
                            <td>{order.order_number}</td>
                            <td>{formatDate(order.created_at)}</td>
                            <td><span className={`admin-status-pill admin-status-${order.status}`}>{order.status}</span></td>
                            <td>{formatPrice(order.total_amount)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {orderTotal > ORDER_PAGE_SIZE && (
                    <div className="admin-seller-order-pagination">
                      <button
                        type="button"
                        className="admin-pagination-btn"
                        disabled={orderPage <= 1 || isLoadingOrders}
                        onClick={() => loadOrders(orderPage - 1)}
                      >
                        Previous
                      </button>
                      <span>Page {orderPage} of {Math.ceil(orderTotal / ORDER_PAGE_SIZE)}</span>
                      <button
                        type="button"
                        className="admin-pagination-btn"
                        disabled={orderPage >= Math.ceil(orderTotal / ORDER_PAGE_SIZE) || isLoadingOrders}
                        onClick={() => loadOrders(orderPage + 1)}
                      >
                        Next
                      </button>
                    </div>
                  )}
                </>
              )}
            </section>
          ) : (
            <div className="admin-seller-details-grid">
              <Detail label="Account status" value={currentStatus} />
              <Detail label="Application status" value={seller.application_status} />
              <Detail label="Application submitted" value={formatDate(seller.application_created_at)} />
              <Detail label="Registered" value={formatDate(seller.created_at)} />
              <Detail label="Business type" value={seller.business_type} />
              <Detail label="Business phone" value={seller.business_phone} />
              <Detail label="Location" value={[seller.city, seller.state, seller.pincode].filter(Boolean).join(', ')} />
              <Detail label="Business address" value={seller.business_address} />
              <Detail label="Products" value={String(seller.product_count ?? 0)} />
              <Detail label="Orders" value={String(seller.order_count ?? 0)} />
              {seller.business_description && (
                <div className="admin-seller-detail admin-seller-detail-wide">
                  <span>Business description</span>
                  <strong>{seller.business_description}</strong>
                </div>
              )}
              {seller.rejection_reason && (
                <div className="admin-seller-detail admin-seller-detail-wide">
                  <span>Latest application rejection reason</span>
                  <strong>{seller.rejection_reason}</strong>
                </div>
              )}
            </div>
          )}

          <footer className="admin-seller-modal-footer">
            <button type="button" className="admin-pagination-btn" onClick={onClose}>Close</button>
          </footer>
        </section>
      </div>

      {/* Confirmation Modal for Suspend / Reactivate */}
      {showConfirmModal && (
        <div
          className="admin-seller-modal-backdrop"
          style={{ zIndex: 1200, backgroundColor: 'var(--modal-overlay, rgba(0, 0, 0, 0.65))' }}
          role="presentation"
        >
          <div
            className="admin-card"
            style={{
              maxWidth: '500px',
              width: '92%',
              margin: 'auto',
              padding: '1.75rem',
              boxShadow: 'var(--shadow-lg, 0 25px 50px -12px rgba(0, 0, 0, 0.7))',
              borderRadius: '12px',
              border: showConfirmModal === 'SUSPEND'
                ? '1px solid var(--status-danger-text, rgba(239, 68, 68, 0.4))'
                : '1px solid var(--status-success-text, rgba(16, 185, 129, 0.4))',
            }}
            role="dialog"
            aria-modal="true"
            aria-labelledby="confirm-modal-title"
          >
            <h3
              id="confirm-modal-title"
              style={{
                margin: '0 0 0.5rem',
                fontSize: '1.15rem',
                color: showConfirmModal === 'SUSPEND' ? 'var(--status-danger-text)' : 'var(--status-success-text)',
              }}
            >
              {showConfirmModal === 'SUSPEND' ? 'Suspend Seller Account' : 'Reactivate Seller Account'}
            </h3>

            <p style={{ fontSize: '0.875rem', color: 'var(--text-secondary)', lineHeight: 1.5, marginBottom: '1.25rem' }}>
              {showConfirmModal === 'SUSPEND'
                ? `Suspending "${seller.shop_name || seller.name}" will immediately deactivate all active product listings, remove them from storefront search, and prevent the seller from logging in or calling protected APIs.`
                : `Reactivating "${seller.shop_name || seller.name}" will allow the seller to log in and automatically restore the active status of products that were active prior to suspension.`}
            </p>

            <label
              htmlFor="suspension-reason-input"
              style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.35rem', color: 'var(--text-primary)' }}
            >
              {showConfirmModal === 'SUSPEND' ? 'Suspension Reason' : 'Reactivation Reason'}
              <span style={{ color: 'var(--status-danger-text)' }}> *</span>
              <span style={{ fontWeight: 400, color: 'var(--text-muted)', marginLeft: '0.5rem' }}>
                (minimum 5 characters)
              </span>
            </label>
            <textarea
              id="suspension-reason-input"
              value={actionReason}
              onChange={(e) => {
                setActionReason(e.target.value)
                if (statusActionError) setStatusActionError(null)
              }}
              placeholder={
                showConfirmModal === 'SUSPEND'
                  ? 'e.g. Terms violation: repeated counterfeit claims or non-fulfillment'
                  : 'e.g. Merchant compliance documents verified and issues resolved'
              }
              rows={3}
              style={{
                width: '100%',
                padding: '0.65rem 0.85rem',
                borderRadius: '8px',
                border: '1px solid var(--border-color)',
                backgroundColor: 'var(--bg-secondary)',
                color: 'var(--text-primary)',
                fontSize: '0.875rem',
                marginBottom: '0.75rem',
                boxSizing: 'border-box',
                fontFamily: 'inherit',
                resize: 'vertical',
              }}
            />

            {/* Status Action Error with 3s auto-dismiss & manual close */}
            <AdminNotification
              message={statusActionError}
              type="error"
              onClose={() => setStatusActionError(null)}
              style={{ marginBottom: '1rem', padding: '0.5rem 0.75rem', fontSize: '0.82rem' }}
            />

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.75rem' }}>
              <button
                type="button"
                className="admin-pagination-btn"
                onClick={() => {
                  setShowConfirmModal(null)
                  setActionReason('')
                  setStatusActionError(null)
                }}
                disabled={isSubmittingStatus}
              >
                Cancel
              </button>
              <button
                type="button"
                className={showConfirmModal === 'SUSPEND' ? 'admin-action-btn-reject' : 'admin-action-btn-approve'}
                style={{
                  fontWeight: 600,
                  opacity: actionReason.trim().length < 5 || isSubmittingStatus ? 0.6 : 1,
                  cursor: actionReason.trim().length < 5 || isSubmittingStatus ? 'not-allowed' : 'pointer',
                }}
                onClick={handleConfirmStatusChange}
                disabled={isSubmittingStatus || actionReason.trim().length < 5}
              >
                {isSubmittingStatus
                  ? 'Processing…'
                  : showConfirmModal === 'SUSPEND'
                  ? 'Confirm Suspension'
                  : 'Confirm Reactivation'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
