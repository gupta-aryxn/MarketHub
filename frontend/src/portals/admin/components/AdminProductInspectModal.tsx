import { useEffect, useMemo, useState } from 'react'
import type { AdminProductItem, AdminProductVariantItem } from '../types'
import { getAdminProductVariants } from '../services/adminService'
import { API_BASE_URL } from '../../../shared/constants/auth'
import { formatPrice } from '../../../shared/utils/currency'
import { formatDate } from '../../../shared/utils/date'

interface AdminProductInspectModalProps {
  product: AdminProductItem
  onClose: () => void
  onModerate: (product: AdminProductItem, newStatus: 'APPROVED' | 'SUSPENDED') => void
  isModerating?: boolean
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

function Detail({
  label,
  value,
  wide = false,
}: {
  label: string
  value?: string | null
  wide?: boolean
}) {
  return (
    <div className={`admin-seller-detail ${wide ? 'admin-seller-detail-wide' : ''}`}>
      <span>{label}</span>
      <strong>{value?.trim() || '—'}</strong>
    </div>
  )
}

function formatVariantAttributes(attributes?: Record<string, unknown> | null): string {
  if (!attributes || typeof attributes !== 'object') return '—'
  const entries = Object.entries(attributes)
    .filter(([, val]) => val !== null && val !== undefined && String(val).trim() !== '')
    .map(([key, val]) => `${key}: ${String(val)}`)
  return entries.length > 0 ? entries.join(', ') : '—'
}

export function AdminProductInspectModal({
  product,
  onClose,
  onModerate,
  isModerating = false,
}: AdminProductInspectModalProps) {
  const gallery = useMemo(() => {
    const urls = new Set<string>()
    if (product.image_url) urls.add(product.image_url)
    for (const img of product.images || []) {
      if (img) urls.add(img)
    }
    return Array.from(urls)
  }, [product])

  const [selectedImage, setSelectedImage] = useState<string>('')
  const [variants, setVariants] = useState<AdminProductVariantItem[]>([])
  const [loadedVariantsForId, setLoadedVariantsForId] = useState<number | null>(null)
  const [variantsError, setVariantsError] = useState<string | null>(null)

  const activeSelectedImage = selectedImage && gallery.includes(selectedImage) ? selectedImage : (gallery[0] || '')
  const isLoadingVariants = loadedVariantsForId !== product.id

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isModerating) {
        onClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isModerating, onClose])

  useEffect(() => {
    let isMounted = true
    getAdminProductVariants(product.id)
      .then((res) => {
        if (isMounted) {
          setVariants(Array.isArray(res) ? res : [])
          setVariantsError(null)
          setLoadedVariantsForId(product.id)
        }
      })
      .catch((err) => {
        if (isMounted) {
          setVariantsError(err instanceof Error ? err.message : 'Unable to load product variants.')
          setVariants([])
          setLoadedVariantsForId(product.id)
        }
      })
    return () => {
      isMounted = false
    }
  }, [product.id])

  const isSuspended = product.moderation_status === 'SUSPENDED'

  return (
    <div
      className="admin-seller-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="admin-product-inspect-title"
      onClick={(e) => {
        if (e.target === e.currentTarget && !isModerating) {
          onClose()
        }
      }}
    >
      <div className="admin-seller-modal" style={{ maxWidth: '820px' }}>
        <div className="admin-seller-modal-header">
          <div>
            <p className="admin-seller-modal-eyebrow">
              Product Inspection &bull; ID #{product.id}
            </p>
            <h2 id="admin-product-inspect-title">{product.name}</h2>
            <p>
              {product.shop_name || 'Boutique'} ({product.seller_name || `Merchant #${product.seller_id}`})
            </p>
          </div>
          <button
            type="button"
            className="admin-seller-modal-close"
            onClick={onClose}
            aria-label="Close product inspection modal"
            disabled={isModerating}
          >
            ✕
          </button>
        </div>

        {/* Status Pills */}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '1rem' }}>
          <span className={`admin-status-pill ${product.is_active ? 'admin-status-APPROVED' : 'admin-status-REJECTED'}`}>
            Seller Status: {product.is_active ? 'Active' : 'Draft'}
          </span>
          <span className={`admin-status-pill ${isSuspended ? 'admin-status-REJECTED' : 'admin-status-APPROVED'}`}>
            Moderation: {product.moderation_status}
          </span>
          <span
            className={`admin-status-pill ${
              product.stock_quantity === 0
                ? 'admin-status-REJECTED'
                : product.stock_quantity <= 5
                  ? 'admin-status-PENDING'
                  : 'admin-status-APPROVED'
            }`}
          >
            Stock: {product.stock_quantity}
          </span>
        </div>

        {/* Image Preview & Gallery */}
        <div
          style={{
            display: 'flex',
            gap: '1rem',
            flexWrap: 'wrap',
            alignItems: 'flex-start',
            marginBottom: '1.25rem',
            padding: '0.85rem',
            borderRadius: '12px',
            background: 'var(--bg-muted, rgba(0, 0, 0, 0.03))',
            border: '1px solid var(--border-subtle)',
          }}
        >
          <div
            style={{
              width: '180px',
              height: '180px',
              borderRadius: '10px',
              overflow: 'hidden',
              backgroundColor: 'var(--bg-card)',
              border: '1px solid var(--border-subtle)',
              flexShrink: 0,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            {activeSelectedImage ? (
              <img
                src={resolveImageUrl(activeSelectedImage)}
                alt={product.name}
                style={{ width: '100%', height: '100%', objectFit: 'cover' }}
              />
            ) : (
              <span style={{ color: 'var(--text-muted)', fontSize: '0.8rem' }}>No Image</span>
            )}
          </div>

          <div style={{ flex: 1, minWidth: '220px', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
            <div style={{ fontSize: '0.78rem', fontWeight: 600, color: 'var(--text-secondary)' }}>
              Product Images ({gallery.length})
            </div>
            {gallery.length > 0 ? (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
                {gallery.map((img, idx) => {
                  const isActive = img === activeSelectedImage
                  return (
                    <button
                      key={`${img}-${idx}`}
                      type="button"
                      onClick={() => setSelectedImage(img)}
                      style={{
                        width: '54px',
                        height: '54px',
                        padding: 0,
                        borderRadius: '8px',
                        overflow: 'hidden',
                        border: isActive ? '2px solid var(--color-primary)' : '1px solid var(--border-subtle)',
                        cursor: 'pointer',
                        background: 'var(--bg-card)',
                      }}
                      title={`View image ${idx + 1}`}
                    >
                      <img
                        src={resolveImageUrl(img)}
                        alt={`${product.name} ${idx + 1}`}
                        style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      />
                    </button>
                  )
                })}
              </div>
            ) : (
              <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>No gallery images registered.</span>
            )}
            {activeSelectedImage && (
              <div
                style={{
                  fontSize: '0.72rem',
                  color: 'var(--text-muted)',
                  wordBreak: 'break-all',
                  marginTop: '0.25rem',
                }}
              >
                URL: {activeSelectedImage}
              </div>
            )}
          </div>
        </div>

        {/* Core Details Grid */}
        <div className="admin-seller-details-grid">
          <Detail label="Product ID" value={`#${product.id}`} />
          <Detail label="SKU" value={product.sku || '—'} />
          <Detail label="Category" value={product.category_name || `Category #${product.category_id}`} />
          <Detail label="Price" value={formatPrice(product.price)} />
          <Detail
            label="Discount"
            value={product.discount && product.discount > 0 ? `${product.discount}%` : 'None'}
          />
          <Detail label="Merchant" value={`${product.shop_name || 'Boutique'} (ID #${product.seller_id})`} />
          <Detail label="Created At" value={product.created_at ? formatDate(product.created_at) : '—'} />
          <Detail label="Updated At" value={product.updated_at ? formatDate(product.updated_at) : '—'} />
          {product.moderation_reason && (
            <Detail label="Moderation Reason" value={product.moderation_reason} wide />
          )}
          <Detail label="Full Description" value={product.description || 'No description provided.'} wide />
        </div>

        {/* Variants Section */}
        <div style={{ marginTop: '1.25rem' }}>
          <h3 style={{ fontSize: '0.92rem', fontWeight: 700, marginBottom: '0.5rem', color: 'var(--text-primary)' }}>
            Product Variants ({variants.length})
          </h3>
          {isLoadingVariants ? (
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Loading variants…</p>
          ) : variantsError ? (
            <p style={{ fontSize: '0.82rem', color: 'var(--status-danger-text)' }}>{variantsError}</p>
          ) : variants.length === 0 ? (
            <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
              No variants configured for this product.
            </p>
          ) : (
            <div className="admin-table-container" style={{ maxHeight: '220px', overflowY: 'auto' }}>
              <table className="admin-table">
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>Attributes</th>
                    <th>Price</th>
                    <th>Stock</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {variants.map((v) => (
                    <tr key={v.id}>
                      <td style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{v.sku}</td>
                      <td style={{ fontSize: '0.8rem' }}>{formatVariantAttributes(v.attributes)}</td>
                      <td style={{ fontWeight: 600 }}>{formatPrice(v.price)}</td>
                      <td>{v.stock_quantity}</td>
                      <td>
                        <span className={`admin-status-pill ${v.is_active ? 'admin-status-APPROVED' : 'admin-status-REJECTED'}`}>
                          {v.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="admin-seller-modal-footer">
          <div className="admin-seller-modal-actions">
            {product.is_active && !isSuspended && (
              <a
                href={`/products/${product.id}`}
                target="_blank"
                rel="noopener noreferrer"
                className="admin-tab-btn"
                style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}
              >
                Open Public PDP ↗
              </a>
            )}
            {isSuspended ? (
              <button
                type="button"
                className="admin-tab-btn is-active"
                disabled={isModerating}
                onClick={() => onModerate(product, 'APPROVED')}
              >
                {isModerating ? 'Updating...' : 'Reactivate Listing'}
              </button>
            ) : (
              <button
                type="button"
                className="admin-tab-btn"
                disabled={isModerating}
                onClick={() => onModerate(product, 'SUSPENDED')}
                style={{ color: 'var(--status-danger-text)' }}
              >
                {isModerating ? 'Updating...' : 'Suspend Listing'}
              </button>
            )}
            <button type="button" className="btn-secondary" onClick={onClose} disabled={isModerating}>
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
