import { useState, useEffect, useRef } from 'react'
import type { PublicProduct } from '../../types/product'
import { resolveProductImageUrl } from '../../services/productService'
import { wishlistService } from '../../services/wishlistService'
import { cartService } from '../../services/cartService'
import { formatPrice } from '../../../../shared/utils/currency'
import { telemetryService, type DemandEventSource } from '../../services/telemetryService'

export interface ProductCardProps {
  product: PublicProduct
  onSelectProduct?: (product: PublicProduct) => void
  priority?: boolean
  onAddToCart?: (product: PublicProduct, message: string) => void
  showQuickAdd?: boolean
  badgeText?: string
  source?: DemandEventSource
}

export function ProductCard({
  product,
  onSelectProduct,
  priority = false,
  onAddToCart,
  showQuickAdd = true,
  badgeText,
  source = 'CATEGORY',
}: ProductCardProps) {
  const [isWishlisted, setIsWishlisted] = useState<boolean>(() =>
    wishlistService.isInWishlist(product.id)
  )
  const [isAdding, setIsAdding] = useState(false)
  const [justAdded, setJustAdded] = useState(false)
  const cardRef = useRef<HTMLElement | null>(null)

  // IntersectionObserver for impression telemetry
  useEffect(() => {
    const node = cardRef.current
    if (!node || typeof IntersectionObserver === 'undefined') return

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            telemetryService.trackProductImpression(product.id, source)
            observer.unobserve(entry.target)
            observer.disconnect()
          }
        })
      },
      { threshold: 0.2 }
    )

    observer.observe(node)
    return () => {
      observer.disconnect()
    }
  }, [product.id, source])

  useEffect(() => {
    const handleUpdate = () => {
      setIsWishlisted(wishlistService.isInWishlist(product.id))
    }
    window.addEventListener('markethub:wishlist-updated', handleUpdate)
    return () => {
      window.removeEventListener('markethub:wishlist-updated', handleUpdate)
    }
  }, [product.id])

  const handleToggleWishlist = (e: React.MouseEvent) => {
    e.stopPropagation()
    e.preventDefault()
    const res = wishlistService.toggleWishlist(product)
    setIsWishlisted(res.inWishlist)
  }

  // Determine variant pricing configuration
  const activeVariants = (product.variants || []).filter((v) => v.is_active && Number(v.price) > 0)
  const isMultiVariant = Boolean(product.has_variants ?? (activeVariants.length > 1))
  const minVariantPrice = typeof product.min_price === 'number'
    ? product.min_price
    : activeVariants.length > 0
    ? Math.min(...activeVariants.map((v) => Number(v.price)))
    : null

  const maxVariantPrice = typeof product.max_price === 'number'
    ? product.max_price
    : activeVariants.length > 0
    ? Math.max(...activeVariants.map((v) => Number(v.price)))
    : null

  const basePrice =
    typeof product.price === 'number'
      ? product.price
      : parseFloat(String(product.price)) || 0

  const sellingPrice = minVariantPrice ?? basePrice

  // Genuine discount detection: only inspect genuine database specifications
  const mrpRaw =
    product.specifications?.mrp ??
    product.specifications?.original_price ??
    product.specifications?.regular_price
  const originalPrice =
    typeof mrpRaw === 'number'
      ? mrpRaw
      : typeof mrpRaw === 'string'
      ? parseFloat(mrpRaw)
      : null
  const hasGenuineDiscount =
    originalPrice !== null && !isNaN(originalPrice) && originalPrice > sellingPrice
  const discountPercent = hasGenuineDiscount
    ? Math.round(((originalPrice - sellingPrice) / originalPrice) * 100)
    : 0

  const resolvedImage = resolveProductImageUrl(product.image_url)
  const brandTitle = product.store_name || product.category_name || product.category || 'Curated'
  const isOutOfStock = product.stock_quantity <= 0 || !product.is_in_stock
  const isLowStock = !isOutOfStock && product.stock_quantity <= 5

  const ratingVal = product.seller_info?.average_rating
  const hasRating = typeof ratingVal === 'number' && ratingVal > 0

  const handleClick = () => {
    telemetryService.trackProductClick(product.id, source)
    if (onSelectProduct) {
      onSelectProduct(product)
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (onSelectProduct && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault()
      telemetryService.trackProductClick(product.id, source)
      onSelectProduct(product)
    }
  }

  const handleQuickAdd = (e: React.MouseEvent) => {
    e.stopPropagation()
    e.preventDefault()
    if (isOutOfStock || isAdding) return

    setIsAdding(true)
    const activeVariants = product.variants?.filter((v) => v.is_active && v.stock_quantity > 0) ?? []
    const defaultVariant = activeVariants[0] ?? product.variants?.find((v) => v.is_active)

    const res = cartService.addToCart({
      productId: product.id,
      variantId: defaultVariant?.id ?? null,
      variant: defaultVariant?.title ?? null,
      name: product.name,
      price: defaultVariant ? Number(defaultVariant.price) : sellingPrice,
      imageUrl: product.image_url,
      quantity: 1,
      maxStock: defaultVariant ? defaultVariant.stock_quantity : product.stock_quantity,
      sellerId: product.seller_id ?? undefined,
      storeName: product.store_name,
    })

    setJustAdded(true)
    setTimeout(() => {
      setJustAdded(false)
      setIsAdding(false)
    }, 1200)

    if (onAddToCart) {
      onAddToCart(product, res.message)
    }
  }

  return (
    <article
      ref={cardRef}
      className={`product-card ${onSelectProduct ? 'product-card-interactive' : ''}`}
      role={onSelectProduct ? 'button' : undefined}
      tabIndex={onSelectProduct ? 0 : undefined}
      onClick={onSelectProduct ? handleClick : undefined}
      onKeyDown={onSelectProduct ? handleKeyDown : undefined}
      aria-label={onSelectProduct ? `View details for ${product.name}` : undefined}
    >
      <div className="product-image-container">
        {resolvedImage ? (
          <img
            src={resolvedImage}
            alt={product.name}
            className="product-image"
            width={600}
            height={600}
            loading={priority ? 'eager' : 'lazy'}
            decoding="async"
            onError={(e) => {
              const target = e.currentTarget
              target.onerror = null
              target.style.display = 'none'
              const parent = target.parentElement
              if (parent) {
                const fallback = parent.querySelector('.product-image-fallback')
                if (fallback) {
                  (fallback as HTMLElement).style.display = 'flex'
                }
              }
            }}
          />
        ) : null}

        {/* Clean SVG Fallback (No Emojis) */}
        <div
          className="product-image-fallback"
          style={{ display: resolvedImage ? 'none' : 'flex' }}
          aria-hidden="true"
        >
          <svg
            className="product-fallback-icon"
            width="36"
            height="36"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
            <line x1="3" y1="6" x2="21" y2="6" />
            <path d="M16 10a4 4 0 0 1-8 0" />
          </svg>
        </div>

        {/* Top Floating Badges */}
        <div className="product-card-top-badges">
          {badgeText ? (
            <span className="product-card-curated-badge">{badgeText}</span>
          ) : hasGenuineDiscount ? (
            <span className="product-card-discount-badge">{discountPercent}% OFF</span>
          ) : null}
        </div>

        {/* Wishlist Bookmark Button */}
        <button
          type="button"
          className={`product-card-wishlist-btn ${isWishlisted ? 'is-active' : ''}`}
          onClick={handleToggleWishlist}
          title={isWishlisted ? 'Remove from wishlist' : 'Save to wishlist'}
          aria-label={isWishlisted ? `Remove ${product.name} from wishlist` : `Save ${product.name} to wishlist`}
        >
          <svg
            width="17"
            height="17"
            viewBox="0 0 24 24"
            fill={isWishlisted ? 'currentColor' : 'none'}
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" />
          </svg>
        </button>

        {/* Quick Add to Bag Floating Action */}
        {showQuickAdd && (
          <div className="product-card-quick-action">
            <button
              type="button"
              className={`product-card-quick-add-btn ${justAdded ? 'is-success' : ''}`}
              onClick={handleQuickAdd}
              disabled={isOutOfStock || isAdding}
              aria-label={
                isOutOfStock
                  ? 'Out of stock'
                  : justAdded
                  ? 'Added to bag'
                  : `Add ${product.name} to bag`
              }
            >
              {isOutOfStock ? (
                <span>Sold Out</span>
              ) : justAdded ? (
                <>
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="20 6 9 17 4 12" />
                  </svg>
                  <span>Added</span>
                </>
              ) : (
                <>
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                    <line x1="3" y1="6" x2="21" y2="6" />
                    <path d="M16 10a4 4 0 0 1-8 0" />
                  </svg>
                  <span>Quick Add</span>
                </>
              )}
            </button>
          </div>
        )}
      </div>

      <div className="product-body">
        <div className="product-header-meta">
          <span className="product-category-tag" title={brandTitle}>{brandTitle}</span>
          {hasRating && (
            <div className="product-rating-pill" aria-label={`Rated ${ratingVal.toFixed(1)} out of 5 stars`}>
              <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" stroke="none">
                <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
              </svg>
              <span>{ratingVal.toFixed(1)}</span>
            </div>
          )}
        </div>

        <h3 className="product-name" title={product.name}>
          {product.name}
        </h3>

        <div className="product-footer">
          <div className="product-price-stack">
            <span className="product-price">
              {isMultiVariant && minVariantPrice !== null && maxVariantPrice !== null && minVariantPrice !== maxVariantPrice
                ? `${formatPrice(minVariantPrice)} – ${formatPrice(maxVariantPrice)}`
                : isMultiVariant && minVariantPrice !== null
                ? `From ${formatPrice(minVariantPrice)}`
                : formatPrice(sellingPrice)}
            </span>
            {hasGenuineDiscount && originalPrice && (
              <span className="product-original-price">{formatPrice(originalPrice)}</span>
            )}
          </div>

          <div className="product-badges-group">
            {isOutOfStock ? (
              <span className="product-badge product-badge-out-of-stock">Out of Stock</span>
            ) : isLowStock ? (
              <span className="product-badge product-badge-low-stock">
                Only {product.stock_quantity} Left
              </span>
            ) : (
              <span className="product-badge product-badge-in-stock">In Stock</span>
            )}
          </div>
        </div>
      </div>
    </article>
  )
}
