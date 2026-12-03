import { useEffect, useState } from 'react'
import { compareService, MAX_COMPARE_ITEMS, type CompareTrayItem } from '../../services/compareService'
import { fetchProductAICompare, resolveProductImageUrl } from '../../services/productService'
import type { AICompareResponse } from '../../types/product'
import { formatPrice } from '../../../../shared/utils/currency'
import { ProductCompareModal } from '../pdp/ProductCompareModal'

interface CompareTrayProps {
  onNavigateProduct?: (productId: number) => void
}

export function CompareTray({ onNavigateProduct }: CompareTrayProps) {
  const [items, setItems] = useState<CompareTrayItem[]>(() => compareService.getItems())
  const [trayNotice, setTrayNotice] = useState<string | null>(null)
  const [isModalOpen, setIsModalOpen] = useState(false)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [compareData, setCompareData] = useState<AICompareResponse | null>(null)

  useEffect(() => {
    let noticeTimer: ReturnType<typeof setTimeout> | null = null
    const sync = () => {
      setItems(compareService.getItems())
    }
    const handleCompareErr = (e: Event) => {
      const msg = (e as CustomEvent<{ message?: string }>).detail?.message
      if (msg) {
        setTrayNotice(msg)
        if (noticeTimer) clearTimeout(noticeTimer)
        noticeTimer = setTimeout(() => setTrayNotice(null), 3500)
      }
    }
    window.addEventListener('markethub:compare-updated', sync)
    window.addEventListener('markethub:compare-error', handleCompareErr)
    window.addEventListener('storage', sync)
    return () => {
      if (noticeTimer) clearTimeout(noticeTimer)
      window.removeEventListener('markethub:compare-updated', sync)
      window.removeEventListener('markethub:compare-error', handleCompareErr)
      window.removeEventListener('storage', sync)
    }
  }, [])

  const handleOpenCompare = async (overrideIds?: number[]) => {
    const activeItems = items
    if (activeItems.length === 0) return

    const sourceId = activeItems[0].id
    const compareIds = overrideIds ?? activeItems.slice(1).map((i) => i.id)

    setIsModalOpen(true)
    setIsLoading(true)
    setError(null)
    try {
      const res = await fetchProductAICompare(sourceId, compareIds.length > 0 ? compareIds : undefined)
      setCompareData(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load product comparison.')
    } finally {
      setIsLoading(false)
    }
  }

  if (items.length === 0 && !isModalOpen) {
    return null
  }

  const emptySlots = Math.max(0, MAX_COMPARE_ITEMS - items.length)

  return (
    <>
      {items.length > 0 && (
        <aside className="mh-compare-tray" aria-label="Product comparison tray">
          {trayNotice && (
            <div
              role="status"
              style={{
                marginBottom: '0.5rem',
                padding: '0.4rem 0.75rem',
                borderRadius: '8px',
                background: 'rgba(239, 68, 68, 0.12)',
                color: '#b91c1c',
                fontSize: '0.8rem',
                fontWeight: 600,
              }}
            >
              {trayNotice}
            </div>
          )}
          <div className="mh-compare-tray-inner">
            <div className="mh-compare-tray-items">
              {items.map((item) => (
                <div key={item.id} className="mh-compare-tray-chip">
                  {item.image_url ? (
                    <img
                      src={resolveProductImageUrl(item.image_url)}
                      alt={item.name}
                      className="mh-compare-tray-thumb"
                    />
                  ) : (
                    <div className="mh-compare-tray-thumb mh-compare-tray-noimg">IMG</div>
                  )}
                  <div className="mh-compare-tray-meta">
                    <span className="mh-compare-tray-name">{item.name}</span>
                    <span className="mh-compare-tray-price">{formatPrice(item.price)}</span>
                  </div>
                  <button
                    type="button"
                    className="mh-compare-tray-remove"
                    onClick={() => compareService.removeCompare(item.id)}
                    aria-label={`Remove ${item.name} from compare`}
                    title="Remove"
                  >
                    ✕
                  </button>
                </div>
              ))}
              {Array.from({ length: emptySlots }).map((_, idx) => (
                <div key={`empty-${idx}`} className="mh-compare-tray-slot">
                  + Add Product
                </div>
              ))}
            </div>

            <div className="mh-compare-tray-actions">
              <button
                type="button"
                className="mh-compare-tray-clear"
                onClick={() => compareService.clearCompare()}
              >
                Clear
              </button>
              <button
                type="button"
                className="mh-compare-tray-btn"
                disabled={items.length < 2}
                onClick={() => handleOpenCompare()}
                title={items.length < 2 ? 'Select at least 2 products to compare' : 'Compare selected products'}
              >
                {items.length < 2
                  ? `Add ${2 - items.length} more`
                  : `Compare Now (${items.length})`}
              </button>
            </div>
          </div>
        </aside>
      )}

      <ProductCompareModal
        isOpen={isModalOpen}
        isLoading={isLoading}
        error={error}
        data={compareData}
        sourceProductId={items[0]?.id ?? compareData?.source_product_id ?? 0}
        onCompareWithIds={(ids) => handleOpenCompare(ids)}
        onClose={() => setIsModalOpen(false)}
        onSelectProductId={(pid) => {
          setIsModalOpen(false)
          if (onNavigateProduct) {
            onNavigateProduct(pid)
          } else {
            window.location.href = `/products/${pid}`
          }
        }}
      />
    </>
  )
}
