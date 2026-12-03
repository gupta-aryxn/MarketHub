import React, { useState, useId, useMemo, useEffect } from 'react'
import type {
  SellerOrderItem,
  FulfillmentStatus,
  FulfillmentUpdatePayload,
} from '../../types'
import { SellerNotification } from '../notifications/SellerNotification'
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification'
import { formatPrice } from '../../../../shared/utils/currency'
import { formatDate } from '../../../../shared/utils/date'

interface SellerOrdersTabProps {
  orders: SellerOrderItem[]
  totalOrders?: number
  isLoading: boolean
  error: string | null
  targetStatus?: string | null
  targetPaymentStatus?: string | null
  targetSearch?: string | null
  targetStartDate?: string | null
  targetEndDate?: string | null
  targetNavTimestamp?: number
  onUpdateFulfillment: (orderItemId: number, payload: FulfillmentUpdatePayload) => Promise<void>
  onOrdersQuery?: (
    page: number,
    status: string,
    search: string,
    paymentStatus?: string,
    startDate?: string | null,
    endDate?: string | null
  ) => Promise<void>
}

export function SellerOrdersTab({
  orders,
  totalOrders,
  isLoading,
  error,
  targetStatus: initialTargetStatus,
  targetPaymentStatus: initialTargetPaymentStatus,
  targetSearch: initialTargetSearch,
  targetStartDate: initialTargetStartDate,
  targetEndDate: initialTargetEndDate,
  targetNavTimestamp,
  onUpdateFulfillment,
  onOrdersQuery,
}: SellerOrdersTabProps) {
  const [statusFilter, setStatusFilter] = useState<string>(initialTargetStatus || 'ALL')
  const [paymentFilter, setPaymentFilter] = useState<string>(initialTargetPaymentStatus || 'ALL')
  const [searchTerm, setSearchTerm] = useState(initialTargetSearch || '')
  const [startDateFilter, setStartDateFilter] = useState<string | null>(initialTargetStartDate || null)
  const [endDateFilter, setEndDateFilter] = useState<string | null>(initialTargetEndDate || null)
  const [hasContributingTab, setHasContributingTab] = useState<boolean>(() =>
    Boolean(initialTargetStatus === 'NON_CANCELLED' || initialTargetStartDate || initialTargetEndDate)
  )
  const [currentPage, setCurrentPage] = useState(1)
  const pageSize = 10
  const [updatingItem, setUpdatingItem] = useState<SellerOrderItem | null>(null)
  const [printingItem, setPrintingItem] = useState<SellerOrderItem | null>(null)
  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3000)

  // Sync with external target navigation timestamp (forces reset even if status was already set)
  const [prevNavTimestamp, setPrevNavTimestamp] = useState<number>(targetNavTimestamp || 0)
  if (targetNavTimestamp && targetNavTimestamp !== prevNavTimestamp) {
    setPrevNavTimestamp(targetNavTimestamp)
    setStatusFilter(initialTargetStatus || 'ALL')
    setPaymentFilter(initialTargetPaymentStatus || 'ALL')
    setSearchTerm(initialTargetSearch || '')
    setStartDateFilter(initialTargetStartDate || null)
    setEndDateFilter(initialTargetEndDate || null)
    setHasContributingTab(Boolean(initialTargetStatus === 'NON_CANCELLED' || initialTargetStartDate || initialTargetEndDate))
    setCurrentPage(1)
  }

  // Sync with external target status navigation during render
  const normalizedTargetStatus = initialTargetStatus || null
  const [prevTargetStatus, setPrevTargetStatus] = useState<string | null>(normalizedTargetStatus)
  if (normalizedTargetStatus !== prevTargetStatus) {
    setPrevTargetStatus(normalizedTargetStatus)
    setStatusFilter(normalizedTargetStatus || 'ALL')
    setHasContributingTab(Boolean(normalizedTargetStatus === 'NON_CANCELLED' || startDateFilter || endDateFilter))
    setCurrentPage(1)
  }

  // Sync with external target payment status navigation during render
  const normalizedTargetPaymentStatus = initialTargetPaymentStatus || null
  const [prevTargetPaymentStatus, setPrevTargetPaymentStatus] = useState<string | null>(normalizedTargetPaymentStatus)
  if (normalizedTargetPaymentStatus !== prevTargetPaymentStatus) {
    setPrevTargetPaymentStatus(normalizedTargetPaymentStatus)
    setPaymentFilter(normalizedTargetPaymentStatus || 'ALL')
    setCurrentPage(1)
  }

  // Sync with external target search navigation during render
  const normalizedTargetSearch = initialTargetSearch || null
  const [prevTargetSearch, setPrevTargetSearch] = useState<string | null>(normalizedTargetSearch)
  if (normalizedTargetSearch !== prevTargetSearch) {
    setPrevTargetSearch(normalizedTargetSearch)
    setSearchTerm(normalizedTargetSearch || '')
    setCurrentPage(1)
  }

  // Sync with external target date navigation during render
  const normalizedTargetStartDate = initialTargetStartDate || null
  const [prevTargetStartDate, setPrevTargetStartDate] = useState<string | null>(normalizedTargetStartDate)
  if (normalizedTargetStartDate !== prevTargetStartDate) {
    setPrevTargetStartDate(normalizedTargetStartDate)
    setStartDateFilter(normalizedTargetStartDate || null)
    setHasContributingTab(Boolean(statusFilter === 'NON_CANCELLED' || normalizedTargetStartDate || endDateFilter))
    setCurrentPage(1)
  }

  const normalizedTargetEndDate = initialTargetEndDate || null
  const [prevTargetEndDate, setPrevTargetEndDate] = useState<string | null>(normalizedTargetEndDate)
  if (normalizedTargetEndDate !== prevTargetEndDate) {
    setPrevTargetEndDate(normalizedTargetEndDate)
    setEndDateFilter(normalizedTargetEndDate || null)
    setHasContributingTab(Boolean(statusFilter === 'NON_CANCELLED' || startDateFilter || normalizedTargetEndDate))
    setCurrentPage(1)
  }

  // Trigger server-side query on page, status filter, payment filter, dates, or debounced search term changes
  useEffect(() => {
    if (!onOrdersQuery) return
    const timer = window.setTimeout(() => {
      void onOrdersQuery(currentPage, statusFilter, searchTerm, paymentFilter, startDateFilter, endDateFilter)
    }, searchTerm ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [currentPage, statusFilter, paymentFilter, searchTerm, startDateFilter, endDateFilter, onOrdersQuery])

  // Modal form states
  const [targetStatus, setTargetStatus] = useState<FulfillmentStatus>('PROCESSING')
  const [trackingNumber, setTrackingNumber] = useState('')
  const [carrierName, setCarrierName] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [modalError, setModalError] = useState<string | null>(null)

  // Escape key handler for packing slip and fulfillment modals
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (printingItem) {
          setPrintingItem(null)
        } else if (updatingItem && !isSubmitting) {
          setUpdatingItem(null)
        }
      }
    }
    if (printingItem || updatingItem) {
      window.addEventListener('keydown', handleKeyDown)
    }
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [printingItem, updatingItem, isSubmitting])

  // Accessible unique IDs for form elements
  const statusSelectId = useId()
  const trackingInputId = useId()
  const carrierInputId = useId()

  const handleOpenUpdateModal = (item: SellerOrderItem) => {
    setUpdatingItem(item)
    // Suggest logical next progression
    if (item.fulfillment_status === 'PENDING') setTargetStatus('PROCESSING')
    else if (item.fulfillment_status === 'PROCESSING') setTargetStatus('READY_TO_SHIP')
    else if (item.fulfillment_status === 'READY_TO_SHIP') setTargetStatus('SHIPPED')
    else if (item.fulfillment_status === 'SHIPPED') setTargetStatus('DELIVERED')
    else setTargetStatus(item.fulfillment_status)

    setTrackingNumber(item.tracking_number || '')
    setCarrierName(item.carrier_name || '')
    setModalError(null)
  }

  const handleFulfillmentSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!updatingItem) return
    setModalError(null)
    setIsSubmitting(true)

    try {
      await onUpdateFulfillment(updatingItem.id, {
        fulfillment_status: targetStatus,
        tracking_number: trackingNumber.trim() || undefined,
        carrier_name: carrierName.trim() || undefined,
      })
      showSuccess(`Order ${updatingItem.order_id} status updated to ${targetStatus}.`)
      setUpdatingItem(null)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not update order status.'
      setModalError(msg)
      showError(msg)
    } finally {
      setIsSubmitting(false)
    }
  }

  const filteredOrders = useMemo(() => {
    if (onOrdersQuery) {
      return orders
    }
    return orders.filter((o) => {
      if (paymentFilter !== 'ALL' && (o.payment_status || '').toUpperCase() !== paymentFilter.toUpperCase()) {
        return false
      }
      if (statusFilter === 'AWAITING_FULFILLMENT') {
        if (o.fulfillment_status !== 'PENDING' && o.fulfillment_status !== 'PROCESSING' && o.fulfillment_status !== 'READY_TO_SHIP') {
          return false
        }
      } else if (statusFilter === 'NON_CANCELLED') {
        if ((o.fulfillment_status || '').toUpperCase() === 'CANCELLED') {
          return false
        }
      } else if (statusFilter !== 'ALL' && o.fulfillment_status !== statusFilter) {
        return false
      }
      if (startDateFilter || endDateFilter) {
        let orderDateStr: string | null = null
        if (o.order_date) {
          try {
            orderDateStr = new Date(o.order_date).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
          } catch {
            orderDateStr = o.order_date.split('T')[0]
          }
        }
        if (startDateFilter && orderDateStr && orderDateStr < startDateFilter) return false
        if (endDateFilter && orderDateStr && orderDateStr > endDateFilter) return false
      }
      if (searchTerm.trim()) {
        const q = searchTerm.toLowerCase()
        const matchCustomer = o.customer_name.toLowerCase().includes(q)
        const matchEmail = o.customer_email.toLowerCase().includes(q)
        const matchProd = o.product_name.toLowerCase().includes(q)
        const matchOrder = String(o.order_id).includes(q)
        if (!matchCustomer && !matchEmail && !matchProd && !matchOrder) return false
      }
      return true
    })
  }, [orders, statusFilter, paymentFilter, searchTerm, startDateFilter, endDateFilter, onOrdersQuery])

  const totalRecords = totalOrders !== undefined ? totalOrders : filteredOrders.length
  const totalPages = Math.ceil(totalRecords / pageSize) || 1
  const pagedOrders = useMemo(() => {
    if (onOrdersQuery) {
      return filteredOrders
    }
    const startIndex = (currentPage - 1) * pageSize
    return filteredOrders.slice(startIndex, startIndex + pageSize)
  }, [filteredOrders, currentPage, pageSize, onOrdersQuery])

  // Permitted options based on workflow
  const getAvailableStatuses = (current: FulfillmentStatus): FulfillmentStatus[] => {
    switch (current) {
      case 'PENDING':
        return ['PROCESSING', 'CANCELLED']
      case 'PROCESSING':
        return ['READY_TO_SHIP', 'SHIPPED', 'CANCELLED']
      case 'READY_TO_SHIP':
        return ['SHIPPED', 'CANCELLED']
      case 'SHIPPED':
        return ['DELIVERED']
      default:
        return []
    }
  }

  const hasActiveFilters = statusFilter !== 'ALL' || paymentFilter !== 'ALL' || Boolean(searchTerm.trim()) || Boolean(startDateFilter) || Boolean(endDateFilter)

  const handleResetFilters = () => {
    setStatusFilter('ALL')
    setPaymentFilter('ALL')
    setSearchTerm('')
    setStartDateFilter(null)
    setEndDateFilter(null)
    setHasContributingTab(false)
    setCurrentPage(1)
  }

  const showContributingTab = hasContributingTab || statusFilter === 'NON_CANCELLED' || Boolean(startDateFilter)
  const filterTabs = [
    { key: 'ALL', label: 'All Orders' },
    ...(showContributingTab ? [{ key: 'NON_CANCELLED', label: 'Contributing Orders' }] : []),
    { key: 'AWAITING_FULFILLMENT', label: 'Awaiting Shipment' },
    { key: 'PENDING', label: 'Pending' },
    { key: 'PROCESSING', label: 'Processing' },
    { key: 'READY_TO_SHIP', label: 'Ready to Ship' },
    { key: 'SHIPPED', label: 'Shipped' },
    { key: 'DELIVERED', label: 'Delivered' },
    { key: 'CANCELLED', label: 'Cancelled' },
  ]

  return (
    <div className="seller-orders">
      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />
      <div className="seller-card">
        {/* Filter Toolbar: Search, Payment, Date, Reset */}
        <div className="seller-orders-filter-toolbar">
          {/* Search Box */}
          <div className="seller-search-box">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="11" cy="11" r="8" />
              <path d="m21 21-4.3-4.3" />
            </svg>
            <input
              type="text"
              placeholder="Search by order ID, customer name, email, product..."
              value={searchTerm}
              onChange={(e) => {
                setSearchTerm(e.target.value)
                setCurrentPage(1)
              }}
            />
          </div>

          {/* Payment Filter */}
          <div className="seller-filter-select-wrap">
            <label htmlFor="seller-order-payment-filter" className="seller-filter-field-label">
              Payment:
            </label>
            <select
              id="seller-order-payment-filter"
              className="seller-filter-select"
              value={paymentFilter}
              onChange={(e) => {
                setPaymentFilter(e.target.value)
                setCurrentPage(1)
              }}
            >
              <option value="ALL">All Payments</option>
              <option value="PAID">Paid Only</option>
              <option value="PENDING">Pending</option>
              <option value="FAILED">Failed</option>
              <option value="REFUNDED">Refunded</option>
            </select>
          </div>

          {/* Compact Calendar-Style Date Picker */}
          <div className="seller-date-picker-wrap">
            <label htmlFor="seller-order-start-date" className="seller-filter-field-label">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ marginRight: '0.25rem', verticalAlign: '-2px' }}>
                <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
                <line x1="16" y1="2" x2="16" y2="6" />
                <line x1="8" y1="2" x2="8" y2="6" />
                <line x1="3" y1="10" x2="21" y2="10" />
              </svg>
              Date:
            </label>
            <div className="seller-date-inputs-group">
              <input
                id="seller-order-start-date"
                type="date"
                className="seller-date-picker-input"
                value={startDateFilter || ''}
                onChange={(e) => {
                  const val = e.target.value || null
                  setStartDateFilter(val)
                  if (!endDateFilter || (val && endDateFilter < val)) {
                    setEndDateFilter(val)
                  }
                  if (val) setHasContributingTab(true)
                  setCurrentPage(1)
                }}
                aria-label="Start Date"
              />
              <span className="seller-date-range-sep">to</span>
              <input
                id="seller-order-end-date"
                type="date"
                className="seller-date-picker-input"
                value={endDateFilter || ''}
                min={startDateFilter || undefined}
                onChange={(e) => {
                  const val = e.target.value || null
                  setEndDateFilter(val)
                  if (!startDateFilter && val) {
                    setStartDateFilter(val)
                  }
                  if (val) setHasContributingTab(true)
                  setCurrentPage(1)
                }}
                aria-label="End Date"
              />
              {(startDateFilter || endDateFilter) && (
                <button
                  type="button"
                  className="seller-date-clear-icon-btn"
                  onClick={() => {
                    setStartDateFilter(null)
                    setEndDateFilter(null)
                    setHasContributingTab(false)
                    if (statusFilter === 'NON_CANCELLED') {
                      setStatusFilter('ALL')
                    }
                    setCurrentPage(1)
                  }}
                  title="Clear date filter"
                  aria-label="Clear date filter"
                >
                  ×
                </button>
              )}
            </div>
          </div>

          {/* Reset Filters */}
          {hasActiveFilters && (
            <button
              type="button"
              className="seller-btn-secondary seller-btn-sm seller-reset-filters-btn"
              onClick={handleResetFilters}
              title="Reset all search, date, status, and payment filters"
            >
              Reset Filters
            </button>
          )}
        </div>

        {/* Status Navigation Tabs with Horizontal Scrolling */}
        <div className="seller-filter-tabs" style={{ marginBottom: '1.25rem' }}>
          {filterTabs.map((tab) => (
            <button
              key={tab.key}
              type="button"
              className={`seller-filter-tab ${statusFilter === tab.key ? 'is-active' : ''}`}
              onClick={() => {
                setStatusFilter(tab.key)
                setCurrentPage(1)
              }}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Orders Table */}
        {isLoading ? (
          <div className="seller-loading-state">
            <div className="seller-spinner" />
            <p>Loading merchant orders...</p>
          </div>
        ) : error ? (
          <div className="seller-empty-state">
            <p style={{ color: 'var(--status-danger-text, #EF4444)' }}>{error}</p>
          </div>
        ) : filteredOrders.length === 0 ? (
          <div className="seller-empty-state">
            <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#8D9088" strokeWidth="1.5">
              <circle cx="8" cy="21" r="1" />
              <circle cx="19" cy="21" r="1" />
              <path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12" />
            </svg>
            <h3>No orders found</h3>
            <p>
              {orders.length === 0
                ? 'Your boutique has not received any customer orders yet.'
                : 'No orders match your filter criteria.'}
            </p>
          </div>
        ) : (
          <>
            <div className="seller-table-container">
              <table className="seller-table">
                <thead>
                  <tr>
                    <th>Order ID</th>
                    <th>Product Item</th>
                    <th>Customer &amp; Shipping</th>
                    <th>Item Total</th>
                    <th>Payment</th>
                    <th>Fulfillment Status</th>
                    <th style={{ textAlign: 'right' }}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {pagedOrders.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <div style={{ fontWeight: 700, color: 'var(--text-primary)' }}>
                          {item.order_number || item.order_id}
                        </div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                          {formatDate(item.order_date)}
                        </div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                          {item.product_name}
                        </div>
                        <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>
                          Qty: {item.quantity} &bull; {formatPrice(item.price_at_purchase)}
                        </div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 500, fontSize: '0.84rem' }}>{item.customer_name}</div>
                        <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)' }}>{item.customer_email}</div>
                        {([item.shipping_address, item.shipping_city, item.shipping_state].filter(Boolean).join(', ')) && (
                          <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginTop: '0.15rem' }}>
                            {[item.shipping_address, item.shipping_city, item.shipping_state].filter(Boolean).join(', ')}
                          </div>
                        )}
                      </td>
                      <td style={{ fontWeight: 700, color: 'var(--color-primary-dark)' }}>
                        {formatPrice(item.total_item_price)}
                      </td>
                      <td>
                        <span className={`status-pill ${item.payment_status === 'PAID' ? 'success' : item.payment_status === 'REFUNDED' ? 'danger' : 'warning'}`}>
                          {item.payment_status}
                        </span>
                      </td>
                      <td>
                        <span className={`status-pill ${item.fulfillment_status === 'DELIVERED' ? 'success' : item.fulfillment_status === 'SHIPPED' ? 'info' : item.fulfillment_status === 'CANCELLED' ? 'danger' : 'warning'}`}>
                          {item.fulfillment_status}
                        </span>
                        {item.tracking_number && (
                          <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', marginTop: '0.2rem' }}>
                            {item.carrier_name || 'Carrier'}: {item.tracking_number}
                          </div>
                        )}
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '0.4rem', justifyContent: 'flex-end' }}>
                          <button
                            type="button"
                            className="seller-btn-secondary seller-btn-sm"
                            onClick={() => setPrintingItem(item)}
                            title="Print Packing Slip"
                          >
                            Slip
                          </button>
                          {getAvailableStatuses(item.fulfillment_status).length > 0 && (
                            <button
                              type="button"
                              className="seller-btn-primary seller-btn-sm"
                              onClick={() => handleOpenUpdateModal(item)}
                            >
                              Update
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Pagination Controls */}
            {totalPages > 1 && (
              <div className="seller-pagination">
                <button
                  type="button"
                  className="seller-btn-secondary seller-btn-sm"
                  onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  disabled={currentPage === 1}
                >
                  Previous
                </button>
                <span className="seller-pagination-info">
                  Page {currentPage} of {totalPages} ({totalRecords} orders)
                </span>
                <button
                  type="button"
                  className="seller-btn-secondary seller-btn-sm"
                  onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                  disabled={currentPage === totalPages}
                >
                  Next
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {/* Fulfillment Status Update Modal */}
      {updatingItem && (
        <div className="seller-modal-overlay">
          <div className="seller-modal-dialog">
            <div className="seller-modal-header">
              <h3 className="seller-modal-title">Update Fulfillment: Order {updatingItem.order_id}</h3>
              <button
                type="button"
                className="seller-modal-close"
                onClick={() => setUpdatingItem(null)}
                disabled={isSubmitting}
              >
                &times;
              </button>
            </div>

            <form onSubmit={handleFulfillmentSubmit}>
              <div className="seller-modal-body">
                {modalError && (
                  <div className="seller-form-error" style={{ marginBottom: '1rem' }}>
                    {modalError}
                  </div>
                )}

                <div className="seller-form-group">
                  <label htmlFor={statusSelectId} className="seller-form-label">New Status</label>
                  <select
                    id={statusSelectId}
                    className="seller-form-select"
                    value={targetStatus}
                    onChange={(e) => setTargetStatus(e.target.value as FulfillmentStatus)}
                  >
                    {getAvailableStatuses(updatingItem.fulfillment_status).map((st) => (
                      <option key={st} value={st}>{st}</option>
                    ))}
                  </select>
                </div>

                {(targetStatus === 'SHIPPED' || targetStatus === 'READY_TO_SHIP') && (
                  <>
                    <div className="seller-form-group">
                      <label htmlFor={carrierInputId} className="seller-form-label">Carrier Name</label>
                      <input
                        id={carrierInputId}
                        type="text"
                        className="seller-form-input"
                        placeholder="e.g. Blue Dart, FedEx, Delhivery"
                        value={carrierName}
                        onChange={(e) => setCarrierName(e.target.value)}
                      />
                    </div>
                    <div className="seller-form-group">
                      <label htmlFor={trackingInputId} className="seller-form-label">Tracking / Consignment Number</label>
                      <input
                        id={trackingInputId}
                        type="text"
                        className="seller-form-input"
                        placeholder="e.g. FEDEX-948204820"
                        value={trackingNumber}
                        onChange={(e) => setTrackingNumber(e.target.value)}
                      />
                    </div>
                  </>
                )}
              </div>

              <div className="seller-modal-footer">
                <button
                  type="button"
                  className="seller-btn-secondary"
                  onClick={() => setUpdatingItem(null)}
                  disabled={isSubmitting}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="seller-btn-primary"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? 'Updating...' : 'Confirm Update'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Packing Slip Modal */}
      {printingItem && (
        <div className="seller-modal-overlay">
          <div className="seller-modal-dialog" style={{ maxWidth: '640px' }}>
            <div className="seller-modal-header">
              <h3 className="seller-modal-title">Packing Slip &bull; Order {printingItem.order_id}</h3>
              <button
                type="button"
                className="seller-modal-close"
                onClick={() => setPrintingItem(null)}
              >
                &times;
              </button>
            </div>

            <div className="seller-modal-body" id="printable-packing-slip">
              <div style={{ display: 'flex', justifyContent: 'space-between', borderBottom: '2px solid var(--seller-border-subtle, #0F172A)', paddingBottom: '0.85rem' }}>
                <div>
                  <h2 style={{ margin: 0, fontSize: '1.25rem', fontWeight: 800 }}>MarketHub Merchant Dispatch</h2>
                  <div style={{ fontSize: '0.8rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>Order Date: {printingItem.order_date || 'Today'}</div>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <div style={{ fontSize: '1.1rem', fontWeight: 700, fontFamily: 'monospace' }}>MH-{printingItem.order_id}</div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--seller-text-muted, #64748B)' }}>Fulfillment: {printingItem.fulfillment_status}</div>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', margin: '1rem 0' }}>
                <div style={{ padding: '0.75rem', backgroundColor: 'var(--seller-surface-hover, #F8FAFC)', borderRadius: '8px', border: '1px solid var(--seller-border-subtle, transparent)' }}>
                  <strong style={{ fontSize: '0.82rem', display: 'block', marginBottom: '0.25rem' }}>Deliver To:</strong>
                  <div style={{ fontSize: '0.82rem', fontWeight: 600 }}>{printingItem.customer_name}</div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--seller-text-secondary, #475569)', marginTop: '0.2rem' }}>{printingItem.shipping_address}</div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>{printingItem.customer_email}</div>
                </div>
                <div style={{ padding: '0.75rem', backgroundColor: 'var(--seller-surface-hover, #F8FAFC)', borderRadius: '8px', border: '1px solid var(--seller-border-subtle, transparent)' }}>
                  <strong style={{ fontSize: '0.82rem', display: 'block', marginBottom: '0.25rem' }}>Logistics:</strong>
                  <div style={{ fontSize: '0.82rem' }}>Carrier: {printingItem.carrier_name || 'BlueDart Express'}</div>
                  <div style={{ fontSize: '0.82rem', fontFamily: 'monospace', marginTop: '0.2rem' }}>
                    AWB: {printingItem.tracking_number || 'Pending Generation'}
                  </div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.2rem' }}>
                    Payment: {printingItem.payment_status}
                  </div>
                </div>
              </div>

              <table style={{ width: '100%', borderCollapse: 'collapse', margin: '1rem 0' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--seller-border-subtle, #CBD5E1)', fontSize: '0.75rem', color: 'var(--seller-text-muted, #64748B)', textAlign: 'left' }}>
                    <th style={{ padding: '0.5rem 0' }}>Item</th>
                    <th style={{ padding: '0.5rem 0', textAlign: 'center' }}>Qty</th>
                    <th style={{ padding: '0.5rem 0', textAlign: 'right' }}>Rate</th>
                    <th style={{ padding: '0.5rem 0', textAlign: 'right' }}>Amount</th>
                  </tr>
                </thead>
                <tbody>
                  <tr style={{ borderBottom: '1px solid var(--seller-border-subtle, #E2E8F0)', fontSize: '0.84rem' }}>
                    <td style={{ padding: '0.6rem 0' }}>
                      <strong>{printingItem.product_name}</strong>
                      <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)' }}>SKU: ART-CER-{printingItem.product_id}</div>
                    </td>
                    <td style={{ padding: '0.6rem 0', textAlign: 'center', fontWeight: 700 }}>{printingItem.quantity}</td>
                    <td style={{ padding: '0.6rem 0', textAlign: 'right' }}>{formatPrice(printingItem.price_at_purchase)}</td>
                    <td style={{ padding: '0.6rem 0', textAlign: 'right', fontWeight: 700 }}>{formatPrice(printingItem.total_item_price)}</td>
                  </tr>
                </tbody>
              </table>

              <div style={{ textAlign: 'right', fontSize: '1rem', fontWeight: 800, marginTop: '0.5rem' }}>
                Total: {formatPrice(printingItem.total_item_price)}
              </div>
            </div>

            <div className="seller-modal-footer">
              <button
                type="button"
                className="seller-btn-secondary"
                onClick={() => setPrintingItem(null)}
              >
                Close
              </button>
              <button
                type="button"
                className="seller-btn-primary"
                onClick={() => window.print()}
              >
                Print Slip
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
