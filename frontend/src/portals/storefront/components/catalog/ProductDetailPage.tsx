/**
 * MarketHub Premium Product Detail Page (PDP)
 * Reference: Myntra + Flipkart | Modern Editorial & GenZ Aesthetic
 *
 * Full-featured shopping experience:
 * - Breadcrumbs & quick navigation
 * - Multi-image gallery with zoom, full-screen lightbox, and mobile touch swipe
 * - High-contrast pricing hierarchy with MRP, savings callout, and discount %
 * - Real database-backed product variants & inventory validation
 * - Dynamic product specifications direct from merchant catalog
 * - Authentic seller / boutique trust profile, genuine ratings & other store listings
 * - Indian Pincode delivery serviceability & COD eligibility checker
 * - Database-backed return & warranty policy transparency
 * - Integrated Add to Bag, Buy Now & Wishlist interactions
 * - Customer ratings breakdown, star distribution, verified purchase badge
 * - Full customer review lifecycle (authenticated submit, edit, delete, helpful voting toggle)
 * - Centralized product inquiries & merchant Q&A
 * - Related category products & recently viewed history
 * - Mobile responsive sticky purchase bottom bar
 */

import { useState, useEffect, useMemo, useCallback, useRef } from 'react'
import type { PublicProduct, StorefrontCategory, ProductInquiry, AICompareResponse } from '../../types/product'
import type { AuthUser } from '../../../../shared/types/auth'
import type { DirectBuyItem } from '../../types/order'
import {
  fetchProductById,
  resolveProductImageUrl,
  checkProductDelivery,
  fetchProductInquiries,
  fetchSimilarProducts,
  fetchPickedForYouProducts,
  fetchProductAICompare,
  type PickedForYouResponse,
} from '../../services/productService'
import { cartService } from '../../services/cartService'
import { wishlistService } from '../../services/wishlistService'
import { compareService } from '../../services/compareService'
import { formatPrice } from '../../../../shared/utils/currency'
import { formatDate } from '../../../../shared/utils/date'
import { recentlyViewedService } from '../../services/recentlyViewedService'
import { telemetryService } from '../../services/telemetryService'
import { getToken } from '../../../../shared/services/authService'
import {
  fetchProductReviews,
  submitProductReview,
  updateProductReview,
  deleteProductReview,
  voteReviewHelpful,
  type ProductReviewsSummary,
} from '../../services/reviewService'
import { ProductCard } from './ProductCard'
import { ContactSupportModal } from '../../../../shared/components/ContactSupportModal'
import { ProductCompareModal } from '../pdp/ProductCompareModal'
import { AskProductAI } from '../pdp/AskProductAI'
import '../../../../styles/components/ProductDetailPage.css'

