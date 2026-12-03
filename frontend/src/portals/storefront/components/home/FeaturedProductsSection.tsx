import type { PublicProduct, StorefrontCategory } from '../../types/product'
import { ProductCard } from '../catalog/ProductCard'

export interface FeaturedProductsSectionProps {
  products: PublicProduct[]
  displayedProducts?: PublicProduct[]
  categories: StorefrontCategory[]
  selectedCategoryId: number | 'ALL'
  totalMatchingCount?: number
  totalCatalogCount?: number
  isLoading: boolean
  isLoadingMore?: boolean
  hasMore?: boolean
  error: string | null
  activeCategory: StorefrontCategory | null
  onFilterCategory: (categoryId: number | 'ALL') => void
  onLoadMore?: () => void
  onSelectProduct: (product: PublicProduct) => void
  onSelectCategory: (category: StorefrontCategory) => void
  onRetry: () => void
  onAddToCart?: (product: PublicProduct, message: string) => void
  title?: string
  subtitle?: string
}

export function FeaturedProductsSection({
  products,
  displayedProducts,
  categories,
  selectedCategoryId,
  totalMatchingCount,
  totalCatalogCount,
  isLoading,
  isLoadingMore = false,
  hasMore = false,
  error,
  activeCategory,
  onFilterCategory,
  onLoadMore,
  onSelectProduct,
  onSelectCategory,
  onRetry,
  onAddToCart,
  title,
  subtitle,
}: FeaturedProductsSectionProps) {
  const itemsToRender = displayedProducts || products

  // Determine accurate catalog and active collection counts
  const sumCategories = categories.reduce((acc, cat) => acc + (cat.product_count || 0), 0)
  const effectiveTotalCatalog = totalCatalogCount ?? (sumCategories > 0 ? sumCategories : itemsToRender.length)

  const effectiveTotalMatching =
    totalMatchingCount ??
    (selectedCategoryId === 'ALL'
      ? effectiveTotalCatalog
      : activeCategory?.product_count ?? itemsToRender.length)

  return (
    <section id="products" className="homepage-section section-featured">
      <div className="container">
        <div className="homepage-section-header">
          <div className="section-eyebrow-wrapper">
            <span className="section-eyebrow-pill section-eyebrow-purple">CURATED CATALOG</span>
          </div>
          <div className="section-header-row">
            <div>
              <h2 className="homepage-section-title">
                {title || (
                  <>
                    Featured <span className="title-highlight-purple">Products</span>
                  </>
                )}
              </h2>
              <p className="homepage-section-subtitle">
                {subtitle || 'Explore handpicked artisan designs and curated goods directly from community makers'}
              </p>
            </div>
          </div>
        </div>

        {/* Loading Skeletons */}
        {isLoading ? (
          <div className="products-grid" aria-label="Loading products">
            {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((n) => (
              <article key={n} className="product-card" style={{ pointerEvents: 'none' }}>
                <div className="product-skeleton-image" />
                <div className="product-body">
                  <div className="product-skeleton-tag" />
                  <div className="product-skeleton-title" />
                  <div className="product-skeleton-title-2" />
                  <div className="product-skeleton-footer">
                    <div className="product-skeleton-price" />
                    <div className="product-skeleton-badge" />
                  </div>
                </div>
              </article>
            ))}
          </div>
        ) : error ? (
          <div className="products-state-card" role="alert">
            <div className="products-state-icon" aria-hidden="true">
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="8" x2="12" y2="12" />
                <line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
            </div>
            <h3 className="products-state-title">Unable to Load Products</h3>
            <p className="products-state-desc">{error}</p>
            <button
              type="button"
              onClick={onRetry}
              className="btn-primary"
              style={{ padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
            >
              Retry Loading
            </button>
          </div>
        ) : itemsToRender.length === 0 ? (
          <div className="products-state-card">
            <div className="products-state-icon" aria-hidden="true">
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                {selectedCategoryId === 'ALL' ? (
                  <>
                    <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                    <line x1="3" y1="6" x2="21" y2="6" />
                    <path d="M16 10a4 4 0 0 1-8 0" />
                  </>
                ) : (
                  <>
                    <path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" />
                    <line x1="7" y1="7" x2="7.01" y2="7" />
                  </>
                )}
              </svg>
            </div>
            <h3 className="products-state-title">
              {selectedCategoryId === 'ALL'
                ? 'No Products Published Yet'
                : `No products in \u201C${activeCategory?.name || 'this category'}\u201D`}
            </h3>
            <p className="products-state-desc">
              {selectedCategoryId === 'ALL'
                ? 'Our approved merchants are preparing their collections. Check back soon or explore our departments!'
                : 'There are currently no items listed under this department. Check out our other collections or view all products.'}
            </p>
            {selectedCategoryId !== 'ALL' && (
              <button
                type="button"
                onClick={() => onFilterCategory('ALL')}
                className="btn-primary"
                style={{ marginTop: '1.25rem', padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
              >
                View All Products
              </button>
            )}
          </div>
        ) : (
          <>
            <div className="products-grid" role="region" aria-label="Featured products">
              {itemsToRender.map((product) => (
                <ProductCard
                  key={product.id}
                  product={product}
                  onSelectProduct={onSelectProduct}
                  onAddToCart={onAddToCart}
                  showQuickAdd={true}
                />
              ))}

              {/* Skeletons rendered at bottom of grid during Load More */}
              {isLoadingMore &&
                [101, 102, 103, 104].map((n) => (
                  <article key={`skeleton-${n}`} className="product-card" style={{ pointerEvents: 'none' }}>
                    <div className="product-skeleton-image" />
                    <div className="product-body">
                      <div className="product-skeleton-tag" />
                      <div className="product-skeleton-title" />
                      <div className="product-skeleton-title-2" />
                      <div className="product-skeleton-footer">
                        <div className="product-skeleton-price" />
                        <div className="product-skeleton-badge" />
                      </div>
                    </div>
                  </article>
                ))}
            </div>

            {/* Load More Pagination Controls */}
            {hasMore && onLoadMore && (
              <div className="products-load-more-container">
                <button
                  type="button"
                  className="btn-load-more"
                  onClick={onLoadMore}
                  disabled={isLoadingMore}
                  aria-label="Load more products"
                >
                  {isLoadingMore ? (
                    <>
                      <span className="btn-load-more-spinner" aria-hidden="true" />
                      <span>Loading More Products...</span>
                    </>
                  ) : (
                    <>
                      <span>Load More Products</span>
                      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                        <polyline points="6 9 12 15 18 9" />
                      </svg>
                    </>
                  )}
                </button>
              </div>
            )}

            {!hasMore && itemsToRender.length > 0 && effectiveTotalMatching > 16 && (
              <div className="products-end-message" role="status">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                <span>All products loaded</span>
              </div>
            )}

            {selectedCategoryId !== 'ALL' && activeCategory && (
              <div style={{ textAlign: 'center', marginTop: '2.5rem' }}>
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => onSelectCategory(activeCategory)}
                  style={{ padding: '0.75rem 2rem', fontSize: '0.95rem' }}
                >
                  Browse Full {activeCategory.name} Department →
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  )
}
