import { useEffect, useState } from 'react'
import type { AICompareProductItem, AICompareResponse, PublicProduct } from '../../types/product'
import { resolveProductImageUrl, searchProducts } from '../../services/productService'
import { formatPrice } from '../../../../shared/utils/currency'

interface ProductCompareModalProps {
  isOpen: boolean
  isLoading: boolean
  error: string | null
  data: AICompareResponse | null
  sourceProductId: number
  onCompareWithIds: (compareIds?: number[]) => void
  onClose: () => void
  onSelectProductId: (productId: number) => void
}

function formatSpecLabel(key: string): string {
  return key
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, (l) => l.toUpperCase())
}

function formatSpecVal(val: unknown): string {
  if (val === null || val === undefined) return '—'
  if (typeof val === 'boolean') return val ? 'Yes' : 'No'
  if (Array.isArray(val)) return val.map((v) => String(v)).join(', ') || '—'
  if (typeof val === 'object') return JSON.stringify(val)
  const s = String(val).trim()
  return s || '—'
}

export function ProductCompareModal({
  isOpen,
  isLoading,
  error,
  data,
  sourceProductId,
  onCompareWithIds,
  onClose,
  onSelectProductId,
}: ProductCompareModalProps) {
  const [searchTerm, setSearchTerm] = useState('')
  const [searchResults, setSearchResults] = useState<PublicProduct[]>([])
  const [isSearching, setIsSearching] = useState(false)
  const [customProducts, setCustomProducts] = useState<PublicProduct[]>([])

  useEffect(() => {
    if (!isOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen, onClose])

  const trimmedQuery = searchTerm.trim()
  const isSearchActive = isOpen && trimmedQuery.length >= 2

  useEffect(() => {
    if (!isSearchActive) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      setIsSearching(true)
      searchProducts(
        {
          q: trimmedQuery,
          categoryId: data?.source_category_id ?? undefined,
          limit: 6,
        },
        controller.signal
      )
        .then((res) => {
          const filtered = (res.products || []).filter(
            (p) =>
              p.id !== sourceProductId &&
              !customProducts.some((c) => c.id === p.id) &&
              (data?.source_category_id == null || p.category_id === data.source_category_id)
          )
          setSearchResults(filtered)
          setIsSearching(false)
        })
        .catch(() => {
          if (!controller.signal.aborted) {
            setSearchResults([])
            setIsSearching(false)
          }
        })
    }, 280)

    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [isSearchActive, trimmedQuery, sourceProductId, customProducts, data?.source_category_id])

  if (!isOpen) return null

  const visibleSearchResults = isSearchActive ? searchResults : []
  const visibleIsSearching = isSearchActive && isSearching

  const items: AICompareProductItem[] = data?.items || []
  const specKeys = data?.spec_keys || []

  const handleSelectCustomProduct = (prod: PublicProduct) => {
    const next = [...customProducts.filter((c) => c.id !== prod.id), prod].slice(-2)
    setCustomProducts(next)
    setSearchTerm('')
    setSearchResults([])
    onCompareWithIds(next.map((c) => c.id))
  }

  const handleRemoveCustomProduct = (pid: number) => {
    const next = customProducts.filter((c) => c.id !== pid)
    setCustomProducts(next)
    if (next.length > 0) {
      onCompareWithIds(next.map((c) => c.id))
    } else {
      onCompareWithIds(undefined)
    }
  }

  const handleResetToAI = () => {
    setCustomProducts([])
    setSearchTerm('')
    setSearchResults([])
    onCompareWithIds(undefined)
  }

  return (
    <div
      className="pdp-ai-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="pdp-compare-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="pdp-ai-modal">
        <div className="pdp-ai-modal-header">
          <div>
            <span className="pdp-ai-eyebrow">AI Side-by-Side Comparison</span>
            <h2 id="pdp-compare-modal-title" className="pdp-ai-modal-title">
              Compare Products
            </h2>
          </div>
          <button
            type="button"
            className="pdp-ai-modal-close"
            onClick={onClose}
            aria-label="Close comparison modal"
          >
            ✕
          </button>
        </div>

        {/* Custom Product Picker */}
        <div
          style={{
            marginBottom: '1rem',
            padding: '0.75rem 0.9rem',
            borderRadius: '10px',
            background: 'var(--bg-muted, #f3f4f6)',
            border: '1px solid var(--border-subtle, #e5e7eb)',
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '0.5rem' }}>
            <span style={{ fontSize: '0.82rem', fontWeight: 600 }}>
              Pick up to 2 products to compare with this item (or use AI picks):
            </span>
            {customProducts.length > 0 && (
              <button
                type="button"
                onClick={handleResetToAI}
                style={{
                  padding: '0.25rem 0.65rem',
                  borderRadius: '6px',
                  border: '1px solid var(--border-subtle, #d1d5db)',
                  background: 'var(--bg-card, #ffffff)',
                  color: 'var(--text-primary, #111827)',
                  fontSize: '0.76rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                }}
              >
                Reset to AI Picks
              </button>
            )}
          </div>

          <div style={{ position: 'relative' }}>
            <input
              type="text"
              className="pdp-ask-ai-input"
              style={{ width: '100%', padding: '0.5rem 0.85rem', fontSize: '0.85rem' }}
              placeholder={
                data?.source_category_name
                  ? `Search ${data.source_category_name} products to compare...`
                  : 'Search products in this category to compare...'
              }
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
            />
            {(visibleIsSearching || visibleSearchResults.length > 0) && (
              <div
                style={{
                  position: 'absolute',
                  top: '100%',
                  left: 0,
                  right: 0,
                  zIndex: 20,
                  marginTop: '0.25rem',
                  background: 'var(--bg-card, #ffffff)',
                  border: '1px solid var(--border-subtle, #d1d5db)',
                  borderRadius: '10px',
                  boxShadow: '0 10px 30px rgba(0,0,0,0.15)',
                  maxHeight: '220px',
                  overflowY: 'auto',
                }}
              >
                {visibleIsSearching ? (
                  <div style={{ padding: '0.65rem 0.9rem', fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                    Searching catalog…
                  </div>
                ) : (
                  visibleSearchResults.map((prod) => (
                    <button
                      key={prod.id}
                      type="button"
                      onClick={() => handleSelectCustomProduct(prod)}
                      style={{
                        width: '100%',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: '0.75rem',
                        padding: '0.55rem 0.85rem',
                        border: 'none',
                        borderBottom: '1px solid var(--border-subtle, #e5e7eb)',
                        background: 'transparent',
                        color: 'var(--text-primary, #111827)',
                        textAlign: 'left',
                        cursor: 'pointer',
                        fontSize: '0.84rem',
                      }}
                    >
                      <span style={{ display: 'flex', alignItems: 'center', gap: '0.55rem', minWidth: 0 }}>
                        {prod.image_url && (
                          <img
                            src={resolveProductImageUrl(prod.image_url)}
                            alt={prod.name}
                            style={{ width: '28px', height: '28px', borderRadius: '4px', objectFit: 'cover', flexShrink: 0 }}
                          />
                        )}
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: 500 }}>
                          {prod.name}
                        </span>
                      </span>
                      <strong style={{ flexShrink: 0 }}>{formatPrice(prod.price)}</strong>
                    </button>
                  ))
                )}
              </div>
            )}
          </div>

          {customProducts.length > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.45rem', marginTop: '0.55rem' }}>
              {customProducts.map((cp) => (
                <span
                  key={cp.id}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '0.35rem',
                    padding: '0.22rem 0.6rem',
                    borderRadius: '999px',
                    background: 'var(--bg-card, #ffffff)',
                    border: '1px solid var(--border-subtle, #d1d5db)',
                    fontSize: '0.78rem',
                    fontWeight: 600,
                  }}
                >
                  {cp.name}
                  <button
                    type="button"
                    onClick={() => handleRemoveCustomProduct(cp.id)}
                    aria-label={`Remove ${cp.name}`}
                    style={{
                      border: 'none',
                      background: 'transparent',
                      cursor: 'pointer',
                      color: 'var(--text-muted)',
                      padding: 0,
                      fontWeight: 700,
                    }}
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        {isLoading ? (
          <div className="pdp-ai-modal-state">
            <div className="pdp-ai-spinner" aria-hidden="true" />
            <p>Analyzing specifications, ratings, and pricing with AI…</p>
          </div>
        ) : error ? (
          <div className="pdp-ai-modal-state pdp-ai-modal-error">
            <p>{error}</p>
          </div>
        ) : items.length === 0 ? (
          <div className="pdp-ai-modal-state">
            <p>No similar products found to compare right now.</p>
          </div>
        ) : (
          <>
            {data?.comparison_summary && (
              <div className="pdp-ai-summary-banner">
                <span className="pdp-ai-summary-badge">AI Verdict</span>
                <p>{data.comparison_summary}</p>
              </div>
            )}

            <div className="pdp-compare-table-wrap">
              <table className="pdp-compare-table">
                <thead>
                  <tr>
                    <th className="pdp-compare-attr-col">Feature</th>
                    {items.map((item) => (
                      <th key={item.id} className={item.is_current ? 'is-current-col' : ''}>
                        <div className="pdp-compare-col-head">
                          {item.winner_tag && (
                            <span className={`pdp-compare-winner-tag ${item.is_current ? 'is-current' : ''}`}>
                              {item.winner_tag}
                            </span>
                          )}
                          {item.is_current && (
                            <span className="pdp-compare-current-label">Current Item</span>
                          )}
                          <div className="pdp-compare-thumb-wrap">
                            {item.image_url ? (
                              <img
                                src={resolveProductImageUrl(item.image_url)}
                                alt={item.name}
                                className="pdp-compare-thumb"
                              />
                            ) : (
                              <span className="pdp-compare-noimg">No Image</span>
                            )}
                          </div>
                          <div className="pdp-compare-name">{item.name}</div>
                          {!item.is_current && (
                            <button
                              type="button"
                              className="pdp-compare-view-btn"
                              onClick={() => {
                                onClose()
                                onSelectProductId(item.id)
                              }}
                            >
                              View Product →
                            </button>
                          )}
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td className="pdp-compare-attr-col">Price</td>
                    {items.map((item) => (
                      <td key={item.id} className={item.is_current ? 'is-current-col' : ''}>
                        <strong className="pdp-compare-price">{formatPrice(item.price)}</strong>
                        {item.original_price && item.original_price > item.price && (
                          <span className="pdp-compare-mrp">{formatPrice(item.original_price)}</span>
                        )}
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="pdp-compare-attr-col">Deal / Savings</td>
                    {items.map((item) => (
                      <td key={item.id} className={item.is_current ? 'is-current-col' : ''}>
                        {item.deal_percentage ? (
                          <span className="pdp-compare-deal-badge">{item.deal_percentage}% OFF</span>
                        ) : (
                          '—'
                        )}
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="pdp-compare-attr-col">Customer Rating</td>
                    {items.map((item) => (
                      <td key={item.id} className={item.is_current ? 'is-current-col' : ''}>
                        {item.review_count > 0 ? (
                          <span>
                            ★ {item.average_rating.toFixed(1)} <small>({item.review_count})</small>
                          </span>
                        ) : (
                          'No reviews yet'
                        )}
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="pdp-compare-attr-col">Availability</td>
                    {items.map((item) => (
                      <td key={item.id} className={item.is_current ? 'is-current-col' : ''}>
                        <span className={`pdp-compare-stock ${item.is_in_stock ? 'in-stock' : 'out-stock'}`}>
                          {item.is_in_stock ? `In Stock (${item.stock_quantity})` : 'Out of Stock'}
                        </span>
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="pdp-compare-attr-col">Warranty</td>
                    {items.map((item) => (
                      <td key={item.id} className={item.is_current ? 'is-current-col' : ''}>
                        {item.warranty_duration || 'Not specified'}
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="pdp-compare-attr-col">Return Window</td>
                    {items.map((item) => (
                      <td key={item.id} className={item.is_current ? 'is-current-col' : ''}>
                        {item.return_window_days > 0 ? `${item.return_window_days} Days` : 'Non-returnable'}
                      </td>
                    ))}
                  </tr>
                  {specKeys.map((sKey) => (
                    <tr key={sKey}>
                      <td className="pdp-compare-attr-col">{formatSpecLabel(sKey)}</td>
                      {items.map((item) => (
                        <td key={item.id} className={item.is_current ? 'is-current-col' : ''}>
                          {formatSpecVal(item.specifications?.[sKey])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
