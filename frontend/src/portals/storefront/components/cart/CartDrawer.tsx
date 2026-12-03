import { useState, useEffect, useMemo } from 'react'
import { cartService, type CartItem } from '../../services/cartService'
import { resolveProductImageUrl } from '../../services/productService'
import { API_BASE_URL } from '../../../../shared/constants/auth'
import { formatPrice } from '../../../../shared/utils/currency'
import type { PublicProduct } from '../../types/product'
import '../../../../styles/components/CartDrawer.css'

interface CartDrawerProps {
  isOpen: boolean
  onClose: () => void
  onOpenCheckout: () => void
  onNavigateHome?: () => void
  onSelectProduct?: (product: PublicProduct) => void
}

export function CartDrawer({
  isOpen,
  onClose,
  onOpenCheckout,
  onNavigateHome,
  onSelectProduct,
}: CartDrawerProps) {
  const [cartItems, setCartItems] = useState<CartItem[]>(() => cartService.getCart())
  const [crossSellItems, setCrossSellItems] = useState<PublicProduct[]>([])

  const bagProductKey = useMemo(
    () =>
      Array.from(new Set(cartItems.map((i) => i.productId)))
        .sort((a, b) => a - b)
        .join(','),
    [cartItems]
  )

  useEffect(() => {
    if (!isOpen || !bagProductKey) {
      return
    }
    const controller = new AbortController()
    const productIds = bagProductKey.split(',').map(Number).filter((n) => n > 0)
    fetch(`${API_BASE_URL}/api/cart/recommendations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ product_ids: productIds, limit: 3 }),
      signal: controller.signal,
    })
      .then((res) => (res.ok ? res.json() : { items: [] }))
      .then((data: { items?: PublicProduct[] }) => {
        setCrossSellItems(Array.isArray(data.items) ? data.items : [])
      })
      .catch(() => {
        // Non-blocking cross-sell
      })
    return () => controller.abort()
  }, [isOpen, bagProductKey])

  useEffect(() => {
    // Reactive listener for cart updates
    const handleCartUpdated = (e: CustomEvent<{ cart: CartItem[] }>) => {
      setCartItems(e.detail.cart)
    }

    window.addEventListener(
      'markethub:cart-updated',
      handleCartUpdated as EventListener
    )
    return () => {
      window.removeEventListener(
        'markethub:cart-updated',
        handleCartUpdated as EventListener
      )
    }
  }, [])

  useEffect(() => {
    if (!isOpen) return
    const prevBodyOverflow = document.body.style.overflow
    const prevHtmlOverflow = document.documentElement.style.overflow
    document.body.style.overflow = 'hidden'
    document.documentElement.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = prevBodyOverflow
      document.documentElement.style.overflow = prevHtmlOverflow
    }
  }, [isOpen])

  if (!isOpen) return null

  const totalCount = cartItems.length
  const subtotal = cartItems.reduce((acc, item) => acc + item.price * item.quantity, 0)
  const hasUnavailableItems = cartItems.some(
    (item) => item.isAvailable === false || item.maxStock <= 0
  )

  // Group items by store / seller
  const groupedByStore = cartItems.reduce((acc, item) => {
    const store = item.storeName || 'Boutique Merchant'
    if (!acc[store]) acc[store] = []
    acc[store].push(item)
    return acc
  }, {} as Record<string, CartItem[]>)

  const handleUpdateQty = (id: string, newQty: number) => {
    cartService.updateQuantity(id, newQty)
  }

  const handleRemove = (id: string) => {
    cartService.removeFromCart(id)
  }

  const handleClear = () => {
    cartService.clearCart()
  }

  const handleProceed = () => {
    onClose()
    onOpenCheckout()
  }

  return (
    <div className="cart-drawer-overlay" onClick={onClose}>
      <aside
        className="cart-drawer"
        role="dialog"
        aria-label="Shopping Bag"
        aria-modal="true"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="cart-drawer-header">
          <div className="cart-drawer-title-row">
            <h2 className="cart-drawer-title">Shopping Bag</h2>
            <span className="cart-drawer-badge">{totalCount}</span>
          </div>
          <button
            type="button"
            className="cart-drawer-close"
            onClick={onClose}
            aria-label="Close bag"
          >
            ✕
          </button>
        </div>

        <div className="cart-drawer-body">
          {cartItems.length === 0 ? (
            <div className="cart-drawer-empty">
              <div className="cart-drawer-empty-icon" aria-hidden="true">
            <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
              <path d="M3 6h18" />
              <path d="M16 10a4 4 0 0 1-8 0" />
            </svg>
          </div>
              <h3>Your bag is empty</h3>
              <p>Explore our curated collections of handcrafted essentials and unique wares.</p>
              {onNavigateHome && (
                <button
                  type="button"
                  className="cart-btn-checkout"
                  onClick={() => {
                    onClose()
                    onNavigateHome()
                  }}
                >
                  Explore Products
                </button>
              )}
            </div>
          ) : (
            Object.entries(groupedByStore).map(([storeName, items]) => (
              <div key={storeName} className="cart-group">
                <div className="cart-group-header">
                  
                  <span>Fulfilled by: <strong>{storeName}</strong></span>
                </div>
                {items.map((item) => {
                  const resolvedImg = resolveProductImageUrl(item.imageUrl)
                  const handleOpenItemPdp = () => {
                    if (!onSelectProduct) return
                    onClose()
                    onSelectProduct({
                      id: item.productId,
                      name: item.name,
                      price: item.price,
                      image_url: item.imageUrl,
                      category_id: 0,
                      category: '',
                      stock_quantity: item.maxStock,
                      is_in_stock: item.maxStock > 0,
                      availability_status: item.maxStock > 5 ? 'IN_STOCK' : item.maxStock > 0 ? 'LOW_STOCK' : 'OUT_OF_STOCK',
                      seller_id: item.sellerId,
                      store_name: item.storeName,
                    })
                  }
                  return (
                    <div key={item.id} className="cart-item">
                      <img
                        src={resolvedImg || 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="68" height="68"%3E%3Crect width="68" height="68" fill="%2323272C"/%3E%3C/svg%3E'}
                        alt={item.name}
                        className="cart-item-img"
                        style={onSelectProduct ? { cursor: 'pointer' } : undefined}
                        onClick={handleOpenItemPdp}
                        loading="lazy"
                        onError={(e) => {
                          e.currentTarget.onerror = null
                          e.currentTarget.src =
                            'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="68" height="68"%3E%3Crect width="68" height="68" fill="%2323272C"/%3E%3C/svg%3E'
                        }}
                      />
                      <div className="cart-item-details">
                        <span
                          className="cart-item-name"
                          title={item.name}
                          style={onSelectProduct ? { cursor: 'pointer' } : undefined}
                          onClick={handleOpenItemPdp}
                        >
                          {item.name}
                        </span>
                        {item.variant && (
                          <span className="cart-item-variant">Variant: {item.variant}</span>
                        )}
                        {(item.isAvailable === false || item.maxStock <= 0) && (
                          <span style={{ color: '#ef4444', fontSize: '0.75rem', fontWeight: 600, display: 'block', marginTop: '2px' }}>
                            Unavailable / Out of Stock
                          </span>
                        )}
                        <div className="cart-item-price-row">
                          <span className="cart-item-price">{formatPrice(item.price * item.quantity)}</span>
                          <div className="cart-item-qty-control">
                            <button
                              type="button"
                              className="cart-item-qty-btn"
                              onClick={() => handleUpdateQty(item.id, item.quantity - 1)}
                              aria-label="Decrease quantity"
                            >
                              -
                            </button>
                            <span className="cart-item-qty-val">{item.quantity}</span>
                            <button
                              type="button"
                              className="cart-item-qty-btn"
                              disabled={item.quantity >= item.maxStock}
                              onClick={() => handleUpdateQty(item.id, item.quantity + 1)}
                              aria-label="Increase quantity"
                            >
                              +
                            </button>
                          </div>
                          <button
                            type="button"
                            className="cart-item-remove-btn"
                            onClick={() => handleRemove(item.id)}
                            title="Remove item"
                            aria-label={`Remove ${item.name} from cart`}
                          >
                            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                              <path d="M3 6h18" />
                              <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                            </svg>
                          </button>
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            ))
          )}

          {cartItems.length > 0 && bagProductKey && crossSellItems.length > 0 && (
            <div className="cart-cross-sell">
              <div className="cart-cross-sell-title">Pairs Well With Your Bag</div>
              <div className="cart-cross-sell-list">
                {crossSellItems.map((rec) => {
                  const recImg = resolveProductImageUrl(rec.image_url)
                  const handleOpenRecPdp = () => {
                    if (!onSelectProduct) return
                    onClose()
                    onSelectProduct(rec)
                  }
                  return (
                    <div key={rec.id} className="cart-cross-sell-item">
                      <img
                        src={recImg || 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="44" height="44"%3E%3Crect width="44" height="44" fill="%2323272C"/%3E%3C/svg%3E'}
                        alt={rec.name}
                        className="cart-cross-sell-img"
                        style={onSelectProduct ? { cursor: 'pointer' } : undefined}
                        onClick={handleOpenRecPdp}
                      />
                      <div className="cart-cross-sell-info">
                        <span
                          className="cart-cross-sell-name"
                          title={rec.name}
                          style={onSelectProduct ? { cursor: 'pointer' } : undefined}
                          onClick={handleOpenRecPdp}
                        >
                          {rec.name}
                        </span>
                        <span className="cart-cross-sell-price">{formatPrice(rec.price)}</span>
                      </div>
                      <button
                        type="button"
                        className="cart-cross-sell-add"
                        onClick={(e) => {
                          e.stopPropagation()
                          cartService.addToCart({
                            productId: rec.id,
                            name: rec.name,
                            price: rec.price,
                            imageUrl: rec.image_url || '',
                            quantity: 1,
                            maxStock: rec.stock_quantity || 10,
                            isAvailable: rec.is_in_stock,
                            sellerId: rec.seller_id ?? undefined,
                            storeName: rec.store_name ?? undefined,
                          })
                        }}
                      >
                        + Add
                      </button>
                    </div>
                  )
                })}
              </div>
            </div>
          )}
        </div>

        {cartItems.length > 0 && (
          <div className="cart-drawer-footer">
            <div className="cart-drawer-summary-row">
              <span>Subtotal</span>
              <span>{formatPrice(subtotal)}</span>
            </div>
            <div className="cart-drawer-summary-row">
              <span>Shipping</span>
              <span style={{ color: 'var(--color-lime-text)' }}>Calculated at checkout</span>
            </div>
            <div className="cart-drawer-summary-row cart-drawer-total-row">
              <span>Estimated Total</span>
              <span className="cart-drawer-total-amount">{formatPrice(subtotal)}</span>
            </div>
            {hasUnavailableItems && (
              <div style={{ color: '#ef4444', fontSize: '0.8rem', padding: '6px 0', textAlign: 'center', fontWeight: 500 }}>
                Please remove unavailable item(s) before checkout.
              </div>
            )}
            <button
              type="button"
              className="cart-btn-checkout"
              disabled={hasUnavailableItems}
              onClick={handleProceed}
            >
              <span>Proceed to Checkout</span>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                <path d="m9 18 6-6-6-6" />
              </svg>
            </button>
            <button
              type="button"
              className="cart-btn-clear"
              onClick={handleClear}
            >
              Empty Bag
            </button>
          </div>
        )}
      </aside>
    </div>
  )
}
