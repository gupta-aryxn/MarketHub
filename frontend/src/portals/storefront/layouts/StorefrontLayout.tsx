import React from 'react'
import type { AuthUser, ProfileNoticeState } from '../../../shared/types/auth'
import type { PublicProduct, StorefrontCategory } from '../types/product'
import type { DirectBuyItem } from '../types/order'
import { Navbar } from '../components/navigation/Navbar'
import { Footer } from '../components/home/Footer'
import { CartDrawer } from '../components/cart/CartDrawer'
import { CheckoutModal } from '../components/checkout/CheckoutModal'
import { BuyerOrdersModal } from '../components/orders/BuyerOrdersModal'
import { AddressManagementModal } from '../components/address/AddressManagementModal'
import { UserProfileModal } from '../../../shared/components/UserProfileModal'
import { UserSettingsModal } from '../../../shared/components/UserSettingsModal'
import { CompareTray } from '../components/catalog/CompareTray'
import { ContactSupportModal } from '../../../shared/components/ContactSupportModal'
import { AuthModal } from '../../../shared/components/AuthModal'
import { SellerAuthModal } from '../../../shared/components/SellerAuthModal'
import { ProfileNotice } from '../../../shared/components/ProfileNotice'
import '../../../styles/components/Homepage.css'

export interface StorefrontLayoutProps {
  currentUser: AuthUser | null
  isAuthChecking: boolean
  profileNotice: ProfileNoticeState | null
  onCloseProfileNotice: () => void

  // Search & Navigation
  navbarSearchQuery: string
  onNavbarSearchChange: (q: string) => void
  onSearchSubmit: (q: string) => void
  onNavigateHome: (hashOrAnchor?: string) => void
  onNavigateToAdmin: () => void
  onNavigateToSeller: () => void
  onOpenSellerModal: () => void
  onNavigateWishlist: () => void
  onNavigateDeals?: () => void
  onSelectProduct: (product: PublicProduct) => void
  onNavigateProduct?: (productId: number) => void
  onSelectCategory: (category: StorefrontCategory) => void
  onViewProfile?: () => void
  onOpenSettings?: () => void
  onLogout: () => void

  // Catalog preview for live search dropdown
  products: PublicProduct[]
  categories: StorefrontCategory[]
  isLoadingProducts: boolean
  productsError: string | null

  // Modals state & controls
  isCartDrawerOpen: boolean
  setIsCartDrawerOpen: (open: boolean) => void
  isCheckoutModalOpen: boolean
  setIsCheckoutModalOpen: (open: boolean) => void
  isOrdersModalOpen: boolean
  setIsOrdersModalOpen: (open: boolean) => void
  isAddressModalOpen: boolean
  setIsAddressModalOpen: (open: boolean) => void
  isProfileModalOpen?: boolean
  setIsProfileModalOpen?: (open: boolean) => void
  isSettingsModalOpen?: boolean
  setIsSettingsModalOpen?: (open: boolean) => void
  onUpdateUser?: (user: AuthUser) => void
  onNotice?: (notice: { type: 'success' | 'error'; message: string }) => void
  isContactSupportModalOpen: boolean
  setIsContactSupportModalOpen: (open: boolean) => void
  isAuthModalOpen: boolean
  setIsAuthModalOpen: (open: boolean) => void
  isSellerAuthModalOpen: boolean
  setIsSellerAuthModalOpen: (open: boolean) => void
  directBuyItem: DirectBuyItem | null
  setDirectBuyItem: (item: DirectBuyItem | null) => void

  onAuthSuccess: (user: AuthUser, welcomeMessage?: string) => void
  onAddToCartNotice?: (message: string) => void

  children: React.ReactNode
}

