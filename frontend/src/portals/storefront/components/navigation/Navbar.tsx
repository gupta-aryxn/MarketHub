import { useState, useEffect, useRef } from 'react'
import type { AuthUser } from '../../../../shared/types/auth'
import type { PublicProduct } from '../../types/product'
import { resolveProductImageUrl, searchProducts } from '../../services/productService'
import { cartService } from '../../services/cartService'
import { wishlistService } from '../../services/wishlistService'
import { formatPrice } from '../../../../shared/utils/currency'
import { ThemeToggle } from '../../../../shared/components/ThemeToggle'
import '../../../../styles/components/Navbar.css'

interface NavbarProps {
  currentUser: AuthUser | null
  isAuthChecking?: boolean
  onOpenAuthModal: () => void
  onViewProfile: () => void
  onLogout: () => void
  onOpenSellerModal: () => void
  onNavigateToAdmin?: () => void
  onNavigateToSeller?: () => void
  searchQuery?: string
  onSearchChange?: (query: string) => void
  onSearchSubmit?: (query: string) => void
  onNavigateHome?: (hash?: string) => void
  products?: PublicProduct[]
  isLoadingProducts?: boolean
  productsError?: string | null
  onSelectProduct?: (product: PublicProduct) => void
  onOpenCart?: () => void
  onOpenOrders?: () => void
  onOpenAddresses?: () => void
  onNavigateWishlist?: () => void
  onNavigateDeals?: () => void
  onOpenSettings?: () => void
}

