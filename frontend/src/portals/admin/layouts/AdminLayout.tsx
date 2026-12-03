import React from 'react'
import type { AuthUser } from '../../../shared/types/auth'
import type { AdminActiveTab } from '../types'
import { AdminSidebar } from './AdminSidebar'
import { AdminNotification } from '../components/notifications/AdminNotification'
import { ThemeToggle } from '../../../shared/components/ThemeToggle'
import '../../../styles/components/AdminDashboard.css'

export interface AdminLayoutProps {
  activeTab: AdminActiveTab
  setActiveTab: (tab: AdminActiveTab) => void
  currentUser: AuthUser | null
  onLogout: () => void
  isMobileOpen: boolean
  setIsMobileOpen: (open: boolean) => void
  title: string
  actionNotice?: string | null
  onCloseActionNotice?: () => void
  children: React.ReactNode
}

export function AdminLayout({
  activeTab,
  setActiveTab,
  currentUser,
  onLogout,
  isMobileOpen,
  setIsMobileOpen,
  title,
  actionNotice,
  onCloseActionNotice,
  children,
}: AdminLayoutProps) {
  return (
    <div className="admin-layout admin-dashboard-layout">
      {/* Mobile Backdrop */}
      {isMobileOpen && (
        <div
          className="admin-sidebar-backdrop"
          onClick={() => setIsMobileOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* 1. Sidebar Navigation */}
      <AdminSidebar
        activeTab={activeTab}
        setActiveTab={(tab: AdminActiveTab) => {
          setActiveTab(tab)
          setIsMobileOpen(false)
        }}
        isMobileOpen={isMobileOpen}
        setIsMobileOpen={setIsMobileOpen}
        currentUser={currentUser}
        onLogout={onLogout}
      />

      {/* 2. Main Content & Header */}
      <main className="admin-main admin-dashboard-main">
        {/* Top Header Bar */}
        <header className="admin-header admin-top-bar admin-topbar">
          <div className="admin-header-left admin-top-bar-left admin-topbar-left">
            <button
              type="button"
              className="admin-mobile-toggle admin-mobile-menu-btn"
              onClick={() => setIsMobileOpen(true)}
              aria-label="Open admin navigation menu"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="3" y1="12" x2="21" y2="12" />
                <line x1="3" y1="6" x2="21" y2="6" />
                <line x1="3" y1="18" x2="21" y2="18" />
              </svg>
            </button>
            <h1 className="admin-page-title">{title}</h1>
          </div>

          <div className="admin-header-right admin-top-bar-right admin-topbar-right">
            <a
              href="#store"
              className="admin-btn-secondary admin-btn-sm"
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

        {/* Content Body */}
        <div className="admin-content">
          {actionNotice && (
            <AdminNotification
              message={actionNotice}
              onClose={onCloseActionNotice || (() => {})}
            />
          )}
          {children}
        </div>
      </main>
    </div>
  )
}
