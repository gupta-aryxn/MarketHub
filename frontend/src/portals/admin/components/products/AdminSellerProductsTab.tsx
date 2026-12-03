import { useState, useEffect, useCallback } from 'react'
import type { SellerCategory } from '../../../seller/types'
import type { AdminProductItem } from '../../types'
import { getAdminCategories, getAdminProducts, moderateProduct } from '../../services/adminService'
import { API_BASE_URL } from '../../../../shared/constants/auth'
import { AdminNotification } from '../notifications/AdminNotification'
import { AdminProductInspectModal } from '../AdminProductInspectModal'
import { formatPrice } from '../../../../shared/utils/currency'

export interface AdminSellerProductsTabProps {
  onRefreshStats?: () => void
  sellerId?: number | null
  onClearSellerFilter?: () => void
  initialStatusFilter?: 'ALL' | 'ACTIVE' | 'INACTIVE'
}

function resolveImageUrl(url?: string | null): string {
  if (!url) return ''
  if (url.startsWith('http://') || url.startsWith('https://') || url.startsWith('data:')) {
    return url
  }
  const cleanBase = API_BASE_URL.replace(/\/+$/, '')
  const cleanPath = url.startsWith('/') ? url : `/${url}`
  return `${cleanBase}${cleanPath}`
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

/**
 * Platform Management: Seller Products Directory & Moderation
 * Allows administrators to oversee all merchant products, inventory levels, and moderate listings.
 */
export function AdminSellerProductsTab({
  onRefreshStats,
  sellerId,
  onClearSellerFilter,
  initialStatusFilter = 'ALL',
}: AdminSellerProductsTabProps) {
  const [categories, setCategories] = useState<SellerCategory[]>([])
  const [categoriesError, setCategoriesError] = useState<string | null>(null)
  const [products, setProducts] = useState<AdminProductItem[]>([])
  const [isLoading, setIsLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)
  const [searchTerm, setSearchTerm] = useState<string>('')
  const [debouncedSearchTerm, setDebouncedSearchTerm] = useState<string>('')
  const [currentPage, setCurrentPage] = useState<number>(1)
  const [totalProducts, setTotalProducts] = useState<number>(0)
  const [totalPages, setTotalPages] = useState<number>(1)
  const pageSize = 10

  // Debounce search input (300ms) to prevent excessive requests
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearchTerm(searchTerm.trim())
      setCurrentPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchTerm])
  const [categoryFilter, setCategoryFilter] = useState<number | undefined>(undefined)
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'ACTIVE' | 'INACTIVE'>(initialStatusFilter)
  const [moderationFilter, setModerationFilter] = useState<'ALL' | 'APPROVED' | 'SUSPENDED'>('ALL')
  const [actionLoadingId, setActionLoadingId] = useState<number | null>(null)
  const [inspectedProduct, setInspectedProduct] = useState<AdminProductItem | null>(null)
  const [notice, setNotice] = useState<{ message: string; type: 'success' | 'error' } | null>(null)

  // Reset pagination to page 1 whenever search query or filters change
  const [prevFilters, setPrevFilters] = useState({ searchTerm, categoryFilter, statusFilter, moderationFilter, sellerId })
  if (
    searchTerm !== prevFilters.searchTerm ||
    categoryFilter !== prevFilters.categoryFilter ||
    statusFilter !== prevFilters.statusFilter ||
    moderationFilter !== prevFilters.moderationFilter ||
    sellerId !== prevFilters.sellerId
  ) {
    setPrevFilters({ searchTerm, categoryFilter, statusFilter, moderationFilter, sellerId })
    setCurrentPage(1)
  }

  const fetchProducts = useCallback(
    (page = currentPage, showSpinner = false) => {
      if (showSpinner) {
        setIsLoading(true)
      }
      setError(null)
      const offset = (page - 1) * pageSize
      getAdminProducts(
        categoryFilter,
        statusFilter === 'ALL' ? undefined : statusFilter,
        moderationFilter === 'ALL' ? undefined : moderationFilter,
        debouncedSearchTerm,
        pageSize,
        offset,
        page,
        sellerId ?? undefined
      )
        .then((res) => {
          setProducts(res.products || [])
          setTotalProducts(res.total_count ?? res.total ?? 0)
          setTotalPages(res.total_pages || Math.max(1, Math.ceil((res.total || 0) / pageSize)))
          setIsLoading(false)
        })
        .catch((err) => {
          setError(err instanceof Error ? err.message : 'Failed to load seller products')
          setProducts([])
          setIsLoading(false)
        })
    },
    [categoryFilter, statusFilter, moderationFilter, debouncedSearchTerm, currentPage, pageSize, sellerId]
  )

  const fetchCategories = useCallback(async () => {
    setCategoriesError(null)
    try {
      const cats = await getAdminCategories()
      setCategories(cats)
    } catch (err) {
      setCategoriesError(err instanceof Error ? err.message : 'Failed to load product categories')
    }
  }, [])

  useEffect(() => {
    let isMounted = true
    getAdminCategories()
      .then((cats) => {
        if (isMounted) {
          setCategories(cats)
          setCategoriesError(null)
        }
      })
      .catch((err) => {
        if (isMounted) {
          setCategoriesError(err instanceof Error ? err.message : 'Failed to load product categories')
        }
      })
    return () => {
      isMounted = false
    }
  }, [])

  useEffect(() => {
    let isCancelled = false
    const offset = (currentPage - 1) * pageSize
    getAdminProducts(
      categoryFilter,
      statusFilter === 'ALL' ? undefined : statusFilter,
      moderationFilter === 'ALL' ? undefined : moderationFilter,
      debouncedSearchTerm,
      pageSize,
      offset,
      currentPage,
      sellerId ?? undefined
    )
      .then((res) => {
        if (!isCancelled) {
          setProducts(res.products || [])
          setTotalProducts(res.total_count ?? res.total ?? 0)
          setTotalPages(res.total_pages || Math.max(1, Math.ceil((res.total || 0) / pageSize)))
          setIsLoading(false)
        }
      })
      .catch((err) => {
        if (!isCancelled) {
          setError(err instanceof Error ? err.message : 'Failed to load seller products')
          setProducts([])
          setIsLoading(false)
        }
      })

    return () => {
      isCancelled = true
    }
  }, [categoryFilter, statusFilter, moderationFilter, debouncedSearchTerm, currentPage, pageSize, sellerId])

  const handleModerate = async (product: AdminProductItem, newStatus: 'APPROVED' | 'SUSPENDED') => {
    let reason: string | undefined = undefined
    if (newStatus === 'SUSPENDED') {
      const promptReason = window.prompt(
        `Please specify a moderation reason for suspending "${product.name}":`,
        'Policy compliance violation or incomplete product details.'
      )
      if (promptReason === null) return // User cancelled
      reason = promptReason.trim() || 'Suspended by marketplace administrator.'
    }

    setNotice(null)
    setActionLoadingId(product.id)
    try {
      const updated = await moderateProduct(product.id, {
        moderation_status: newStatus,
        moderation_reason: reason,
      })
      setProducts((prev) =>
        prev.map((p) => (p.id === updated.id ? { ...p, ...updated } : p))
      )
      setInspectedProduct((prev) => (prev && prev.id === updated.id ? { ...prev, ...updated } : prev))
      setNotice({
        message: `Product "${product.name}" has been ${newStatus.toLowerCase()} successfully.`,
        type: 'success',
      })
      if (onRefreshStats) onRefreshStats()
    } catch (err) {
      setNotice({
        message: `Moderation failed: ${err instanceof Error ? err.message : 'Action failed.'}`,
        type: 'error',
      })
    } finally {
      setActionLoadingId(null)
    }
  }

  const startRecord = totalProducts === 0 ? 0 : (currentPage - 1) * pageSize + 1
  const endRecord = Math.min(totalProducts, currentPage * pageSize)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
      {/* Action Notification Banner */}
      <AdminNotification
        message={notice?.message}
        type={notice?.type}
        onClose={() => setNotice(null)}
      />

      {/* Filter and Search Bar */}
      <div className="admin-card">
        <div className="admin-products-toolbar">
          <div className="admin-products-filters-left">
            {/* Search Input */}
            <div className="admin-search-wrapper admin-products-search-wrap">
              <input
                type="text"
                placeholder="Search by ID, title, SKU, seller, shop..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="admin-search-input"
              />
              {searchTerm && (
                <button
                  type="button"
                  className="admin-search-clear"
                  onClick={() => setSearchTerm('')}
                  title="Clear search"
                  aria-label="Clear search input"
                >
                  ✕
                </button>
              )}
            </div>

            {/* Category Dropdown */}
            <select
              value={categoryFilter || ''}
              onChange={(e) => setCategoryFilter(e.target.value ? Number(e.target.value) : undefined)}
              className="admin-search-input admin-products-category-select"
              disabled={Boolean(categoriesError)}
            >
              <option value="">All Categories ({categories.length})</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            {categoriesError && (
              <span role="alert" style={{ color: 'var(--status-danger-text, #EF4444)', fontSize: '0.78rem' }}>
                Categories unavailable.{' '}
                <button type="button" className="admin-seller-text-button" onClick={() => void fetchCategories()}>
                  Retry
                </button>
              </span>
            )}
          </div>

          <div className="admin-products-filters-right">
            {/* Moderation Filter Tabs */}
            <div className="admin-filter-tabs">
              <button
                type="button"
                className={`admin-tab-btn ${moderationFilter === 'ALL' ? 'is-active' : ''}`}
                onClick={() => setModerationFilter('ALL')}
              >
                All Moderation
              </button>
              <button
                type="button"
                className={`admin-tab-btn ${moderationFilter === 'APPROVED' ? 'is-active' : ''}`}
                onClick={() => setModerationFilter('APPROVED')}
              >
                Approved
              </button>
              <button
                type="button"
                className={`admin-tab-btn ${moderationFilter === 'SUSPENDED' ? 'is-active' : ''}`}
                onClick={() => setModerationFilter('SUSPENDED')}
              >
                Suspended
              </button>
            </div>

            {/* Status Filter Tabs */}
            <div className="admin-filter-tabs">
              <button
                type="button"
                className={`admin-tab-btn ${statusFilter === 'ALL' ? 'is-active' : ''}`}
                onClick={() => setStatusFilter('ALL')}
              >
                All Visibility
              </button>
              <button
                type="button"
                className={`admin-tab-btn ${statusFilter === 'ACTIVE' ? 'is-active' : ''}`}
                onClick={() => setStatusFilter('ACTIVE')}
              >
                Active
              </button>
              <button
                type="button"
                className={`admin-tab-btn ${statusFilter === 'INACTIVE' ? 'is-active' : ''}`}
                onClick={() => setStatusFilter('INACTIVE')}
              >
                Draft
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Products Table Card */}
      <div className="admin-card">
        <div className="admin-card-header">
          <div>
            <h3 className="admin-card-title">
              {sellerId ? `Seller ${sellerId} Product Catalog` : 'Seller Product Catalog'}
            </h3>
            <p className="admin-card-subtitle">
              {sellerId
                ? `${totalProducts} product listings for this seller`
                : `${products.length} ${products.length === 1 ? 'product listing' : 'product listings'} across merchant storefronts`}
            </p>
          </div>
          {sellerId && onClearSellerFilter && (
            <button type="button" className="admin-pagination-btn" onClick={onClearSellerFilter}>
              Show all sellers
            </button>
          )}
        </div>

        {isLoading ? (
          <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            <div className="admin-spinner" style={{ margin: '0 auto 0.75rem' }} />
            <p>Loading seller product listings...</p>
          </div>
        ) : error ? (
          <div style={{ padding: '2.5rem', textAlign: 'center', color: 'var(--status-danger-text, #EF4444)' }}>
            <p>{error}</p>
            <button
              type="button"
              className="admin-tab-btn is-active"
              onClick={() => fetchProducts(currentPage, true)}
              style={{ marginTop: '0.75rem' }}
            >
              Retry
            </button>
          </div>
        ) : products.length === 0 ? (
          <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            <svg
              width="44"
              height="44"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              style={{ margin: '0 auto 0.75rem', opacity: 0.5 }}
            >
              <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
              <path d="m3.3 7 8.7 5 8.7-5" />
              <path d="M12 22V12" />
            </svg>
            <h4 style={{ fontWeight: 700, color: 'var(--text-primary)', marginBottom: '0.25rem' }}>
              No Products Found
            </h4>
            <p style={{ fontSize: '0.85rem' }}>
              {searchTerm || categoryFilter || statusFilter !== 'ALL' || moderationFilter !== 'ALL'
                ? 'No products match your active search or filter criteria.'
                : 'No seller products have been created on the platform yet. When approved merchants add items to their storefronts, they will appear here.'}
            </p>
          </div>
        ) : (
          <div className="admin-table-container">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Product</th>
                  <th>Merchant</th>
                  <th>Category</th>
                  <th>SKU</th>
                  <th>Price</th>
                  <th>Stock</th>
                  <th>Seller Status</th>
                  <th>Moderation</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {products.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                        {p.image_url ? (
                          <img
                            src={resolveImageUrl(p.image_url)}
                            alt={p.name}
                            style={{
                              width: '36px',
                              height: '36px',
                              borderRadius: '6px',
                              objectFit: 'cover',
                            }}
                            onError={(e) => {
                              (e.target as HTMLElement).style.display = 'none'
                            }}
                          />
                        ) : (
                          <div
                            style={{
                              width: '36px',
                              height: '36px',
                              borderRadius: '6px',
                              backgroundColor: 'var(--bg-muted)',
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              color: 'var(--text-muted)',
                              fontSize: '0.72rem',
                            }}
                          >
                            IMG
                          </div>
                        )}
                        <div>
                          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{p.name}</div>
                          {p.description && (
                            <div
                              style={{
                                fontSize: '0.72rem',
                                color: 'var(--text-muted)',
                                whiteSpace: 'nowrap',
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                maxWidth: '220px',
                              }}
                            >
                              {p.description}
                            </div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td>
                      <div>
                        <div style={{ fontWeight: 500, color: 'var(--text-primary)', fontSize: '0.82rem' }}>
                          {p.shop_name || 'Boutique'}
                        </div>
                        <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                          {p.seller_name || `Merchant ${p.seller_id}`}
                        </div>
                      </div>
                    </td>
                    <td style={{ color: 'var(--text-secondary)' }}>{p.category_name || 'Unassigned'}</td>
                    <td style={{ color: 'var(--text-muted)', fontSize: '0.78rem' }}>{p.sku || '—'}</td>
                    <td style={{ fontWeight: 700, color: 'var(--color-primary-dark)' }}>
                      {formatPrice(p.price)}
                    </td>
                    <td>
                      <span
                        className={`admin-status-pill ${p.stock_quantity === 0
                          ? 'admin-status-REJECTED'
                          : p.stock_quantity <= 5
                            ? 'admin-status-PENDING'
                            : 'admin-status-APPROVED'
                          }`}
                      >
                        {p.stock_quantity}
                      </span>
                    </td>
                    <td>
                      <span
                        className={`admin-status-pill ${p.is_active ? 'admin-status-APPROVED' : 'admin-status-REJECTED'
                          }`}
                      >
                        {p.is_active ? 'Active' : 'Draft'}
                      </span>
                    </td>
                    <td>
                      <span
                        className={`admin-status-pill ${p.moderation_status === 'APPROVED' ? 'admin-status-APPROVED' : 'admin-status-REJECTED'
                          }`}
                        title={p.moderation_reason || undefined}
                      >
                        {p.moderation_status}
                      </span>
                    </td>
                    <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                      <div style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}>
                        <button
                          type="button"
                          className="admin-tab-btn"
                          onClick={() => setInspectedProduct(p)}
                          style={{
                            fontSize: '0.75rem',
                            padding: '0.25rem 0.6rem',
                          }}
                          title="Inspect full product details, images, and variants"
                        >
                          Inspect
                        </button>
                        {p.moderation_status === 'APPROVED' ? (
                          <button
                            type="button"
                            className="admin-tab-btn"
                            disabled={actionLoadingId === p.id}
                            onClick={() => handleModerate(p, 'SUSPENDED')}
                            style={{
                              fontSize: '0.75rem',
                              padding: '0.25rem 0.6rem',
                              color: 'var(--status-danger-text)',
                              borderColor: 'var(--border-subtle)',
                            }}
                            title="Suspend this listing from being shown or purchased"
                          >
                            {actionLoadingId === p.id ? 'Updating...' : 'Suspend'}
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="admin-tab-btn is-active"
                            disabled={actionLoadingId === p.id}
                            onClick={() => handleModerate(p, 'APPROVED')}
                            style={{ fontSize: '0.75rem', padding: '0.25rem 0.6rem' }}
                            title="Restore listing to approved status"
                          >
                            {actionLoadingId === p.id ? 'Updating...' : 'Reactivate'}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Server-Side Pagination Controls */}
        {!isLoading && !error && totalProducts > 0 && (
          <div className="admin-pagination">
            <div className="admin-pagination-info">
              Showing <strong>{startRecord}</strong>–<strong>{endRecord}</strong> of <strong>{totalProducts}</strong> products
            </div>
            <div className="admin-pagination-controls">
              <button
                type="button"
                className="admin-pagination-btn"
                onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                disabled={currentPage <= 1 || isLoading}
                aria-label="Previous page"
              >
                ← Previous
              </button>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.25rem' }}>
                {getPageNumbers(currentPage, totalPages).map((item, idx) =>
                  item === 'ellipsis' ? (
                    <span key={`ellipsis-${idx}`} style={{ padding: '0 0.35rem', color: 'var(--text-muted, #6C727A)' }}>
                      …
                    </span>
                  ) : (
                    <button
                      key={item}
                      type="button"
                      className={`admin-pagination-btn ${item === currentPage ? 'is-active' : ''}`}
                      onClick={() => setCurrentPage(item)}
                      disabled={isLoading}
                      style={
                        item === currentPage
                          ? {
                            backgroundColor: 'var(--text-primary)',
                            color: 'var(--bg-card)',
                            borderColor: 'var(--text-primary)',
                            fontWeight: 600,
                          }
                          : {}
                      }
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
                className="admin-pagination-btn"
                onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                disabled={currentPage >= totalPages || isLoading}
                aria-label="Next page"
              >
                Next →
              </button>
            </div>
          </div>
        )}
      </div>

      {inspectedProduct && (
        <AdminProductInspectModal
          product={inspectedProduct}
          onClose={() => setInspectedProduct(null)}
          onModerate={handleModerate}
          isModerating={actionLoadingId === inspectedProduct.id}
        />
      )}
    </div>
  )
}
