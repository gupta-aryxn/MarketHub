import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import type { PublicProduct, StorefrontCategory, ProductSortOption } from '../../types/product'
import { ProductCard } from './ProductCard'
import { searchProducts } from '../../services/productService'
import { telemetryService } from '../../services/telemetryService'
import '../../../../styles/components/SearchResultsPage.css'

interface SearchResultsPageProps {
  query: string
  categories?: StorefrontCategory[]
  onClearSearch: () => void
  onSelectProduct: (product: PublicProduct) => void
  onSearchSubmit?: (query: string) => void
  // Legacy / optional props for backwards compatibility
  products?: PublicProduct[]
  isLoading?: boolean
  error?: string | null
  onRetry?: () => void
}

const PAGE_SIZE = 10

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

export function SearchResultsPage({
  query,
  categories = [],
  onClearSearch,
  onSelectProduct,
}: SearchResultsPageProps) {
  // Read initial filter values from URL parameters if available
  const urlParams = useMemo(() => {
    if (typeof window === 'undefined') return new URLSearchParams()
    return new URLSearchParams(window.location.search)
  }, [])

  const initialCategoryId = useMemo<number | 'ALL'>(() => {
    const raw = urlParams.get('category_id')
    if (raw && !isNaN(Number(raw))) {
      return Number(raw)
    }
    return 'ALL'
  }, [urlParams])

  const initialSort = useMemo<ProductSortOption>(() => {
    const raw = urlParams.get('sort')
    if (raw === 'price_asc' || raw === 'price_desc' || raw === 'newest' || raw === 'relevance') {
      return raw
    }
    return 'relevance'
  }, [urlParams])

  const initialInStock = useMemo<boolean>(() => {
    return urlParams.get('in_stock') === 'true'
  }, [urlParams])

  const initialMinPrice = useMemo<string>(() => {
    return urlParams.get('min_price') || ''
  }, [urlParams])

  const initialMaxPrice = useMemo<string>(() => {
    return urlParams.get('max_price') || ''
  }, [urlParams])

  const initialPage = useMemo<number>(() => {
    const raw = urlParams.get('page')
    if (raw && !isNaN(Number(raw)) && Number(raw) >= 1) {
      return Number(raw)
    }
    return 1
  }, [urlParams])

  // Filter and pagination states
  const [selectedCategory, setSelectedCategory] = useState<number | 'ALL'>(initialCategoryId)
  const [selectedSort, setSelectedSort] = useState<ProductSortOption>(initialSort)
  const [inStockOnly, setInStockOnly] = useState<boolean>(initialInStock)
  const [minPriceInput, setMinPriceInput] = useState<string>(initialMinPrice)
  const [maxPriceInput, setMaxPriceInput] = useState<string>(initialMaxPrice)
  const [appliedMinPrice, setAppliedMinPrice] = useState<number | undefined>(
    initialMinPrice ? Number(initialMinPrice) : undefined
  )
  const [appliedMaxPrice, setAppliedMaxPrice] = useState<number | undefined>(
    initialMaxPrice ? Number(initialMaxPrice) : undefined
  )
  const [currentPage, setCurrentPage] = useState<number>(initialPage)

  // Request sequencing and query validation refs to prevent stale responses
  const latestRequestIdRef = useRef<number>(0)
  const [prevQuery, setPrevQuery] = useState<string>(query)

  // Data fetching states
  const [searchResults, setSearchResults] = useState<PublicProduct[]>([])
  const [totalHits, setTotalHits] = useState<number>(0)
  const [totalPages, setTotalPages] = useState<number>(1)
  const [searchMode, setSearchMode] = useState<string | null>(null)
  const [aiBudgetFilter, setAiBudgetFilter] = useState<{ min?: number; max?: number } | null>(null)
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [retryCount, setRetryCount] = useState<number>(0)

  // When query changes, immediately clear stale results and reset pagination to page 1 during render.
  // This guarantees that products belonging to an older query are NEVER displayed under the latest search heading,
  // and loading skeletons appear instantly.
  if (query !== prevQuery) {
    setPrevQuery(query)
    setCurrentPage(1)
    setSearchResults([])
    setTotalHits(0)
    setSearchMode(null)
    setIsLoading(true)
    setSearchError(null)
  }

  // Synchronize URL with active search filters
  const updateUrl = useCallback(
    (opts: {
      q: string
      categoryId: number | 'ALL'
      sort: ProductSortOption
      inStock: boolean
      minPrice?: number
      maxPrice?: number
      page: number
    }) => {
      if (typeof window === 'undefined') return
      const params = new URLSearchParams()
      if (opts.q.trim()) params.set('q', opts.q.trim())
      if (opts.categoryId !== 'ALL') params.set('category_id', String(opts.categoryId))
      if (opts.sort !== 'relevance') params.set('sort', opts.sort)
      if (opts.inStock) params.set('in_stock', 'true')
      if (opts.minPrice !== undefined && !isNaN(opts.minPrice)) {
        params.set('min_price', String(opts.minPrice))
      }
      if (opts.maxPrice !== undefined && !isNaN(opts.maxPrice)) {
        params.set('max_price', String(opts.maxPrice))
      }
      if (opts.page > 1) params.set('page', String(opts.page))

      const qs = params.toString()
      const newUrl = `/search${qs ? `?${qs}` : ''}`
      window.history.replaceState(null, '', newUrl)
    },
    []
  )

  // Keep filter/sort state synchronized with browser history navigation (Back/Forward)
  useEffect(() => {
    const handlePopState = () => {
      const params = new URLSearchParams(window.location.search)
      const catRaw = params.get('category_id')
      const nextCat: number | 'ALL' = catRaw && !isNaN(Number(catRaw)) ? Number(catRaw) : 'ALL'
      const sortRaw = params.get('sort')
      const nextSort: ProductSortOption =
        sortRaw === 'price_asc' || sortRaw === 'price_desc' || sortRaw === 'newest' || sortRaw === 'relevance'
          ? sortRaw
          : 'relevance'
      const nextInStock = params.get('in_stock') === 'true'
      const nextMinRaw = params.get('min_price') || ''
      const nextMaxRaw = params.get('max_price') || ''
      const pageRaw = params.get('page')
      const nextPage = pageRaw && !isNaN(Number(pageRaw)) && Number(pageRaw) >= 1 ? Number(pageRaw) : 1

      setIsLoading(true)
      setSelectedCategory(nextCat)
      setSelectedSort(nextSort)
      setInStockOnly(nextInStock)
      setMinPriceInput(nextMinRaw)
      setMaxPriceInput(nextMaxRaw)
      setAppliedMinPrice(nextMinRaw ? Number(nextMinRaw) : undefined)
      setAppliedMaxPrice(nextMaxRaw ? Number(nextMaxRaw) : undefined)
      setCurrentPage(nextPage)
    }

    window.addEventListener('popstate', handlePopState)
    return () => window.removeEventListener('popstate', handlePopState)
  }, [])

  // Primary search effect: queries the backend search API
  useEffect(() => {
    let ignore = false
    const controller = new AbortController()
    const requestId = ++latestRequestIdRef.current

    const catId = selectedCategory === 'ALL' ? undefined : selectedCategory

    searchProducts(
      {
        q: query.trim() || undefined,
        categoryId: catId,
        minPrice: appliedMinPrice,
        maxPrice: appliedMaxPrice,
        inStock: inStockOnly ? true : undefined,
        sort: selectedSort,
        page: currentPage,
        limit: PAGE_SIZE,
      },
      controller.signal
    )
      .then((response) => {
        // Discard response if another search was triggered or component unmounted
        if (ignore || requestId !== latestRequestIdRef.current) return

        // Validate query consistency to ensure an older response never overwrites newer results
        const currentTrimmed = query.trim().toLowerCase()
        const returnedOrig = (response.original_query ?? '').trim().toLowerCase()
        const returnedNorm = (response.normalized_query ?? '').trim().toLowerCase()
        if (currentTrimmed !== '') {
          const matchesOrig = returnedOrig !== '' && returnedOrig === currentTrimmed
          const matchesNorm = returnedNorm !== '' && returnedNorm === currentTrimmed
          // If neither original nor normalized query matches current input, drop stale response
          if (response.original_query !== undefined && !matchesOrig && !matchesNorm) {
            return // Dropped outdated response from an older query
          }
        }

        // Only the latest search response controls the product grid
        setSearchResults(response.products || [])
        setTotalHits(response.total || 0)
        setTotalPages(response.total_pages || Math.max(1, Math.ceil((response.total || 0) / PAGE_SIZE)))
        setSearchMode(response.search_mode || null)
        const diag = response.search_diagnostics as { applied_min_price?: number; applied_max_price?: number } | null | undefined
        if (diag && (typeof diag.applied_min_price === 'number' || typeof diag.applied_max_price === 'number')) {
          setAiBudgetFilter({ min: diag.applied_min_price, max: diag.applied_max_price })
        } else {
          setAiBudgetFilter(null)
        }
        setIsLoading(false)
        setSearchError(null)

        if (query.trim()) {
          telemetryService.trackSearchQuery(query.trim(), response.total ?? response.products?.length ?? 0, 'SEARCH')
        }

        // Sync browser address bar
        updateUrl({
          q: query,
          categoryId: selectedCategory,
          sort: selectedSort,
          inStock: inStockOnly,
          minPrice: appliedMinPrice,
          maxPrice: appliedMaxPrice,
          page: currentPage,
        })
      })
      .catch((err: unknown) => {
        if (ignore || requestId !== latestRequestIdRef.current || (err instanceof Error && err.name === 'AbortError')) {
          return
        }
        setSearchResults([])
        setTotalHits(0)
        setTotalPages(1)
        setSearchError(
          err instanceof Error
            ? err.message
            : 'Unable to load search results. Please check your connection.'
        )
        setIsLoading(false)
      })

    return () => {
      ignore = true
      controller.abort()
    }
  }, [
    query,
    selectedCategory,
    appliedMinPrice,
    appliedMaxPrice,
    inStockOnly,
    selectedSort,
    currentPage,
    retryCount,
    updateUrl,
  ])

  // Filter change handlers (reset page to 1 and show loading state)
  const handleCategorySelect = (catId: number | 'ALL') => {
    setIsLoading(true)
    setSelectedCategory(catId)
    setCurrentPage(1)
    updateUrl({
      q: query,
      categoryId: catId,
      sort: selectedSort,
      inStock: inStockOnly,
      minPrice: appliedMinPrice,
      maxPrice: appliedMaxPrice,
      page: 1,
    })
  }

  const handleSortChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const nextSort = e.target.value as ProductSortOption
    setIsLoading(true)
    setSelectedSort(nextSort)
    setCurrentPage(1)
    updateUrl({
      q: query,
      categoryId: selectedCategory,
      sort: nextSort,
      inStock: inStockOnly,
      minPrice: appliedMinPrice,
      maxPrice: appliedMaxPrice,
      page: 1,
    })
  }

  const handleToggleInStock = () => {
    const nextInStock = !inStockOnly
    setIsLoading(true)
    setInStockOnly(nextInStock)
    setCurrentPage(1)
    updateUrl({
      q: query,
      categoryId: selectedCategory,
      sort: selectedSort,
      inStock: nextInStock,
      minPrice: appliedMinPrice,
      maxPrice: appliedMaxPrice,
      page: 1,
    })
  }

  const handleApplyPriceFilter = (e?: React.FormEvent) => {
    if (e) e.preventDefault()
    const parsedMin = minPriceInput.trim() !== '' ? Number(minPriceInput) : undefined
    const parsedMax = maxPriceInput.trim() !== '' ? Number(maxPriceInput) : undefined
    const nextMin = parsedMin !== undefined && !isNaN(parsedMin) ? parsedMin : undefined
    const nextMax = parsedMax !== undefined && !isNaN(parsedMax) ? parsedMax : undefined
    setIsLoading(true)
    setAppliedMinPrice(nextMin)
    setAppliedMaxPrice(nextMax)
    setCurrentPage(1)
    updateUrl({
      q: query,
      categoryId: selectedCategory,
      sort: selectedSort,
      inStock: inStockOnly,
      minPrice: nextMin,
      maxPrice: nextMax,
      page: 1,
    })
  }

  const handleClearFilters = () => {
    setIsLoading(true)
    setSelectedCategory('ALL')
    setSelectedSort('relevance')
    setInStockOnly(false)
    setMinPriceInput('')
    setMaxPriceInput('')
    setAppliedMinPrice(undefined)
    setAppliedMaxPrice(undefined)
    setCurrentPage(1)
    updateUrl({
      q: query,
      categoryId: 'ALL',
      sort: 'relevance',
      inStock: false,
      minPrice: undefined,
      maxPrice: undefined,
      page: 1,
    })
  }

  const handlePageChange = (newPage: number) => {
    if (newPage < 1 || newPage > totalPages || newPage === currentPage) return
    setIsLoading(true)
    setCurrentPage(newPage)
    updateUrl({
      q: query,
      categoryId: selectedCategory,
      sort: selectedSort,
      inStock: inStockOnly,
      minPrice: appliedMinPrice,
      maxPrice: appliedMaxPrice,
      page: newPage,
    })
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const handleRetry = () => {
    setIsLoading(true)
    setRetryCount((prev) => prev + 1)
  }

  const hasActiveFilters =
    selectedCategory !== 'ALL' ||
    selectedSort !== 'relevance' ||
    inStockOnly ||
    appliedMinPrice !== undefined ||
    appliedMaxPrice !== undefined

  const activeCategoryObj = useMemo(() => {
    if (selectedCategory === 'ALL') return null
    return categories.find((c) => c.id === selectedCategory) || null
  }, [categories, selectedCategory])

  return (
    <main className="search-results-page" id="main-content">
      <div className="container">
        {/* Navigation Breadcrumb / Return */}
        <div className="search-results-header">
          <button
            type="button"
            className="search-results-back"
            onClick={onClearSearch}
            aria-label="Return to all products"
          >
            &larr; Return to All Products
          </button>

          <h1 className="search-results-title">
            {query.trim() ? (
              <>Search results for &ldquo;<span>{query.trim()}</span>&rdquo;</>
            ) : (
              <>All Marketplace Products</>
            )}
          </h1>

          <div className="search-results-meta">
            <div className="search-results-count-group">
              {searchMode && !isLoading && totalHits > 0 && (
                <span
                  className={`search-mode-pill search-mode-${searchMode}`}
                  title={`Retrieved via ${searchMode.replace(/_/g, ' ')} strategy`}
                >
                  {searchMode === 'hybrid' && 'Hybrid Search'}
                  {searchMode === 'semantic_fallback' && 'Semantic Search'}
                  {searchMode === 'keyword' && 'Keyword Search'}
                  {searchMode === 'postgresql_fallback' && 'Catalog Search'}
                </span>
              )}
            </div>

            {hasActiveFilters && (
              <button
                type="button"
                className="search-results-clear-btn"
                onClick={handleClearFilters}
              >
                Reset All Filters
              </button>
            )}
          </div>

          {/* Search Controls Toolbar: Sorting, In-Stock Toggle, Price Filter */}
          <div className="search-toolbar">
            {/* Left: In-Stock Toggle & Price Range */}
            <div className="search-toolbar-left">
              {/* In-Stock Toggle */}
              <button
                type="button"
                className={`search-toolbar-toggle ${inStockOnly ? 'active' : ''}`}
                onClick={handleToggleInStock}
                aria-pressed={inStockOnly}
              >
                <span className="search-toolbar-toggle-dot" aria-hidden="true" />
                <span>In Stock Only</span>
              </button>

              {/* Price Range Filter Form */}
              <form className="search-price-form" onSubmit={handleApplyPriceFilter}>
                <div className="search-price-inputs">
                  <span className="search-price-currency">₹</span>
                  <input
                    type="number"
                    min="0"
                    placeholder="Min"
                    value={minPriceInput}
                    onChange={(e) => setMinPriceInput(e.target.value)}
                    className="search-price-input"
                    aria-label="Minimum price"
                  />
                  <span className="search-price-divider">&ndash;</span>
                  <input
                    type="number"
                    min="0"
                    placeholder="Max"
                    value={maxPriceInput}
                    onChange={(e) => setMaxPriceInput(e.target.value)}
                    className="search-price-input"
                    aria-label="Maximum price"
                  />
                </div>
                <button type="submit" className="search-price-btn" title="Apply price filter">
                  Apply
                </button>
              </form>
            </div>

            {/* Right: Sort Dropdown */}
            <div className="search-toolbar-right">
              <label htmlFor="search-sort-select" className="search-sort-label">
                Sort by:
              </label>
              <select
                id="search-sort-select"
                className="search-sort-select"
                value={selectedSort}
                onChange={handleSortChange}
              >
                <option value="relevance">Most Relevant</option>
                <option value="price_asc">Price: Low to High</option>
                <option value="price_desc">Price: High to Low</option>
                <option value="newest">Newest Arrivals</option>
              </select>
            </div>
          </div>

          {/* Active Filter Badges */}
          {(hasActiveFilters || aiBudgetFilter) && (
            <div className="search-active-badges" aria-label="Active filters">
              <span className="search-active-label">Active:</span>
              {aiBudgetFilter && appliedMinPrice === undefined && appliedMaxPrice === undefined && (
                <span className="search-active-pill" title="Detected automatically from your search query">
                  AI Budget:{' '}
                  {aiBudgetFilter.min !== undefined && aiBudgetFilter.max !== undefined
                    ? `₹${aiBudgetFilter.min} – ₹${aiBudgetFilter.max}`
                    : aiBudgetFilter.max !== undefined
                      ? `Under ₹${aiBudgetFilter.max}`
                      : `₹${aiBudgetFilter.min}+`}
                </span>
              )}
              {activeCategoryObj && (
                <span className="search-active-pill">
                  {activeCategoryObj.name}
                  <button
                    type="button"
                    onClick={() => handleCategorySelect('ALL')}
                    aria-label={`Remove category ${activeCategoryObj.name} filter`}
                  >
                    &times;
                  </button>
                </span>
              )}
              {inStockOnly && (
                <span className="search-active-pill">
                  In Stock Only
                  <button
                    type="button"
                    onClick={handleToggleInStock}
                    aria-label="Remove in stock filter"
                  >
                    &times;
                  </button>
                </span>
              )}
              {(appliedMinPrice !== undefined || appliedMaxPrice !== undefined) && (
                <span className="search-active-pill">
                  Price: ₹{appliedMinPrice ?? 0} &ndash; {appliedMaxPrice !== undefined ? `₹${appliedMaxPrice}` : 'Any'}
                  <button
                    type="button"
                    onClick={() => {
                      setMinPriceInput('')
                      setMaxPriceInput('')
                      setAppliedMinPrice(undefined)
                      setAppliedMaxPrice(undefined)
                      setCurrentPage(1)
                    }}
                    aria-label="Remove price filter"
                  >
                    &times;
                  </button>
                </span>
              )}
            </div>
          )}
        </div>

        {/* Content States */}
        {isLoading ? (
          <div className="products-grid" aria-label="Loading search results">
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
        ) : searchError ? (
          <div className="products-state-card" role="alert">
            <div className="products-state-icon" aria-hidden="true">
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="8" x2="12" y2="12" />
                <line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
            </div>
            <h3 className="products-state-title">Unable to load search results</h3>
            <p className="products-state-desc">{searchError}</p>
            <div style={{ display: 'flex', gap: '0.75rem', justifyContent: 'center', marginTop: '1.5rem', flexWrap: 'wrap' }}>
              <button
                type="button"
                onClick={handleRetry}
                className="btn-primary"
                style={{ padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
              >
                Retry Search
              </button>
              <button
                type="button"
                onClick={onClearSearch}
                className="btn-secondary"
                style={{ padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
              >
                Return to All Products
              </button>
            </div>
          </div>
        ) : searchResults.length === 0 ? (
          <div className="products-state-card">
            <div className="products-state-icon" aria-hidden="true">
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="11" cy="11" r="8" />
                <line x1="21" y1="21" x2="16.65" y2="16.65" />
              </svg>
            </div>
            <h2 className="products-state-title">
              {query.trim()
                ? 'No matching products found'
                : 'No products match your filters'}
            </h2>
            <p className="products-state-desc">
              {query.trim() ? (
                <>
                  We couldn&rsquo;t find any items matching &ldquo;{query.trim()}&rdquo;.
                  Check your spelling or try broader search terms.
                </>
              ) : (
                <>
                  Try adjusting or resetting your price and department filters to see more products.
                </>
              )}
            </p>
            <div style={{ display: 'flex', gap: '0.75rem', justifyContent: 'center', marginTop: '1.5rem', flexWrap: 'wrap' }}>
              {hasActiveFilters && (
                <button
                  type="button"
                  onClick={handleClearFilters}
                  className="btn-primary"
                  style={{ padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
                >
                  Clear Filters
                </button>
              )}
              <button
                type="button"
                onClick={onClearSearch}
                className={hasActiveFilters ? 'btn-secondary' : 'btn-primary'}
                style={{ padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
              >
                Return to All Products
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="products-grid">
              {searchResults.map((product) => (
                <ProductCard
                  key={product.id}
                  product={product}
                  onSelectProduct={onSelectProduct}
                  source="SEARCH"
                />
              ))}
            </div>

            {/* Pagination Controls */}
            {totalPages > 1 && (
              <nav className="search-pagination" aria-label="Search results pagination">
                <button
                  type="button"
                  className="search-pagination-btn"
                  onClick={() => handlePageChange(currentPage - 1)}
                  disabled={currentPage <= 1}
                  aria-label="Previous page"
                >
                  &larr; Previous
                </button>

                <div className="search-pagination-pages">
                  {getPageNumbers(currentPage, totalPages).map((item, idx) =>
                    item === 'ellipsis' ? (
                      <span key={`ellipsis-${idx}`} className="search-pagination-ellipsis" aria-hidden="true">
                        &hellip;
                      </span>
                    ) : (
                      <button
                        key={item}
                        type="button"
                        className={`search-pagination-number ${
                          item === currentPage ? 'active' : ''
                        }`}
                        onClick={() => handlePageChange(item)}
                        aria-current={item === currentPage ? 'page' : undefined}
                      >
                        {item}
                      </button>
                    )
                  )}
                </div>

                <button
                  type="button"
                  className="search-pagination-btn"
                  onClick={() => handlePageChange(currentPage + 1)}
                  disabled={currentPage >= totalPages}
                  aria-label="Next page"
                >
                  Next &rarr;
                </button>
              </nav>
            )}
          </>
        )}
      </div>
    </main>
  )
}