function formatSpecificationLabel(key: string) {
  return key
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function formatSpecificationValue(value: unknown): string | null {
  if (typeof value === 'string') return value.trim() || null
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : null
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (Array.isArray(value)) {
    const values = value
      .map(formatSpecificationValue)
      .filter((item): item is string => item !== null)
    return values.length ? values.join(', ') : null
  }
  if (value && typeof value === 'object') {
    const values = Object.entries(value)
      .map(([key, item]) => {
        const formatted = formatSpecificationValue(item)
        return formatted ? `${formatSpecificationLabel(key)}: ${formatted}` : null
      })
      .filter((item): item is string => item !== null)
    return values.length ? values.join('; ') : null
  }
  return null
}

function isSkuSpecification(key: string) {
  return /\bsku\b|stock\s*keeping\s*unit/i.test(key)
}

export interface ProductDetailPageProps {
  productId: number
  initialProduct?: PublicProduct | null
  allProducts: PublicProduct[]
  categories: StorefrontCategory[]
  currentUser?: AuthUser | null
  onNavigateHome: (hash?: string) => void
  onSelectCategory: (category: StorefrontCategory) => void
  onSelectProduct: (product: PublicProduct) => void
  onOpenCheckout?: (directBuyItem?: DirectBuyItem) => void
  onNavigateToStore?: (sellerId: number | string) => void
}

export function ProductDetailPage({
  productId,
  initialProduct,
  allProducts,
  categories,
  currentUser,
  onNavigateHome,
  onSelectCategory,
  onSelectProduct,
  onOpenCheckout,
  onNavigateToStore,
}: ProductDetailPageProps) {
  // 1. Core Product Data State
  const [product, setProduct] = useState<PublicProduct | null>(() => {
    if (initialProduct && initialProduct.id === productId) {
      return initialProduct
    }
    return null
  })
  const [isLoading, setIsLoading] = useState<boolean>(() => {
    return !(initialProduct && initialProduct.id === productId) && !isNaN(productId) && productId > 0
  })
  const [error, setError] = useState<string | null>(() => {
    if (isNaN(productId) || productId <= 0) {
      return 'Invalid product ID requested.'
    }
    return null
  })

  // 2. Real Database-Backed Variant Selection State (prefer in-stock discounted variant if deal active)
  const [selectedVariantId, setSelectedVariantId] = useState<number | null>(() => {
    if (initialProduct?.variants && initialProduct.variants.length > 0) {
      const discountedInStock = initialProduct.variants.find(
        (v) =>
          v.stock_quantity > 0 &&
          (v.attributes?.offer_price !== undefined ||
            (v.attributes?.original_price !== undefined && Number(v.attributes.original_price) > v.price))
      )
      const firstInStock =
        discountedInStock || initialProduct.variants.find((v) => v.stock_quantity > 0) || initialProduct.variants[0]
      return firstInStock.id
    }
    return null
  })
  const [quantity, setQuantity] = useState<number>(1)
  const [variantError, setVariantError] = useState<boolean>(false)
  const [isWishlisted, setIsWishlisted] = useState<boolean>(() => {
    return !isNaN(productId) ? wishlistService.isInWishlist(productId) : false
  })
  const [isInCompareTray, setIsInCompareTray] = useState<boolean>(() => {
    return !isNaN(productId) ? compareService.isInCompare(productId) : false
  })

  useEffect(() => {
    const syncCompare = () => {
      setIsInCompareTray(!isNaN(productId) ? compareService.isInCompare(productId) : false)
    }
    syncCompare()
    window.addEventListener('markethub:compare-updated', syncCompare)
    return () => window.removeEventListener('markethub:compare-updated', syncCompare)
  }, [productId])

  // 3. Multi-Image Gallery State
  const [activeImageIndex, setActiveImageIndex] = useState<number>(0)
  const [isLightboxOpen, setIsLightboxOpen] = useState<boolean>(false)
  const [imageError, setImageError] = useState<boolean>(false)

  // 4. Delivery Pincode & COD Serviceability State
  const [pincode, setPincode] = useState<string>('')
  const [isCheckingPincode, setIsCheckingPincode] = useState<boolean>(false)
  const [pincodeStatus, setPincodeStatus] = useState<{ checked: boolean; valid: boolean; message: string }>({
    checked: false,
    valid: false,
    message: '',
  })

  // 5. Toast Feedback State
  const [toastMessage, setToastMessage] = useState<string | null>(null)
  const toastTimeoutRef = useRef<number | null>(null)

  const showToast = useCallback((msg: string) => {
    if (toastTimeoutRef.current) {
      window.clearTimeout(toastTimeoutRef.current)
    }
    setToastMessage(msg)
    toastTimeoutRef.current = window.setTimeout(() => {
      setToastMessage(null)
    }, 4000)
  }, [])

  // 6. Ratings & Reviews State
  const [reviewsData, setReviewsData] = useState<ProductReviewsSummary>({
    product_id: productId,
    average_rating: 0,
    total_reviews: 0,
    rating_distribution: { '1': 0, '2': 0, '3': 0, '4': 0, '5': 0 },
    user_review: null,
    can_review: true,
    is_verified_purchaser: false,
    reviews: [],
  })
  const [isLoadingReviews, setIsLoadingReviews] = useState<boolean>(true)
  const [reviewsError, setReviewsError] = useState<string | null>(null)
  const [selectedStarFilter, setSelectedStarFilter] = useState<number | 'ALL'>('ALL')
  const reviewsRequestIdRef = useRef(0)
  const [reviewsForProductId, setReviewsForProductId] = useState(productId)
  if (reviewsForProductId !== productId) {
    setReviewsForProductId(productId)
    setReviewsData({
      product_id: productId,
      average_rating: 0,
      total_reviews: 0,
      rating_distribution: { '1': 0, '2': 0, '3': 0, '4': 0, '5': 0 },
      user_review: null,
      can_review: true,
      is_verified_purchaser: false,
      reviews: [],
    })
    setIsLoadingReviews(true)
    setReviewsError(null)
  }

  // Review Modal State (Handles both Create and Edit)
  const [isReviewModalOpen, setIsReviewModalOpen] = useState<boolean>(false)
  const [reviewModalMode, setReviewModalMode] = useState<'CREATE' | 'EDIT'>('CREATE')
  const [editingReviewId, setEditingReviewId] = useState<number | null>(null)
  const [reviewRating, setReviewRating] = useState<number>(5)
  const [reviewTitle, setReviewTitle] = useState<string>('')
  const [reviewComment, setReviewComment] = useState<string>('')
  const [isSubmittingReview, setIsSubmittingReview] = useState<boolean>(false)
  const [reviewFormError, setReviewFormError] = useState<string | null>(null)

  // 7. Customer Inquiries & Q&A State
  const [inquiries, setInquiries] = useState<ProductInquiry[]>([])
  const [isLoadingInquiries, setIsLoadingInquiries] = useState<boolean>(true)
  const [inquiriesError, setInquiriesError] = useState<string | null>(null)
  const inquiriesRequestIdRef = useRef(0)
  const [inquiriesForProductId, setInquiriesForProductId] = useState(productId)
  if (inquiriesForProductId !== productId) {
    setInquiriesForProductId(productId)
    setInquiries([])
    setIsLoadingInquiries(true)
    setInquiriesError(null)
  }
  const [isSupportModalOpen, setIsSupportModalOpen] = useState<boolean>(false)

  // 8. Size Guide Modal State
  const [isSizeGuideOpen, setIsSizeGuideOpen] = useState<boolean>(false)

  // Touch coordinates for mobile image swipe
  const touchStartXRef = useRef<number>(0)
  const touchEndXRef = useRef<number>(0)

  // Fetch or refresh product details
  useEffect(() => {
    if (isNaN(productId) || productId <= 0) {
      return
    }

    let isSubscribed = true

    fetchProductById(productId)
      .then((data) => {
        if (!isSubscribed) return
        setProduct(data)
        setIsLoading(false)
        recentlyViewedService.addRecentlyViewed(data)
        telemetryService.trackProductView(data.id, 'PDP')
        // Default select first available discounted variant (or first in-stock variant) if present
        if (data.variants && data.variants.length > 0) {
          const discountedInStock = data.variants.find(
            (v) =>
              v.stock_quantity > 0 &&
              (v.attributes?.offer_price !== undefined ||
                (v.attributes?.original_price !== undefined && Number(v.attributes.original_price) > v.price))
          )
          const firstInStock =
            discountedInStock || data.variants.find((v) => v.stock_quantity > 0) || data.variants[0]
          setSelectedVariantId(firstInStock.id)
        } else {
          setSelectedVariantId(null)
        }
      })
      .catch((err) => {
        if (!isSubscribed) return
        setError(err.message || `Product ${productId} could not be loaded.`)
        setIsLoading(false)
      })

    return () => {
      isSubscribed = false
    }
  }, [productId])

  // Sync wishlist status
  useEffect(() => {
    const handleWishlistChange = () => {
      setIsWishlisted(wishlistService.isInWishlist(productId))
    }
    window.addEventListener('markethub:wishlist-updated', handleWishlistChange)
    return () => window.removeEventListener('markethub:wishlist-updated', handleWishlistChange)
  }, [productId])

  // Refresh Reviews (invoked by user actions: submit, update, delete)
  const refreshReviews = useCallback(() => {
    const requestId = ++reviewsRequestIdRef.current
    const token = getToken()
    setIsLoadingReviews(true)
    setReviewsError(null)
    fetchProductReviews(productId, token)
      .then((res) => {
        if (requestId !== reviewsRequestIdRef.current) return
        setReviewsData(res)
        setIsLoadingReviews(false)
      })
      .catch((err) => {
        if (requestId !== reviewsRequestIdRef.current) return
        setReviewsError(err instanceof Error ? err.message : 'Unable to load reviews.')
        setIsLoadingReviews(false)
      })
  }, [productId])

  useEffect(() => {
    const requestId = ++reviewsRequestIdRef.current
    fetchProductReviews(productId, getToken())
      .then((res) => {
        if (requestId !== reviewsRequestIdRef.current) return
        setReviewsData(res)
        setIsLoadingReviews(false)
      })
      .catch((err) => {
        if (requestId !== reviewsRequestIdRef.current) return
        setReviewsError(err instanceof Error ? err.message : 'Unable to load reviews.')
        setIsLoadingReviews(false)
      })
    return () => {
      reviewsRequestIdRef.current += 1
    }
  }, [productId])

  // Refresh Product Inquiries (invoked on user inquiry submit)
  const refreshInquiries = useCallback(() => {
    const requestId = ++inquiriesRequestIdRef.current
    setIsLoadingInquiries(true)
    setInquiriesError(null)
    fetchProductInquiries(productId)
      .then((res) => {
        if (requestId !== inquiriesRequestIdRef.current) return
        setInquiries(res)
        setIsLoadingInquiries(false)
      })
      .catch((err) => {
        if (requestId !== inquiriesRequestIdRef.current) return
        setInquiriesError(err instanceof Error ? err.message : 'Unable to load product inquiries.')
        setIsLoadingInquiries(false)
      })
  }, [productId])

  useEffect(() => {
    const requestId = ++inquiriesRequestIdRef.current
    fetchProductInquiries(productId)
      .then((res) => {
        if (requestId !== inquiriesRequestIdRef.current) return
        setInquiries(res)
        setIsLoadingInquiries(false)
      })
      .catch((err) => {
        if (requestId !== inquiriesRequestIdRef.current) return
        setInquiriesError(err instanceof Error ? err.message : 'Unable to load product inquiries.')
        setIsLoadingInquiries(false)
      })
    return () => {
      inquiriesRequestIdRef.current += 1
    }
  }, [productId])

  // Derived Category Object
  const categoryObject = useMemo(() => {
    if (!product) return null
    return (
      categories.find((c) => c.id === product.category_id) ||
      categories.find(
        (c) =>
          c.name.toLowerCase() === (product.category_name || '').toLowerCase() ||
          c.name.toLowerCase() === (product.category || '').toLowerCase()
      ) ||
      null
    )
  }, [product, categories])

  // Semantically Similar Products via local Ollama embeddings
  const [similarProducts, setSimilarProducts] = useState<PublicProduct[]>([])
  const [loadedProductId, setLoadedProductId] = useState<number | null>(null)
  const [similarIsSemantic, setSimilarIsSemantic] = useState<boolean>(true)
  const isSimilarLoading = loadedProductId !== productId

  // AI Compare Modal State
  const [isCompareOpen, setIsCompareOpen] = useState<boolean>(false)
  const [isCompareLoading, setIsCompareLoading] = useState<boolean>(false)
  const [compareError, setCompareError] = useState<string | null>(null)
  const [compareData, setCompareData] = useState<AICompareResponse | null>(null)

  const activeCompareData = compareData && compareData.source_product_id === productId ? compareData : null

  const handleOpenCompare = async (customIds?: number[]) => {
    setIsCompareOpen(true)
    if (!customIds && activeCompareData) return
    setIsCompareLoading(true)
    setCompareError(null)
    try {
      const res = await fetchProductAICompare(productId, customIds)
      setCompareData(res)
    } catch (err) {
      setCompareError(err instanceof Error ? err.message : 'Unable to load AI comparison.')
    } finally {
      setIsCompareLoading(false)
    }
  }

  useEffect(() => {
    let isCancelled = false

    fetchSimilarProducts(productId, 10)
      .then((res) => {
        if (!isCancelled) {
          setSimilarProducts(res.items || [])
          setSimilarIsSemantic(Boolean(res.is_semantic))
          setLoadedProductId(productId)
        }
      })
      .catch((err) => {
        console.warn('Failed to load similar products:', err)
        if (!isCancelled) {
          // Client-side fallback to same category products from allProducts if API fails
          if (product) {
            const fallback = allProducts
              .filter((p) => p.id !== product.id && p.category_id === product.category_id)
              .slice(0, 8)
            setSimilarProducts(fallback)
            setSimilarIsSemantic(false)
          } else {
            setSimilarProducts([])
          }
          setLoadedProductId(productId)
        }
      })

    return () => {
      isCancelled = true
    }
  }, [productId, product, allProducts])

  // Recently Viewed Products
  const recentlyViewed = useMemo(() => {
    return recentlyViewedService.getRecentlyViewed(productId)
  }, [productId])

  // Personalized 'Picked For You' (Recent Views + Cart/Wishlist/Orders Embeddings)
  const [pickedForYouProducts, setPickedForYouProducts] = useState<PublicProduct[]>([])
  const [pickedForYouSource, setPickedForYouSource] = useState<PickedForYouResponse['source']>('none')
  const [pickedForYouIsSemantic, setPickedForYouIsSemantic] = useState<boolean>(false)
  const [isPickedForYouLoading, setIsPickedForYouLoading] = useState<boolean>(false)

  useEffect(() => {
    let isCancelled = false
    const recentIds = recentlyViewed.map((p) => p.id)
    const token = getToken()
    if (recentIds.length === 0 && !token) {
      return
    }

    const fetchTimer = setTimeout(() => {
      if (isCancelled) return
      setIsPickedForYouLoading(true)
      fetchPickedForYouProducts({ recentIds, excludeId: productId, limit: 10, token })
        .then((res) => {
          if (!isCancelled) {
            setPickedForYouProducts(res.items || [])
            setPickedForYouSource(res.source || 'none')
            setPickedForYouIsSemantic(Boolean(res.is_semantic))
          }
        })
        .catch(() => {
          if (!isCancelled) {
            setPickedForYouProducts([])
            setPickedForYouSource('none')
          }
        })
        .finally(() => {
          if (!isCancelled) {
            setIsPickedForYouLoading(false)
          }
        })
    }, 0)

    return () => {
      isCancelled = true
      clearTimeout(fetchTimer)
    }
  }, [productId, recentlyViewed])

  const similarRowRef = useRef<HTMLDivElement | null>(null)
  const pickedRowRef = useRef<HTMLDivElement | null>(null)
  const recentRowRef = useRef<HTMLDivElement | null>(null)

  const scrollRow = useCallback((ref: React.RefObject<HTMLDivElement | null>, dir: 'left' | 'right') => {
    if (!ref.current) return
    const step = Math.max(320, Math.round(ref.current.clientWidth * 0.8))
    const delta = dir === 'left' ? -step : step
    ref.current.scrollBy({ left: delta, behavior: 'smooth' })
  }, [])

  // Category Title
  const categoryTitle = product?.category_name || product?.category || categoryObject?.name || 'Curated Collection'

  // Selected Variant (Real Database Variant)
  const selectedVariant = useMemo(() => {
    if (!product?.variants || product.variants.length === 0) return null
    return product.variants.find((v) => v.id === selectedVariantId) || product.variants[0]
  }, [product, selectedVariantId])

  // Effective SKU from selected variant or parent product
  const effectiveSku = selectedVariant?.sku || (product as unknown as { sku?: string })?.sku || null

  const specificationEntries = useMemo(() => {
    const entries = new Map<string, { key: string; label: string; value: string }>()
    const sources = [product?.specifications ?? {}, selectedVariant?.attributes ?? {}]

    if (effectiveSku) {
      entries.set('sku', {
        key: 'sku',
        label: 'SKU / Identifier',
        value: String(effectiveSku),
      })
    }

    sources.forEach((source) => {
      Object.entries(source).forEach(([key, value]) => {
        const normalizedKey = key.trim().toLowerCase()
        const formattedValue = formatSpecificationValue(value)
        if (!normalizedKey || isSkuSpecification(key) || !formattedValue || entries.has(normalizedKey)) {
          return
        }
        entries.set(normalizedKey, {
          key,
          label: formatSpecificationLabel(key),
          value: formattedValue,
        })
      })
    })

    return Array.from(entries.values())
  }, [product?.specifications, selectedVariant, effectiveSku])

  const highlightedSpecifications = specificationEntries.slice(0, 3)
  const remainingSpecifications = specificationEntries.slice(3)

  // Real Database-Backed Image Gallery with Variant Priority & Parent Fallback
  const galleryImages = useMemo(() => {
    // 1. If variant is selected or genuine single variant exists, check for variant-specific images
    const activeVar = selectedVariant || (product?.variants && product.variants.length === 1 ? product.variants[0] : null)
    if (activeVar) {
      // Check variant.images array first
      if (activeVar.images && Array.isArray(activeVar.images) && activeVar.images.length > 0) {
        return activeVar.images.map((url, idx) => ({
          label: `Variant View ${idx + 1}`,
          url: resolveProductImageUrl(url),
        }))
      }
      // Check attributes.images array
      const attrImgs = activeVar.attributes?.images
      if (attrImgs && Array.isArray(attrImgs) && attrImgs.length > 0) {
        return (attrImgs as string[]).map((url, idx) => ({
          label: `Variant View ${idx + 1}`,
          url: resolveProductImageUrl(url),
        }))
      }
      // Check single image attribute
      const singleAttrImg = (activeVar.attributes?.image_url as string | undefined) || (activeVar.attributes?.image as string | undefined)
      if (singleAttrImg) {
        return [{ label: 'Variant View 1', url: resolveProductImageUrl(singleAttrImg) }]
      }
    }

    // 2. Fallback to Parent Product images
    if (product?.images && Array.isArray(product.images) && product.images.length > 0) {
      return product.images.map((url, idx) => ({
        label: `View ${idx + 1}`,
        url: resolveProductImageUrl(url),
      }))
    }
    const single = resolveProductImageUrl(product?.image_url)
    return single ? [{ label: 'Primary View', url: single }] : []
  }, [product, selectedVariant])

  // Effective price based on selected variant or base product
  const priceMetrics = useMemo(() => {
    if (!product) {
      return {
        sellingPrice: '0.00',
        formattedPrice: '₹0.00',
        originalPrice: null as number | null,
        hasDiscount: false,
        discountPercent: 0,
        savings: 0,
        badge: null as string | null,
      }
    }
    const sellingPrice = selectedVariant
      ? typeof selectedVariant.price === 'number'
        ? selectedVariant.price
        : parseFloat(String(selectedVariant.price)) || 0
      : typeof product.price === 'number'
      ? product.price
      : parseFloat(String(product.price)) || 0

    // Inspect genuine MRP / original price from variant attributes or product specifications
    const mrpRaw = selectedVariant
      ? (selectedVariant.attributes?.original_price ??
          selectedVariant.attributes?.mrp ??
          selectedVariant.attributes?.regular_price)
      : (product.specifications?.original_price ??
          product.specifications?.mrp ??
          product.specifications?.deal_original_price ??
          product.specifications?.regular_price)

    const originalPrice =
      typeof mrpRaw === 'number'
        ? mrpRaw
        : typeof mrpRaw === 'string'
        ? parseFloat(mrpRaw)
        : null

    const hasDiscount = originalPrice !== null && !isNaN(originalPrice) && originalPrice > sellingPrice
    const discountPercent = hasDiscount
      ? Math.round(((originalPrice - sellingPrice) / originalPrice) * 100)
      : 0
    const savings = hasDiscount ? originalPrice - sellingPrice : 0

    const badge =
      (selectedVariant?.attributes?.badge as string) ||
      (product.specifications?.badge as string) ||
      (hasDiscount ? `${discountPercent}% OFF` : null)

    const activeVars = (product.variants || []).filter((v) => v.is_active && Number(v.price) > 0)
    const isMultiVariant = Boolean(product.has_variants ?? (activeVars.length > 1))
    const minVariantPrice = typeof product.min_price === 'number'
      ? product.min_price
      : activeVars.length > 0
      ? Math.min(...activeVars.map((v) => Number(v.price)))
      : null
    const maxVariantPrice = typeof product.max_price === 'number'
      ? product.max_price
      : activeVars.length > 0
      ? Math.max(...activeVars.map((v) => Number(v.price)))
      : null

    const hasRange = isMultiVariant && minVariantPrice !== null && maxVariantPrice !== null && minVariantPrice !== maxVariantPrice
    const priceRangeFormatted = hasRange ? `${formatPrice(minVariantPrice)} – ${formatPrice(maxVariantPrice)}` : null

    return {
      sellingPrice: sellingPrice.toFixed(2),
      formattedPrice: formatPrice(sellingPrice),
      originalPrice,
      hasDiscount,
      discountPercent,
      savings,
      badge,
      priceRangeFormatted,
      isMultiVariant,
    }
  }, [product, selectedVariant])

  // Inventory & Stock Status based on selected variant or base product
  const effectiveStock = selectedVariant ? selectedVariant.stock_quantity : product?.stock_quantity ?? 0
  const isOutOfStock = effectiveStock <= 0 || (selectedVariant ? false : !product?.is_in_stock)
  const isLowStock = !isOutOfStock && effectiveStock <= 5

  // Clamp quantity if selected variant has less stock than current quantity
  useEffect(() => {
    if (effectiveStock > 0 && quantity > effectiveStock) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setQuantity(effectiveStock)
    }
  }, [effectiveStock, quantity])

  // Reset active image index to 0 (primary image) when switching variants
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setActiveImageIndex(0)
    setImageError(false)
  }, [selectedVariant?.id])

  // Mobile Swipe
  const handleTouchStart = (e: React.TouchEvent) => {
    touchStartXRef.current = e.targetTouches[0].clientX
  }
  const handleTouchMove = (e: React.TouchEvent) => {
    touchEndXRef.current = e.targetTouches[0].clientX
  }
  const handleTouchEnd = () => {
    if (!touchStartXRef.current || !touchEndXRef.current) return
    const diff = touchStartXRef.current - touchEndXRef.current
    if (diff > 50 && activeImageIndex < galleryImages.length - 1) {
      setActiveImageIndex((prev) => prev + 1)
    } else if (diff < -50 && activeImageIndex > 0) {
      setActiveImageIndex((prev) => prev - 1)
    }
    touchStartXRef.current = 0
    touchEndXRef.current = 0
  }

  // Keyboard navigation for Lightbox
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (!isLightboxOpen) return
      if (e.key === 'Escape') setIsLightboxOpen(false)
      if (e.key === 'ArrowRight' && activeImageIndex < galleryImages.length - 1) {
        setActiveImageIndex((prev) => prev + 1)
      }
      if (e.key === 'ArrowLeft' && activeImageIndex > 0) {
        setActiveImageIndex((prev) => prev - 1)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [isLightboxOpen, activeImageIndex, galleryImages.length])

  // Pincode Delivery Check
  const handlePincodeCheck = async (e: React.FormEvent) => {
    e.preventDefault()
    const cleaned = pincode.trim()
    if (!/^[1-9][0-9]{5}$/.test(cleaned)) {
      setPincodeStatus({
        checked: true,
        valid: false,
        message: 'Please enter a valid 6-digit Indian postal code (e.g. 110001).',
      })
      return
    }

    setIsCheckingPincode(true)
    try {
      const result = await checkProductDelivery(productId, cleaned)
      setPincodeStatus({
        checked: true,
        valid: result.is_serviceable,
        message: result.message,
      })
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not check delivery serviceability.'
      setPincodeStatus({
        checked: true,
        valid: false,
        message: msg,
      })
    } finally {
      setIsCheckingPincode(false)
    }
  }

  // Wishlist Toggle
  const handleToggleWishlist = () => {
    if (!product) return
    const res = wishlistService.toggleWishlist(product)
    setIsWishlisted(res.inWishlist)
    showToast(res.message)
  }

  // Add to Cart (Preserves existing cart functionality without modifying cart module)
  const handleAddToCart = () => {
    if (!product || isOutOfStock) return
    if (product.variants && product.variants.length > 0 && !selectedVariant) {
      setVariantError(true)
      showToast('Please select your preferred option.')
      return
    }
    setVariantError(false)

    const variantImg =
      (selectedVariant?.attributes?.image_url as string | undefined) ||
      (selectedVariant?.attributes?.image as string | undefined) ||
      product.image_url

    const res = cartService.addToCart({
      productId: product.id,
      variantId: selectedVariant?.id ?? null,
      sellerId: product.seller_id ?? undefined,
      name: product.name,
      price: selectedVariant
        ? Number(selectedVariant.price)
        : typeof product.price === 'number'
        ? product.price
        : parseFloat(String(product.price)) || 0,
      imageUrl: variantImg,
      variant: selectedVariant?.title || null,
      quantity,
      maxStock: effectiveStock,
      storeName: product.store_name,
    })

    showToast(res.message)
  }

  // Buy Now (Triggers express direct checkout flow)
  const handleBuyNow = () => {
    if (!product || isOutOfStock) return
    if (product.variants && product.variants.length > 0 && !selectedVariant) {
      setVariantError(true)
      showToast('Please select an option first.')
      return
    }
    if (onOpenCheckout) {
      onOpenCheckout({
        product_id: product.id,
        variant_id: selectedVariant?.id ?? null,
        quantity,
      })
    } else {
      handleAddToCart()
      showToast(`Order initiated for ${product.name}! Check your shopping bag.`)
    }
  }

  // Filtered Reviews list
  const filteredReviews = useMemo(() => {
    if (selectedStarFilter === 'ALL') {
      return reviewsData.reviews
    }
    return reviewsData.reviews.filter((r) => r.rating === selectedStarFilter)
  }, [reviewsData.reviews, selectedStarFilter])

  // Helpful Vote Toggle
  const handleVoteHelpful = async (reviewId: number) => {
    const token = getToken()
    if (!token) {
      showToast('Please sign in to vote on customer reviews.')
      return
    }

    try {
      const res = await voteReviewHelpful(productId, reviewId, token)
      setReviewsData((prev) => ({
        ...prev,
        reviews: prev.reviews.map((r) =>
          r.id === reviewId ? { ...r, helpful_count: res.helpful_count, has_voted_helpful: res.voted } : r
        ),
      }))
      showToast(res.message)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not register vote at this time.'
      showToast(msg)
    }
  }

  // Open Create Review Modal
  const handleOpenCreateReview = () => {
    const token = getToken()
    if (!token || !currentUser) {
      showToast('Please sign in with your account to write a review.')
      return
    }
    if (reviewsData.user_review) {
      showToast('You have already submitted a review. You can edit your existing review.')
      return
    }
    setReviewModalMode('CREATE')
    setEditingReviewId(null)
    setReviewRating(5)
    setReviewTitle('')
    setReviewComment('')
    setReviewFormError(null)
    setIsReviewModalOpen(true)
  }

  // Open Edit Review Modal
  const handleOpenEditReview = (item: ProductReviewsSummary['user_review']) => {
    if (!item) return
    setReviewModalMode('EDIT')
    setEditingReviewId(item.id)
    setReviewRating(item.rating)
    setReviewTitle(item.title)
    setReviewComment(item.comment)
    setReviewFormError(null)
    setIsReviewModalOpen(true)
  }

  // Delete Review
  const handleDeleteReview = async (reviewId: number) => {
    const token = getToken()
    if (!token) {
      showToast('Authentication required.')
      return
    }

    const confirmDelete = window.confirm('Are you sure you want to delete your review?')
    if (!confirmDelete) return

    try {
      await deleteProductReview(productId, reviewId, token)
      showToast('Your review was successfully removed.')
      refreshReviews()
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Could not delete review.'
      showToast(msg)
    }
  }

  // Submit Review Form (Handles Create or Edit)
  const handleSubmitReview = async (e: React.FormEvent) => {
    e.preventDefault()
    const token = getToken()
    if (!token) {
      setReviewFormError('Please sign in to submit a review.')
      return
    }

    if (!reviewTitle.trim() || !reviewComment.trim()) {
      setReviewFormError('Please fill in both the review headline and detailed feedback.')
      return
    }

    setIsSubmittingReview(true)
    setReviewFormError(null)

    try {
      if (reviewModalMode === 'CREATE') {
        await submitProductReview(
          productId,
          {
            rating: reviewRating,
            title: reviewTitle.trim(),
            comment: reviewComment.trim(),
          },
          token
        )
        showToast('Your customer review was successfully published!')
      } else if (reviewModalMode === 'EDIT' && editingReviewId) {
        await updateProductReview(
          productId,
          editingReviewId,
          {
            rating: reviewRating,
            title: reviewTitle.trim(),
            comment: reviewComment.trim(),
          },
          token
        )
        showToast('Your review was successfully updated!')
      }

      setIsReviewModalOpen(false)
      refreshReviews()
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to publish review'
      setReviewFormError(msg)
    } finally {
      setIsSubmittingReview(false)
    }
  }

  // Back Navigation
  const handleBack = () => {
    if (window.history.length > 2) {
      window.history.back()
    } else {
      onNavigateHome()
    }
  }

  // 1. Loading Skeleton View
  if (isLoading) {
    return (
      <main className="product-detail-page">
        <div className="container">
          <div className="product-detail-skeleton-grid">
            <div className="product-detail-skeleton-img" />
            <div className="product-detail-info">
              <div className="product-detail-skeleton-line" style={{ width: '120px', height: '28px', borderRadius: '9999px' }} />
              <div className="product-detail-skeleton-line" style={{ width: '85%', height: '42px', marginTop: '0.5rem' }} />
              <div className="product-detail-skeleton-line" style={{ width: '50%', height: '42px' }} />
              <div className="product-detail-skeleton-line" style={{ width: '180px', height: '36px', marginTop: '1rem' }} />
              <div className="product-detail-skeleton-line" style={{ width: '100%', height: '140px', marginTop: '1rem', borderRadius: '16px' }} />
              <div className="product-detail-skeleton-line" style={{ width: '100%', height: '52px', marginTop: '1rem', borderRadius: '9999px' }} />
            </div>
          </div>
        </div>
      </main>
    )
  }

  // 2. Error / Unavailable View
  if (error || !product) {
    return (
      <main className="product-detail-page">
        <div className="container">
          <div className="product-detail-state-card" role="alert">
            <div className="product-detail-state-icon" aria-hidden="true">
              <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="8" x2="12" y2="12" />
                <line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
            </div>
            <h1 className="product-detail-state-title">Listing Unavailable</h1>
            <p className="product-detail-state-desc">
              {error || `Product ${productId} is inactive, unapproved, or has been removed from our catalog.`}
            </p>
            <div className="product-detail-state-actions">
              <button
                type="button"
                className="btn-primary"
                onClick={() => onNavigateHome('#products')}
                style={{ padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
              >
                Explore Curated Catalog
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => onNavigateHome('#categories')}
                style={{ padding: '0.65rem 1.6rem', fontSize: '0.92rem' }}
              >
                Browse Departments
              </button>
            </div>
          </div>
        </div>
      </main>
    )
  }

  const currentDisplayImage = galleryImages[activeImageIndex]?.url || resolveProductImageUrl(product.image_url)

  return (
    <main className="product-detail-page">
      {/* Toast Notification Banner */}
      {toastMessage && (
        <div className="pdp-toast" role="status" aria-live="polite">
          <span className="pdp-toast-icon">✓</span>
          <span className="pdp-toast-text">{toastMessage}</span>
          <button
            type="button"
            className="pdp-toast-close"
            onClick={() => setToastMessage(null)}
            aria-label="Dismiss message"
          >
            ×
          </button>
        </div>
      )}

      <div className="container">
        {/* Breadcrumb Navigation & Back Anchor */}
        <div className="product-detail-nav">
          <nav className="product-detail-breadcrumbs" aria-label="Breadcrumb navigation">
            <button type="button" className="product-breadcrumb-link" onClick={() => onNavigateHome()}>
              Home
            </button>
            <span className="product-breadcrumb-sep" aria-hidden="true">&gt;</span>

            {categoryObject ? (
              <button
                type="button"
                className="product-breadcrumb-link"
                onClick={() => onSelectCategory(categoryObject)}
              >
                {categoryTitle}
              </button>
            ) : (
              <span className="product-breadcrumb-link">{categoryTitle}</span>
            )}

            <span className="product-breadcrumb-sep" aria-hidden="true">&gt;</span>
            <span className="product-breadcrumb-current" title={product.name} aria-current="page">
              {product.name}
            </span>
          </nav>

          <button
            type="button"
            className="product-detail-back-btn"
            onClick={handleBack}
            aria-label="Return to previous page"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <line x1="19" y1="12" x2="5" y2="12" />
              <polyline points="12 19 5 12 12 5" />
            </svg>
            <span>Back</span>
          </button>
        </div>

        {/* Master 2-Column Showcase */}
        <div className="pdp-showcase-grid">
          {/* LEFT: Multi-Image Gallery with Zoom & Lightbox */}
          <div className="pdp-gallery-container">
            {/* Thumbnails Strip (Visible if multiple images exist) */}
            {galleryImages.length > 1 && (
              <div className="pdp-thumbnails-strip" role="tablist" aria-label="Product image angles">
                {galleryImages.map((img, idx) => (
                  <button
                    key={idx}
                    type="button"
                    className={`pdp-thumb-btn ${idx === activeImageIndex ? 'is-active' : ''}`}
                    onClick={() => {
                      setActiveImageIndex(idx)
                      setImageError(false)
                    }}
                    role="tab"
                    aria-selected={idx === activeImageIndex}
                    aria-label={`View angle ${idx + 1}: ${img.label}`}
                  >
                    <img
                      src={img.url}
                      alt=""
                      className="pdp-thumb-img"
                      loading="lazy"
                      onError={(e) => {
                        // In case of broken external URL, fallback thumbnail cleanly
                        (e.currentTarget as HTMLImageElement).style.opacity = '0.3'
                      }}
                    />
                  </button>
                ))}
              </div>
            )}

            {/* Primary Visual Card with Uncropped Image Presentation & Mobile Swipe */}
            <div
              className="pdp-main-image-card"
              onTouchStart={handleTouchStart}
              onTouchMove={handleTouchMove}
              onTouchEnd={handleTouchEnd}
            >
              {/* Floating Wishlist Heart */}
              <button
                type="button"
                className={`pdp-wishlist-fab ${isWishlisted ? 'is-active' : ''}`}
                onClick={handleToggleWishlist}
                title={isWishlisted ? 'Remove from Wishlist' : 'Save to Wishlist'}
                aria-label={isWishlisted ? 'Remove from Wishlist' : 'Save to Wishlist'}
              >
                <svg
                  width="20"
                  height="20"
                  viewBox="0 0 24 24"
                  fill={isWishlisted ? '#E11D48' : 'none'}
                  stroke={isWishlisted ? '#E11D48' : 'currentColor'}
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z" />
                </svg>
              </button>

              {/* Click to expand Lightbox */}
              <button
                type="button"
                className="pdp-expand-fab"
                onClick={() => setIsLightboxOpen(true)}
                title="Expand fullscreen viewer"
                aria-label="Expand fullscreen image"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="15 3 21 3 21 9" />
                  <polyline points="9 21 3 21 3 15" />
                  <line x1="21" y1="3" x2="14" y2="10" />
                  <line x1="3" y1="21" x2="10" y2="14" />
                </svg>
              </button>

              {/* Image Element */}
              {currentDisplayImage && !imageError ? (
                <div className="pdp-img-wrapper">
                  <img
                    src={currentDisplayImage}
                    alt={product.name}
                    className="pdp-main-img"
                    width={800}
                    height={800}
                    loading="eager"
                    onError={() => setImageError(true)}
                  />
                </div>
              ) : (
                <div className="product-detail-image-fallback" aria-hidden="true">
                  <svg width="56" height="56" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                    <line x1="3" y1="6" x2="21" y2="6" />
                    <path d="M16 10a4 4 0 0 1-8 0" />
                  </svg>
                  <span className="product-detail-fallback-text">Boutique Curated Item</span>
                </div>
              )}

              {/* Mobile Carousel Indicators */}
              {galleryImages.length > 1 && (
                <div className="pdp-mobile-pagination" aria-hidden="true">
                  {galleryImages.map((_, i) => (
                    <span key={i} className={`pdp-dot ${i === activeImageIndex ? 'is-active' : ''}`} />
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* RIGHT: Product Information & Purchase Actions */}
          <div className="pdp-info-panel">
            {/* Header: Department & Store Attribution */}
            <div className="pdp-meta-header">
              <div className="pdp-brand-row">
                {categoryObject ? (
                  <button
                    type="button"
                    className="pdp-category-tag"
                    onClick={() => onSelectCategory(categoryObject)}
                  >
                    <span>{categoryTitle}</span>
                  </button>
                ) : (
                  <span className="pdp-category-tag">{categoryTitle}</span>
                )}
                {effectiveSku && (
                  <span className="pdp-sku-badge" title={`SKU: ${effectiveSku}`}>
                    SKU: {effectiveSku}
                  </span>
                )}
              </div>

              <h1 className="pdp-title">{product.name}</h1>

              {/* Merchant Store Attribution */}
              {(product.store_name || product.seller_info?.shop_name) && (() => {
                const sellerTarget = product.store_slug || product.seller_info?.slug || product.seller_id || product.seller_info?.seller_id
                const sellerName = product.seller_info?.shop_name || product.store_name || 'Boutique Merchant'
                const isSellerClickable = Boolean(sellerTarget && onNavigateToStore)

                const handleStoreNavigation = () => {
                  if (sellerTarget && onNavigateToStore) {
                    onNavigateToStore(sellerTarget)
                  }
                }

                return (
                  <div
                    className={`pdp-merchant-bar ${isSellerClickable ? 'is-clickable' : ''}`}
                    onClick={isSellerClickable ? handleStoreNavigation : undefined}
                    role={isSellerClickable ? 'button' : undefined}
                    tabIndex={isSellerClickable ? 0 : undefined}
                    onKeyDown={
                      isSellerClickable
                        ? (e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault()
                              handleStoreNavigation()
                            }
                          }
                        : undefined
                    }
                    title={isSellerClickable ? `Visit ${sellerName}'s storefront` : undefined}
                    aria-label={isSellerClickable ? `Sold by ${sellerName}. Click to visit storefront.` : undefined}
                  >
                    <svg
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
                      <path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
                      <polyline points="9 22 9 12 15 12 15 22" />
                    </svg>
                    <span>
                      Sold by <strong className={isSellerClickable ? 'pdp-seller-link' : ''}>{sellerName}</strong>
                    </span>
                    {(product.seller_info?.is_verified ?? true) && (
                      <span className="pdp-verified-check">Verified</span>
                    )}
                    {isSellerClickable && (
                      <svg
                        className="pdp-merchant-arrow"
                        width="14"
                        height="14"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <polyline points="9 18 15 12 9 6" />
                      </svg>
                    )}
                  </div>
                )
              })()}

              {/* Star Rating Quick Badge */}
              <div className="pdp-rating-pill-row">
                <a href="#reviews-section" className="pdp-rating-pill" title="Jump to Customer Reviews">
                  {reviewsData.total_reviews > 0 && (
                    <>
                      <span className="pdp-rating-star">★</span>
                      <span className="pdp-rating-score">{reviewsData.average_rating.toFixed(1)}</span>
                      <span className="pdp-rating-divider">|</span>
                    </>
                  )}
                  <span className="pdp-rating-count">
                    {reviewsData.total_reviews > 0
                      ? `${reviewsData.total_reviews} ${reviewsData.total_reviews === 1 ? 'review' : 'reviews'}`
                      : 'No reviews yet'}
                  </span>
                </a>
              </div>
            </div>

            {/* Pricing Section */}
            <div className="pdp-pricing-card">
              <div className="pdp-price-row">
                <span className="pdp-selling-price">{priceMetrics.formattedPrice}</span>
                {priceMetrics.hasDiscount && priceMetrics.originalPrice && (
                  <span className="pdp-original-price">{formatPrice(priceMetrics.originalPrice)}</span>
                )}
                {priceMetrics.hasDiscount && (
                  <span className="pdp-discount-badge">{priceMetrics.discountPercent}% OFF</span>
                )}
                {priceMetrics.badge && (
                  <span className="pdp-deal-pill">{priceMetrics.badge}</span>
                )}
              </div>

              {priceMetrics.priceRangeFormatted && (
                <div className="pdp-price-range-callout" style={{ fontSize: '0.85rem', color: 'var(--color-text-muted, #64748b)', marginTop: '2px', marginBottom: '6px' }}>
                  Available options: <strong>{priceMetrics.priceRangeFormatted}</strong>
                </div>
              )}

              {priceMetrics.hasDiscount && priceMetrics.savings > 0 && (
                <p className="pdp-savings-callout">
                  You save <strong>{formatPrice(priceMetrics.savings)}</strong> ({priceMetrics.discountPercent}%)
                </p>
              )}

              {/* Stock Availability Indicator */}
              <div className="pdp-stock-indicator">
                {isOutOfStock ? (
                  <span className="pdp-stock-badge is-out">Sold Out</span>
                ) : isLowStock ? (
                  <span className="pdp-stock-badge is-low">Only {effectiveStock} left in stock - order soon</span>
                ) : (
                  <span className="pdp-stock-badge is-in">In Stock ({effectiveStock} units)</span>
                )}
              </div>
            </div>

            {/* Real Database-Backed Product Variants (Only rendered if multiple variants exist in DB) */}
            {product.variants && product.variants.length > 1 && (
              <div className="pdp-variant-block">
                <div className="pdp-variant-header">
                  <span className="pdp-variant-label">
                    Select Option: <strong>{selectedVariant?.title || 'Choose an option'}</strong>
                  </span>
                  {categoryTitle.toLowerCase().includes('clothing') && (
                    <button
                      type="button"
                      className="pdp-size-guide-btn"
                      onClick={() => setIsSizeGuideOpen(true)}
                    >
                      Size Chart
                    </button>
                  )}
                </div>

                <div className="pdp-variants-grid" role="radiogroup" aria-label="Product options">
                  {product.variants.map((v) => {
                    const isVarOutOfStock = v.stock_quantity <= 0
                    return (
                      <button
                        key={v.id}
                        type="button"
                        role="radio"
                        aria-checked={selectedVariantId === v.id}
                        className={`pdp-variant-chip ${selectedVariantId === v.id ? 'is-selected' : ''} ${isVarOutOfStock ? 'is-out-of-stock' : ''}`}
                        onClick={() => {
                          setSelectedVariantId(v.id)
                          setVariantError(false)
                        }}
                      >
                        {v.title}
                        {isVarOutOfStock && <span style={{ fontSize: '0.7rem', opacity: 0.8, marginLeft: '4px' }}>(Sold Out)</span>}
                      </button>
                    )
                  })}
                </div>
                {variantError && (
                  <p className="pdp-field-error" role="alert">Please select an option to proceed</p>
                )}
              </div>
            )}

            {/* Quantity Stepper */}
            <div className="pdp-quantity-row">
              <span className="pdp-qty-label">Quantity:</span>
              <div className="pdp-qty-stepper">
                <button
                  type="button"
                  className="pdp-qty-btn"
                  onClick={() => setQuantity((prev) => Math.max(1, prev - 1))}
                  disabled={quantity <= 1 || isOutOfStock}
                  aria-label="Decrease quantity"
                >
                  −
                </button>
                <span className="pdp-qty-val" aria-live="polite">{quantity}</span>
                <button
                  type="button"
                  className="pdp-qty-btn"
                  onClick={() => setQuantity((prev) => Math.min(effectiveStock, prev + 1))}
                  disabled={quantity >= effectiveStock || isOutOfStock}
                  aria-label="Increase quantity"
                >
                  +
                </button>
              </div>
            </div>

            {/* Primary Action Buttons (Add to Cart / Buy Now) */}
            <div className="pdp-cta-group">
              <button
                type="button"
                className="pdp-btn-add-cart"
                onClick={handleAddToCart}
                disabled={isOutOfStock}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" />
                  <line x1="3" y1="6" x2="21" y2="6" />
                  <path d="M16 10a4 4 0 0 1-8 0" />
                </svg>
                <span>{isOutOfStock ? 'Sold Out' : 'Add to Bag'}</span>
              </button>

              <button
                type="button"
                className="pdp-btn-buy-now"
                onClick={handleBuyNow}
                disabled={isOutOfStock}
              >
                <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
                </svg>
                <span>Buy Now</span>
              </button>
            </div>

            {/* Quick AI Compare & Tray Triggers (above the fold) */}
            <div style={{ marginTop: '0.65rem', display: 'flex', gap: '0.6rem', flexWrap: 'wrap' }}>
              <button
                type="button"
                className="pdp-btn-ai-compare"
                onClick={() => handleOpenCompare()}
                style={{ flex: 1, minWidth: '180px', justifyContent: 'center', padding: '0.6rem 1rem' }}
              >
                Compare with Similar (AI)
              </button>
              <button
                type="button"
                className={`pdp-btn-add-compare ${isInCompareTray ? 'is-active' : ''}`}
                onClick={() => {
                  const res = compareService.toggleCompare(product)
                  if (res.limitReached || res.categoryMismatch) {
                    showToast(res.errorMessage || 'Cannot add product to Compare Tray.')
                    return
                  }
                  setIsInCompareTray(res.inCompare)
                  showToast(res.inCompare ? 'Added to Compare Tray' : 'Removed from Compare Tray')
                }}
              >
                {isInCompareTray ? '✓ In Compare Tray' : '+ Add to Compare'}
              </button>
            </div>

            {/* Indian Pincode Delivery Checker & Real Policies */}
            <div className="pdp-delivery-card">
              <div className="pdp-delivery-title-row">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="1" y="3" width="15" height="13" />
                  <polygon points="16 8 20 8 23 11 23 16 16 16 16 8" />
                  <circle cx="5.5" cy="18.5" r="2.5" />
                  <circle cx="18.5" cy="18.5" r="2.5" />
                </svg>
                <span className="pdp-delivery-heading">Check Delivery Availability</span>
              </div>

              <form onSubmit={handlePincodeCheck} className="pdp-pincode-form">
                <input
                  type="text"
                  className="pdp-pincode-input"
                  placeholder="Enter 6-digit Indian PIN (e.g. 110001)"
                  value={pincode}
                  onChange={(e) => setPincode(e.target.value)}
                  maxLength={6}
                />
                <button type="submit" className="pdp-pincode-btn" disabled={isCheckingPincode}>
                  {isCheckingPincode ? 'Checking...' : 'Check'}
                </button>
              </form>

              {pincodeStatus.checked && (
                <p className={`pdp-pincode-feedback ${pincodeStatus.valid ? 'is-valid' : 'is-invalid'}`}>
                  {pincodeStatus.message}
                </p>
              )}

              {/* Database-Backed Trust & Assurance Policies */}
              <div className="pdp-trust-grid">
                <div className="pdp-trust-item">
                  <span className="pdp-trust-icon">↺</span>
                  <span>
                    {product.is_returnable
                      ? `${product.return_window_days != null ? `${product.return_window_days}-Day ` : ''}Return & Replacement`
                      : 'Non-Returnable (Final Sale)'}
                  </span>
                </div>
                {(product.warranty_duration || product.warranty_details) && (
                  <div className="pdp-trust-item">
                    <span className="pdp-trust-icon">W</span>
                    <span>
                      Warranty: {[product.warranty_duration, product.warranty_details].filter(Boolean).join(' · ')}
                    </span>
                  </div>
                )}
                <div className="pdp-trust-item">
                  <span className="pdp-trust-icon">'•'</span>
                  <span>
                    {product.is_cod_eligible
                      ? 'Cash on Delivery (COD) Available'
                      : 'Prepaid Orders Only (No COD)'}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* SECTION 2: Structured Description & Editorial Highlights */}
        <section className="pdp-section pdp-desc-section" aria-labelledby="desc-heading">
          <div className="pdp-section-header">
            <h2 id="desc-heading" className="pdp-section-title">Product Description & Highlights</h2>
            <p className="pdp-section-subtitle">Description and product details provided for this listing</p>
          </div>

          <div className={`pdp-desc-layout${highlightedSpecifications.length === 0 ? ' has-no-highlights' : ''}`}>
            <div className="pdp-description-copy">
              <h3 className="pdp-content-label">About this product</h3>
              {product.description?.trim() ? (
                <p className="pdp-desc-lead">{product.description.trim()}</p>
              ) : (
                <p className="pdp-desc-empty">No product description was provided for this listing.</p>
              )}
            </div>

            {highlightedSpecifications.length > 0 && (
              <div className="pdp-highlights-panel">
                <h3 className="pdp-content-label">Product highlights</h3>
                <ul className="pdp-highlights-list">
                  {highlightedSpecifications.map(({ key, label, value }) => (
                    <li key={key} className="pdp-highlight-item">
                      <span className="pdp-highlight-marker" aria-hidden="true">•</span>
                      <span className="pdp-highlight-label">{label}</span>
                      <span className="pdp-highlight-value">{value}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </section>

        {/* SECTION 3: Dynamic Technical Specifications */}
        <section className="pdp-section pdp-specs-section" aria-labelledby="specs-heading">
          <div className="pdp-section-header">
            <h2 id="specs-heading" className="pdp-section-title">Technical Specifications</h2>
            <p className="pdp-section-subtitle">
              {categoryTitle} details supplied for this product and selected option
            </p>
          </div>

          {remainingSpecifications.length > 0 ? (
            <dl className="pdp-specs-table">
              {remainingSpecifications.map(({ key, label, value }) => (
                <div key={key} className="pdp-specs-row">
                  <dt className="pdp-spec-name">{label}</dt>
                  <dd className="pdp-spec-value">{value}</dd>
                </div>
              ))}
            </dl>
          ) : specificationEntries.length > 0 ? (
            <p className="pdp-specs-empty">All available product details are summarized in the highlights above.</p>
          ) : (
            <p className="pdp-specs-empty">No specifications were provided for this listing.</p>
          )}
        </section>

        {/* SECTION 4: Ask AI About This Product */}
        <AskProductAI key={product.id} productId={product.id} productName={product.name} />

        {/* SECTION 5: Customer Ratings & Reviews */}
        <section id="reviews-section" className="pdp-section pdp-reviews-section" aria-labelledby="reviews-heading">
          <div className="pdp-section-header pdp-reviews-header-bar">
            <div>
              <h2 id="reviews-heading" className="pdp-section-title">Customer Ratings & Reviews</h2>
              <p className="pdp-section-subtitle">Real verified feedback from MarketHub patrons</p>
            </div>
            {!reviewsData.user_review && (
              <button
                type="button"
                className="pdp-btn-write-review"
                onClick={handleOpenCreateReview}
              >
                Write a Review
              </button>
            )}
          </div>

          {/* Rating Summary Breakdown Card */}
          <div className="pdp-ratings-breakdown-card">
            <div className="pdp-ratings-score-box">
              <span className="pdp-big-rating">
                {reviewsData.total_reviews > 0 ? reviewsData.average_rating.toFixed(1) : '0.0'}
              </span>
              <div className="pdp-big-stars">
                {'★'.repeat(Math.round(reviewsData.average_rating || 0))}
                {'☆'.repeat(5 - Math.round(reviewsData.average_rating || 0))}
              </div>
              <p className="pdp-verified-badge">
                {reviewsData.total_reviews} {reviewsData.total_reviews === 1 ? 'review' : 'reviews'} verified
              </p>
            </div>

            <div className="pdp-rating-bars">
              {[5, 4, 3, 2, 1].map((stars) => {
                const count = reviewsData.rating_distribution[String(stars)] || 0
                const percent = reviewsData.total_reviews > 0 ? Math.round((count / reviewsData.total_reviews) * 100) : 0
                return (
                  <div key={stars} className="pdp-bar-row">
                    <span className="pdp-bar-label">{stars} ★</span>
                    <div className="pdp-progress-track">
                      <div className="pdp-progress-fill" style={{ width: `${percent}%` }} />
                    </div>
                    <span className="pdp-bar-count">{count}</span>
                  </div>
                )
              })}
            </div>
          </div>

          {/* User's Own Review Highlight Card (With Edit & Delete options) */}
          {reviewsData.user_review && (
            <div className="pdp-my-review-card">
              <div className="pdp-my-review-header">
                <div>
                  <span className="pdp-my-review-badge">Your Review</span>
                  <span style={{ marginLeft: '8px', color: 'var(--status-warning-text, #F59E0B)' }}>
                    {'★'.repeat(reviewsData.user_review.rating)}
                    {'☆'.repeat(5 - reviewsData.user_review.rating)}
                  </span>
                </div>
                <div className="pdp-review-actions-group">
                  <button
                    type="button"
                    className="pdp-btn-small pdp-btn-edit"
                    onClick={() => handleOpenEditReview(reviewsData.user_review)}
                  >
                    Edit Review
                  </button>
                  <button
                    type="button"
                    className="pdp-btn-small pdp-btn-delete"
                    onClick={() => handleDeleteReview(reviewsData.user_review!.id)}
                  >
                    Delete Review
                  </button>
                </div>
              </div>
              <h4 style={{ margin: '0.25rem 0', fontWeight: 800 }}>{reviewsData.user_review.title}</h4>
              <p style={{ margin: '0.25rem 0 0.5rem', color: 'var(--text-secondary)' }}>{reviewsData.user_review.comment}</p>
              <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>
                {reviewsData.user_review.verified_purchase && (
                  <span className="pdp-verified-tag" style={{ marginRight: '8px' }}>Verified Purchase</span>
                )}
                <span>{reviewsData.user_review.helpful_count} people found this helpful</span>
              </div>
            </div>
          )}

          {/* Star Filter Pills */}
          <div className="pdp-review-filters" role="tablist" aria-label="Filter reviews by star rating">
            <button
              type="button"
              className={`pdp-filter-chip ${selectedStarFilter === 'ALL' ? 'is-active' : ''}`}
              onClick={() => setSelectedStarFilter('ALL')}
            >
              All Reviews ({reviewsData.reviews.length})
            </button>
            {[5, 4, 3, 2, 1].map((s) => (
              <button
                key={s}
                type="button"
                className={`pdp-filter-chip ${selectedStarFilter === s ? 'is-active' : ''}`}
                onClick={() => setSelectedStarFilter(s)}
              >
                {s} Stars ({reviewsData.rating_distribution[String(s)] || 0})
              </button>
            ))}
          </div>

          {/* Reviews List */}
          <div className="pdp-reviews-list">
            {isLoadingReviews ? (
              <p className="pdp-reviews-loading">Loading customer reviews...</p>
            ) : reviewsError ? (
              <div role="alert">
                <p>{reviewsError}</p>
                <button type="button" className="btn-secondary" onClick={refreshReviews}>Retry loading reviews</button>
              </div>
            ) : filteredReviews.length > 0 ? (
              filteredReviews.map((rev) => (
                <article key={rev.id} className="pdp-review-card">
                  <div className="pdp-review-header">
                    <div className="pdp-reviewer-info">
                      <span className="pdp-review-stars">
                        {'★'.repeat(rev.rating)}
                        {'☆'.repeat(5 - rev.rating)}
                      </span>
                      <h4 className="pdp-review-title">{rev.title}</h4>
                    </div>
                    <span className="pdp-review-date">
                      {rev.created_at ? formatDate(rev.created_at) : 'Verified Buyer'}
                    </span>
                  </div>

                  <p className="pdp-review-body">{rev.comment}</p>

                  {rev.seller_response && (
                    <div
                      className="pdp-seller-reply"
                      style={{
                        marginTop: '0.75rem',
                        padding: '0.65rem 0.85rem',
                        borderRadius: '8px',
                        backgroundColor: 'var(--bg-surface-hover, #F8FAFC)',
                        borderLeft: '3px solid var(--accent-primary, #FF9900)',
                        fontSize: '0.88rem',
                      }}
                    >
                      <div style={{ fontWeight: 700, marginBottom: '0.2rem', color: 'var(--text-primary)' }}>
                        Seller Response
                        {rev.seller_response_at && (
                          <span style={{ fontWeight: 400, fontSize: '0.76rem', color: 'var(--text-muted)', marginLeft: '8px' }}>
                            {formatDate(rev.seller_response_at)}
                          </span>
                        )}
                      </div>
                      <p style={{ margin: 0, color: 'var(--text-secondary)' }}>{rev.seller_response}</p>
                    </div>
                  )}

                  <div className="pdp-review-footer">
                    <span className="pdp-reviewer-name">
                      {rev.user_name}
                      {rev.verified_purchase && (
                        <span className="pdp-verified-tag">Verified Purchase</span>
                      )}
                    </span>

                    <button
                      type="button"
                      className={`pdp-helpful-btn ${rev.has_voted_helpful ? 'is-voted' : ''}`}
                      onClick={() => handleVoteHelpful(rev.id)}
                      title={rev.has_voted_helpful ? 'Click to remove helpful vote' : 'Vote this review helpful'}
                    >
                      {rev.has_voted_helpful ? 'Helpful' : 'Helpful'} ({rev.helpful_count || 0})
                    </button>
                  </div>
                </article>
              ))
            ) : (
              <div className="pdp-empty-reviews">
                <p>No reviews yet matching your selection.</p>
                {!reviewsData.user_review && (
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={handleOpenCreateReview}
                    style={{ marginTop: '0.75rem', padding: '0.5rem 1.25rem' }}
                  >
                    Be the first to review this product
                  </button>
                )}
              </div>
            )}
          </div>
        </section>

        {/* SECTION 6: Customer Questions & Inquiries (Q&A) */}
        <section className="pdp-section pdp-faq-section" aria-labelledby="faq-heading">
          <div className="pdp-section-header pdp-faq-header-bar">
            <div>
              <h2 id="faq-heading" className="pdp-section-title">Customer Questions & Answers</h2>
              <p className="pdp-section-subtitle">Direct inquiries and store clarifications</p>
            </div>
            <button
              type="button"
              className="pdp-btn-ask-question"
              onClick={() => setIsSupportModalOpen(true)}
            >
              Ask a Question About This Product
            </button>
          </div>

          <div className="pdp-inquiries-container">
            {isLoadingInquiries ? (
              <p style={{ color: 'var(--text-secondary)' }}>Loading inquiries...</p>
            ) : inquiriesError ? (
              <div role="alert">
                <p>{inquiriesError}</p>
                <button type="button" className="btn-secondary" onClick={refreshInquiries}>Retry loading questions</button>
              </div>
            ) : inquiries.length > 0 ? (
              inquiries.map((inq) => (
                <div key={inq.id} className="pdp-inquiry-bubble">
                  <div className="pdp-inquiry-q-row">
                    <span className="pdp-inquiry-badge-q">Q</span>
                    <div>
                      <p className="pdp-inquiry-q-text">{inq.question || inq.subject}</p>
                      <div className="pdp-inquiry-asker">
                        Asked by {inq.name} • {inq.created_at ? formatDate(inq.created_at) : 'Customer'}
                      </div>
                    </div>
                  </div>

                  {inq.replies && inq.replies.length > 0 ? (
                    <div className="pdp-replies-list">
                      {inq.replies.map((rep) => (
                        <div key={rep.id} className="pdp-reply-item">
                          <div className="pdp-reply-meta">
                            <span className="pdp-reply-author">
                              {rep.sender_name || 'Seller Response'}
                            </span>
                            <span className="pdp-reply-date">
                              {rep.created_at ? formatDate(rep.created_at) : 'Recently'}
                            </span>
                          </div>
                          <p className="pdp-reply-body">{rep.message}</p>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)', margin: '0.5rem 0 0 2rem', fontStyle: 'italic' }}>
                      Awaiting response from merchant.
                    </p>
                  )}
                </div>
              ))
            ) : (
              <div className="pdp-empty-inquiries">
                <p>Have questions about size, compatibility, or material?</p>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setIsSupportModalOpen(true)}
                  style={{ marginTop: '0.75rem', padding: '0.5rem 1.25rem' }}
                >
                  Ask the Merchant First
                </button>
              </div>
            )}
          </div>
        </section>

        {/* SECTION 7: Semantically Similar Products (Ollama nomic-embed-text) */}
        {(isSimilarLoading || similarProducts.length > 0) && (
          <section className="pdp-section pdp-related-section" aria-labelledby="similar-heading">
            <div className="pdp-section-header pdp-related-header-bar">
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                  <h2 id="similar-heading" className="pdp-section-title" style={{ margin: 0 }}>
                    Similar Items You Might Like
                  </h2>
                  {similarIsSemantic && (
                    <span className="pdp-ai-badge">
                      AI Semantic Match
                    </span>
                  )}
                </div>
                <p className="pdp-section-subtitle" style={{ marginTop: '0.25rem' }}>
                  {similarIsSemantic
                    ? `Semantically matched items based on features, styling, and specifications`
                    : `Curated recommendations from ${categoryTitle}`}
                </p>
              </div>
              <div className="pdp-scroll-header-actions">
                {!isSimilarLoading && similarProducts.length > 1 && (
                  <div className="pdp-scroll-controls" aria-label="Scroll similar items">
                    <button
                      type="button"
                      className="pdp-scroll-nav-btn"
                      onClick={() => scrollRow(similarRowRef, 'left')}
                      aria-label="Scroll left"
                    >
                      &lsaquo;
                    </button>
                    <button
                      type="button"
                      className="pdp-scroll-nav-btn"
                      onClick={() => scrollRow(similarRowRef, 'right')}
                      aria-label="Scroll right"
                    >
                      &rsaquo;
                    </button>
                  </div>
                )}
                {categoryObject && (
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => onSelectCategory(categoryObject)}
                    style={{ padding: '0.45rem 1.15rem', fontSize: '0.85rem' }}
                  >
                    View All in {categoryTitle} &rarr;
                  </button>
                )}
              </div>
            </div>

            {isSimilarLoading ? (
              <div
                className="pdp-scroll-track"
                role="region"
                aria-label="Loading similar products"
                style={{ opacity: 0.6 }}
              >
                {[1, 2, 3, 4].map((n) => (
                  <div
                    key={n}
                    className="product-card skeleton-card"
                    style={{
                      height: '320px',
                      borderRadius: '12px',
                      background: 'rgba(150, 150, 150, 0.08)',
                      animation: 'pulse 1.5s ease-in-out infinite',
                    }}
                  />
                ))}
              </div>
            ) : (
              <div
                ref={similarRowRef}
                className="pdp-scroll-track"
                role="region"
                aria-label={`Similar products for ${product.name}`}
              >
                {similarProducts.map((sim) => (
                  <ProductCard key={sim.id} product={sim} onSelectProduct={onSelectProduct} />
                ))}
              </div>
            )}
          </section>
        )}

        {/* SECTION 8: Personalized Picked For You (Recent Views + Cart/Wishlist/Orders Embeddings) */}
        {(isPickedForYouLoading || pickedForYouProducts.length > 0) && (
          <section className="pdp-section pdp-related-section" aria-labelledby="picked-for-you-heading">
            <div className="pdp-section-header pdp-related-header-bar">
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                  <h2 id="picked-for-you-heading" className="pdp-section-title" style={{ margin: 0 }}>
                    Picked For You
                  </h2>
                  <span className="pdp-ai-badge is-personalized">
                    {pickedForYouIsSemantic ? 'Inspired by Your Recent Views' : 'Personalized Picks'}
                  </span>
                </div>
                <p className="pdp-section-subtitle" style={{ marginTop: '0.25rem' }}>
                  {pickedForYouSource === 'hybrid'
                    ? 'Matched from your recently viewed items, bag, wishlist & past orders'
                    : pickedForYouSource === 'recent_views'
                      ? 'Inspired by products you recently viewed'
                      : 'Curated from your bag, wishlist & order activity'}
                </p>
              </div>
              {!isPickedForYouLoading && pickedForYouProducts.length > 1 && (
                <div className="pdp-scroll-controls" aria-label="Scroll personalized picks">
                  <button
                    type="button"
                    className="pdp-scroll-nav-btn"
                    onClick={() => scrollRow(pickedRowRef, 'left')}
                    aria-label="Scroll left"
                  >
                    &lsaquo;
                  </button>
                  <button
                    type="button"
                    className="pdp-scroll-nav-btn"
                    onClick={() => scrollRow(pickedRowRef, 'right')}
                    aria-label="Scroll right"
                  >
                    &rsaquo;
                  </button>
                </div>
              )}
            </div>

            {isPickedForYouLoading ? (
              <div
                className="pdp-scroll-track"
                role="region"
                aria-label="Loading personalized picks"
                style={{ opacity: 0.6 }}
              >
                {[1, 2, 3, 4].map((n) => (
                  <div
                    key={n}
                    className="product-card skeleton-card"
                    style={{
                      height: '320px',
                      borderRadius: '12px',
                      background: 'rgba(150, 150, 150, 0.08)',
                      animation: 'pulse 1.5s ease-in-out infinite',
                    }}
                  />
                ))}
              </div>
            ) : (
              <div
                ref={pickedRowRef}
                className="pdp-scroll-track"
                role="region"
                aria-label="Personalized picks for you"
              >
                {pickedForYouProducts.map((picked) => (
                  <ProductCard key={picked.id} product={picked} onSelectProduct={onSelectProduct} />
                ))}
              </div>
            )}
          </section>
        )}

        {/* SECTION 9: Recently Viewed Products */}
        {recentlyViewed.length > 0 && (
          <section className="pdp-section pdp-recent-section" aria-labelledby="recent-heading">
            <div className="pdp-section-header pdp-related-header-bar">
              <div>
                <h2 id="recent-heading" className="pdp-section-title">Recently Viewed</h2>
                <p className="pdp-section-subtitle">Pick up right where you left off</p>
              </div>
              {recentlyViewed.length > 1 && (
                <div className="pdp-scroll-controls" aria-label="Scroll recently viewed">
                  <button
                    type="button"
                    className="pdp-scroll-nav-btn"
                    onClick={() => scrollRow(recentRowRef, 'left')}
                    aria-label="Scroll left"
                  >
                    &lsaquo;
                  </button>
                  <button
                    type="button"
                    className="pdp-scroll-nav-btn"
                    onClick={() => scrollRow(recentRowRef, 'right')}
                    aria-label="Scroll right"
                  >
                    &rsaquo;
                  </button>
                </div>
              )}
            </div>

            <div
              ref={recentRowRef}
              className="pdp-scroll-track"
              role="region"
              aria-label="Recently viewed products"
            >
              {recentlyViewed.map((rec) => (
                <ProductCard key={rec.id} product={rec} onSelectProduct={onSelectProduct} />
              ))}
            </div>
          </section>
        )}
      </div>

      {/* MOBILE STICKY PURCHASE BOTTOM BAR */}
      <div className="pdp-mobile-sticky-bar" aria-label="Quick purchase actions">
        <div className="pdp-sticky-price-box">
          <div style={{ display: 'flex', alignItems: 'baseline', gap: '0.4rem' }}>
            <span className="pdp-sticky-price">{priceMetrics.formattedPrice}</span>
            {priceMetrics.hasDiscount && priceMetrics.originalPrice && (
              <span className="pdp-sticky-original-price">{formatPrice(priceMetrics.originalPrice)}</span>
            )}
          </div>
        </div>
        <div className="pdp-sticky-cta-group">
          <button
            type="button"
            className="pdp-sticky-btn-cart"
            onClick={handleAddToCart}
            disabled={isOutOfStock}
          >
            Add to Bag
          </button>
          <button
            type="button"
            className="pdp-sticky-btn-buy"
            onClick={handleBuyNow}
            disabled={isOutOfStock}
          >
            Buy Now
          </button>
        </div>
      </div>

      {/* FULLSCREEN LIGHTBOX MODAL */}
      {isLightboxOpen && (
        <div className="pdp-lightbox-overlay" role="dialog" aria-modal="true" aria-label="Full-screen image viewer">
          <div className="pdp-lightbox-content">
            <button
              type="button"
              className="pdp-lightbox-close"
              onClick={() => setIsLightboxOpen(false)}
              aria-label="Close fullscreen view"
            >
              ×
            </button>

            <img src={currentDisplayImage} alt={product.name} className="pdp-lightbox-img" />

            {galleryImages.length > 1 && (
              <div className="pdp-lightbox-nav">
                <button
                  type="button"
                  className="pdp-lightbox-arrow"
                  onClick={() => setActiveImageIndex((prev) => Math.max(0, prev - 1))}
                  disabled={activeImageIndex <= 0}
                  aria-label="Previous image"
                >
                  ‹
                </button>
                <span className="pdp-lightbox-counter">
                  {activeImageIndex + 1} / {galleryImages.length}
                </span>
                <button
                  type="button"
                  className="pdp-lightbox-arrow"
                  onClick={() => setActiveImageIndex((prev) => Math.min(galleryImages.length - 1, prev + 1))}
                  disabled={activeImageIndex >= galleryImages.length - 1}
                  aria-label="Next image"
                >
                  ›
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* WRITE / EDIT REVIEW MODAL */}
      {isReviewModalOpen && (
        <div className="pdp-modal-overlay" role="dialog" aria-modal="true" aria-label="Review dialog">
          <div className="pdp-modal-card">
            <div className="pdp-modal-header">
              <h3 className="pdp-modal-title">
                {reviewModalMode === 'EDIT' ? 'Edit Your Review' : `Write a Review for ${product.name}`}
              </h3>
              <button
                type="button"
                className="pdp-modal-close"
                onClick={() => setIsReviewModalOpen(false)}
                aria-label="Close dialog"
              >
                ×
              </button>
            </div>

            <form onSubmit={handleSubmitReview} className="pdp-review-form">
              {reviewFormError && (
                <div className="pdp-form-error" role="alert">{reviewFormError}</div>
              )}

              <div className="pdp-form-group">
                <label className="pdp-form-label">Overall Rating</label>
                <div className="pdp-star-picker" role="radiogroup" aria-label="Choose star rating">
                  {[1, 2, 3, 4, 5].map((star) => (
                    <button
                      key={star}
                      type="button"
                      className={`pdp-star-btn ${star <= reviewRating ? 'is-lit' : ''}`}
                      onClick={() => setReviewRating(star)}
                      aria-label={`${star} star`}
                    >
                      ★
                    </button>
                  ))}
                  <span className="pdp-star-picker-text">{reviewRating} out of 5 stars</span>
                </div>
              </div>

              <div className="pdp-form-group">
                <label className="pdp-form-label" htmlFor="review-title">Review Headline</label>
                <input
                  id="review-title"
                  type="text"
                  className="pdp-form-input"
                  placeholder="e.g. Exceptional craftsmanship, truly pleased"
                  value={reviewTitle}
                  onChange={(e) => setReviewTitle(e.target.value)}
                  maxLength={100}
                  required
                />
              </div>

              <div className="pdp-form-group">
                <label className="pdp-form-label" htmlFor="review-comment">Detailed Feedback</label>
                <textarea
                  id="review-comment"
                  className="pdp-form-textarea"
                  placeholder="Describe the build quality, sizing accuracy, and overall experience..."
                  value={reviewComment}
                  onChange={(e) => setReviewComment(e.target.value)}
                  rows={4}
                  required
                />
              </div>

              <div className="pdp-modal-actions">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setIsReviewModalOpen(false)}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn-primary"
                  disabled={isSubmittingReview}
                >
                  {isSubmittingReview
                    ? 'Saving...'
                    : reviewModalMode === 'EDIT'
                    ? 'Update Review'
                    : 'Post Review'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* SIZE GUIDE MODAL */}
      {isSizeGuideOpen && (
        <div className="pdp-modal-overlay" role="dialog" aria-modal="true" aria-label="Garment size guide">
          <div className="pdp-modal-card">
            <div className="pdp-modal-header">
              <h3 className="pdp-modal-title">Standard Apparel Size Chart</h3>
              <button
                type="button"
                className="pdp-modal-close"
                onClick={() => setIsSizeGuideOpen(false)}
                aria-label="Close size guide"
              >
                ×
              </button>
            </div>
            <div className="pdp-size-chart-table">
              <table>
                <thead>
                  <tr>
                    <th>Size</th>
                    <th>Chest (in)</th>
                    <th>Waist (in)</th>
                    <th>Length (in)</th>
                  </tr>
                </thead>
                <tbody>
                  <tr><td>XS</td><td>34 - 36</td><td>28 - 30</td><td>27</td></tr>
                  <tr><td>S</td><td>36 - 38</td><td>30 - 32</td><td>28</td></tr>
                  <tr><td>M</td><td>38 - 40</td><td>32 - 34</td><td>29</td></tr>
                  <tr><td>L</td><td>40 - 42</td><td>34 - 36</td><td>30</td></tr>
                  <tr><td>XL</td><td>42 - 44</td><td>36 - 38</td><td>31</td></tr>
                  <tr><td>XXL</td><td>44 - 46</td><td>38 - 40</td><td>32</td></tr>
                </tbody>
              </table>
            </div>
            <p className="pdp-size-note">Measurements are taken in inches across flat garment.</p>
          </div>
        </div>
      )}

      {/* CUSTOMER SUPPORT MODAL FOR PRODUCT INQUIRIES */}
      <ContactSupportModal
        isOpen={isSupportModalOpen}
        onClose={() => setIsSupportModalOpen(false)}
        currentUser={currentUser || null}
        initialSubject={`Product Inquiry ${product.id}: ${product.name}`}
        productId={product.id}
        onSubmitted={() => {
          refreshInquiries()
          showToast('Your inquiry has been submitted!')
        }}
      />

      {/* AI SIDE-BY-SIDE COMPARISON MODAL */}
      <ProductCompareModal
        key={product.id}
        isOpen={isCompareOpen}
        isLoading={isCompareLoading}
        error={compareError}
        data={activeCompareData}
        sourceProductId={product.id}
        onCompareWithIds={(ids) => handleOpenCompare(ids)}
        onClose={() => setIsCompareOpen(false)}
        onSelectProductId={(pid) => {
          const found = similarProducts.find((s) => s.id === pid) || allProducts.find((a) => a.id === pid)
          if (found) {
            onSelectProduct(found)
          } else {
            window.location.href = `/products/${pid}`
          }
        }}
      />
    </main>
  )
}
