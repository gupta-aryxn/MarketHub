import type { StorefrontCategory, PublicProduct } from '../../types/product'
import { resolveProductImageUrl } from '../../services/productService'

interface HeroSectionProps {
  categories: StorefrontCategory[]
  heroProduct?: PublicProduct
  onSelectCategory?: (category: StorefrontCategory) => void
  onNavigateSection?: (hash: string) => void
}

export function HeroSection({
  categories,
  heroProduct,
  onSelectCategory,
  onNavigateSection,
}: HeroSectionProps) {
  const handlePrimaryClick = (e: React.MouseEvent) => {
    e.preventDefault()
    if (onNavigateSection) {
      onNavigateSection('#trending')
    } else {
      document.getElementById('trending')?.scrollIntoView({ behavior: 'smooth' })
    }
  }

  const handleSecondaryClick = (e: React.MouseEvent) => {
    e.preventDefault()
    if (onNavigateSection) {
      onNavigateSection('#categories')
    } else {
      document.getElementById('categories')?.scrollIntoView({ behavior: 'smooth' })
    }
  }

  const colorThemes = ['purple', 'coral', 'lime'] as const
  const heroImageUrl = heroProduct ? resolveProductImageUrl(heroProduct.image_url) : ''

  return (
    <section id="home" className="hero-editorial">
      <div className="container hero-editorial-grid">
        <div className="hero-editorial-left">
          <div className="hero-editorial-badge">
            <span className="hero-badge-sparkle" aria-hidden="true">✦</span>
            <span>Curated Storefront • 2026 Edition</span>
          </div>

          <h1 className="hero-editorial-title">
            The New Wave of <span className="hero-title-gradient">Independent</span> Commerce.
          </h1>

          <p className="hero-editorial-subtitle">
            Skip mass-produced generic goods. Explore hand-crafted creations, boutique fashion,
            studio-grade tech, and artisan decor gathered from verified makers worldwide.
          </p>

          <div className="hero-editorial-actions">
            <a
              href="#trending"
              className="hero-cta-primary"
              onClick={handlePrimaryClick}
            >
              <span>Explore Trending Drops</span>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <line x1="5" y1="12" x2="19" y2="12" />
                <polyline points="12 5 19 12 12 19" />
              </svg>
            </a>
            <a
              href="#categories"
              className="hero-cta-secondary"
              onClick={handleSecondaryClick}
            >
              <span>Shop All Departments</span>
            </a>
          </div>

          {/* Live Platform Proof Pills */}
          <div className="hero-trust-row" aria-label="Store guarantees">
            <div className="hero-trust-item">
              <div className="hero-trust-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                </svg>
              </div>
              <div className="hero-trust-text">
                <strong>100% Verified</strong>
                <span>Approved Boutiques</span>
              </div>
            </div>

            <div className="hero-trust-item">
              <div className="hero-trust-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="10" />
                  <polyline points="12 6 12 12 16 14" />
                </svg>
              </div>
              <div className="hero-trust-text">
                <strong>Fast Dispatch</strong>
                <span>Direct From Studios</span>
              </div>
            </div>

            <div className="hero-trust-item">
              <div className="hero-trust-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38l5.67-5.67" />
                </svg>
              </div>
              <div className="hero-trust-text">
                <strong>7-Day Returns</strong>
                <span>Buyer Protected</span>
              </div>
            </div>
          </div>
        </div>

        {/* Right: Editorial Visual Showcase Frame */}
        <div className="hero-editorial-right">
          <div className="hero-visual-card">
            <div className="hero-image-wrapper">
              {heroImageUrl ? (
                <img
                  src={heroImageUrl}
                  alt={heroProduct?.name || 'Featured Marketplace Product'}
                  className="hero-main-img"
                  width={800}
                  height={600}
                  fetchPriority="high"
                />
              ) : (
                <div className="hero-fallback-backdrop">
                  <div className="hero-fallback-icon">✦</div>
                  <span className="hero-fallback-title">MarketHub Curated Marketplace</span>
                  <span className="hero-fallback-sub">Independent Boutiques &amp; Direct Creators</span>
                </div>
              )}
              <div className="hero-image-overlay-grad" />
            </div>


          </div>
        </div>
      </div>

      {/* Campaign Highlights Strip: Dynamically rendered from real database categories */}
      {categories.length > 0 && (
        <div className="container hero-campaign-highlights">
          {categories.slice(0, 3).map((category, index) => {
            const theme = colorThemes[index % colorThemes.length]
            return (
              <div
                key={category.id}
                role="button"
                tabIndex={0}
                className={`hero-campaign-card hero-campaign-card-${theme}`}
                onClick={() => onSelectCategory?.(category)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    onSelectCategory?.(category)
                  }
                }}
                aria-label={`Explore ${category.name} department`}
              >
                <div className="hero-campaign-info">
                  <h3 className="hero-campaign-heading">{category.name}</h3>
                  <span className="hero-campaign-link">Explore {category.name} →</span>
                </div>
                {category.image ? (
                  <div className="hero-campaign-media">
                    <img
                      src={category.image}
                      alt={category.name}
                      loading="lazy"
                    />
                  </div>
                ) : null}
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

