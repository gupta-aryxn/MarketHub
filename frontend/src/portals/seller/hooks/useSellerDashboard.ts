import { useState, useCallback } from 'react'
import type { SellerActiveTab } from '../types'

export function getSellerTabTitle(tab: SellerActiveTab): string {
  switch (tab) {
    case 'overview':
      return 'Seller Dashboard Overview'
    case 'analytics':
      return 'Sales & Performance Analytics'
    case 'products':
      return 'Product Catalog'
    case 'inventory':
      return 'Inventory & Stock Control'
    case 'orders':
      return 'Order Fulfillment'
    case 'returns':
      return 'Customer Returns'
    case 'refunds':
      return 'Refund Claims'
    case 'reviews':
      return 'Customer Reviews & Feedback'
    case 'inquiries':
      return 'Product Inquiries & Q&A'
    case 'profile':
      return 'Shop Settings & Profile'
    default:
      return 'Seller Hub'
  }
}

export function useSellerDashboard(initialTab: SellerActiveTab = 'overview') {
  const [activeTab, setActiveTab] = useState<SellerActiveTab>(initialTab)
  const [isMobileOpen, setIsMobileOpen] = useState(false)
  const [notification, setNotification] = useState<{ message: string; type: 'success' | 'error' } | null>(null)

  const showNotification = useCallback((message: string, type: 'success' | 'error' = 'success') => {
    setNotification({ message, type })
  }, [])

  const clearNotification = useCallback(() => {
    setNotification(null)
  }, [])

  return {
    activeTab,
    setActiveTab,
    isMobileOpen,
    setIsMobileOpen,
    notification,
    showNotification,
    clearNotification,
    tabTitle: getSellerTabTitle(activeTab),
  }
}

