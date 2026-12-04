import { useState, useEffect, useCallback, useRef } from 'react'
import type { AuthUser } from '../../../../shared/types/auth'
import type {
  AddressResponse,
  AddressCreate,
  CheckoutSummaryResponse,
  DirectBuyItem,
  OrderResponse,
} from '../../types/order'
import { addressService } from '../../services/addressService'
import { orderService } from '../../services/orderService'
import { cartService } from '../../services/cartService'
import { formatPrice } from '../../../../shared/utils/currency'
import '../../../../styles/components/CheckoutModal.css'

interface CheckoutModalProps {
  isOpen: boolean
  onClose: () => void
  directBuyItem?: DirectBuyItem | null
  currentUser: AuthUser | null
  onOpenAuthModal: () => void
  onOrderPlaced?: (order: OrderResponse) => void
  onOpenOrders?: () => void
}

export function CheckoutModal({
  isOpen,
  onClose,
  directBuyItem,
  currentUser,
  onOpenAuthModal,
  onOrderPlaced,
  onOpenOrders,
}: CheckoutModalProps) {
  // Address states
  const [addresses, setAddresses] = useState<AddressResponse[]>([])
  const [selectedAddressId, setSelectedAddressId] = useState<number | null>(null)
  const [isAddingNewAddress, setIsAddingNewAddress] = useState(false)
  const [newAddrForm, setNewAddrForm] = useState<AddressCreate>({
    full_name: '',
    phone: '',
    street_address: '',
    apartment: '',
    city: '',
    state: '',
    pincode: '',
    is_default: false,
    address_type: 'HOME',
  })

  // Checkout summary state
  const [summary, setSummary] = useState<CheckoutSummaryResponse | null>(null)
  const [isLoadingSummary, setIsLoadingSummary] = useState(Boolean(isOpen && currentUser))
  const [summaryError, setSummaryError] = useState<string | null>(null)

  // Payment method & customer notes
  const [paymentMethod, setPaymentMethod] = useState<'COD' | 'PREPAID_PENDING'>('COD')
  const [customerNotes, setCustomerNotes] = useState('')

  // Submission & Confirmation state
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [orderError, setOrderError] = useState<string | null>(null)
  const [placedOrder, setPlacedOrder] = useState<OrderResponse | null>(null)
  const idempotencyKeyRef = useRef<string | null>(null)
  const summaryRequestKey = JSON.stringify([
    isOpen,
    currentUser?.id ?? null,
    selectedAddressId,
    directBuyItem ?? null,
  ])
  const [previousSummaryRequestKey, setPreviousSummaryRequestKey] = useState(summaryRequestKey)
  if (previousSummaryRequestKey !== summaryRequestKey) {
    setPreviousSummaryRequestKey(summaryRequestKey)
    setSummary(null)
    setIsLoadingSummary(Boolean(isOpen && currentUser))
    setSummaryError(null)
    setOrderError(null)
  }

  useEffect(() => {
    idempotencyKeyRef.current =
      typeof crypto !== 'undefined' && crypto.randomUUID
        ? crypto.randomUUID()
        : `mh-${Date.now()}-${Math.random().toString(36).slice(2)}`
  }, [summaryRequestKey])

  // Fetch addresses on modal open
  useEffect(() => {
    if (!isOpen || !currentUser) return
    let isSubscribed = true

    addressService.getAddresses()
      .then((list) => {
        if (!isSubscribed) return
        setAddresses(list)
        const def = list.find((a: AddressResponse) => a.is_default) || list[0]
        if (def) {
          setSelectedAddressId(def.id)
        } else {
          setIsAddingNewAddress(true)
        }
      })
      .catch(() => {})

    return () => {
      isSubscribed = false
    }
  }, [isOpen, currentUser])

  const loadCheckoutSummary = useCallback(() => {
    if (!isOpen || !currentUser) return
    let isSubscribed = true

    orderService.getCheckoutSummary({
      address_id: selectedAddressId ?? undefined,
      direct_buy_item: directBuyItem ?? undefined,
    })
      .then((res) => {
        if (!isSubscribed) return
        setSummary(res)
        setSummaryError(null)
        setIsLoadingSummary(false)
        if (!res.cod_eligible_all) {
          setPaymentMethod((prev) => (prev === 'COD' ? 'PREPAID_PENDING' : prev))
        }
      })
      .catch((err) => {
        if (!isSubscribed) return
        setSummaryError(err instanceof Error ? err.message : 'Could not calculate checkout summary.')
        setIsLoadingSummary(false)
      })

    return () => {
      isSubscribed = false
    }
  }, [isOpen, currentUser, selectedAddressId, directBuyItem])

  // Fetch checkout summary whenever selectedAddressId or directBuyItem changes
  useEffect(() => loadCheckoutSummary(), [loadCheckoutSummary])

  if (!isOpen) return null

  // 1. Unauthenticated Gate
  if (!currentUser) {
    return (
      <div className="checkout-overlay" onClick={onClose}>
        <div className="checkout-modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: '440px' }}>
          <div className="checkout-header">
            <h3 className="checkout-title">Sign in to Checkout</h3>
            <button type="button" className="checkout-close-btn" onClick={onClose}>✕</button>
          </div>
          <div className="checkout-body" style={{ textAlign: 'center', padding: '2rem 1.5rem' }}>
            <div style={{ display: 'flex', justifyContent: 'center', marginBottom: '1rem', color: 'var(--text-muted)' }}>
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
            <rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
            <path d="M7 11V7a5 5 0 0 1 10 0v4" />
          </svg>
        </div>
            <p style={{ color: 'var(--text-secondary, #9CA3AF)', marginBottom: '1.5rem', lineHeight: '1.5' }}>
              Please sign in with your MarketHub account to access your saved addresses and secure multi-vendor checkout.
            </p>
            <button
              type="button"
              className="checkout-btn-place-order"
              style={{ width: '100%', justifyContent: 'center' }}
              onClick={() => {
                onClose()
                onOpenAuthModal()
              }}
            >
              Sign In / Register
            </button>
          </div>
        </div>
      </div>
    )
  }

  // 2. Order Success View
  if (placedOrder) {
    return (
      <div className="checkout-overlay" onClick={onClose}>
        <div className="checkout-modal" onClick={(e) => e.stopPropagation()} style={{ maxWidth: '540px' }}>
          <div className="checkout-header">
            <h3 className="checkout-title">Order Confirmed</h3>
            <button type="button" className="checkout-close-btn" onClick={onClose}>✕</button>
          </div>
          <div className="checkout-body checkout-success-view">
            <div className="checkout-success-icon" aria-hidden="true">✓</div>
            <h2 style={{ fontSize: '1.35rem', margin: '0 0 0.5rem', color: 'var(--text-primary)' }}>Thank you for your order!</h2>
            <p style={{ color: 'var(--text-secondary)', fontSize: '0.9rem', margin: 0 }}>
              Your order has been routed directly to our verified boutique partners for packaging and dispatch.
            </p>

            <div>
              <span className="checkout-success-ordernum">{placedOrder.order_number}</span>
            </div>

            <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
              {placedOrder.payment_method === 'COD'
                ? 'Payment due on delivery'
                : 'Payment pending — no payment was collected, and the order will not be dispatched until payment is verified'}
              : <strong>{formatPrice(placedOrder.total_amount)}</strong>
            </p>

            <div className="checkout-success-actions">
              {onOpenOrders && (
                <button
                  type="button"
                  className="checkout-btn-place-order"
                  onClick={() => {
                    onClose()
                    onOpenOrders()
                  }}
                >
                  Track in My Orders
                </button>
              )}
              <button
                type="button"
                className="cart-btn-clear"
                style={{ padding: '0.85rem 1.25rem' }}
                onClick={onClose}
              >
                Continue Shopping
              </button>
            </div>
          </div>
        </div>
      </div>
    )
  }

  // Handle saving new address inline
  const handleSaveAddress = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      const created = await addressService.createAddress(newAddrForm)
      setAddresses((prev) => [created, ...prev])
      setSelectedAddressId(created.id)
      setIsAddingNewAddress(false)
      setNewAddrForm({
        full_name: '',
        phone: '',
        street_address: '',
        apartment: '',
        city: '',
        state: '',
        pincode: '',
        is_default: false,
        address_type: 'HOME',
      })
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to save address')
    }
  }

  // Handle final order creation
  const handlePlaceOrder = async () => {
    if (isLoadingSummary || !summary || summaryError) {
      setOrderError(summaryError || 'Wait for the latest checkout total to finish loading.')
      return
    }
    if (!selectedAddressId) {
      setOrderError('Please select or enter a delivery address.')
      return
    }
    setOrderError(null)
    setIsSubmitting(true)

    if (!idempotencyKeyRef.current) {
      idempotencyKeyRef.current =
        typeof crypto !== 'undefined' && crypto.randomUUID
          ? crypto.randomUUID()
          : `mh-${Date.now()}-${Math.random().toString(36).slice(2)}`
    }

    try {
      const order = await orderService.createOrder({
        address_id: selectedAddressId,
        payment_method: paymentMethod,
        direct_buy_item: directBuyItem ?? undefined,
        customer_notes: customerNotes.trim() || undefined,
        idempotency_key: idempotencyKeyRef.current,
      })

      // If cart purchase, clear cart
      if (!directBuyItem) {
        cartService.clearCart()
      }

      setPlacedOrder(order)
      if (onOrderPlaced) {
        onOrderPlaced(order)
      }
    } catch (err) {
      setOrderError(err instanceof Error ? err.message : 'Could not place order. Please review your order items and try again.')
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <div className="checkout-overlay" onClick={onClose}>
      <div className="checkout-modal" onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className="checkout-header">
          <h2 className="checkout-title">
                        <span>MarketHub Express Checkout</span>
          </h2>
          <div className="checkout-steps-tracker">
            <span className="checkout-step-pill is-active">1. Delivery</span>
            <span className="checkout-step-pill is-active">2. Payment</span>
            <span className="checkout-step-pill is-active">3. Confirmation</span>
          </div>
          <button type="button" className="checkout-close-btn" onClick={onClose} aria-label="Close checkout">✕</button>
        </div>

        {/* Content Body */}
        <div className="checkout-body">
          {orderError && (
            <div style={{ background: 'var(--status-danger-bg)', border: '1px solid rgba(239, 68, 68, 0.4)', color: 'var(--status-danger-text)', padding: '0.75rem 1rem', borderRadius: '8px', fontSize: '0.88rem' }}>
              {orderError}
            </div>
          )}

          {/* Section 1: Delivery Address Selection */}
          <section className="checkout-section" aria-labelledby="shipping-heading">
            <div className="checkout-section-header">
              <h3 id="shipping-heading" className="checkout-section-title">
                                <span>Shipping Address</span>
              </h3>
              {!isAddingNewAddress && addresses.length > 0 && (
                <button
                  type="button"
                  style={{ background: 'transparent', border: 'none', color: 'var(--color-lime-text)', fontSize: '0.82rem', fontWeight: 600, cursor: 'pointer' }}
                  onClick={() => setIsAddingNewAddress(true)}
                >
                  + Add New Address
                </button>
              )}
            </div>

            {!isAddingNewAddress ? (
              <div className="checkout-address-grid">
                {addresses.map((addr) => (
                  <div
                    key={addr.id}
                    className={`checkout-address-card ${selectedAddressId === addr.id ? 'is-selected' : ''}`}
                    onClick={() => setSelectedAddressId(addr.id)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => { if (e.key === 'Enter') setSelectedAddressId(addr.id) }}
                  >
                    <div className="checkout-address-name">{addr.full_name}</div>
                    <div className="checkout-address-phone">{addr.phone}</div>
                    <div className="checkout-address-text">
                      {addr.street_address}{addr.apartment ? `, ${addr.apartment}` : ''}<br />
                      {addr.city}, {addr.state} - {addr.pincode}
                    </div>
                    {addr.is_default && (
                      <span className="checkout-address-badge-default">Default</span>
                    )}
                  </div>
                ))}
                {addresses.length === 0 && (
                  <button
                    type="button"
                    className="checkout-btn-add-addr"
                    onClick={() => setIsAddingNewAddress(true)}
                  >
                    <span>+ Add Delivery Address</span>
                  </button>
                )}
              </div>
            ) : (
              <form onSubmit={handleSaveAddress} className="checkout-inline-form">
                <div className="checkout-form-group">
                  <label className="checkout-form-label">Full Name *</label>
                  <input
                    type="text"
                    required
                    className="checkout-form-input"
                    value={newAddrForm.full_name}
                    onChange={(e) => setNewAddrForm({ ...newAddrForm, full_name: e.target.value })}
                  />
                </div>
                <div className="checkout-form-group">
                  <label className="checkout-form-label">Phone Number *</label>
                  <input
                    type="tel"
                    required
                    className="checkout-form-input"
                    value={newAddrForm.phone}
                    onChange={(e) => setNewAddrForm({ ...newAddrForm, phone: e.target.value })}
                  />
                </div>
                <div className="checkout-form-group col-span-2">
                  <label className="checkout-form-label">Street Address / House No. *</label>
                  <input
                    type="text"
                    required
                    className="checkout-form-input"
                    value={newAddrForm.street_address}
                    onChange={(e) => setNewAddrForm({ ...newAddrForm, street_address: e.target.value })}
                  />
                </div>
                <div className="checkout-form-group col-span-2">
                  <label className="checkout-form-label">Apartment / Suite (Optional)</label>
                  <input
                    type="text"
                    className="checkout-form-input"
                    value={newAddrForm.apartment || ''}
                    onChange={(e) => setNewAddrForm({ ...newAddrForm, apartment: e.target.value })}
                  />
                </div>
                <div className="checkout-form-group">
                  <label className="checkout-form-label">City *</label>
                  <input
                    type="text"
                    required
                    className="checkout-form-input"
                    value={newAddrForm.city}
                    onChange={(e) => setNewAddrForm({ ...newAddrForm, city: e.target.value })}
                  />
                </div>
                <div className="checkout-form-group">
                  <label className="checkout-form-label">State *</label>
                  <input
                    type="text"
                    required
                    className="checkout-form-input"
                    value={newAddrForm.state}
                    onChange={(e) => setNewAddrForm({ ...newAddrForm, state: e.target.value })}
                  />
                </div>
                <div className="checkout-form-group">
                  <label className="checkout-form-label">Postal Code (PIN) *</label>
                  <input
                    type="text"
                    required
                    maxLength={6}
                    className="checkout-form-input"
                    value={newAddrForm.pincode}
                    onChange={(e) => setNewAddrForm({ ...newAddrForm, pincode: e.target.value })}
                  />
                </div>
                <div className="checkout-form-group" style={{ justifyContent: 'center' }}>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                    <input
                      type="checkbox"
                      checked={newAddrForm.is_default}
                      onChange={(e) => setNewAddrForm({ ...newAddrForm, is_default: e.target.checked })}
                    />
                    Set as default address
                  </label>
                </div>
                <div className="checkout-form-group col-span-2" style={{ flexDirection: 'row', gap: '0.6rem', marginTop: '0.5rem' }}>
                  <button type="submit" className="checkout-btn-place-order" style={{ padding: '0.6rem 1.25rem', fontSize: '0.88rem' }}>
                    Save & Use Address
                  </button>
                  {addresses.length > 0 && (
                    <button
                      type="button"
                      className="cart-btn-clear"
                      onClick={() => setIsAddingNewAddress(false)}
                    >
                      Cancel
                    </button>
                  )}
                </div>
              </form>
            )}
          </section>

          {/* Section 2: Multi-Seller Order Review & Fulfillment Breakdown */}
          <section className="checkout-section" aria-labelledby="review-heading">
            <h3 id="review-heading" className="checkout-section-title" style={{ marginBottom: '0.85rem' }}>
                            <span>Order Summary & Multi-Seller Fulfillment</span>
            </h3>

            {isLoadingSummary ? (
              <div style={{ textAlign: 'center', padding: '1rem', color: 'var(--text-muted)', fontSize: '0.88rem' }}>
                Calculating boutique line items and shipping...
              </div>
            ) : summaryError ? (
              <div style={{ color: 'var(--status-danger-text, #EF4444)', fontSize: '0.88rem' }}>{summaryError}</div>
            ) : summary ? (
              <div>
                {summary.groups.map((grp) => (
                  <div key={grp.seller_id} className="checkout-seller-group">
                    <div className="checkout-seller-group-header">
                      <span>Merchant: <strong>{grp.store_name}</strong></span>
                      <span style={{ fontSize: '0.78rem', color: 'var(--color-lime-text)' }}>
                        Subtotal: {formatPrice(grp.group_subtotal)}
                      </span>
                    </div>
                    {grp.items.map((it) => (
                      <div key={`${it.product_id}-${it.variant_id || 'base'}`} className="checkout-item-row">
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                          <span style={{ fontWeight: 600 }}>{it.product_name}</span>
                          {it.variant_title && (
                            <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>({it.variant_title})</span>
                          )}
                          <span style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>× {it.quantity}</span>
                        </div>
                        <span style={{ fontWeight: 700, color: 'var(--text-primary)' }}>
                          {formatPrice(it.unit_price * it.quantity)}
                        </span>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            ) : null}
          </section>

          {/* Section 3: Payment Method Selection */}
          <section className="checkout-section" aria-labelledby="payment-heading">
            <h3 id="payment-heading" className="checkout-section-title" style={{ marginBottom: '0.85rem' }}>
                            <span>Select Payment Method</span>
            </h3>

            <div className="checkout-payment-grid">
              {/* Cash On Delivery Option */}
              <div
                className={`checkout-payment-option ${paymentMethod === 'COD' ? 'is-selected' : ''} ${summary && !summary.cod_eligible_all ? 'is-disabled' : ''}`}
                onClick={() => {
                  if (summary?.cod_eligible_all) {
                    setPaymentMethod('COD')
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && summary?.cod_eligible_all) setPaymentMethod('COD')
                }}
              >
                <div className="checkout-payment-title">
                  <span>Cash on Delivery (COD)</span>
                </div>
                <div className="checkout-payment-desc">
                  {summary && !summary.cod_eligible_all
                    ? 'Unavailable: One or more selected products in your order do not support COD.'
                    : 'Pay with cash upon arrival at your doorstep.'}
                </div>
              </div>

              {/* Prepaid remains pending until a verified payment provider is integrated. */}
              <div
                className={`checkout-payment-option ${paymentMethod === 'PREPAID_PENDING' ? 'is-selected' : ''}`}
                onClick={() => setPaymentMethod('PREPAID_PENDING')}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter') setPaymentMethod('PREPAID_PENDING') }}
              >
                <div className="checkout-payment-title">
                  <span>Prepaid (payment pending)</span>
                </div>
                <div className="checkout-payment-desc">
                  No payment provider is connected. The order remains pending and sellers cannot dispatch it until payment is verified.
                </div>
              </div>
            </div>

            {/* Optional Customer Notes */}
            <div style={{ marginTop: '1rem' }}>
              <label style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '0.35rem' }}>
                Delivery instructions / notes for sellers (optional):
              </label>
              <textarea
                rows={2}
                placeholder="E.g. Please leave package at front door or call before arrival..."
                value={customerNotes}
                onChange={(e) => setCustomerNotes(e.target.value)}
                className="checkout-form-input"
                style={{ width: '100%', resize: 'none' }}
              />
            </div>
          </section>
        </div>

        {/* Footer with Authoritative Total and Action Button */}
        <div className="checkout-footer">
          <div className="checkout-summary-breakdown">
            <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
              Subtotal: <strong>{formatPrice(summary?.subtotal ?? 0)}</strong>
              {summary && summary.discount_amount > 0 && (
                <> • Discount: <strong style={{ color: '#10b981' }}>-{formatPrice(summary.discount_amount)}</strong></>
              )}
              {' • '}Shipping: <strong>{formatPrice(summary?.shipping_fee ?? 0)}</strong>
            </div>
            <div className="checkout-summary-total">
              Total: {formatPrice(summary?.total ?? 0)}
            </div>
          </div>

          <button
            type="button"
            className="checkout-btn-place-order"
            onClick={handlePlaceOrder}
            disabled={isSubmitting || !selectedAddressId || isLoadingSummary || !summary || Boolean(summaryError)}
          >
            {isSubmitting ? (
              <span>Securing Order...</span>
            ) : (
              <>
                <span>Place Order ({formatPrice(summary?.total ?? 0)})</span>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <path d="m9 18 6-6-6-6" />
                </svg>
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  )
}
