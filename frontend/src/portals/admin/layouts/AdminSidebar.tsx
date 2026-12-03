import type { AuthUser } from '../../../shared/types/auth'
import type { AdminActiveTab } from '../types'

/**
 * Props for the AdminSidebar component.
 * Allows switching tabs, opening/closing the mobile drawer, and logging out.
 */
interface AdminSidebarProps {
  activeTab: AdminActiveTab
  setActiveTab: (tab: AdminActiveTab) => void
  isMobileOpen: boolean
  setIsMobileOpen: (open: boolean) => void
  currentUser: AuthUser | null
  onLogout?: () => void
}

/**
 * Navigation sidebar for the MarketHub Admin Portal.
 * Includes brand identity, core administrative navigation links,
 * and admin user profile card.
 * Streamlined to 7 organized operational groups with zero dead placeholder links.
 */
export function AdminSidebar({
  activeTab,
  setActiveTab,
  isMobileOpen,
  setIsMobileOpen,
  currentUser,
}: AdminSidebarProps) {
  // Helper to change tab and close mobile drawer
  const handleNavClick = (tab: AdminActiveTab) => {
    setActiveTab(tab)
    setIsMobileOpen(false)
  }

  const isUsersActive = activeTab === 'users' || activeTab === 'sellers'
  const isReturnsActive = activeTab === 'returns' || activeTab === 'refunds'
  const isAnalyticsActive =
    activeTab === 'analytics' ||
    activeTab === 'analytics-sales' ||
    activeTab === 'analytics-sellers' ||
    activeTab === 'analytics-products'

  return (
    <>
      {/* Mobile Backdrop: Closes sidebar when tapped outside on small screens */}
      {isMobileOpen && (
        <div
          className="admin-sidebar-backdrop"
          onClick={() => setIsMobileOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside className={`admin-sidebar ${isMobileOpen ? 'is-open' : ''}`}>
        {/* Brand Header */}
        <div className="admin-sidebar-header">
          <a
            href="#admin"
            className="admin-brand"
            onClick={(e) => {
              e.preventDefault()
              handleNavClick('overview')
            }}
          >
            <span className="admin-brand-logo">MarketHub</span>
            <span className="admin-badge">Admin</span>
          </a>
          <button
            type="button"
            className="admin-sidebar-close-btn"
            onClick={() => setIsMobileOpen(false)}
            aria-label="Close navigation"
            title="Close sidebar"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>

        {/* Navigation Items */}
        <nav className="admin-sidebar-nav" aria-label="Admin Navigation">
          {/* GROUP 1: Overview */}
          <div className="admin-nav-group-title">Overview</div>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'overview' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('overview')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <rect width="7" height="9" x="3" y="3" rx="1" />
              <rect width="7" height="5" x="14" y="3" rx="1" />
              <rect width="7" height="9" x="14" y="12" rx="1" />
              <rect width="7" height="5" x="3" y="16" rx="1" />
            </svg>
            <span>Dashboard Overview</span>
          </button>

          {/* GROUP 2: Marketplace */}
          <div className="admin-nav-group-title">Marketplace</div>

          <button
            type="button"
            className={`admin-nav-item ${isUsersActive ? 'is-active' : ''}`}
            onClick={() => handleNavClick('users')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
              <circle cx="9" cy="7" r="4" />
              <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
              <path d="M16 3.13a4 4 0 0 1 0 7.75" />
            </svg>
            <span>Users &amp; Sellers</span>
          </button>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'applications' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('applications')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="m2 7 4.41-4.41A2 2 0 0 1 7.83 2h8.34a2 2 0 0 1 1.42.59L22 7" />
              <path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8" />
              <path d="M15 22v-4a2 2 0 0 0-2-2h-2a2 2 0 0 0-2 2v4" />
              <path d="M2 7h20" />
            </svg>
            <span>Seller Applications</span>
          </button>

          {/* GROUP 3: Commerce */}
          <div className="admin-nav-group-title">Commerce</div>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'orders' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('orders')}
          >
            <svg className="admin-nav-item-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M3 3h2l2.4 12.4a2 2 0 0 0 2 1.6h8.8a2 2 0 0 0 2-1.6L22 8H6" />
              <circle cx="10" cy="21" r="1" />
              <circle cx="18" cy="21" r="1" />
            </svg>
            <span>Orders</span>
          </button>

          <button
            type="button"
            className={`admin-nav-item ${isReturnsActive ? 'is-active' : ''}`}
            onClick={() => handleNavClick('returns')}
          >
            <svg className="admin-nav-item-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M3 7v6h6" />
              <path d="M21 17a9 9 0 0 0-15-6.7L3 13" />
              <path d="M21 17v-6h-6" />
              <path d="M3 7a9 9 0 0 0 15 6.7l3-2.7" />
            </svg>
            <span>Returns &amp; Refunds</span>
          </button>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'queries' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('queries')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </svg>
            <span>Customer Support</span>
          </button>

          {/* GROUP 4: Catalog */}
          <div className="admin-nav-group-title">Catalog</div>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'products' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('products')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
              <path d="m3.3 7 8.7 5 8.7-5" />
              <path d="M12 22V12" />
            </svg>
            <span>Products</span>
          </button>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'offers' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('offers')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" />
              <line x1="7" y1="7" x2="7.01" y2="7" />
            </svg>
            <span>Promotional Offers</span>
          </button>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'categories' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('categories')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M4 9h16M4 15h16M10 3L8 21M16 3l-2 18" />
            </svg>
            <span>Categories</span>
          </button>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'reviews' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('reviews')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
            </svg>
            <span>Reviews</span>
          </button>

          {/* GROUP 5: Analytics */}
          <div className="admin-nav-group-title">Analytics</div>

          <button
            type="button"
            className={`admin-nav-item ${isAnalyticsActive ? 'is-active' : ''}`}
            onClick={() => handleNavClick('analytics')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M3 3v18h18" />
              <path d="m19 9-5 5-4-4-3 3" />
            </svg>
            <span>Analytics</span>
          </button>

          {/* GROUP 6: System & Security */}
          <div className="admin-nav-group-title">System &amp; Security</div>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'notifications' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('notifications')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
              <path d="M13.73 21a2 2 0 0 1-3.46 0" />
            </svg>
            <span>Notifications</span>
          </button>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'audit-logs' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('audit-logs')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
              <path d="m9 12 2 2 4-4" />
            </svg>
            <span>Audit Logs</span>
          </button>

          <button
            type="button"
            className={`admin-nav-item ${activeTab === 'settings' ? 'is-active' : ''}`}
            onClick={() => handleNavClick('settings')}
          >
            <svg
              className="admin-nav-item-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
            </svg>
            <span>Settings</span>
          </button>
        </nav>

        {/* Sidebar Footer: Admin User Identity Card */}
        <div className="admin-sidebar-footer">
          <div className="admin-user-card">
            <div className="admin-user-avatar">
              {currentUser?.name ? currentUser.name.charAt(0).toUpperCase() : 'A'}
            </div>
            <div className="admin-user-info">
              <div className="admin-user-name">{currentUser?.name || 'Administrator'}</div>
              <div className="admin-user-role">Administrator</div>
            </div>
          </div>
        </div>
      </aside>
    </>
  )
}
