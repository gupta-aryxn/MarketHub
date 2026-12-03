import { useRef } from 'react'
import type { PublicProduct } from '../../types/product'
import { ProductCard } from '../catalog/ProductCard'

interface TrendingSectionProps {
  products: PublicProduct[]
  onSelectProduct: (product: PublicProduct) => void
  onAddToCart?: (product: PublicProduct, message: string) => void
  onViewAll?: () => void
  title?: string
  subtitle?: string
}

export function TrendingSection({
  products,
  onSelectProduct,
  onAddToCart,
  onViewAll,
  title,
  subtitle,
}: TrendingSectionProps) {
  const scrollRef = useRef<HTMLDivElement>(null)

  // Filter in-stock trending items from actual catalog
  const trendingProducts = products
    .filter((p) => p.is_in_stock && p.stock_quantity > 0)
    .slice(0, 10)

  if (trendingProducts.length === 0) return null

  const handleScroll = (direction: 'left' | 'right') => {
    if (!scrollRef.current) return
    const step = Math.max(320, Math.round(scrollRef.current.clientWidth * 0.8))
    const offset = direction === 'left' ? -step : step
    scrollRef.current.scrollBy({ left: offset, behavior: 'smooth' })
  }

  return (
    <section id="trending" className="homepage-section section-trending">
      <div className="container">
        <div className="homepage-section-header">
          <div className="section-eyebrow-wrapper">
            <span className="section-eyebrow-pill section-eyebrow-coral">WHAT’S HOT NOW</span>
          </div>
          <div className="section-header-row">
            <div>
              <h2 className="homepage-section-title">
                {title || (
                  <>
                    Trending <span className="title-highlight-coral">Now</span>
                  </>
                )}
              </h2>
              <p className="homepage-section-subtitle">
                {subtitle || 'High-demand pieces loved by our conscious shopper community'}
              </p>
            </div>

            <div className="section-header-controls">
              {onViewAll && (
                <button
                  type="button"
                  className="section-header-link"
                  onClick={onViewAll}
                >
                  <span>View All Trending</span>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="5" y1="12" x2="19" y2="12" />
                    <polyline points="12 5 19 12 12 19" />
                  </svg>
                </button>
              )}
              <div className="section-carousel-arrows">
                <button
                  type="button"
                  className="carousel-arrow-btn"
                  onClick={() => handleScroll('left')}
                  aria-label="Scroll trending products left"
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
                  aria-label="Scroll trending products right"
                  title="Next products"
                >
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="5" y1="12" x2="19" y2="12" />
                    <polyline points="12 5 19 12 12 19" />
                  </svg>
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Horizontal Carousel Track with smooth touch scroll */}
        <div
          ref={scrollRef}
          className="trending-carousel-track"
          role="region"
          aria-label="Trending Products Carousel"
        >
          {trendingProducts.map((product) => {
            const badge = (product.specifications?.badge as string) || "Trending Now"
            const trendReason = (product.specifications?.trend_reason as string) || null
            return (
              <div key={product.id} className="trending-carousel-item">
                <ProductCard
                  product={product}
                  onSelectProduct={onSelectProduct}
                  onAddToCart={onAddToCart}
                  badgeText={badge}
                  showQuickAdd={true}
                  source="HOMEPAGE"
                />
                {trendReason && (
                  <div
                    className="trending-reason-caption"
                    style={{
                      fontSize: '0.75rem',
                      color: 'var(--color-text-muted, #6b7280)',
                      marginTop: '0.35rem',
                      padding: '0 0.25rem',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.35rem',
                    }}
                  >
                    <span
                      style={{
                        width: '6px',
                        height: '6px',
                        borderRadius: '50%',
                        backgroundColor: '#10b981',
                        display: 'inline-block',
                        flexShrink: 0,
                      }}
                    />
                    <span
                      style={{
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                      title={trendReason}
                    >
                      {trendReason}
                    </span>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      </div>
    </section>
  )
}

