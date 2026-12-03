import type { StorefrontCategory, PublicProduct } from '../../types/product'
import { resolveProductImageUrl } from '../../services/productService'

interface CategoryShowcaseProps {
  categories: StorefrontCategory[]
  products: PublicProduct[]
  onSelectCategory: (category: StorefrontCategory) => void
  title?: string
  subtitle?: string
}

export function CategoryShowcase({
  categories,
  onSelectCategory,
  title,
  subtitle,
}: CategoryShowcaseProps) {
  if (categories.length === 0) return null

  return (
    <section id="categories" className="homepage-section section-categories">
      <div className="container">
        <div className="homepage-section-header">
          <div className="section-eyebrow-wrapper">
            <span className="section-eyebrow-pill section-eyebrow-purple">CURATED DEPARTMENTS</span>
          </div>
          <div className="section-header-row">
            <div>
              <h2 className="homepage-section-title">
                {title || (
                  <>
                    Shop by <span className="title-highlight-purple">Category</span>
                  </>
                )}
              </h2>
              <p className="homepage-section-subtitle">
                {subtitle || 'Explore handpicked departments from independent sellers and verified studios'}
              </p>
            </div>
            <span className="section-meta-count">
              {categories.length} Departments Available
            </span>
          </div>
        </div>

        <div className="category-showcase-grid" role="region" aria-label="Product Categories">
          {categories.map((category) => {
            const catImage = category.image || resolveProductImageUrl((category as unknown as { image_url?: string }).image_url)

            return (
              <div
                key={category.id}
                role="button"
                tabIndex={0}
                aria-label={`View ${category.name} collection`}
                className="category-showcase-card"
                onClick={() => onSelectCategory(category)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    onSelectCategory(category)
                  }
                }}
              >
                <div className="category-showcase-media">
                  {catImage ? (
                    <img
                      src={catImage}
                      alt={category.name}
                      className="category-showcase-img"
                      width={400}
                      height={300}
                      loading="lazy"
                      decoding="async"
                    />
                  ) : (
                    <div className="category-showcase-fallback">
                      <div className="category-showcase-fallback-icon">
                        <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                          <rect x="3" y="3" width="7" height="7" rx="1.5" />
                          <rect x="14" y="3" width="7" height="7" rx="1.5" />
                          <rect x="14" y="14" width="7" height="7" rx="1.5" />
                          <rect x="3" y="14" width="7" height="7" rx="1.5" />
                        </svg>
                      </div>
                      <span className="category-showcase-fallback-text">{category.name}</span>
                    </div>
                  )}
                  <div className="category-showcase-overlay" />
                </div>

                <div className="category-showcase-body">
                  <div className="category-showcase-info">
                    <h3 className="category-showcase-name" title={category.name}>
                      {category.name}
                    </h3>
                    <p className="category-showcase-desc">
                      {category.description || 'Verified artisan designs'}
                    </p>
                  </div>
                  <div className="category-showcase-arrow" aria-hidden="true">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                      <line x1="5" y1="12" x2="19" y2="12" />
                      <polyline points="12 5 19 12 12 19" />
                    </svg>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      </div>
    </section>
  )
}

