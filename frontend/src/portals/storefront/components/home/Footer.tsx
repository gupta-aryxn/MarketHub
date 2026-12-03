import type { StorefrontCategory } from '../../types/product'

interface FooterProps {
  categories: StorefrontCategory[]
  onSelectCategory?: (category: StorefrontCategory) => void
  onOpenContactSupport?: () => void
  onBecomeSeller?: () => void
  onNavigateHome?: (hash?: string) => void
}

export function Footer({
  categories,
  onSelectCategory,
  onOpenContactSupport,
  onBecomeSeller,
  onNavigateHome,
}: FooterProps) {
  const currentYear = new Date().getFullYear()

  const handleCategoryClick = (e: React.MouseEvent, category: StorefrontCategory) => {
    e.preventDefault()
    if (onSelectCategory) {
      onSelectCategory(category)
    }
  }

  const handleHashLink = (e: React.MouseEvent, hash: string) => {
    e.preventDefault()
    if (onNavigateHome) {
      onNavigateHome(hash)
    } else {
      document.getElementById(hash.replace(/^#/, ''))?.scrollIntoView({ behavior: 'smooth' })
    }
  }

  return (
    <footer className="footer-editorial" role="contentinfo">
      <div className="container">
        <div className="footer-top-grid">
          {/* 1. Brand & Collective Statement */}
          <div className="footer-brand-col">
            <a
              href="#home"
              className="footer-brand-logo"
              onClick={(e) => handleHashLink(e, '#home')}
              aria-label="MarketHub Home"
            >
              <span className="footer-brand-text">MarketHub</span>
              <span className="footer-brand-badge">GEN-Z</span>
            </a>
            <p className="footer-brand-tagline">
              A modern multi-vendor marketplace connecting conscious shoppers with independent
              designers, artisan ateliers, and boutique labels worldwide.
            </p>

            <div className="footer-trust-badges">
              <div className="footer-trust-pill">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                </svg>
                <span>SSL 256-Bit Secure</span>
              </div>
              <div className="footer-trust-pill">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                <span>Verified Merchants</span>
              </div>
            </div>
          </div>

          {/* 2. Shop Categories */}
          <div className="footer-col">
            <h4 className="footer-col-title">Departments</h4>
            <ul className="footer-link-list">
              {categories.map((cat) => (
                <li key={cat.id}>
                  <a
                    href={`/categories/${cat.slug}`}
                    onClick={(e) => handleCategoryClick(e, cat)}
                    className="footer-nav-link"
                  >
                    {cat.name}
                  </a>
                </li>
              ))}
              <li>
                <a
                  href="#deals"
                  onClick={(e) => handleHashLink(e, '#deals')}
                  className="footer-nav-link footer-nav-highlight"
                >
                  ⚡ Today’s Deals
                </a>
              </li>
            </ul>
          </div>

          {/* 3. Customer Care & Support */}
          <div className="footer-col">
            <h4 className="footer-col-title">Customer Care</h4>
            <ul className="footer-link-list">
              <li>
                <a
                  href="#contact"
                  onClick={(e) => {
                    e.preventDefault()
                    if (onOpenContactSupport) onOpenContactSupport()
                  }}
                  className="footer-nav-link"
                >
                  Help Desk &amp; Contact Support
                </a>
              </li>
              <li>
                <a
                  href="#home"
                  onClick={(e) => handleHashLink(e, '#home')}
                  className="footer-nav-link"
                >
                  Track Order Status
                </a>
              </li>
              <li>
                <a
                  href="#home"
                  onClick={(e) => handleHashLink(e, '#home')}
                  className="footer-nav-link"
                >
                  Shipping &amp; Delivery Policies
                </a>
              </li>
              <li>
                <a
                  href="#home"
                  onClick={(e) => handleHashLink(e, '#home')}
                  className="footer-nav-link"
                >
                  7-Day Returns &amp; Refunds
                </a>
              </li>
            </ul>
          </div>

          {/* 4. Sell & Partner */}
          <div className="footer-col">
            <h4 className="footer-col-title">Sell &amp; Partner</h4>
            <ul className="footer-link-list">
              <li>
                <a
                  href="/become-a-seller"
                  onClick={(e) => {
                    e.preventDefault()
                    if (onBecomeSeller) onBecomeSeller()
                  }}
                  className="footer-nav-link footer-nav-highlight-lime"
                >
                  ✦ Become a Verified Seller
                </a>
              </li>
              <li>
                <a
                  href="#about"
                  onClick={(e) => handleHashLink(e, '#about')}
                  className="footer-nav-link"
                >
                  Creator Standards &amp; Quality
                </a>
              </li>
            </ul>
          </div>

          {/* 5. Social & Community */}
          <div className="footer-col">
            <h4 className="footer-col-title">Community</h4>
            <p className="footer-social-desc">
              Join our community of independent makers and conscious shoppers.
            </p>
            <div className="footer-social-links" aria-label="Social Media Links">
              <a
                href="https://instagram.com/markethub"
                target="_blank"
                rel="noopener noreferrer"
                className="footer-social-btn"
                aria-label="MarketHub on Instagram"
                title="Follow on Instagram"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect width="20" height="20" x="2" y="2" rx="5" ry="5" />
                  <path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z" />
                  <line x1="17.5" x2="17.51" y1="6.5" y2="6.5" />
                </svg>
              </a>
              <a
                href="https://facebook.com/markethub"
                target="_blank"
                rel="noopener noreferrer"
                className="footer-social-btn"
                aria-label="MarketHub on Facebook"
                title="Follow on Facebook"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M18 2h-3a5 5 0 0 0-5 5v3H7v4h3v8h4v-8h3l1-4h-4V7a1 1 0 0 1 1-1h3z" />
                </svg>
              </a>
              <a
                href="https://linkedin.com/company/markethub"
                target="_blank"
                rel="noopener noreferrer"
                className="footer-social-btn"
                aria-label="MarketHub on LinkedIn"
                title="Follow on LinkedIn"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M16 8a6 6 0 0 1 6 6v7h-4v-7a2 2 0 0 0-2-2 2 2 0 0 0-2 2v7h-4v-7a6 6 0 0 1 6-6z" />
                  <rect width="4" height="12" x="2" y="9" />
                  <circle cx="4" cy="4" r="2" />
                </svg>
              </a>
              <a
                href="https://youtube.com/@markethub"
                target="_blank"
                rel="noopener noreferrer"
                className="footer-social-btn"
                aria-label="MarketHub on YouTube"
                title="Follow on YouTube"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M2.5 17a24.12 24.12 0 0 1 0-10 2 2 0 0 1 1.4-1.4 49.56 49.56 0 0 1 16.2 0A2 2 0 0 1 21.5 7a24.12 24.12 0 0 1 0 10 2 2 0 0 1-1.4 1.4 49.55 49.55 0 0 1-16.2 0A2 2 0 0 1 2.5 17" />
                  <polygon points="10 15 15 12 10 9 10 15" fill="currentColor" />
                </svg>
              </a>
              <a
                href="https://x.com/markethub"
                target="_blank"
                rel="noopener noreferrer"
                className="footer-social-btn"
                aria-label="MarketHub on X"
                title="Follow on X"
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
                  <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z" />
                </svg>
              </a>
            </div>
          </div>
        </div>

        {/* Bottom Legal Bar */}
        <div className="footer-bottom-bar">
          <div className="footer-legal-links">
            <a href="#terms">Terms of Service</a>
            <span>•</span>
            <a href="#privacy">Privacy Policy</a>
            <span>•</span>
            <a href="#cookies">Cookie Settings</a>
            <span>•</span>
            <a href="#security">Security &amp; Compliance</a>
          </div>

          <p className="footer-copyright">
            &copy; {currentYear} MarketHub Inc. All rights reserved. Crafted with care for independent commerce.
          </p>
        </div>
      </div>
    </footer>
  )
}

