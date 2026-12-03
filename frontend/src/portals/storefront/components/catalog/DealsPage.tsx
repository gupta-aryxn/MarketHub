import { useState, useEffect, useMemo } from 'react'
import type { PublicProduct } from '../../types/product'
import type { PublicDealItem, DealCategoryFacet } from '../../../seller/types'
import { getPublicDeals, type DealFilterParams } from '../../services/dealService'
import { cartService } from '../../services/cartService'
import '../../../../styles/components/DealsPage.css'

interface DealsPageProps {
  onSelectProduct: (product: PublicProduct) => void
  onAddToCart?: (product: PublicProduct, message: string) => void
  onNavigateHome: (hash?: string) => void
}

function getPageNumbers(current: number, total: number): (number | 'ellipsis')[] {
  if (total <= 7) {
    return Array.from({ length: total }, (_, i) => i + 1)
  }
  if (current <= 4) {
    return [1, 2, 3, 4, 5, 'ellipsis', total]
  }
  if (current >= total - 3) {
    return [1, 'ellipsis', total - 4, total - 3, total - 2, total - 1, total]
  }
  return [1, 'ellipsis', current - 1, current, current + 1, 'ellipsis', total]
}

export function DealsPage({ onSelectProduct, onAddToCart, onNavigateHome }: DealsPageProps) {
  const pageSize = 10
  const [currentPage, setCurrentPage] = useState<number>(1)
  const [deals, setDeals] = useState<PublicDealItem[]>([])
  const [categories, setCategories] = useState<DealCategoryFacet[]>([])
  const [totalPages, setTotalPages] = useState<number>(1)
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState<number>(0)

  // Filters State
  const [selectedCategoryId, setSelectedCategoryId] = useState<number | 'ALL'>('ALL')
  const [minDiscount, setMinDiscount] = useState<number | ''>('')
  const [minPrice, setMinPrice] = useState<string>('')
  const [maxPrice, setMaxPrice] = useState<string>('')
  const [searchTerm, setSearchTerm] = useState<string>('')
  const [sortBy, setSortBy] = useState<'discount_desc' | 'price_asc' | 'newest'>('discount_desc')

  useEffect(() => {
    let active = true
    const params: DealFilterParams = {
      limit: pageSize,
      offset: (currentPage - 1) * pageSize,
      sort_by: sortBy,
    }

    if (selectedCategoryId !== 'ALL') {
      params.category_id = selectedCategoryId
    }
    if (minDiscount !== '') {
      params.min_discount = Number(minDiscount)
    }
    if (minPrice.trim() !== '' && !isNaN(Number(minPrice))) {
      params.min_price = Number(minPrice)
    }
    if (maxPrice.trim() !== '' && !isNaN(Number(maxPrice))) {
      params.max_price = Number(maxPrice)
    }
    if (searchTerm.trim() !== '') {
      params.search = searchTerm.trim()
    }

    getPublicDeals(params)
      .then((res) => {
        if (active) {
          setDeals(res.items || [])
          setTotalPages(Math.max(1, Math.ceil((res.total || 0) / pageSize)))
          if (res.categories && res.categories.length > 0) {
            setCategories(res.categories)
          }
          setIsLoading(false)
          setError(null)
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : 'Failed to load promotional deals.')
          setIsLoading(false)
        }
      })

    return () => {
      active = false
    }
  }, [currentPage, selectedCategoryId, minDiscount, minPrice, maxPrice, searchTerm, sortBy, pageSize, reloadKey])

  const handlePageChange = (page: number) => {
    if (page < 1 || page > totalPages || page === currentPage) return
    setCurrentPage(page)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const handleCategorySelect = (catId: number | 'ALL') => {
    setSelectedCategoryId(catId)
    setCurrentPage(1)
  }

  const handleDiscountSelect = (discount: number | '') => {
    setMinDiscount(discount)
    setCurrentPage(1)
  }

  const handleMinPriceChange = (val: string) => {
    setMinPrice(val)
    setCurrentPage(1)
  }

  const handleMaxPriceChange = (val: string) => {
    setMaxPrice(val)
    setCurrentPage(1)
  }

  const handleSearchChange = (val: string) => {
    setSearchTerm(val)
    setCurrentPage(1)
  }

  const handleSortChange = (val: 'discount_desc' | 'price_asc' | 'newest') => {
    setSortBy(val)
    setCurrentPage(1)
  }

  const handleResetFilters = () => {
    setSelectedCategoryId('ALL')
    setMinDiscount('')
    setMinPrice('')
    setMaxPrice('')
    setSearchTerm('')
    setSortBy('discount_desc')
    setCurrentPage(1)
  }

  // Convert deal item to PublicProduct representation for selection/cart
  const handleDealClick = (deal: PublicDealItem) => {
    const prod: PublicProduct = {
      id: deal.product_id,
      name: deal.product_name,
      price: deal.offer_price,
      image_url: deal.product_image_url || '',
      images: deal.product_image_url ? [deal.product_image_url] : [],
      category: deal.category_name || '',
      category_id: deal.category_id || 0,
      category_name: deal.category_name || undefined,
      stock_quantity: deal.available_stock,
      availability_status: deal.available_stock > 5 ? 'IN_STOCK' : deal.available_stock > 0 ? 'LOW_STOCK' : 'OUT_OF_STOCK',
      store_name: deal.seller_shop_name || deal.seller_name || 'MarketHub Seller',
      seller_id: deal.seller_id,
      is_in_stock: deal.available_stock > 0,
      specifications: {
        original_price: deal.original_price,
        deal_price: deal.offer_price,
        discount_percentage: deal.discount_percentage,
        badge: `${Math.round(deal.discount_percentage)}% OFF`,
        variant_id: deal.variant_id,
        variant_title: deal.variant_title,
      },
    }
    onSelectProduct(prod)
  }

  const handleQuickAdd = (e: React.MouseEvent, deal: PublicDealItem) => {
    e.stopPropagation()
    const res = cartService.addToCart({
      productId: deal.product_id,
      variantId: deal.variant_id ?? null,
      variant: deal.variant_title ?? null,
      name: deal.product_name,
      price: deal.offer_price,
      imageUrl: deal.product_image_url || '',
      quantity: 1,
      maxStock: deal.available_stock,
      sellerId: deal.seller_id,
      storeName: deal.seller_shop_name || deal.seller_name || 'MarketHub Seller',
    })
    if (!res.success) {
      alert(res.message || 'Failed to add deal to cart.')
      return
    }
    if (!onAddToCart) return
    const prod: PublicProduct = {
      id: deal.product_id,
      name: deal.product_name,
      price: deal.offer_price,
      image_url: deal.product_image_url || '',
      images: deal.product_image_url ? [deal.product_image_url] : [],
      category: deal.category_name || '',
      category_id: deal.category_id || 0,
      category_name: deal.category_name || undefined,
      stock_quantity: deal.available_stock,
      availability_status: deal.available_stock > 5 ? 'IN_STOCK' : deal.available_stock > 0 ? 'LOW_STOCK' : 'OUT_OF_STOCK',
      store_name: deal.seller_shop_name || deal.seller_name || 'MarketHub Seller',
      seller_id: deal.seller_id,
      is_in_stock: deal.available_stock > 0,
      specifications: {
        original_price: deal.original_price,
        deal_price: deal.offer_price,
        discount_percentage: deal.discount_percentage,
        variant_id: deal.variant_id,
        variant_title: deal.variant_title,
      },
    }
    onAddToCart(prod, `Added ${deal.product_name} at promotional rate ₹${deal.offer_price.toFixed(2)} to cart!`)
  }

  const pageNumbers = useMemo(() => getPageNumbers(currentPage, totalPages), [currentPage, totalPages])

  return (
    <div className="deals-catalog-page">
      {/* Hero Header */}
      <div className="deals-page-hero">
        <div className="container">
          <div className="deals-hero-breadcrumbs">
            <button type="button" onClick={() => onNavigateHome()} className="breadcrumb-link">
              Home
            </button>
            <span className="breadcrumb-sep">/</span>
            <span className="breadcrumb-current">All Deals</span>
          </div>

          <div className="deals-hero-content">
            <span className="deals-hero-pill">⚡ LIMITED-TIME PROMOTIONS</span>
            <h1 className="deals-hero-title">Exclusive Deals &amp; Discounts</h1>
            <p className="deals-hero-subtitle">
              Authentic promotional discounts direct from verified sellers. Prices update dynamically with verified stock.
            </p>
          </div>
        </div>
      </div>

      <div className="container deals-page-body">
        {/* Filter Controls Bar */}
        <div className="deals-filter-bar">
          {/* Search Input */}
          <div className="deals-search-box">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <input
              type="text"
              placeholder="Search deals by product, deal title or merchant..."
              value={searchTerm}
              onChange={(e) => handleSearchChange(e.target.value)}
              className="deals-search-input"
            />
            {searchTerm && (
              <button type="button" onClick={() => handleSearchChange('')} className="deals-clear-search">
                &times;
              </button>
            )}
          </div>

          {/* Sort Selector */}
          <div className="deals-sort-wrapper">
            <label htmlFor="deals-sort">Sort By:</label>
            <select
              id="deals-sort"
              value={sortBy}
              onChange={(e) => handleSortChange(e.target.value as 'discount_desc' | 'price_asc' | 'newest')}
              className="deals-sort-select"
            >
              <option value="discount_desc">Highest Discount</option>
              <option value="price_asc">Price: Low to High</option>
              <option value="newest">Newest Deals</option>
            </select>
          </div>
        </div>

        {/* Secondary Filter Row: Categories, Discounts, Price Range */}
        <div className="deals-secondary-filters">
          {/* Category Filter Pills */}
          <div className="deals-filter-group">
            <span className="filter-group-label">Category:</span>
            <div className="filter-pills-row">
              <button
                type="button"
                className={`deals-filter-pill ${selectedCategoryId === 'ALL' ? 'is-active' : ''}`}
                onClick={() => handleCategorySelect('ALL')}
              >
                All Categories
              </button>
              {categories.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className={`deals-filter-pill ${selectedCategoryId === c.id ? 'is-active' : ''}`}
                  onClick={() => handleCategorySelect(c.id)}
                >
                  {c.name} ({c.count})
                </button>
              ))}
            </div>
          </div>

          {/* Discount Percentage Filter Pills */}
          <div className="deals-filter-group">
            <span className="filter-group-label">Discount:</span>
            <div className="filter-pills-row">
              {[
                { label: 'All Discounts', value: '' },
                { label: '10%+ Off', value: 10 },
                { label: '20%+ Off', value: 20 },
                { label: '30%+ Off', value: 30 },
                { label: '50%+ Off', value: 50 },
              ].map((d) => (
                <button
                  key={d.label}
                  type="button"
                  className={`deals-filter-pill ${minDiscount === d.value ? 'is-active' : ''}`}
                  onClick={() => handleDiscountSelect(d.value as number | '')}
                >
                  {d.label}
                </button>
              ))}
            </div>
          </div>

          {/* Price Range Filter Inputs */}
          <div className="deals-filter-group price-filter-group">
            <span className="filter-group-label">Price Range:</span>
            <div className="price-inputs-row">
              <input
                type="number"
                placeholder="Min ₹"
                value={minPrice}
                onChange={(e) => handleMinPriceChange(e.target.value)}
                className="price-input"
              />
              <span className="price-sep">-</span>
              <input
                type="number"
                placeholder="Max ₹"
                value={maxPrice}
                onChange={(e) => handleMaxPriceChange(e.target.value)}
                className="price-input"
              />
              {(minPrice || maxPrice || minDiscount !== '' || selectedCategoryId !== 'ALL' || searchTerm) && (
                <button type="button" onClick={handleResetFilters} className="deals-reset-btn">
                  Reset
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Content Area */}
        {isLoading ? (
          <div className="deals-loading-state">
            <div className="deals-spinner" />
            <p>Loading active deals...</p>
          </div>
        ) : error ? (
          <div className="deals-error-state">
            <p className="error-title">Unable to load deals</p>
            <p className="error-msg">{error}</p>
            <button type="button" onClick={() => setReloadKey((k) => k + 1)} className="deals-retry-btn">
              Try Again
            </button>
          </div>
        ) : deals.length === 0 ? (
          <div className="deals-empty-state">
            <div className="empty-icon">🏷️</div>
            <h3>No Promotional Deals Found</h3>
            <p>
              We couldn’t find any active deals matching your selected criteria. Try adjusting your search keywords, price range, or category filter.
            </p>
            <button type="button" onClick={handleResetFilters} className="deals-reset-btn primary">
              Clear All Filters
            </button>
          </div>
        ) : (
          <>
            <div className="deals-catalog-grid">
              {deals.map((deal) => (
                <div
                  key={deal.id}
                  className="deal-catalog-card"
                  onClick={() => handleDealClick(deal)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => e.key === 'Enter' && handleDealClick(deal)}
                >
                  <div className="deal-image-wrapper">
                    {deal.product_image_url ? (
                      <img src={deal.product_image_url} alt={deal.product_name} className="deal-image" />
                    ) : (
                      <div className="deal-image-placeholder">No Image</div>
                    )}
                    <span className="deal-discount-badge">{Math.round(deal.discount_percentage)}% OFF</span>
                  </div>

                  <div className="deal-card-content">
                    <div className="deal-meta-row">
                      <span className="deal-category-tag">{deal.category_name || 'Marketplace'}</span>
                      {deal.variant_title && (
                        <span className="deal-variant-tag">{deal.variant_title}</span>
                      )}
                    </div>

                    <h3 className="deal-product-name">{deal.product_name}</h3>
                    {deal.title && <p className="deal-custom-title">{deal.title}</p>}

                    <div className="deal-seller-info">
                      Sold by <span className="seller-shop">{deal.seller_shop_name || 'Verified Merchant'}</span>
                    </div>

                    <div className="deal-pricing-row">
                      <div className="deal-price-block">
                        <span className="deal-offer-price">₹{deal.offer_price.toFixed(2)}</span>
                        <span className="deal-original-price">₹{deal.original_price.toFixed(2)}</span>
                      </div>
                      <span className="deal-savings-label">
                        Save ₹{(deal.original_price - deal.offer_price).toFixed(2)}
                      </span>
                    </div>

                    <div className="deal-stock-row">
                      <span className="deal-stock-status">
                        ✓ In Stock ({deal.available_stock} available)
                      </span>
                    </div>

                    <div className="deal-card-actions">
                      <button
                        type="button"
                        className="deal-add-cart-btn"
                        onClick={(e) => handleQuickAdd(e, deal)}
                      >
                        Add to Cart
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>

            {/* Pagination Controls */}
            {totalPages > 1 && (
              <div className="deals-pagination">
                <button
                  type="button"
                  className="deals-page-nav-btn"
                  disabled={currentPage <= 1}
                  onClick={() => handlePageChange(currentPage - 1)}
                >
                  &larr; Previous
                </button>

                <div className="deals-page-numbers">
                  {pageNumbers.map((p, idx) =>
                    p === 'ellipsis' ? (
                      <span key={`ellipsis-${idx}`} className="deals-page-ellipsis">
                        &hellip;
                      </span>
                    ) : (
                      <button
                        key={`page-${p}`}
                        type="button"
                        className={`deals-page-btn ${currentPage === p ? 'is-active' : ''}`}
                        onClick={() => handlePageChange(p)}
                      >
                        {p}
                      </button>
                    )
                  )}
                </div>

                <button
                  type="button"
                  className="deals-page-nav-btn"
                  disabled={currentPage >= totalPages}
                  onClick={() => handlePageChange(currentPage + 1)}
                >
                  Next &rarr;
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
