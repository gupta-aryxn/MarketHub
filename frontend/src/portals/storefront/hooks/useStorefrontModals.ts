import { useState, useCallback } from 'react'
import type { DirectBuyItem } from '../types/order'

export function useStorefrontModals() {
  const [isCartDrawerOpen, setIsCartDrawerOpen] = useState(false)
  const [isCheckoutModalOpen, setIsCheckoutModalOpen] = useState(false)
  const [isOrdersModalOpen, setIsOrdersModalOpen] = useState(false)
  const [isAddressModalOpen, setIsAddressModalOpen] = useState(false)
  const [isContactSupportModalOpen, setIsContactSupportModalOpen] = useState(false)
  const [directBuyItem, setDirectBuyItem] = useState<DirectBuyItem | null>(null)

  const openCart = useCallback(() => setIsCartDrawerOpen(true), [])
  const closeCart = useCallback(() => setIsCartDrawerOpen(false), [])

  const openCheckout = useCallback((item?: DirectBuyItem | null) => {
    setDirectBuyItem(item || null)
    setIsCheckoutModalOpen(true)
  }, [])
  const closeCheckout = useCallback(() => {
    setIsCheckoutModalOpen(false)
    setDirectBuyItem(null)
  }, [])

  const openOrders = useCallback(() => setIsOrdersModalOpen(true), [])
  const closeOrders = useCallback(() => setIsOrdersModalOpen(false), [])

  const openAddresses = useCallback(() => setIsAddressModalOpen(true), [])
  const closeAddresses = useCallback(() => setIsAddressModalOpen(false), [])

  const openContactSupport = useCallback(() => setIsContactSupportModalOpen(true), [])
  const closeContactSupport = useCallback(() => setIsContactSupportModalOpen(false), [])

  return {
    isCartDrawerOpen,
    isCheckoutModalOpen,
    isOrdersModalOpen,
    isAddressModalOpen,
    isContactSupportModalOpen,
    directBuyItem,
    openCart,
    closeCart,
    openCheckout,
    closeCheckout,
    openOrders,
    closeOrders,
    openAddresses,
    closeAddresses,
    openContactSupport,
    closeContactSupport,
    setDirectBuyItem,
  }
}

