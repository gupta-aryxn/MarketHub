import type { AuthUser } from '../../../shared/types/auth'
import type { SellerActiveTab } from '../types'

interface SellerSidebarProps {
  activeTab: SellerActiveTab
  onTabChange: (tab: SellerActiveTab) => void
  currentUser: AuthUser
  shopName?: string
  lowStockCount?: number
  pendingOrdersCount?: number
  pendingReturnsCount?: number
  pendingRefundsCount?: number
  onLogout?: () => void
  isOpenMobile: boolean
  onCloseMobile: () => void
}

export function SellerSidebar({
  activeTab,
  onTabChange,
  currentUser,
  shopName,
  lowStockCount = 0,
  pendingOrdersCount = 0,
  pendingReturnsCount = 0,
  pendingRefundsCount = 0,
  isOpenMobile,
  onCloseMobile,
}: SellerSidebarProps) {
  const handleSelectTab = (tab: SellerActiveTab) => {
    onTabChange(tab)
    onCloseMobile()
  }

  const pendingReturnsTotal = (pendingReturnsCount || 0) + (pendingRefundsCount || 0)

  return (
    <aside className={`seller-sidebar ${isOpenMobile ? 'is-open' : ''}`}>
      {/* Brand Header */}
      <div className="seller-sidebar-header">
        <div className="seller-brand">
          <span className="seller-brand-logo">MarketHub</span>
        </div>
        <button
          type="button"
          className="seller-sidebar-close-btn"
          onClick={onCloseMobile}
          aria-label="Close navigation"
          title="Close sidebar"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        </button>
      </div>

      {/* Navigation Links */}
      <nav className="seller-sidebar-nav" aria-label="Seller Portal Navigation">
        <div className="seller-nav-group">
          <span className="seller-nav-group-title">Store Management</span>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'overview' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('overview')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect width="7" height="9" x="3" y="3" rx="1" />
              <rect width="7" height="5" x="14" y="3" rx="1" />
              <rect width="7" height="9" x="14" y="12" rx="1" />
              <rect width="7" height="5" x="3" y="16" rx="1" />
            </svg>
            <span>Overview</span>
          </button>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'analytics' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('analytics')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <line x1="18" y1="20" x2="18" y2="10" />
              <line x1="12" y1="20" x2="12" y2="4" />
              <line x1="6" y1="20" x2="6" y2="14" />
            </svg>
            <span>Analytics</span>
          </button>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'products' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('products')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="m7.5 4.27 9 5.15" />
              <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
              <path d="m3.3 7 8.7 5 8.7-5" />
              <path d="M12 22V12" />
            </svg>
            <span>Products</span>
          </button>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'offers' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('offers')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" />
              <line x1="7" y1="7" x2="7.01" y2="7" />
            </svg>
            <span>Offers & Deals</span>
          </button>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'inventory' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('inventory')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
              <polyline points="3.29 7 12 12 20.71 7" />
              <line x1="12" y1="22" x2="12" y2="12" />
            </svg>
            <span>Inventory</span>
            {lowStockCount > 0 && (
              <span className="seller-nav-badge is-alert">{lowStockCount} low</span>
            )}
          </button>
        </div>

        <div className="seller-nav-group">
          <span className="seller-nav-group-title">Orders &amp; Service</span>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'orders' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('orders')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="8" cy="21" r="1" />
              <circle cx="19" cy="21" r="1" />
              <path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12" />
            </svg>
            <span>Orders</span>
            {pendingOrdersCount > 0 && (
              <span className="seller-nav-badge">{pendingOrdersCount}</span>
            )}
          </button>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'returns' || activeTab === 'refunds' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('returns')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
              <path d="M3 3v5h5" />
            </svg>
            <span>Returns &amp; Refunds</span>
            {pendingReturnsTotal > 0 && (
              <span className="seller-nav-badge is-alert">{pendingReturnsTotal}</span>
            )}
          </button>
        </div>

        <div className="seller-nav-group">
          <span className="seller-nav-group-title">Customer Experience</span>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'reviews' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('reviews')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
            </svg>
            <span>Customer Reviews</span>
          </button>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'inquiries' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('inquiries')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </svg>
            <span>Product Inquiries</span>
          </button>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'profile' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('profile')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="m2 7 4.41-4.41A2 2 0 0 1 7.83 2h8.34a2 2 0 0 1 1.42.59L22 7" />
              <path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8" />
              <path d="M15 22v-4a2 2 0 0 0-2-2h-2a2 2 0 0 0-2 2v4" />
              <path d="M2 7h20" />
            </svg>
            <span>Shop Profile</span>
          </button>

          <button
            type="button"
            className={`seller-nav-item ${activeTab === 'activity' ? 'is-active' : ''}`}
            onClick={() => handleSelectTab('activity')}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 8v4l3 3" />
              <circle cx="12" cy="12" r="10" />
            </svg>
            <span>Store Activity Log</span>
          </button>
        </div>
      </nav>

      {/* Footer Profile */}
      <div className="seller-sidebar-footer">
        <div className="seller-user-card">
          <div className="seller-user-avatar">
            {currentUser.name ? currentUser.name.charAt(0).toUpperCase() : 'S'}
          </div>
          <div className="seller-user-meta">
            <div className="seller-user-name">{currentUser.name}</div>
            <div className="seller-shop-name">{shopName || 'Merchant Storefront'}</div>
          </div>
        </div>
      </div>
    </aside>
  )
}