export function Navbar({
  currentUser,
  isAuthChecking = false,
  onOpenAuthModal,
  onViewProfile,
  onLogout,
  onOpenSellerModal,
  onNavigateToAdmin,
  onNavigateToSeller,
  searchQuery = '',
  onSearchChange,
  onSearchSubmit,
  onNavigateHome,
  onSelectProduct,
  onOpenCart,
  onOpenOrders,
  onOpenAddresses,
  onNavigateWishlist,
  onOpenSettings,
}: NavbarProps) {
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false)
  const [isProfileOpen, setIsProfileOpen] = useState(false)
  const [isSearchDropdownOpen, setIsSearchDropdownOpen] = useState(false)
  const [cartCount, setCartCount] = useState<number>(() => cartService.getCartCount())
  const [wishlistCount, setWishlistCount] = useState<number>(() => wishlistService.getWishlistCount())
  const profileDropdownRef = useRef<HTMLDivElement>(null)
  const searchContainerRef = useRef<HTMLDivElement>(null)
  const searchInputRef = useRef<HTMLInputElement>(null)
  const headerRef = useRef<HTMLElement>(null)

  // Listen to live cart updates
  useEffect(() => {
    const handleCartUpdate = (e: CustomEvent<{ count: number }>) => {
      setCartCount(e.detail.count)
    }
    window.addEventListener('markethub:cart-updated', handleCartUpdate as EventListener)
    return () => {
      window.removeEventListener('markethub:cart-updated', handleCartUpdate as EventListener)
    }
  }, [])

  // Listen to live wishlist updates
  useEffect(() => {
    const handleWishlistUpdate = (e: CustomEvent<{ count: number }>) => {
      setWishlistCount(e.detail.count)
    }
    window.addEventListener('markethub:wishlist-updated', handleWishlistUpdate as EventListener)
    return () => {
      window.removeEventListener('markethub:wishlist-updated', handleWishlistUpdate as EventListener)
    }
  }, [])

  // The "Become a Seller / Sign Up" CTA is strictly for guest/unauthenticated visitors.
  // Hide it immediately when logged in across all roles (BUYER, SELLER, ADMIN),
  // and prevent flickering on page refresh while token validation is in progress.
  const showBecomeSeller = !isAuthChecking && !currentUser

  // Close menus when clicking outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Node
      if (headerRef.current && !headerRef.current.contains(target)) {
        setIsMobileMenuOpen(false)
        setIsProfileOpen(false)
        setIsSearchDropdownOpen(false)
      } else {
        if (
          profileDropdownRef.current &&
          !profileDropdownRef.current.contains(target)
        ) {
          setIsProfileOpen(false)
        }
        if (
          searchContainerRef.current &&
          !searchContainerRef.current.contains(target)
        ) {
          setIsSearchDropdownOpen(false)
        }
      }
    }

    if (isProfileOpen || isMobileMenuOpen || isSearchDropdownOpen) {
      document.addEventListener('mousedown', handleClickOutside)
    }
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [isProfileOpen, isMobileMenuOpen, isSearchDropdownOpen])

  // Close menus and dropdowns when pressing Escape
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsMobileMenuOpen(false)
        setIsProfileOpen(false)
        setIsSearchDropdownOpen(false)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [])

  // Auto-close mobile drawer when window widens past tablet breakpoint (768px)
  useEffect(() => {
    const handleResize = () => {
      if (window.innerWidth > 768) {
        setIsMobileMenuOpen(false)
      }
    }
    window.addEventListener('resize', handleResize)
    return () => window.removeEventListener('resize', handleResize)
  }, [])

  const closeMenus = () => {
    setIsMobileMenuOpen(false)
    setIsProfileOpen(false)
    setIsSearchDropdownOpen(false)
  }

  // Live backend-powered suggestions (debounced 280ms with request cancellation)
  const [suggestions, setSuggestions] = useState<PublicProduct[]>([])
  const [totalMatchesCount, setTotalMatchesCount] = useState<number>(0)
  const [isLoadingSuggestions, setIsLoadingSuggestions] = useState<boolean>(false)
  const [suggestionsError, setSuggestionsError] = useState<string | null>(null)

  useEffect(() => {
    const trimmed = searchQuery.trim()
    if (!trimmed) {
      return
    }

    const controller = new AbortController()
    const timer = setTimeout(() => {
      setIsLoadingSuggestions(true)
      setSuggestionsError(null)

      searchProducts({ q: trimmed, limit: 6, suggest: true }, controller.signal)
        .then((res) => {
          setSuggestions(res.products || [])
          setTotalMatchesCount(res.total || 0)
          setIsLoadingSuggestions(false)
        })
        .catch((err: unknown) => {
          if (err instanceof Error && err.name === 'AbortError') return
          setSuggestions([])
          setTotalMatchesCount(0)
          setSuggestionsError(
            err instanceof Error ? err.message : 'Error fetching suggestions'
          )
          setIsLoadingSuggestions(false)
        })
    }, 280)

    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [searchQuery])

  const displayedSuggestions = searchQuery.trim() ? suggestions : []

  // Highlights matched substring within text
  const highlightMatch = (text: string, query: string) => {
    const trimmed = query.trim()
    if (!trimmed) return text
    const escaped = trimmed.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    const regex = new RegExp(`(${escaped})`, 'gi')
    const parts = text.split(regex)

    return parts.map((part, index) =>
      regex.test(part) ? (
        <mark key={index} className="navbar-search-highlight">
          {part}
        </mark>
      ) : (
        part
      )
    )
  }

  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = e.target.value
    onSearchChange?.(val)
    if (val.trim().length > 0) {
      setIsSearchDropdownOpen(true)
    } else {
      setIsSearchDropdownOpen(false)
      setSuggestions([])
      setTotalMatchesCount(0)
    }
  }

  const handleClear = () => {
    onSearchChange?.('')
    setSuggestions([])
    setTotalMatchesCount(0)
    setIsSearchDropdownOpen(false)
    searchInputRef.current?.focus()
  }

  const handleSelectResult = (product: PublicProduct) => {
    setIsSearchDropdownOpen(false)
    onSearchChange?.(product.name)
    if (onSelectProduct) {
      onSelectProduct(product)
    } else if (onSearchSubmit) {
      onSearchSubmit(product.name)
    }
  }

  return (
    <header className="navbar" ref={headerRef}>
      <div className="container navbar-inner">
        {/* 1. Left: Brand Logo & Desktop Navigation Links */}
        <div className="navbar-left">
          <a
            href="#home"
            className="logo"
            onClick={(e) => {
              if (onNavigateHome) {
                e.preventDefault()
                onNavigateHome('#home')
              }
              closeMenus()
            }}
            aria-label="MarketHub Home"
          >
            <span className="logo-text-main">Market</span>
            <span className="logo-badge">Hub</span>
          </a>

          <nav className="nav-menu desktop-nav" aria-label="Main Navigation">
            <ul className="nav-links">
              <li>
                <a
                  href="#home"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#home')
                    }
                  }}
                >
                  Home
                </a>
              </li>
              <li>
                <a
                  href="#categories"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#categories')
                    }
                  }}
                >
                  Categories
                </a>
              </li>
              <li>
                <a
                  href="#trending"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#trending')
                    }
                  }}
                >
                  Trending
                </a>
              </li>
              <li>
                <a
                  href="#deals"
                  className="nav-link-deals"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#deals')
                    }
                  }}
                >
                  ⚡ Deals
                </a>
              </li>
              <li>
                <a
                  href="#products"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#products')
                    }
                  }}
                >
                  Featured
                </a>
              </li>
              <li>
                <a
                  href="#arrivals"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#arrivals')
                    }
                  }}
                >
                  New In
                </a>
              </li>
            </ul>
          </nav>
        </div>

        {/* 2. Center: Product Search Bar with Live Dropdown */}
        <div className="navbar-search" ref={searchContainerRef}>
          <form
            className="navbar-search-form"
            role="search"
            onSubmit={(e) => {
              e.preventDefault()
              const trimmed = searchQuery.trim()
              if (!trimmed) {
                // Empty search must not trigger navigation
                return
              }
              setIsSearchDropdownOpen(false)
              if (onSearchSubmit) {
                onSearchSubmit(trimmed)
              }
            }}
          >
            <div className="navbar-search-wrapper">
              <button
                type="submit"
                className="navbar-search-btn"
                aria-label="Search products"
                title="Search products"
              >
                <svg
                  className="navbar-search-icon"
                  width="16"
                  height="16"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <circle cx="11" cy="11" r="8" />
                  <line x1="21" y1="21" x2="16.65" y2="16.65" />
                </svg>
              </button>
              <input
                ref={searchInputRef}
                type="text"
                className="navbar-search-input"
                placeholder="Search products..."
                value={searchQuery}
                onChange={handleInputChange}
                onFocus={() => {
                  if (searchQuery.trim().length > 0) {
                    setIsSearchDropdownOpen(true)
                  }
                }}
                aria-label="Search products"
                aria-expanded={isSearchDropdownOpen && searchQuery.trim().length > 0}
                aria-haspopup="listbox"
              />
              {searchQuery.length > 0 && (
                <button
                  type="button"
                  className="navbar-search-clear"
                  onClick={handleClear}
                  aria-label="Clear product search"
                  title="Clear search"
                >
                  <svg
                    width="13"
                    height="13"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <line x1="18" y1="6" x2="6" y2="18" />
                    <line x1="6" y1="6" x2="18" y2="18" />
                  </svg>
                </button>
              )}
            </div>
          </form>

          {/* Live Search Dropdown */}
          {isSearchDropdownOpen && searchQuery.trim().length > 0 && (
            <div className="navbar-search-dropdown" role="region" aria-label="Search results preview">
              {isLoadingSuggestions ? (
                <div className="navbar-search-status">
                  <span className="navbar-search-spinner" aria-hidden="true" />
                  <span>Searching products...</span>
                </div>
              ) : suggestionsError ? (
                <div className="navbar-search-status navbar-search-error">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                    <circle cx="12" cy="12" r="10" />
                    <line x1="12" y1="8" x2="12" y2="12" />
                    <line x1="12" y1="16" x2="12.01" y2="16" />
                  </svg>
                  <span>{suggestionsError}</span>
                </div>
              ) : displayedSuggestions.length === 0 ? (
                <div className="navbar-search-no-results">
                  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" style={{ marginBottom: '0.5rem', opacity: 0.6 }}>
                    <circle cx="11" cy="11" r="8" />
                    <path d="m21 21-4.3-4.3" />
                  </svg>
                  <p className="navbar-search-no-results-title">No products found. Try another search.</p>
                </div>
              ) : (
                <>
                  <ul className="navbar-search-results" role="listbox" aria-label="Product search results">
                    {displayedSuggestions.map((product) => {
                      const resolvedImg = resolveProductImageUrl(product.image_url)
                      const categoryTag = product.category_name || product.category || null
                      const isOutOfStock = !product.is_in_stock || product.stock_quantity <= 0
                      return (
                        <li key={product.id} role="option">
                          <button
                            type="button"
                            className="navbar-search-item"
                            onClick={() => handleSelectResult(product)}
                          >
                            <div className="navbar-search-item-img-container">
                              {resolvedImg ? (
                                <img
                                  src={resolvedImg}
                                  alt={product.name}
                                  className="navbar-search-item-img"
                                  loading="lazy"
                                  onError={(e) => {
                                    const target = e.currentTarget
                                    target.onerror = null
                                    target.src =
                                      'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40"%3E%3Crect width="40" height="40" fill="%23222"%2F%3E%3Ctext x="50%25" y="50%25" dominant-baseline="middle" text-anchor="middle" font-size="18"%3E%F0%9F%93%A6%3C%2Ftext%3E%3C%2Fsvg%3E'
                                  }}
                                />
                              ) : (
                                <span className="navbar-search-item-fallback-icon">
                                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                                      <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
                                    </svg>
                                  </span>
                              )}
                            </div>
                            <div className="navbar-search-item-info">
                              <span className="navbar-search-item-name">
                                {highlightMatch(product.name, searchQuery)}
                              </span>
                              <span className="navbar-search-item-meta">
                                {categoryTag && (
                                  <span className="navbar-search-item-category">
                                    {highlightMatch(categoryTag, searchQuery)}
                                  </span>
                                )}
                                {product.store_name && (
                                  <span className="navbar-search-item-seller">
                                    by {highlightMatch(product.store_name, searchQuery)}
                                  </span>
                                )}
                                {typeof product.price === 'number' && (
                                  <span className="navbar-search-item-price">
                                    {formatPrice(product.price)}
                                  </span>
                                )}
                                {isOutOfStock && (
                                  <span className="navbar-search-item-badge-oos">Out of stock</span>
                                )}
                              </span>
                            </div>
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                  <div className="navbar-search-dropdown-footer">
                    <button
                      type="button"
                      className="navbar-search-view-all"
                      onClick={() => {
                        const trimmed = searchQuery.trim()
                        if (!trimmed) return
                        setIsSearchDropdownOpen(false)
                        if (onSearchSubmit) {
                          onSearchSubmit(trimmed)
                        }
                      }}
                    >
                      {totalMatchesCount > 6
                        ? `View all ${totalMatchesCount} results →`
                        : 'View all results →'}
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>

        {/* 3. Right: Become Seller, Portals, Theme Toggle, Profile, Mobile Hamburger */}
        <div className="navbar-right">
          {/* Become a Seller Action */}
          {showBecomeSeller && (
            <button
              type="button"
              className="btn-become-seller"
              onClick={onOpenSellerModal}
              title="Become a Seller / Sign Up"
              aria-label="Become a Seller / Sign Up"
            >
              <svg
                className="btn-become-seller-icon"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                <path d="M3 6h18" />
                <path d="M16 10a4 4 0 0 1-8 0" />
              </svg>
              <span className="btn-become-seller-text">Become a Seller / Sign Up</span>
            </button>
          )}

          {/* Seller Dashboard Portal Button */}
          {currentUser?.role === 'SELLER' && onNavigateToSeller && (
            <button
              type="button"
              className="btn-seller-portal"
              onClick={onNavigateToSeller}
              title="Open Seller Dashboard"
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                <path d="M3 6h18" />
                <path d="M16 10a4 4 0 0 1-8 0" />
              </svg>
              <span className="portal-btn-text">
                {currentUser?.role === 'SELLER' ? 'Seller Dashboard' : 'Applicant Portal'}
              </span>
            </button>
          )}

          {/* Admin Dashboard Portal Button */}
          {currentUser?.role === 'ADMIN' && onNavigateToAdmin && (
            <button
              type="button"
              className="btn-admin-portal"
              onClick={onNavigateToAdmin}
              title="Open Admin Dashboard"
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                <rect width="7" height="9" x="3" y="3" rx="1" />
                <rect width="7" height="5" x="14" y="3" rx="1" />
                <rect width="7" height="9" x="14" y="12" rx="1" />
                <rect width="7" height="5" x="3" y="16" rx="1" />
              </svg>
              <span className="portal-btn-text">Admin Dashboard</span>
            </button>
          )}

          {/* Wishlist Button with Live Badge */}
          {onNavigateWishlist && (
            <button
              type="button"
              className="btn-navbar-wishlist"
              onClick={onNavigateWishlist}
              title="Saved Wishlist"
              aria-label={`Saved wishlist with ${wishlistCount} items`}
              style={{
                position: 'relative',
                background: 'transparent',
                border: 'none',
                color: 'var(--text-primary, #F3F4F6)',
                padding: '0.45rem',
                borderRadius: '8px',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" />
              </svg>
              {wishlistCount > 0 && (
                <span
                  style={{
                    position: 'absolute',
                    top: '-2px',
                    right: '-2px',
                    background: '#C8F169',
                    color: '#0F141C',
                    fontSize: '0.72rem',
                    fontWeight: 800,
                    borderRadius: '9999px',
                    minWidth: '18px',
                    height: '18px',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    padding: '0 4px',
                  }}
                >
                  {wishlistCount > 99 ? '99+' : wishlistCount}
                </span>
              )}
            </button>
          )}

          {/* Shopping Bag Button with Live Badge */}
          <button
            type="button"
            className="btn-navbar-cart"
            onClick={onOpenCart}
            title="Shopping Bag"
            aria-label={`Shopping bag with ${cartCount} items`}
            style={{
              position: 'relative',
              background: 'transparent',
              border: 'none',
              color: 'var(--text-primary, #F3F4F6)',
              padding: '0.45rem',
              borderRadius: '8px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
              <path d="M3 6h18" />
              <path d="M16 10a4 4 0 0 1-8 0" />
            </svg>
            {cartCount > 0 && (
              <span
                style={{
                  position: 'absolute',
                  top: '-2px',
                  right: '-2px',
                  background: '#C8F169',
                  color: '#0F141C',
                  fontSize: '0.72rem',
                  fontWeight: 800,
                  borderRadius: '9999px',
                  minWidth: '18px',
                  height: '18px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  padding: '0 4px',
                }}
              >
                {cartCount > 99 ? '99+' : cartCount}
              </span>
            )}
          </button>

          {/* Global Theme Toggle */}
          <ThemeToggle />

          {/* Profile Dropdown Container */}
          <div className="profile-dropdown-container" ref={profileDropdownRef}>
            <button
              type="button"
              className={`profile-button ${isProfileOpen ? 'is-active' : ''} ${currentUser ? 'has-user' : ''}`}
              aria-label={currentUser ? `Profile for ${currentUser.name}` : 'User Profile'}
              aria-haspopup="true"
              aria-expanded={isProfileOpen}
              title={currentUser ? currentUser.name : 'Profile'}
              onClick={() => {
                setIsMobileMenuOpen(false)
                setIsProfileOpen((prev) => !prev)
              }}
            >
              {currentUser ? (
                <span className="profile-btn-initial">
                  {currentUser.name ? currentUser.name.charAt(0).toUpperCase() : 'U'}
                </span>
              ) : (
                <svg
                  className="profile-icon"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
                  <circle cx="12" cy="7" r="4" />
                </svg>
              )}
            </button>

            {/* Profile Dropdown Menu */}
            {isProfileOpen && (
              <div className="profile-dropdown-menu" role="menu" aria-label="Profile Options">
                {currentUser ? (
                  <>
                    <div className="profile-menu-header profile-menu-user-header">
                      <div className="profile-avatar-circle">
                        {currentUser.name ? currentUser.name.charAt(0).toUpperCase() : 'U'}
                      </div>
                      <div className="profile-user-details">
                        <p className="profile-user-name">{currentUser.name}</p>
                        <p className="profile-user-email">{currentUser.email}</p>
                      </div>
                    </div>

                    <div className="profile-menu-divider" />

                    <div className="profile-menu-items">
                      <button
                        type="button"
                        className="profile-menu-item"
                        role="menuitem"
                        onClick={() => {
                          setIsProfileOpen(false)
                          onViewProfile()
                        }}
                      >
                        <svg
                          className="profile-menu-item-icon"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="2"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          aria-hidden="true"
                        >
                          <path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" />
                          <circle cx="12" cy="7" r="4" />
                        </svg>
                        <span>My Profile</span>
                      </button>

                      <button
                        type="button"
                        className="profile-menu-item"
                        role="menuitem"
                        onClick={() => {
                          setIsProfileOpen(false)
                          onOpenOrders?.()
                        }}
                      >
                        <svg
                          className="profile-menu-item-icon"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="2"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          aria-hidden="true"
                        >
                          <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                          <path d="M3 6h18" />
                          <path d="M16 10a4 4 0 0 1-8 0" />
                        </svg>
                        <span>My Orders</span>
                      </button>

                      {onNavigateWishlist && (
                        <button
                          type="button"
                          className="profile-menu-item"
                          role="menuitem"
                          onClick={() => {
                            setIsProfileOpen(false)
                            onNavigateWishlist()
                          }}
                        >
                          <svg
                            className="profile-menu-item-icon"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" />
                          </svg>
                          <span>My Wishlist</span>
                        </button>
                      )}

                      <button
                        type="button"
                        className="profile-menu-item"
                        role="menuitem"
                        onClick={() => {
                          setIsProfileOpen(false)
                          onOpenAddresses?.()
                        }}
                      >
                        <svg
                          className="profile-menu-item-icon"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="2"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          aria-hidden="true"
                        >
                          <path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z" />
                          <circle cx="12" cy="10" r="3" />
                        </svg>
                        <span>Saved Addresses</span>
                      </button>

                      {currentUser.role === 'SELLER' && onNavigateToSeller && (
                        <button
                          type="button"
                          className="profile-menu-item"
                          style={{ color: 'var(--status-info-text, #0284C7)', fontWeight: 600 }}
                          role="menuitem"
                          onClick={() => {
                            setIsProfileOpen(false)
                            onNavigateToSeller()
                          }}
                        >
                          <svg
                            className="profile-menu-item-icon"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z" />
                            <path d="M3 6h18" />
                            <path d="M16 10a4 4 0 0 1-8 0" />
                          </svg>
                          <span>Seller Dashboard (/seller)</span>
                        </button>
                      )}

                      {currentUser.role === 'ADMIN' && onNavigateToAdmin && (
                        <button
                          type="button"
                          className="profile-menu-item"
                          style={{ color: 'var(--color-lime-text, #15803D)', fontWeight: 600 }}
                          role="menuitem"
                          onClick={() => {
                            setIsProfileOpen(false)
                            onNavigateToAdmin()
                          }}
                        >
                          <svg
                            className="profile-menu-item-icon"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <rect width="7" height="9" x="3" y="3" rx="1" />
                            <rect width="7" height="5" x="14" y="3" rx="1" />
                            <rect width="7" height="9" x="14" y="12" rx="1" />
                            <rect width="7" height="5" x="3" y="16" rx="1" />
                          </svg>
                          <span>Admin Dashboard (/admin)</span>
                        </button>
                      )}

                      <button
                        type="button"
                        className="profile-menu-item"
                        role="menuitem"
                        onClick={() => {
                          setIsProfileOpen(false)
                          onOpenSettings?.()
                        }}
                      >
                        <SettingsIcon />
                        <span>Settings</span>
                      </button>

                      <div className="profile-menu-divider" />

                      <button
                        type="button"
                        className="profile-menu-item profile-menu-item-logout"
                        role="menuitem"
                        onClick={() => {
                          setIsProfileOpen(false)
                          onLogout()
                        }}
                      >
                        <svg
                          className="profile-menu-item-icon"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="2"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          aria-hidden="true"
                        >
                          <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                          <polyline points="16 17 21 12 16 7" />
                          <line x1="21" y1="12" x2="9" y2="12" />
                        </svg>
                        <span>Logout</span>
                      </button>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="profile-menu-header">
                      <p className="profile-menu-greeting">Welcome to MarketHub</p>
                    </div>

                    <div className="profile-menu-divider" />

                    <div className="profile-menu-items">
                      <button
                        type="button"
                        className="profile-menu-item"
                        role="menuitem"
                        onClick={() => {
                          setIsProfileOpen(false)
                          onOpenAuthModal()
                        }}
                      >
                        <svg
                          className="profile-menu-item-icon"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="2"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          aria-hidden="true"
                        >
                          <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" />
                          <polyline points="10 17 15 12 10 7" />
                          <line x1="15" y1="12" x2="3" y2="12" />
                        </svg>
                        <span>Login / Sign Up</span>
                      </button>

                      <button
                        type="button"
                        className="profile-menu-item"
                        role="menuitem"
                        onClick={() => {
                          setIsProfileOpen(false)
                          onOpenSettings?.()
                        }}
                      >
                        <SettingsIcon />
                        <span>Settings</span>
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>

          {/* Accessible Hamburger Toggle Button (Mobile Only) */}
          <button
            type="button"
            className={`hamburger-button ${isMobileMenuOpen ? 'is-active' : ''}`}
            onClick={() => {
              setIsProfileOpen(false)
              setIsMobileMenuOpen((prev) => !prev)
            }}
            aria-expanded={isMobileMenuOpen}
            aria-controls="mobile-navigation"
            aria-label={isMobileMenuOpen ? 'Close Navigation Menu' : 'Open Navigation Menu'}
          >
            <svg
              className="hamburger-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              {isMobileMenuOpen ? (
                <>
                  <line x1="18" y1="6" x2="6" y2="18" />
                  <line x1="6" y1="6" x2="18" y2="18" />
                </>
              ) : (
                <>
                  <line x1="4" y1="7" x2="20" y2="7" />
                  <line x1="4" y1="12" x2="20" y2="12" />
                  <line x1="4" y1="17" x2="20" y2="17" />
                </>
              )}
            </svg>
          </button>
        </div>
      </div>

      {/* Mobile Navigation Drawer */}
      <div
        id="mobile-navigation"
        className={`mobile-nav-drawer ${isMobileMenuOpen ? 'is-open' : ''}`}
        aria-hidden={!isMobileMenuOpen}
      >
        <div className="container">
          <nav aria-label="Mobile Navigation">
            <ul className="mobile-nav-links">
              <li>
                <a
                  href="#home"
                  className="mobile-nav-link"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#home')
                    }
                    closeMenus()
                  }}
                >
                  Home
                </a>
              </li>
              <li>
                <a
                  href="#categories"
                  className="mobile-nav-link"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#categories')
                    }
                    closeMenus()
                  }}
                >
                  Categories
                </a>
              </li>
              <li>
                <a
                  href="#trending"
                  className="mobile-nav-link"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#trending')
                    }
                    closeMenus()
                  }}
                >
                  Trending
                </a>
              </li>
              <li>
                <a
                  href="#deals"
                  className="mobile-nav-link"
                  style={{ color: 'var(--color-coral)', fontWeight: 700 }}
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#deals')
                    }
                    closeMenus()
                  }}
                >
                  ⚡ Deals
                </a>
              </li>
              <li>
                <a
                  href="#products"
                  className="mobile-nav-link"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#products')
                    }
                    closeMenus()
                  }}
                >
                  Featured
                </a>
              </li>
              <li>
                <a
                  href="#arrivals"
                  className="mobile-nav-link"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#arrivals')
                    }
                    closeMenus()
                  }}
                >
                  New In
                </a>
              </li>
              <li>
                <a
                  href="#about"
                  className="mobile-nav-link"
                  onClick={(e) => {
                    if (onNavigateHome) {
                      e.preventDefault()
                      onNavigateHome('#about')
                    }
                    closeMenus()
                  }}
                >
                  About
                </a>
              </li>
              <li>
                <button
                  type="button"
                  className="mobile-nav-link"
                  style={{ textAlign: 'left', cursor: 'pointer', background: 'none', display: 'flex', alignItems: 'center', gap: '0.5rem' }}
                  onClick={() => {
                    closeMenus()
                    onOpenCart?.()
                  }}
                >
                  <span>Shopping Bag ({cartCount})</span>
                </button>
              </li>
              {onNavigateWishlist && (
                <li>
                  <button
                    type="button"
                    className="mobile-nav-link"
                    style={{ textAlign: 'left', cursor: 'pointer', background: 'none', display: 'flex', alignItems: 'center', gap: '0.5rem' }}
                    onClick={() => {
                      closeMenus()
                      onNavigateWishlist()
                    }}
                  >
                    <span>Saved Wishlist ({wishlistCount})</span>
                  </button>
                </li>
              )}
              {currentUser && (
                <>
                  <li>
                    <button
                      type="button"
                      className="mobile-nav-link"
                      style={{ textAlign: 'left', cursor: 'pointer', background: 'none' }}
                      onClick={() => {
                        closeMenus()
                        onOpenOrders?.()
                      }}
                    >
                      My Orders
                    </button>
                  </li>
                  <li>
                    <button
                      type="button"
                      className="mobile-nav-link"
                      style={{ textAlign: 'left', cursor: 'pointer', background: 'none' }}
                      onClick={() => {
                        closeMenus()
                        onOpenAddresses?.()
                      }}
                    >
                      Saved Addresses
                    </button>
                  </li>
                </>
              )}
              {currentUser?.role === 'SELLER' && onNavigateToSeller && (
                <li>
                  <button
                    type="button"
                    className="mobile-nav-link"
                    style={{ textAlign: 'left', cursor: 'pointer', color: 'var(--status-info-text, #0284C7)', fontWeight: 700, background: 'none' }}
                    onClick={() => {
                      closeMenus()
                      onNavigateToSeller()
                    }}
                  >
                    Seller Dashboard
                  </button>
                </li>
              )}
              {currentUser?.role === 'ADMIN' && onNavigateToAdmin && (
                <li>
                  <button
                    type="button"
                    className="mobile-nav-link"
                    style={{ textAlign: 'left', cursor: 'pointer', color: 'var(--color-lime-text, #15803D)', fontWeight: 700, background: 'none' }}
                    onClick={() => {
                      closeMenus()
                      onNavigateToAdmin()
                    }}
                  >
                    Admin Dashboard
                  </button>
                </li>
              )}
            </ul>
          </nav>
        </div>
      </div>
    </header>
  )
}

function SettingsIcon() {
  return (
    <svg
      className="profile-menu-item-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
    </svg>
  )
}
