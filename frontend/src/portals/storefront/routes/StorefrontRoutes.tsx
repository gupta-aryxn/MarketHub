import { Suspense, lazy } from 'react'
import type { AuthUser } from '../../../shared/types/auth'
import type { PublicProduct, StorefrontCategory } from '../types/product'
import type { DirectBuyItem } from '../types/order'
import type { HomepageSection } from '../types/homepage'
import { RouteLoadingFallback } from '../../../shared/components/RouteLoadingFallback'
import { HeroSection } from '../components/home/HeroSection'
import { CategoryShowcase } from '../components/home/CategoryShowcase'
import { TrendingSection } from '../components/home/TrendingSection'
import { DealsSection } from '../components/home/DealsSection'
import { FeaturedProductsSection } from '../components/home/FeaturedProductsSection'
import { NewArrivalsSection } from '../components/home/NewArrivalsSection'
import { PopularPicksSection } from '../components/home/PopularPicksSection'
import { NewsletterSection } from '../components/home/NewsletterSection'

const SearchResultsPage = lazy(() =>
  import('../components/catalog/SearchResultsPage').then((m) => ({ default: m.SearchResultsPage }))
)
const CategoryPage = lazy(() =>
  import('../components/catalog/CategoryPage').then((m) => ({ default: m.CategoryPage }))
)
const ProductDetailPage = lazy(() =>
  import('../components/catalog/ProductDetailPage').then((m) => ({ default: m.ProductDetailPage }))
)
const SellerStorePage = lazy(() =>
  import('../components/catalog/SellerStorePage').then((m) => ({ default: m.SellerStorePage }))
)
const WishlistPage = lazy(() =>
  import('../components/catalog/WishlistPage').then((m) => ({ default: m.WishlistPage }))
)
const DealsPage = lazy(() =>
  import('../components/catalog/DealsPage').then((m) => ({ default: m.DealsPage }))
)

export interface StorefrontRoutesProps {
  currentPath: string
  currentUser: AuthUser | null
  activeSearchQuery: string
  categories: StorefrontCategory[]
  activeCategorySlug: string | null
  activeCategoryObject: StorefrontCategory | null
  activeProductId: number | null
  isProductRoute: boolean
  activeStoreIdentifier: number | string | null
  storefrontProducts: PublicProduct[]
  totalStorefrontProducts: number
  totalCatalogCount: number
  selectedCategoryId: number | 'ALL'
  isLoadingProducts: boolean
  isLoadingMoreProducts: boolean
  productsError: string | null
  heroProduct?: PublicProduct
  activeCategory: StorefrontCategory | null
  homepageSections: HomepageSection[]

  // Action handlers
  onSelectProduct: (product: PublicProduct) => void
  onNavigateHome: (hash?: string) => void
  onNavigateDeals?: () => void
  onOpenAuthModal: () => void
  onClearSearch: () => void
  onSearchSubmit: (q: string) => void
  onSelectCategory: (category: StorefrontCategory) => void
  onOpenCheckout: (item?: DirectBuyItem) => void
  onNavigateToStore: (sellerId: number | string) => void
  onFilterCategory: (categoryId: number | 'ALL') => void
  onLoadMore: () => void
  onRetryProducts: () => void
  onAddToCart: (product: PublicProduct, message: string) => void
}

