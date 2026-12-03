import { useState, useEffect, useCallback, useRef } from 'react'
import type { PublicProduct } from '../../types/product'
import type { AuthUser } from '../../../../shared/types/auth'
import { wishlistService, type WishlistItem } from '../../services/wishlistService'
import { cartService } from '../../services/cartService'
import { resolveProductImageUrl } from '../../services/productService'
import { formatPrice } from '../../../../shared/utils/currency'
import { formatDate as formatStandardDate } from '../../../../shared/utils/date'
import '../../../../styles/components/WishlistPage.css'

interface WishlistPageProps {
  onSelectProduct?: (product: PublicProduct) => void
  onNavigateHome: (hash?: string) => void
  onOpenAuthModal?: () => void
  currentUser?: AuthUser | null
}

export function WishlistPage({
  onSelectProduct,
  onNavigateHome,
  currentUser,
}: WishlistPageProps) {
  const [items, setItems] = useState<WishlistItem[]>(() => wishlistService.getWishlist())
  const [toastMessage, setToastMessage] = useState<string | null>(null)
  const [toastType, setToastType] = useState<'success' | 'info' | 'error'>('success')
  const [addingId, setAddingId] = useState<number | null>(null)
  const [isAddingAll, setIsAddingAll] = useState<boolean>(false)
  const [showClearConfirm, setShowClearConfirm] = useState<boolean>(false)

  const toastTimeoutRef = useRef<number | null>(null)

  const showToast = useCallback((msg: string, type: 'success' | 'info' | 'error' = 'success') => {
    if (toastTimeoutRef.current) {
      window.clearTimeout(toastTimeoutRef.current)
    }
    setToastMessage(msg)
    setToastType(type)
    toastTimeoutRef.current = window.setTimeout(() => {
      setToastMessage(null)
    }, 3000)
  }, [])

  useEffect(() => {
    return () => {
      if (toastTimeoutRef.current) {
        window.clearTimeout(toastTimeoutRef.current)
      }
    }
  }, [])

  // Listen to live wishlist updates across the application
  useEffect(() => {
    const handleWishlistUpdate = (e: CustomEvent<{ wishlist: WishlistItem[] }>) => {
      setItems(e.detail.wishlist)
    }
    window.addEventListener('markethub:wishlist-updated', handleWishlistUpdate as EventListener)
    return () => {
      window.removeEventListener('markethub:wishlist-updated', handleWishlistUpdate as EventListener)
    }
  }, [])

  // Sync with backend if user is authenticated
  useEffect(() => {
    if (currentUser?.id) {
      void wishlistService.refreshFromServer().then((fresh) => {
        setItems(fresh)
      })
    }
  }, [currentUser?.id])

  // Navigate to PDP
  const handleProductClick = (item: WishlistItem) => {
    if (onSelectProduct) {
      const isOut = item.isInStock === false || (item.stockQuantity !== undefined && item.stockQuantity <= 0)
      const isLow = !isOut && item.stockQuantity !== undefined && item.stockQuantity <= 5
      const status = isOut ? 'OUT_OF_STOCK' : isLow ? 'LOW_STOCK' : 'IN_STOCK'

      onSelectProduct({
        id: item.productId,
        name: item.name,
        price: item.price,
        category_id: 1,
        category_name: item.categoryTitle || 'Curated',
        image_url: item.imageUrl || null,
        stock_quantity: item.stockQuantity ?? (item.isInStock === false ? 0 : 25),
        is_in_stock: item.isInStock ?? true,
        availability_status: status,
      })
    } else {
      const path = `/products/${item.productId}`
      window.history.pushState(null, '', path)
      window.dispatchEvent(new PopStateEvent('popstate'))
    }
  }

  // Remove single item
  const handleRemove = (productId: number, e?: React.MouseEvent) => {
    if (e) e.stopPropagation()
    const res = wishlistService.removeFromWishlist(productId)
    showToast(res.message, 'info')
  }

  // Add single item to shopping bag
  const handleAddToCart = (item: WishlistItem, e?: React.MouseEvent) => {
    if (e) e.stopPropagation()
    const isOutOfStock = item.isInStock === false || (item.stockQuantity !== undefined && item.stockQuantity <= 0)
    if (isOutOfStock) {
      showToast(`${item.name} is currently out of stock.`, 'error')
      return
    }

    setAddingId(item.productId)
    try {
      const res = cartService.addToCart({
        productId: item.productId,
        name: item.name,
        price: item.price,
        imageUrl: item.imageUrl,
        variant: null,
        variantId: null,
        quantity: 1,
        maxStock: item.stockQuantity ?? 99,
      })

      if (res.success) {
        showToast(`Added ${item.name} to your shopping bag!`, 'success')
      } else {
        showToast(res.message, 'error')
      }
    } finally {
      setAddingId(null)
    }
  }

  // Move item to bag (Add to cart + remove from wishlist)
  const handleMoveToCart = (item: WishlistItem, e?: React.MouseEvent) => {
    if (e) e.stopPropagation()
    const isOutOfStock = item.isInStock === false || (item.stockQuantity !== undefined && item.stockQuantity <= 0)
    if (isOutOfStock) {
      showToast(`${item.name} is currently out of stock.`, 'error')
      return
    }

    setAddingId(item.productId)
    try {
      const res = cartService.addToCart({
        productId: item.productId,
        name: item.name,
        price: item.price,
        imageUrl: item.imageUrl,
        variant: null,
        variantId: null,
        quantity: 1,
        maxStock: item.stockQuantity ?? 99,
      })

      if (res.success) {
        wishlistService.removeFromWishlist(item.productId)
        showToast(`Moved ${item.name} to your shopping bag!`, 'success')
      } else {
        showToast(res.message, 'error')
      }
    } finally {
      setAddingId(null)
    }
  }

  // Add all in-stock items to bag
  const handleAddAllToBag = () => {
    const inStockItems = items.filter(
      (item) => item.isInStock !== false && (item.stockQuantity === undefined || item.stockQuantity > 0)
    )

    if (inStockItems.length === 0) {
      showToast('No in-stock items available in your wishlist.', 'info')
      return
    }

    setIsAddingAll(true)
    let addedCount = 0

    try {
      for (const item of inStockItems) {
        const res = cartService.addToCart({
          productId: item.productId,
          name: item.name,
          price: item.price,
          imageUrl: item.imageUrl,
          variant: null,
          variantId: null,
          quantity: 1,
          maxStock: item.stockQuantity ?? 99,
        })
        if (res.success) {
          addedCount += 1
        }
      }

      if (addedCount > 0) {
        showToast(`Successfully added ${addedCount} ${addedCount === 1 ? 'item' : 'items'} to your shopping bag!`, 'success')
      } else {
        showToast('All items are already in your shopping bag at maximum stock.', 'info')
      }
    } finally {
      setIsAddingAll(false)
    }
  }

  // Clear all items
  const handleClearAll = () => {
    wishlistService.clearWishlist()
    setShowClearConfirm(false)
    showToast('Your wishlist has been cleared.', 'info')
  }

  // Format date helper (standardized DD/MM/YYYY)
  const formatDate = (isoStr: string) => {
    return formatStandardDate(isoStr)
  }

  return (
    <div className="wishlist-page">
      {/* Toast Notification */}
      {toastMessage && (
        <div className={`wishlist-toast wishlist-toast-${toastType}`} role="status" aria-live="polite">
          <span className="wishlist-toast-icon" aria-hidden="true">
            {toastType === 'success' ? '✓' : toastType === 'error' ? '!' : 'ℹ'}
          </span>
          <span className="wishlist-toast-text">{toastMessage}</span>
          <button
            type="button"
            className="wishlist-toast-close"
            onClick={() => setToastMessage(null)}
            aria-label="Dismiss notification"
          >
            ✕
          </button>
        </div>
      )}

      <div className="container">
        {/* 1. Breadcrumbs */}
        <nav className="wishlist-breadcrumb" aria-label="Breadcrumb">
          <ol className="wishlist-breadcrumb-list">
            <li>
              <button
                type="button"
                onClick={() => onNavigateHome()}
                className="wishlist-breadcrumb-link"
              >
                Home
              </button>
            </li>
            <li className="wishlist-breadcrumb-separator" aria-hidden="true">
              /
            </li>
            <li className="wishlist-breadcrumb-current" aria-current="page">
              Saved Wishlist
            </li>
          </ol>
        </nav>

        {/* 2. Header Section */}
        <header className="wishlist-header">
          <div className="wishlist-header-info">
            <div className="wishlist-eyebrow">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" />
              </svg>
              <span>Saved Collection</span>
            </div>
            <div className="wishlist-title-row">
              <h1 className="wishlist-title">My Wishlist</h1>
              <span className="wishlist-count-badge">
                {items.length} {items.length === 1 ? 'item' : 'items'}
              </span>
            </div>
            <p className="wishlist-subtitle">
              Keep track of items you love, monitor live stock availability, and effortlessly move them into your bag.
            </p>
          </div>

          {items.length > 0 && (
            <div className="wishlist-header-actions">
              <button
                type="button"
                className="btn-wishlist-add-all"
                onClick={handleAddAllToBag}
                disabled={isAddingAll}
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                  <path d="M3 6h18" />
                  <path d="M16 10a4 4 0 0 1-8 0" />
                </svg>
                <span>{isAddingAll ? 'Adding All...' : 'Add All to Bag'}</span>
              </button>

              <button
                type="button"
                className="btn-wishlist-clear"
                onClick={() => setShowClearConfirm(true)}
                title="Clear all saved items"
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M3 6h18" />
                  <path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6" />
                  <path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2" />
                </svg>
                <span>Clear Wishlist</span>
              </button>
            </div>
          )}
        </header>

        {/* Clear Confirmation Modal */}
        {showClearConfirm && (
          <div className="wishlist-modal-backdrop" onClick={() => setShowClearConfirm(false)}>
            <div className="wishlist-modal-card" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
              <div className="wishlist-modal-icon" aria-hidden="true">
                <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M3 6h18" />
                  <path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6" />
                  <path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2" />
                </svg>
              </div>
              <h2 className="wishlist-modal-title">Clear your entire wishlist?</h2>
              <p className="wishlist-modal-desc">
                This will remove all {items.length} saved products. You can always add items back whenever you browse the store.
              </p>
              <div className="wishlist-modal-actions">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setShowClearConfirm(false)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn-danger"
                  onClick={handleClearAll}
                >
                  Yes, Clear All
                </button>
              </div>
            </div>
          </div>
        )}

        {/* 3. Main Content: Empty State or Grid */}
        {items.length === 0 ? (
          <div className="wishlist-empty-card">
            <div className="wishlist-empty-glow" aria-hidden="true" />
            <div className="wishlist-empty-icon-wrap" aria-hidden="true">
              <svg className="wishlist-empty-heart" width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" />
              </svg>
            </div>
            <span className="wishlist-empty-tag">Wishlist Is Empty</span>
            <h2 className="wishlist-empty-title">Your saved collection is feeling empty</h2>
            <p className="wishlist-empty-desc">
              Discover artisanal creations, trendy staples, and standout essentials. Tap the heart icon on any product to save it right here for later.
            </p>
            <div className="wishlist-empty-actions">
              <button
                type="button"
                className="btn-primary wishlist-empty-btn"
                onClick={() => onNavigateHome('#products')}
              >
                <span>Continue Shopping</span>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M5 12h14" />
                  <path d="m12 5 7 7-7 7" />
                </svg>
              </button>
            </div>

            <div className="wishlist-perks-row">
              <div className="wishlist-perk-item">
                <span className="wishlist-perk-icon" aria-hidden="true">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
                    <path d="M7 11V7a5 5 0 0 1 10 0v4" />
                  </svg>
                </span>
                <div>
                  <h4 className="wishlist-perk-heading">Synced Everywhere</h4>
                  <p className="wishlist-perk-text">Your list saves to your account and stays updated on every device.</p>
                </div>
              </div>
              <div className="wishlist-perk-item">
                <span className="wishlist-perk-icon" aria-hidden="true">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M12 2v4" />
                    <path d="m16.2 7.8 2.9-2.9" />
                    <path d="M18 12h4" />
                    <path d="m16.2 16.2 2.9 2.9" />
                    <path d="M12 18v4" />
                    <path d="m4.9 19.1 2.9-2.9" />
                    <path d="M2 12h4" />
                    <path d="m4.9 4.9 2.9 2.9" />
                  </svg>
                </span>
                <div>
                  <h4 className="wishlist-perk-heading">Live Availability</h4>
                  <p className="wishlist-perk-text">Real-time alerts when low stock or out-of-stock items change status.</p>
                </div>
              </div>
              <div className="wishlist-perk-item">
                <span className="wishlist-perk-icon" aria-hidden="true">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                    <path d="M3 6h18" />
                    <path d="M16 10a4 4 0 0 1-8 0" />
                  </svg>
                </span>
                <div>
                  <h4 className="wishlist-perk-heading">One-Tap Checkout</h4>
                  <p className="wishlist-perk-text">Transfer single items or your whole list directly into your bag.</p>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <div className="wishlist-grid" role="list">
            {items.map((item) => {
              const resolvedImage = resolveProductImageUrl(item.imageUrl)
              const isOutOfStock =
                item.isInStock === false || (item.stockQuantity !== undefined && item.stockQuantity <= 0)
              const isLowStock =
                !isOutOfStock && item.stockQuantity !== undefined && item.stockQuantity <= 5
              const isAdding = addingId === item.productId

              return (
                <article
                  key={item.productId}
                  className="wishlist-card"
                  role="listitem"
                  onClick={() => handleProductClick(item)}
                >
                  {/* Card Media Container */}
                  <div className="wishlist-card-media">
                    {resolvedImage ? (
                      <img
                        src={resolvedImage}
                        alt={item.name}
                        className="wishlist-card-image"
                        loading="lazy"
                        decoding="async"
                        onError={(e) => {
                          const target = e.currentTarget
                          target.onerror = null
                          target.style.display = 'none'
                          const parent = target.parentElement
                          if (parent) {
                            const fallback = parent.querySelector('.wishlist-image-fallback')
                            if (fallback) {
                              (fallback as HTMLElement).style.display = 'flex'
                            }
                          }
                        }}
                      />
                    ) : null}

                    {/* SVG Fallback */}
                    <div
                      className="wishlist-image-fallback"
                      style={{ display: resolvedImage ? 'none' : 'flex' }}
                      aria-hidden="true"
                    >
                      <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                        <line x1="3" y1="6" x2="21" y2="6" />
                        <path d="M16 10a4 4 0 0 1-8 0" />
                      </svg>
                    </div>

                    {/* Availability & Discount Badges */}
                    <div className="wishlist-card-badges">
                      {isOutOfStock ? (
                        <span className="wishlist-stock-badge badge-out-of-stock">Out of Stock</span>
                      ) : isLowStock ? (
                        <span className="wishlist-stock-badge badge-low-stock">
                          Only {item.stockQuantity} Left
                        </span>
                      ) : (
                        <span className="wishlist-stock-badge badge-in-stock">In Stock</span>
                      )}

                      {item.discount && (
                        <span className="wishlist-stock-badge badge-discount">
                          {typeof item.discount === 'number' ? `-${item.discount}%` : item.discount}
                        </span>
                      )}
                    </div>

                    {/* Quick Remove Floating Button */}
                    <button
                      type="button"
                      className="wishlist-quick-remove"
                      onClick={(e) => handleRemove(item.productId, e)}
                      title={`Remove ${item.name} from wishlist`}
                      aria-label={`Remove ${item.name} from wishlist`}
                    >
                      <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" stroke="none">
                        <path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" />
                      </svg>
                    </button>
                  </div>

                  {/* Card Content */}
                  <div className="wishlist-card-content">
                    <div className="wishlist-card-category-row">
                      <span className="wishlist-card-category">
                        {item.categoryTitle || 'Curated'}
                      </span>
                      {item.addedAt && (
                        <span className="wishlist-card-date">
                          Added {formatDate(item.addedAt)}
                        </span>
                      )}
                    </div>

                    <h3 className="wishlist-card-title" title={item.name}>
                      {item.name}
                    </h3>

                    <div className="wishlist-card-price-row">
                      <span className="wishlist-card-price">
                        {formatPrice(item.price)}
                      </span>
                    </div>

                    {/* Card Actions */}
                    <div className="wishlist-card-actions" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        className={`btn-wishlist-action-bag ${isOutOfStock ? 'is-disabled' : ''}`}
                        onClick={(e) => handleAddToCart(item, e)}
                        disabled={isOutOfStock || isAdding}
                        title={isOutOfStock ? 'Item is out of stock' : 'Add to Shopping Bag'}
                      >
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                          <path d="M3 6h18" />
                          <path d="M16 10a4 4 0 0 1-8 0" />
                        </svg>
                        <span>{isAdding ? 'Adding...' : isOutOfStock ? 'Out of Stock' : 'Add to Bag'}</span>
                      </button>

                      <button
                        type="button"
                        className="btn-wishlist-action-move"
                        onClick={(e) => handleMoveToCart(item, e)}
                        disabled={isOutOfStock || isAdding}
                        title="Move to bag and remove from wishlist"
                      >
                        Move
                      </button>

                      <button
                        type="button"
                        className="btn-wishlist-action-remove"
                        onClick={(e) => handleRemove(item.productId, e)}
                        title="Remove from wishlist"
                        aria-label="Remove item"
                      >
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M3 6h18" />
                          <path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6" />
                          <path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2" />
                        </svg>
                      </button>
                    </div>
                  </div>
                </article>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}

