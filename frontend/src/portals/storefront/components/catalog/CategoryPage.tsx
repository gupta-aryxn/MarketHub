import { useState, useEffect, useMemo } from 'react'
import type { PublicProduct, StorefrontCategory } from '../../types/product'
import { ProductCard } from './ProductCard'
import { fetchPublicProductsResponse } from '../../services/productService'
import '../../../../styles/components/CategoryPage.css'

interface CategoryPageProps {
  categorySlug: string
  category?: StorefrontCategory | null
  allCategories: StorefrontCategory[]
  products?: PublicProduct[]
  isLoading?: boolean
  error?: string | null
  onNavigateHome: (hash?: string) => void
  onSelectCategory: (category: StorefrontCategory) => void
  onSelectProduct: (product: PublicProduct) => void
  onRetry?: () => void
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

export function CategoryPage({
  categorySlug,
  category,
  allCategories,
  onNavigateHome,
  onSelectProduct,
}: CategoryPageProps) {
  // Resolve current category from prop or lookup from loaded categories
  const currentCategory = useMemo(() => {
    if (category) return category
    if (categorySlug) {
      const match = allCategories.find((c) => c.slug.toLowerCase() === categorySlug.toLowerCase())
      if (match) return match
    }
    return null
  }, [category, categorySlug, allCategories])

  // Pagination & data fetching state (10 products per page: 2 rows of 5)
  const pageSize = 10
  const [currentPage, setCurrentPage] = useState<number>(1)
  const [categoryProducts, setCategoryProducts] = useState<PublicProduct[]>([])
  const [totalProducts, setTotalProducts] = useState<number>(0)
  const [totalPages, setTotalPages] = useState<number>(1)
  const [isLoading, setIsLoading] = useState<boolean>(Boolean(currentCategory))
  const [error, setError] = useState<string | null>(null)

  // Reset pagination to page 1 whenever category changes
  const [prevCatId, setPrevCatId] = useState(currentCategory?.id)
  const [prevSlug, setPrevSlug] = useState(categorySlug)
  const [prevPage, setPrevPage] = useState(currentPage)
  const categoryChanged = currentCategory?.id !== prevCatId || categorySlug !== prevSlug
  if (categoryChanged || currentPage !== prevPage) {
    setPrevCatId(currentCategory?.id)
    setPrevSlug(categorySlug)
    setPrevPage(categoryChanged ? 1 : currentPage)
    if (categoryChanged) setCurrentPage(1)
    setCategoryProducts([])
    setIsLoading(Boolean(currentCategory))
    setError(null)
    if (!currentCategory) {
      setTotalProducts(0)
      setTotalPages(1)
    }
  }

  // Fetch paginated category products from backend
  useEffect(() => {
    if (!currentCategory) return

    let isSubscribed = true
    const controller = new AbortController()

    fetchPublicProductsResponse(
      {
        categoryId: currentCategory.id,
        page: currentPage,
        limit: pageSize,
      },
      controller.signal
    )
      .then((res) => {
        if (!isSubscribed) return
        setCategoryProducts(res.products || [])
        const total = res.total_count ?? res.total ?? (res.products ? res.products.length : 0)
        setTotalProducts(total)
        setTotalPages(res.total_pages || Math.max(1, Math.ceil(total / pageSize)))
        setIsLoading(false)
        setError(null)
      })
      .catch((err) => {
        if (!isSubscribed || (err instanceof Error && err.name === 'AbortError')) return
        setError(err instanceof Error ? err.message : 'Unable to load department products')
        setCategoryProducts([])
        setIsLoading(false)
      })

    return () => {
      isSubscribed = false
      controller.abort()
    }
  }, [currentCategory, currentPage])

  const handlePageChange = (newPage: number) => {
    setCurrentPage(newPage)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const handleRetry = () => {
    if (!currentCategory) return
    setIsLoading(true)
    setError(null)
    fetchPublicProductsResponse({
      categoryId: currentCategory.id,
      page: currentPage,
      limit: pageSize,
    })
      .then((res) => {
        setCategoryProducts(res.products || [])
        const total = res.total_count ?? res.total ?? (res.products ? res.products.length : 0)
        setTotalProducts(total)
        setTotalPages(res.total_pages || Math.max(1, Math.ceil(total / pageSize)))
        setIsLoading(false)
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : 'Unable to load department products')
        setIsLoading(false)
      })
  }

  return (
    <main className="category-page" id="main-content">
      <div className="container">
        {/* 1. Breadcrumb Navigation */}
        <nav className="category-breadcrumb" aria-label="Breadcrumb">
          <ol className="category-breadcrumb-list">
            <li className="category-breadcrumb-item">
              <button
                type="button"
                className="category-breadcrumb-link"
                onClick={() => onNavigateHome()}
              >
                Home
              </button>
            </li>
            <li className="category-breadcrumb-separator" aria-hidden="true">/</li>
            <li className="category-breadcrumb-item">
              <button
                type="button"
                className="category-breadcrumb-link"
                onClick={() => onNavigateHome('#categories')}
              >
                Categories
              </button>
            </li>
            <li className="category-breadcrumb-separator" aria-hidden="true">/</li>
            <li className="category-breadcrumb-item category-breadcrumb-current" aria-current="page">
              {currentCategory ? currentCategory.name : 'Category Not Found'}
            </li>
          </ol>
        </nav>

        {/* 2. Loading State */}
        {isLoading ? (
          <div className="category-page-header">
            <div className="category-skeleton-title" />
            <div className="category-skeleton-desc" />
            <div className="products-grid" style={{ marginTop: '2.5rem' }} aria-label="Loading department products">
              {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => (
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
          </div>
        ) : error ? (
          /* 3. Error State */
          <div className="category-state-card" role="alert">
            <div className="category-state-icon" aria-hidden="true">
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="8" x2="12" y2="12" />
                <line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
            </div>
            <h2 className="category-state-title">Unable to load department products</h2>
            <p className="category-state-desc">{error}</p>
            <button
              type="button"
              onClick={handleRetry}
              className="btn-primary"
              style={{ marginTop: '1rem', padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
            >
              Retry
            </button>
          </div>
        ) : !currentCategory ? (
          /* 4. Category Not Found (Invalid URL) */
          <div className="category-state-card">
            <div className="category-state-icon" aria-hidden="true">
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <polygon points="16.24 7.76 14.12 14.12 7.76 16.24 9.88 9.88 16.24 7.76" />
              </svg>
            </div>
            <h1 className="category-state-title">Department Not Found</h1>
            <p className="category-state-desc">
              We couldn&rsquo;t find a department matching &ldquo;{categorySlug}&rdquo;. It may have been moved or the URL might be incorrect.
            </p>
            <div className="category-state-actions">
              <button
                type="button"
                className="btn-primary"
                onClick={() => onNavigateHome('#categories')}
              >
                Browse All Categories
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => onNavigateHome()}
              >
                Return to Home
              </button>
            </div>
          </div>
        ) : (
          /* 5. Valid Category View */
          <>
            <header className="category-page-header">
              <div className="category-page-eyebrow">
                    <span>Curated Department</span>
              </div>
              <h1 className="category-page-title">{currentCategory.name}</h1>
              {currentCategory.description && (
                <p className="category-page-desc">{currentCategory.description}</p>
              )}
            </header>

            {/* 6. Empty Category State */}
            {totalProducts === 0 ? (
              <div className="category-state-card">
                <div className="category-state-icon" aria-hidden="true">
                  <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                    <line x1="3" y1="6" x2="21" y2="6" />
                    <path d="M16 10a4 4 0 0 1-8 0" />
                  </svg>
                </div>
                <h2 className="category-state-title">No products in this department yet</h2>
                <p className="category-state-desc">
                  Our approved merchants haven&rsquo;t listed any items under {currentCategory.name} yet. Check back soon as new collections arrive daily.
                </p>
                <div className="category-state-actions">
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={() => onNavigateHome('#categories')}
                  >
                    Explore Other Categories
                  </button>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => onNavigateHome()}
                  >
                    Back to Storefront
                  </button>
                </div>
              </div>
            ) : (
              <>
                {/* 7. Category Products Grid */}
                <div className="products-grid" role="region" aria-label={`${currentCategory.name} products`}>
                  {categoryProducts.map((product) => (
                    <ProductCard
                      key={product.id}
                      product={product}
                      onSelectProduct={onSelectProduct}
                    />
                  ))}
                </div>

                {/* 8. Server-Side Pagination Controls */}
                {totalPages > 1 && (
                  <nav className="category-pagination" aria-label="Department pagination">
                    <button
                      type="button"
                      className="category-pagination-btn"
                      onClick={() => handlePageChange(Math.max(1, currentPage - 1))}
                      disabled={currentPage <= 1 || isLoading}
                      aria-label="Previous page"
                    >
                      ← Previous
                    </button>
                    <div className="category-pagination-pages">
                      {getPageNumbers(currentPage, totalPages).map((item, idx) =>
                        item === 'ellipsis' ? (
                          <span key={`ellipsis-${idx}`} className="category-pagination-ellipsis">
                            …
                          </span>
                        ) : (
                          <button
                            key={item}
                            type="button"
                            className={`category-pagination-number ${item === currentPage ? 'active' : ''}`}
                            onClick={() => handlePageChange(item)}
                            disabled={isLoading}
                            aria-label={`Page ${item}`}
                            aria-current={item === currentPage ? 'page' : undefined}
                          >
                            {item}
                          </button>
                        )
                      )}
                    </div>
                    <button
                      type="button"
                      className="category-pagination-btn"
                      onClick={() => handlePageChange(Math.min(totalPages, currentPage + 1))}
                      disabled={currentPage >= totalPages || isLoading}
                      aria-label="Next page"
                    >
                      Next →
                    </button>
                  </nav>
                )}
              </>
            )}
          </>
        )}
      </div>
    </main>
  )
}
