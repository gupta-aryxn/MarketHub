import { useMemo, useRef } from 'react'
import type { PublicProduct } from '../../types/product'
import { ProductCard } from '../catalog/ProductCard'

interface NewArrivalsSectionProps {
  products: PublicProduct[]
  onSelectProduct: (product: PublicProduct) => void
  onAddToCart?: (product: PublicProduct, message: string) => void
  title?: string
  subtitle?: string
}

export function NewArrivalsSection({
  products,
  onSelectProduct,
  onAddToCart,
  title,
  subtitle,
}: NewArrivalsSectionProps) {
  const scrollRef = useRef<HTMLDivElement>(null)

  const newArrivals = useMemo(() => {
    return products.slice(0, 10)
  }, [products])

  if (newArrivals.length === 0) return null

  const handleScroll = (direction: 'left' | 'right') => {
    if (!scrollRef.current) return
    const step = Math.max(320, Math.round(scrollRef.current.clientWidth * 0.8))
    const offset = direction === 'left' ? -step : step
    scrollRef.current.scrollBy({ left: offset, behavior: 'smooth' })
  }

  return (
    <section id="arrivals" className="homepage-section section-arrivals">
      <div className="container">
        <div className="homepage-section-header">
          <div className="section-eyebrow-wrapper">
            <span className="section-eyebrow-pill section-eyebrow-lime">FRESH DROPS</span>
          </div>
          <div className="section-header-row">
            <div>
              <h2 className="homepage-section-title">
                {title || (
                  <>
                    New <span className="title-highlight-lime">Arrivals</span>
                  </>
                )}
              </h2>
              <p className="homepage-section-subtitle">
                {subtitle || 'The latest creations freshly published by our community of approved boutique sellers'}
              </p>
            </div>
            <div className="section-header-controls">
              <span className="section-meta-count">Just Added This Week</span>
              {newArrivals.length > 1 && (
                <div className="section-carousel-arrows">
                  <button
                    type="button"
                    className="carousel-arrow-btn"
                    onClick={() => handleScroll('left')}
                    aria-label="Scroll new arrivals left"
                    title="Previous products"
                  >
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                      <line x1="19" y1="12" x2="5" y2="12" />
                      <polyline points="12 19 5 12 12 5" />
                    </svg>
                  </button>
                  <button
                    type="button"
                    className="carousel-arrow-btn"
                    onClick={() => handleScroll('right')}
                    aria-label="Scroll new arrivals right"
                    title="Next products"
                  >
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                      <line x1="5" y1="12" x2="19" y2="12" />
                      <polyline points="12 5 19 12 12 19" />
                    </svg>
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>

        <div
          ref={scrollRef}
          className="homepage-carousel-track"
          role="region"
          aria-label="New arrivals"
        >
          {newArrivals.map((product) => (
            <div key={product.id} className="homepage-carousel-item">
              <ProductCard
                product={product}
                onSelectProduct={onSelectProduct}
                onAddToCart={onAddToCart}
                badgeText={(product.specifications?.badge as string) || "New Drop"}
                showQuickAdd={true}
              />
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