export function StorefrontLayout({
  currentUser,
  isAuthChecking,
  profileNotice,
  onCloseProfileNotice,
  navbarSearchQuery,
  onNavbarSearchChange,
  onSearchSubmit,
  onNavigateHome,
  onNavigateToAdmin,
  onNavigateToSeller,
  onOpenSellerModal,
  onNavigateWishlist,
  onNavigateDeals,
  onSelectProduct,
  onNavigateProduct,
  onSelectCategory,
  onViewProfile,
  onOpenSettings,
  onLogout,
  products,
  categories,
  isLoadingProducts,
  productsError,
  isCartDrawerOpen,
  setIsCartDrawerOpen,
  isCheckoutModalOpen,
  setIsCheckoutModalOpen,
  isOrdersModalOpen,
  setIsOrdersModalOpen,
  isAddressModalOpen,
  setIsAddressModalOpen,
  isProfileModalOpen,
  setIsProfileModalOpen,
  isSettingsModalOpen,
  setIsSettingsModalOpen,
  onUpdateUser,
  onNotice,
  isContactSupportModalOpen,
  setIsContactSupportModalOpen,
  isAuthModalOpen,
  setIsAuthModalOpen,
  isSellerAuthModalOpen,
  setIsSellerAuthModalOpen,
  directBuyItem,
  setDirectBuyItem,
  onAuthSuccess,
  onAddToCartNotice,
  children,
}: StorefrontLayoutProps) {
  const openAuth = () => setIsAuthModalOpen(true)

  return (
    <>
      {/* 1. Storefront Navigation Bar */}
      <Navbar
        currentUser={currentUser}
        isAuthChecking={isAuthChecking}
        onOpenAuthModal={openAuth}
        onViewProfile={onViewProfile || (() => {})}
        onLogout={onLogout}
        onOpenSellerModal={onOpenSellerModal}
        onNavigateToAdmin={onNavigateToAdmin}
        onNavigateToSeller={onNavigateToSeller}
        onNavigateWishlist={onNavigateWishlist}
        onNavigateDeals={onNavigateDeals}
        searchQuery={navbarSearchQuery}
        onSearchChange={onNavbarSearchChange}
        onSearchSubmit={onSearchSubmit}
        onNavigateHome={onNavigateHome}
        products={products}
        isLoadingProducts={isLoadingProducts}
        productsError={productsError}
        onSelectProduct={onSelectProduct}
        onOpenCart={() => setIsCartDrawerOpen(true)}
        onOpenOrders={() => {
          if (!currentUser) openAuth()
          else setIsOrdersModalOpen(true)
        }}
        onOpenAddresses={() => {
          if (!currentUser) openAuth()
          else setIsAddressModalOpen(true)
        }}
        onOpenSettings={onOpenSettings || (() => {
          if (!currentUser) openAuth()
          else setIsSettingsModalOpen?.(true)
        })}
      />

      {/* 2. Main Page Content */}
      {children}

      {/* 3. Comprehensive Editorial Footer */}
      <Footer
        categories={categories}
        onSelectCategory={onSelectCategory}
        onOpenContactSupport={() => setIsContactSupportModalOpen(true)}
        onBecomeSeller={onOpenSellerModal}
        onNavigateHome={onNavigateHome}
      />

      {/* 4. Feedback Notice Toast */}
      <ProfileNotice notice={profileNotice} onClose={onCloseProfileNotice} />

      {/* 5. Modals & Drawers */}
      <AuthModal
        isOpen={isAuthModalOpen}
        onClose={() => setIsAuthModalOpen(false)}
        onSuccess={onAuthSuccess}
      />

      <SellerAuthModal
        isOpen={isSellerAuthModalOpen}
        onClose={() => setIsSellerAuthModalOpen(false)}
        onSuccess={(user, msg) => {
          setIsSellerAuthModalOpen(false)
          onAuthSuccess(user, msg)
        }}
      />

      <ContactSupportModal
        key={isContactSupportModalOpen ? 'contact-modal-open' : 'contact-modal-closed'}
        isOpen={isContactSupportModalOpen}
        onClose={() => setIsContactSupportModalOpen(false)}
        currentUser={currentUser}
      />

      <CartDrawer
        isOpen={isCartDrawerOpen}
        onClose={() => setIsCartDrawerOpen(false)}
        onOpenCheckout={() => {
          setDirectBuyItem(null)
          setIsCheckoutModalOpen(true)
        }}
        onNavigateHome={() => onNavigateHome('#products')}
        onSelectProduct={onSelectProduct}
      />

      <CheckoutModal
        isOpen={isCheckoutModalOpen}
        onClose={() => {
          setIsCheckoutModalOpen(false)
          setDirectBuyItem(null)
        }}
        directBuyItem={directBuyItem}
        currentUser={currentUser}
        onOpenAuthModal={openAuth}
        onOpenOrders={() => setIsOrdersModalOpen(true)}
      />

      <BuyerOrdersModal
        isOpen={isOrdersModalOpen}
        onClose={() => setIsOrdersModalOpen(false)}
        currentUser={currentUser}
        onOpenAuthModal={openAuth}
        onNavigateProduct={(productId) => {
          setIsOrdersModalOpen(false)
          if (onNavigateProduct) {
            onNavigateProduct(productId)
          } else {
            const p = products.find((prod) => prod.id === productId)
            if (p) onSelectProduct(p)
          }
        }}
        onAddToCartNotice={onAddToCartNotice}
      />

      <AddressManagementModal
        isOpen={isAddressModalOpen}
        onClose={() => setIsAddressModalOpen(false)}
      />

      <UserProfileModal
        isOpen={Boolean(isProfileModalOpen)}
        onClose={() => setIsProfileModalOpen?.(false)}
        currentUser={currentUser}
        onUpdateUser={onUpdateUser || (() => {})}
        onNavigateToSeller={onNavigateToSeller}
        onNavigateToAdmin={onNavigateToAdmin}
      />

      <UserSettingsModal
        isOpen={Boolean(isSettingsModalOpen)}
        onClose={() => setIsSettingsModalOpen?.(false)}
        currentUser={currentUser}
        onLogout={onLogout}
        onNotice={onNotice}
      />

      <CompareTray onNavigateProduct={onNavigateProduct} />
    </>
  )
}
