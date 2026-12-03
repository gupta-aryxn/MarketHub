import { useState, useEffect, useMemo } from 'react'
import type { PublicStoreProfileResponse } from '../../types/order'
import type { PublicProduct } from '../../types/product'
import { storeService } from '../../services/storeService'
import { resolveProductImageUrl } from '../../services/productService'
import { formatPrice } from '../../../../shared/utils/currency'
import '../../../../styles/components/SellerStorePage.css'

interface SellerStorePageProps {
  sellerId: number | string
  onSelectProduct: (product: PublicProduct) => void
  onNavigateHome: () => void
}

export function SellerStorePage({
  sellerId,
  onSelectProduct,
  onNavigateHome,
}: SellerStorePageProps) {
  const [loadedSellerId, setLoadedSellerId] = useState<number | string | null>(null)
  const [profile, setProfile] = useState<PublicStoreProfileResponse | null>(null)
  const [isFetching, setIsFetching] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)

  const [selectedCategory, setSelectedCategory] = useState<string>('ALL')
  const [searchQuery, setSearchQuery] = useState('')

  const isLoading = isFetching || loadedSellerId !== sellerId

  useEffect(() => {
    let isSubscribed = true

    storeService.getPublicStoreProfile(sellerId)
      .then((data) => {
        if (isSubscribed) {
          setProfile(data)
          setLoadedSellerId(sellerId)
          setIsFetching(false)
        }
      })
      .catch((err) => {
        if (isSubscribed) {
          setError(err instanceof Error ? err.message : 'Could not find merchant boutique.')
          setLoadedSellerId(sellerId)
          setIsFetching(false)
        }
      })

    window.scrollTo({ top: 0, behavior: 'smooth' })
    return () => {
      isSubscribed = false
    }
  }, [sellerId])

  // Extract distinct categories from seller's active products
  const categories = useMemo(() => {
    if (!profile) return []
    const set = new Set<string>()
    profile.products.forEach((p: PublicProduct) => {
      const cat = p.category_name || (p as unknown as { category?: string }).category
      if (cat) set.add(cat)
    })
    return Array.from(set)
  }, [profile])

  // Filter products by category and in-store search
  const filteredProducts = useMemo(() => {
    if (!profile) return []
    return profile.products.filter((p: PublicProduct) => {
      const cat = p.category_name || (p as unknown as { category?: string }).category
      if (selectedCategory !== 'ALL' && cat !== selectedCategory) return false
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase()
        const matchName = p.name.toLowerCase().includes(q)
        const matchDesc = p.description?.toLowerCase().includes(q)
        if (!matchName && !matchDesc) return false
      }
      return true
    })
  }, [profile, selectedCategory, searchQuery])

  // Rating fallback helper
  const effectiveRating = profile?.average_rating ?? profile?.rating ?? null

  if (isLoading) {
    return (
      <div className="store-page" aria-busy="true" aria-label="Loading boutique storefront">
        {/* Banner Skeleton */}
        <div className="store-banner store-skeleton-pulse" style={{ height: '220px' }} />

        <div className="container store-header-container">
          <div className="store-header-card">
            <div className="store-logo-wrapper store-skeleton-pulse" style={{ width: '110px', height: '110px' }} />
            <div className="store-info-content" style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              <div className="store-skeleton-pulse" style={{ height: '32px', width: '260px' }} />
              <div className="store-skeleton-pulse" style={{ height: '18px', width: '380px' }} />
              <div className="store-skeleton-pulse" style={{ height: '40px', width: '520px' }} />
            </div>
          </div>

          <div style={{ marginTop: '2.5rem' }}>
            <div className="store-products-grid">
              {[1, 2, 3, 4].map((n) => (
                <div key={n} className="store-product-card" style={{ cursor: 'default' }}>
                  <div className="store-product-img-box store-skeleton-pulse" />
                  <div className="store-product-info" style={{ gap: '0.5rem' }}>
                    <div className="store-skeleton-pulse" style={{ height: '18px', width: '80%' }} />
                    <div className="store-skeleton-pulse" style={{ height: '14px', width: '50%' }} />
                    <div className="store-skeleton-pulse" style={{ height: '20px', width: '35%', marginTop: 'auto' }} />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    )
  }

  if (error || !profile) {
    return (
      <div className="store-page" style={{ padding: '6rem 1.5rem', textAlign: 'center' }}>
        <div className="store-empty-box" style={{ maxWidth: '520px', margin: '0 auto' }}>
          <svg className="store-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
            <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
            <polyline points="9 22 9 12 15 12 15 22" />
          </svg>
          <h2 className="store-empty-title">Boutique Not Available</h2>
          <p className="store-empty-desc">
            {error || 'This merchant boutique does not exist or has no active listings currently.'}
          </p>
          <button
            type="button"
            className="cart-btn-checkout"
            style={{ maxWidth: '240px', margin: '0 auto' }}
            onClick={onNavigateHome}
          >
            Return to Marketplace
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="store-page">
      {/* Banner */}
      <div
        className="store-banner"
        style={{
          backgroundImage: profile.banner_url ? `url(${profile.banner_url})` : undefined,
        }}
      >
        <div className="store-banner-overlay" />
      </div>

      {/* Header Info */}
      <div className="container store-header-container">
        <div className="store-header-card">
          <div className="store-logo-wrapper">
            {profile.logo_url ? (
              <img src={profile.logo_url} alt={profile.shop_name} className="store-logo-img" />
            ) : (
              <span className="store-logo-placeholder">
                <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                  <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                  <path d="M3 6h18" />
                  <path d="M16 10a4 4 0 0 1-8 0" />
                </svg>
              </span>
            )}
          </div>

          <div className="store-info-content">
            <div className="store-title-row">
              <h1 className="store-name">{profile.shop_name}</h1>
              {profile.is_verified && (
                <span className="store-verified-pill" title="Verified MarketHub Merchant">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                    <path d="M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z" />
                  </svg>
                  Verified Merchant
                </span>
              )}
            </div>

            <div className="store-meta-row">
              {profile.city && profile.state && (
                <span>📍 {profile.city}, {profile.state}</span>
              )}
              {profile.member_since && (
                <span>Member since {profile.member_since}</span>
              )}
              <span>
                {effectiveRating && profile.total_reviews > 0 ? (
                  <strong style={{ color: 'var(--status-warning-text, #F59E0B)', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
                    <span>★</span>
                    <span>{effectiveRating.toFixed(1)}</span>
                    <span style={{ color: 'var(--text-muted)', fontWeight: 400 }}>({profile.total_reviews} {profile.total_reviews === 1 ? 'review' : 'reviews'})</span>
                  </strong>
                ) : (
                  <span>★ New Seller</span>
                )}
              </span>
              <span>🏷️ {profile.products.length} Active {profile.products.length === 1 ? 'Listing' : 'Listings'}</span>
            </div>

            {profile.business_description && (
              <p className="store-desc">{profile.business_description}</p>
            )}
          </div>

          <div>
            <button
              type="button"
              className="cart-btn-clear"
              style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.6rem 1.25rem', whiteSpace: 'nowrap' }}
              onClick={onNavigateHome}
              title="Return to MarketHub Homepage"
            >
              <span>← Marketplace</span>
            </button>
          </div>
        </div>

        {/* Filter and In-Store Search Bar */}
        <div className="store-filter-bar">
          <div className="store-category-pills">
            <button
              type="button"
              className={`store-cat-pill ${selectedCategory === 'ALL' ? 'is-active' : ''}`}
              onClick={() => setSelectedCategory('ALL')}
            >
              All Items ({profile.products.length})
            </button>
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                className={`store-cat-pill ${selectedCategory === cat ? 'is-active' : ''}`}
                onClick={() => setSelectedCategory(cat)}
              >
                {cat}
              </button>
            ))}
          </div>

          <div style={{ maxWidth: '280px', width: '100%' }}>
            <input
              type="text"
              placeholder={`Search ${profile.shop_name}...`}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="checkout-form-input"
              style={{ width: '100%' }}
              aria-label={`Search in ${profile.shop_name}`}
            />
          </div>
        </div>

        {/* Products Grid */}
        {profile.products.length === 0 ? (
          <div className="store-empty-box">
            <svg className="store-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <rect x="2" y="7" width="20" height="14" rx="2" ry="2" />
              <path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16" />
            </svg>
            <h3 className="store-empty-title">No Active Listings</h3>
            <p className="store-empty-desc">
              This merchant has not published any active listings in their boutique yet.
            </p>
            <button
              type="button"
              className="cart-btn-checkout"
              style={{ maxWidth: '220px', margin: '0 auto' }}
              onClick={onNavigateHome}
            >
              Explore Marketplace
            </button>
          </div>
        ) : filteredProducts.length === 0 ? (
          <div className="store-empty-box">
            <svg className="store-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <h3 className="store-empty-title">No Matches Found</h3>
            <p className="store-empty-desc">
              No products in this boutique match your search or category filter.
            </p>
            <button
              type="button"
              className="cart-btn-checkout"
              style={{ maxWidth: '200px', margin: '0 auto' }}
              onClick={() => {
                setSelectedCategory('ALL')
                setSearchQuery('')
              }}
            >
              Reset Filters
            </button>
          </div>
        ) : (
          <div className="store-products-grid" role="region" aria-label={`${profile.shop_name} catalog`}>
            {filteredProducts.map((product: PublicProduct) => {
              const imgUrl = resolveProductImageUrl(product.image_url)
              const isOutOfStock = !product.is_in_stock || product.stock_quantity <= 0

              return (
                <div
                  key={product.id}
                  className="store-product-card"
                  onClick={() => onSelectProduct(product)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelectProduct(product); } }}
                  aria-label={`View ${product.name}, ${formatPrice(product.price)}`}
                >
                  <div className="store-product-img-box">
                    {isOutOfStock && (
                      <span className="store-stock-badge">Out of Stock</span>
                    )}
                    <img
                      src={imgUrl || 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="300" height="300"%3E%3Crect width="300" height="300" fill="%2323272C"/%3E%3C/svg%3E'}
                      alt={product.name}
                      className="store-product-img"
                      loading="lazy"
                      onError={(e) => {
                        e.currentTarget.src = 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="300" height="300"%3E%3Crect width="300" height="300" fill="%2323272C"/%3E%3C/svg%3E'
                      }}
                    />
                  </div>
                  <div className="store-product-info">
                    <div className="store-product-name" title={product.name}>{product.name}</div>
                    <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
                      {product.category_name || (product as unknown as { category?: string }).category || 'Curated'}
                    </div>
                    <div className="store-product-price">
                      {formatPrice(product.price)}
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
