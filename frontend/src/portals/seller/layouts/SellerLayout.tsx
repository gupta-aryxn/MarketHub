import React from 'react'
import type { AuthUser } from '../../../shared/types/auth'
import type { SellerActiveTab } from '../types'
import { SellerSidebar } from './SellerSidebar'
import { SellerNotification } from '../components/notifications/SellerNotification'
import { ThemeToggle } from '../../../shared/components/ThemeToggle'
import '../../../styles/components/SellerDashboard.css'

export interface SellerLayoutProps {
  activeTab: SellerActiveTab
  onTabChange: (tab: SellerActiveTab) => void
  currentUser: AuthUser
  shopName?: string
  lowStockCount?: number
  pendingOrdersCount?: number
  onLogout: () => void
  isMobileOpen: boolean
  setIsMobileOpen: (open: boolean) => void
  title?: string
  notification?: { message: string; type: 'success' | 'error' } | null
  onCloseNotification?: () => void
  children: React.ReactNode
}

export function SellerLayout({
  activeTab,
  onTabChange,
  currentUser,
  shopName,
  lowStockCount = 0,
  pendingOrdersCount = 0,
  onLogout,
  isMobileOpen,
  setIsMobileOpen,
  title,
  notification,
  onCloseNotification,
  children,
}: SellerLayoutProps) {
  return (
    <div className="seller-layout seller-dashboard-layout">
      {/* Mobile Drawer Overlay */}
      {isMobileOpen && (
        <div
          className="seller-mobile-overlay"
          onClick={() => setIsMobileOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Sidebar Navigation */}
      <SellerSidebar
        activeTab={activeTab}
        onTabChange={(tab: SellerActiveTab) => {
          onTabChange(tab)
          setIsMobileOpen(false)
        }}
        currentUser={currentUser}
        shopName={shopName}
        lowStockCount={lowStockCount}
        pendingOrdersCount={pendingOrdersCount}
        onLogout={onLogout}
        isOpenMobile={isMobileOpen}
        onCloseMobile={() => setIsMobileOpen(false)}
      />

      {/* Main Workspace Area */}
      <main className="seller-main seller-dashboard-main">
        {/* Top Header Bar */}
        <header className="seller-header seller-top-bar">
          <div className="seller-header-left seller-top-bar-left">
            <button
              type="button"
              className="seller-mobile-toggle seller-mobile-menu-btn"
              onClick={() => setIsMobileOpen(true)}
              aria-label="Open seller navigation menu"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="3" y1="12" x2="21" y2="12" />
                <line x1="3" y1="6" x2="21" y2="6" />
                <line x1="3" y1="18" x2="21" y2="18" />
              </svg>
            </button>
            <h1 className="seller-page-title">{title}</h1>
          </div>

          <div className="seller-header-right seller-top-bar-right">
            <a
              href="#store"
              className="seller-btn-secondary seller-btn-sm"
              style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: '0.35rem', borderRadius: '6px' }}
              title="Open buyer storefront"
            >
              <span>View Store</span>
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                <polyline points="15 3 21 3 21 9" />
                <line x1="10" y1="14" x2="21" y2="3" />
              </svg>
            </a>
            <ThemeToggle className="theme-toggle-dashboard" />
          </div>
        </header>

        {/* Global Notifications */}
        {notification && (
          <SellerNotification
            message={notification.message}
            type={notification.type}
            onClose={onCloseNotification || (() => {})}
          />
        )}

        {/* Main Content Body */}
        {children}
      </main>
    </div>
  )
}