export function StorefrontRoutes({
  currentPath,
  currentUser,
  activeSearchQuery,
  categories,
  activeCategorySlug,
  activeCategoryObject,
  activeProductId,
  isProductRoute,
  activeStoreIdentifier,
  storefrontProducts,
  totalStorefrontProducts,
  totalCatalogCount,
  selectedCategoryId,
  isLoadingProducts,
  isLoadingMoreProducts,
  productsError,
  heroProduct,
  activeCategory,
  homepageSections,
  onSelectProduct,
  onNavigateHome,
  onNavigateDeals,
  onOpenAuthModal,
  onClearSearch,
  onSearchSubmit,
  onSelectCategory,
  onOpenCheckout,
  onNavigateToStore,
  onFilterCategory,
  onLoadMore,
  onRetryProducts,
  onAddToCart,
}: StorefrontRoutesProps) {
  return (
    <Suspense fallback={<RouteLoadingFallback />}>
      {currentPath === '/wishlist' ? (
        <WishlistPage
          onSelectProduct={onSelectProduct}
          onNavigateHome={onNavigateHome}
          onOpenAuthModal={onOpenAuthModal}
          currentUser={currentUser}
        />
      ) : currentPath === '/deals' ? (
        <DealsPage
          onSelectProduct={onSelectProduct}
          onAddToCart={onAddToCart}
          onNavigateHome={onNavigateHome}
        />
      ) : currentPath === '/search' ? (
        <SearchResultsPage
          query={activeSearchQuery}
          categories={categories}
          onClearSearch={onClearSearch}
          onSelectProduct={onSelectProduct}
          onSearchSubmit={onSearchSubmit}
        />
      ) : activeCategorySlug ? (
        <CategoryPage
          categorySlug={activeCategorySlug}
          category={activeCategoryObject}
          allCategories={categories}
          onNavigateHome={onNavigateHome}
          onSelectCategory={onSelectCategory}
          onSelectProduct={onSelectProduct}
        />
      ) : activeStoreIdentifier ? (
        <SellerStorePage
          sellerId={activeStoreIdentifier}
          onSelectProduct={onSelectProduct}
          onNavigateHome={() => onNavigateHome()}
        />
      ) : isProductRoute ? (
        <ProductDetailPage
          key={activeProductId ?? 'invalid-product'}
          productId={activeProductId ?? NaN}
          initialProduct={storefrontProducts.find((p) => p.id === activeProductId) || null}
          allProducts={storefrontProducts}
          categories={categories}
          currentUser={currentUser}
          onNavigateHome={onNavigateHome}
          onSelectCategory={onSelectCategory}
          onSelectProduct={onSelectProduct}
          onOpenCheckout={onOpenCheckout}
          onNavigateToStore={onNavigateToStore}
        />
      ) : (
        <main className="storefront-main">
          {/* 1. Hero Campaign Section */}
          <HeroSection
            categories={categories}
            heroProduct={heroProduct}
            onSelectCategory={onSelectCategory}
            onNavigateSection={onNavigateHome}
          />

          {/* Dynamic Admin-Controlled Homepage Sections */}
          {homepageSections.map((sec) => {
            if (!sec.is_enabled) return null

            switch (sec.section_key) {
              case 'categories': {
                const catsToUse = sec.categories && sec.categories.length > 0 ? sec.categories : categories
                return (
                  <CategoryShowcase
                    key={sec.section_key}
                    categories={catsToUse}
                    products={storefrontProducts}
                    onSelectCategory={onSelectCategory}
                    title={sec.title}
                    subtitle={sec.subtitle || undefined}
                  />
                )
              }
              case 'trending': {
                const prodsToUse = sec.products && sec.products.length > 0 ? sec.products : storefrontProducts
                return (
                  <TrendingSection
                    key={sec.section_key}
                    products={prodsToUse}
                    onSelectProduct={onSelectProduct}
                    onAddToCart={onAddToCart}
                    onViewAll={() => {}}
                    title={sec.title}
                    subtitle={sec.subtitle || undefined}
                  />
                )
              }
              case 'deals': {
                const prodsToUse = sec.products && sec.products.length > 0 ? sec.products : storefrontProducts
                return (
                  <DealsSection
                    key={sec.section_key}
                    products={prodsToUse}
                    onSelectProduct={onSelectProduct}
                    onAddToCart={onAddToCart}
                    title={sec.title}
                    subtitle={sec.subtitle || undefined}
                    onNavigateDeals={onNavigateDeals}
                  />
                )
              }
              case 'featured': {
                const hasRankedFeatured = Boolean(sec.products && sec.products.length > 0)
                const baseFeatured = hasRankedFeatured ? sec.products : storefrontProducts
                const prodsToUse =
                  selectedCategoryId === 'ALL'
                    ? baseFeatured
                    : baseFeatured.filter(
                        (p) =>
                          p.category_id === selectedCategoryId ||
                          Number(p.category_id) === Number(selectedCategoryId)
                      )
                return (
                  <FeaturedProductsSection
                    key={sec.section_key}
                    products={prodsToUse}
                    categories={categories}
                    selectedCategoryId={selectedCategoryId}
                    totalMatchingCount={hasRankedFeatured ? prodsToUse.length : totalStorefrontProducts}
                    totalCatalogCount={totalCatalogCount}
                    isLoading={hasRankedFeatured ? false : isLoadingProducts}
                    isLoadingMore={hasRankedFeatured ? false : isLoadingMoreProducts}
                    hasMore={hasRankedFeatured ? false : storefrontProducts.length < totalStorefrontProducts}
                    error={hasRankedFeatured ? null : productsError}
                    activeCategory={activeCategory}
                    onFilterCategory={onFilterCategory}
                    onLoadMore={onLoadMore}
                    onSelectProduct={onSelectProduct}
                    onSelectCategory={onSelectCategory}
                    onRetry={onRetryProducts}
                    onAddToCart={onAddToCart}
                    title={sec.title}
                    subtitle={sec.subtitle || undefined}
                  />
                )
              }
              case 'new_arrivals': {
                const prodsToUse = sec.products && sec.products.length > 0 ? sec.products : storefrontProducts
                return (
                  <NewArrivalsSection
                    key={sec.section_key}
                    products={prodsToUse}
                    onSelectProduct={onSelectProduct}
                    onAddToCart={onAddToCart}
                    title={sec.title}
                    subtitle={sec.subtitle || undefined}
                  />
                )
              }
              case 'popular': {
                const prodsToUse = sec.products && sec.products.length > 0 ? sec.products : []
                return (
                  <PopularPicksSection
                    key={sec.section_key}
                    products={prodsToUse}
                    onSelectProduct={onSelectProduct}
                    onAddToCart={onAddToCart}
                    title={sec.title}
                    subtitle={sec.subtitle || undefined}
                  />
                )
              }
              default:
                return null
            }
          })}

          {/* 10. Newsletter */}
          <NewsletterSection />
        </main>
      )}
    </Suspense>
  )
}
