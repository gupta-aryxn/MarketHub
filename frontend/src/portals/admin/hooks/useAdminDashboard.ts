import { useState, useCallback } from 'react'
import type { AdminActiveTab } from '../types'

export function getAdminTabTitle(tab: AdminActiveTab): string {
  switch (tab) {
    case 'overview':
      return 'Dashboard Overview'
    case 'users':
      return 'Users Management'
    case 'applications':
      return 'Seller Applications'
    case 'orders':
      return 'Marketplace Orders'
    case 'returns':
      return 'Returns & Refunds'
    case 'queries':
      return 'Customer Queries'
    case 'products':
      return 'Seller Products'
    case 'categories':
      return 'Category Management'
    case 'audit-logs':
      return 'Administrative Audit Logs'
    case 'analytics':
      return 'Reports & Analytics'
    case 'notifications':
      return 'Notification Management'
    case 'settings':
      return 'Platform Settings'
    default:
      return 'Admin Portal'
  }
}

export function useAdminDashboard(initialTab: AdminActiveTab = 'overview') {
  const [activeTab, setActiveTab] = useState<AdminActiveTab>(initialTab)
  const [isMobileOpen, setIsMobileOpen] = useState(false)
  const [actionNotice, setActionNotice] = useState<string | null>(null)

  const showNotice = useCallback((message: string) => {
    setActionNotice(message)
  }, [])

  const clearNotice = useCallback(() => {
    setActionNotice(null)
  }, [])

  return {
    activeTab,
    setActiveTab,
    isMobileOpen,
    setIsMobileOpen,
    actionNotice,
    showNotice,
    clearNotice,
    tabTitle: getAdminTabTitle(activeTab),
  }
}

