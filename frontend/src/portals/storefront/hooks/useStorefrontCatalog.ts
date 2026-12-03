import { useState, useCallback, useRef, useMemo } from 'react'
import type { PublicProduct, StorefrontCategory } from '../types/product'
import {
  fetchPublicProductsResponse,
  deriveStorefrontCategories,
} from '../services/productService'

export const STOREFRONT_PAGE_SIZE = 12

export function useStorefrontCatalog() {
  const [storefrontProducts, setStorefrontProducts] = useState<PublicProduct[]>([])
  const [totalStorefrontProducts, setTotalStorefrontProducts] = useState<number>(0)
  const [storefrontPage, setStorefrontPage] = useState<number>(1)
  const [isLoadingProducts, setIsLoadingProducts] = useState<boolean>(true)
  const [isLoadingMoreProducts, setIsLoadingMoreProducts] = useState<boolean>(false)
  const [productsError, setProductsError] = useState<string | null>(null)
  const [selectedCategoryId, setSelectedCategoryId] = useState<number | 'ALL'>('ALL')
  const [serverCategories, setServerCategories] = useState<StorefrontCategory[]>([])

  const storefrontCacheRef = useRef<Map<number | 'ALL', { products: PublicProduct[]; total: number; page: number }>>(new Map())

  const categories = useMemo<StorefrontCategory[]>(
    () => deriveStorefrontCategories(storefrontProducts, serverCategories),
    [storefrontProducts, serverCategories]
  )

  const heroProduct = useMemo<PublicProduct | undefined>(
    () => storefrontProducts.find((p) => Boolean(p.image_url?.trim())) || storefrontProducts[0],
    [storefrontProducts]
  )

  const totalCatalogCount = useMemo(() => {
    const sum = categories.reduce((acc, c) => acc + (c.product_count || 0), 0)
    return sum > 0 ? sum : totalStorefrontProducts
  }, [categories, totalStorefrontProducts])

  const activeCategory = useMemo<StorefrontCategory | null>(() => {
    if (selectedCategoryId === 'ALL') return null
    return categories.find((c) => c.id === selectedCategoryId) || null
  }, [categories, selectedCategoryId])

  const loadCategoryProducts = useCallback(
    async (catId: number | 'ALL', page: number, isLoadMore = false, signal?: AbortSignal) => {
      if (isLoadMore) {
        setIsLoadingMoreProducts(true)
      } else {
        setIsLoadingProducts(true)
        setProductsError(null)
      }

      try {
        const res = await fetchPublicProductsResponse(
          {
            categoryId: catId === 'ALL' ? undefined : catId,
            limit: STOREFRONT_PAGE_SIZE,
            page,
          },
          signal
        )

        setStorefrontProducts((prev) => {
          const updated = isLoadMore ? [...prev, ...res.products] : res.products
          storefrontCacheRef.current.set(catId, {
            products: updated,
            total: res.total,
            page,
          })
          return updated
        })
        setTotalStorefrontProducts(res.total)
        setStorefrontPage(page)
      } catch (err) {
        if (err instanceof Error && err.name === 'AbortError') return
        if (!isLoadMore) {
          setProductsError(err instanceof Error ? err.message : 'Unable to load products. Please check your connection.')
        } else {
          console.error('Failed to load more products:', err)
        }
      } finally {
        setIsLoadingProducts(false)
        setIsLoadingMoreProducts(false)
      }
    },
    []
  )

  const handleFilterCategory = useCallback(
    (categoryId: number | 'ALL') => {
      setSelectedCategoryId(categoryId)
      const cached = storefrontCacheRef.current.get(categoryId)
      if (cached && cached.products.length > 0) {
        setStorefrontProducts(cached.products)
        setTotalStorefrontProducts(cached.total)
        setStorefrontPage(cached.page)
        setIsLoadingProducts(false)
        setProductsError(null)
      } else {
        void loadCategoryProducts(categoryId, 1, false)
      }
    },
    [loadCategoryProducts]
  )

  const handleLoadMore = useCallback(() => {
    if (isLoadingProducts || isLoadingMoreProducts) return
    if (storefrontProducts.length >= totalStorefrontProducts) return
    const nextPage = storefrontPage + 1
    void loadCategoryProducts(selectedCategoryId, nextPage, true)
  }, [isLoadingProducts, isLoadingMoreProducts, storefrontProducts.length, totalStorefrontProducts, storefrontPage, loadCategoryProducts, selectedCategoryId])

  return {
    storefrontProducts,
    setStorefrontProducts,
    totalStorefrontProducts,
    setTotalStorefrontProducts,
    storefrontPage,
    isLoadingProducts,
    setIsLoadingProducts,
    isLoadingMoreProducts,
    productsError,
    setProductsError,
    selectedCategoryId,
    setSelectedCategoryId,
    serverCategories,
    setServerCategories,
    categories,
    heroProduct,
    totalCatalogCount,
    activeCategory,
    loadCategoryProducts,
    handleFilterCategory,
    handleLoadMore,
  }
}

