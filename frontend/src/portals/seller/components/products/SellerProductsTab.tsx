import { useState, useEffect, useId, useMemo, useCallback } from 'react'
import type {
  SellerProduct,
  SellerCategory,
  SellerProductVariant,
  ProductCreatePayload,
  ProductUpdatePayload,
  BulkPricePreviewResponse,
} from '../../types'
import {
  getSellerProduct,
  getSellerProductVariants,
  createSellerProductVariant,
  updateSellerProductVariant,
  deleteSellerProductVariant,
  bulkUpdateProductPrices,
  previewBulkPriceUpdate,
} from '../../services/sellerService'
import { API_BASE_URL } from '../../../../shared/constants/auth'
import { formatPrice } from '../../../../shared/utils/currency'
import { SellerNotification } from '../notifications/SellerNotification'
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification'
import { SellerPagination } from '../SellerPagination'
import { MultipleImageManager } from './MultipleImageManager'
import { AIListingGeneratorSection, type SpecEntry } from './AIListingGeneratorSection'

function resolveImageUrl(url?: string | null): string {
  if (!url) return ''
  if (url.startsWith('http://') || url.startsWith('https://') || url.startsWith('data:')) {
    return url
  }
  const cleanBase = API_BASE_URL.replace(/\/+$/, '')
  const cleanPath = url.startsWith('/') ? url : `/${url}`
  return `${cleanBase}${cleanPath}`
}

function isValidProductImageUrl(url?: string | null): boolean {
  if (!url || !url.trim()) return true // Optional image field
  const trimmed = url.trim()
  // Local uploaded image path (e.g. /uploads/products/...)
  if (trimmed.startsWith('/uploads/') || trimmed.startsWith('uploads/')) {
    return true
  }
  // External HTTP/HTTPS URL or data URI
  if (/^https?:\/\/.+/i.test(trimmed) || /^data:image\/.+/i.test(trimmed)) {
    return true
  }
  return false
}

interface SellerProductsTabProps {
  products: SellerProduct[]
  totalProducts?: number
  categories: SellerCategory[]
  isLoading: boolean
  error: string | null
  targetStatus?: 'ALL' | 'ACTIVE' | 'INACTIVE' | null
  targetSearch?: string | null
  onCreateProduct: (payload: ProductCreatePayload) => Promise<void>
  onUpdateProduct: (id: number, payload: ProductUpdatePayload) => Promise<void>
  onDeleteProduct: (id: number) => Promise<void>
  onRefreshProducts?: () => Promise<void>
  onProductsQuery?: (
    page: number,
    pageSize: number,
    categoryId?: number,
    status?: 'ALL' | 'ACTIVE' | 'INACTIVE',
    search?: string
  ) => Promise<void>
  isAddModalOpen: boolean
  setIsAddModalOpen: (open: boolean) => void
}

export function SellerProductsTab({
  products,
  totalProducts,
  categories,
  isLoading,
  error,
  targetStatus: initialTargetStatus,
  targetSearch: initialTargetSearch,
  onCreateProduct,
  onUpdateProduct,
  onDeleteProduct,
  onRefreshProducts,
  onProductsQuery,
  isAddModalOpen,
  setIsAddModalOpen,
}: SellerProductsTabProps) {
  const [searchTerm, setSearchTerm] = useState(initialTargetSearch || '')
  const [debouncedSearchTerm, setDebouncedSearchTerm] = useState(initialTargetSearch || '')
  const [selectedCategory, setSelectedCategory] = useState<number | 'ALL'>('ALL')
  const [statusFilter, setStatusFilter] = useState<'ALL' | 'ACTIVE' | 'INACTIVE'>(initialTargetStatus || 'ALL')
  const [currentPage, setCurrentPage] = useState<number>(1)
  const pageSize = 10

  // Debounce search input by 300ms
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearchTerm(searchTerm)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchTerm])

  // Sync with incoming target status navigation during render
  const normalizedTargetStatus = initialTargetStatus || null
  const [prevTargetStatus, setPrevTargetStatus] = useState<'ALL' | 'ACTIVE' | 'INACTIVE' | null>(normalizedTargetStatus)
  if (normalizedTargetStatus !== prevTargetStatus) {
    setPrevTargetStatus(normalizedTargetStatus)
    setStatusFilter(normalizedTargetStatus || 'ALL')
    setCurrentPage(1)
  }

  // Sync with incoming target search navigation during render
  const normalizedTargetSearch = initialTargetSearch || null
  const [prevTargetSearch, setPrevTargetSearch] = useState<string | null>(normalizedTargetSearch)
  if (normalizedTargetSearch !== prevTargetSearch) {
    setPrevTargetSearch(normalizedTargetSearch)
    setSearchTerm(normalizedTargetSearch || '')
    setDebouncedSearchTerm(normalizedTargetSearch || '')
    setCurrentPage(1)
  }

  // Trigger server-side query when pagination or filters change
  useEffect(() => {
    if (onProductsQuery) {
      void onProductsQuery(
        currentPage,
        pageSize,
        selectedCategory === 'ALL' ? undefined : selectedCategory,
        statusFilter,
        debouncedSearchTerm
      )
    }
  }, [onProductsQuery, currentPage, pageSize, selectedCategory, statusFilter, debouncedSearchTerm])

  // Edit product modal state
  const [editingProduct, setEditingProduct] = useState<SellerProduct | null>(null)

  // Form states
  const [formName, setFormName] = useState('')
  const [formDesc, setFormDesc] = useState('')
  const [formSpecs, setFormSpecs] = useState<SpecEntry[]>([])
  const [formPrice, setFormPrice] = useState('')
  const [formCostPrice, setFormCostPrice] = useState('')
  const [formCategory, setFormCategory] = useState<number>(categories[0]?.id || 1)
  const [formSku, setFormSku] = useState('')
  const [formImage, setFormImage] = useState('')
  const [formImages, setFormImages] = useState<string[]>([])
  const [formStock, setFormStock] = useState('10')
  const [formIsActive, setFormIsActive] = useState(true)
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  // Variant management state
  const [managingVariantProduct, setManagingVariantProduct] = useState<SellerProduct | null>(null)
  const [productVariants, setProductVariants] = useState<SellerProductVariant[]>([])
  const [isLoadingVariants, setIsLoadingVariants] = useState(false)
  const [variantModalError, setVariantModalError] = useState<string | null>(null)
  const [variantModalSuccess, setVariantModalSuccess] = useState<string | null>(null)

  // New variant form state
  const [newVariantSku, setNewVariantSku] = useState('')
  const [newVariantTitle, setNewVariantTitle] = useState('')
  const [newVariantPrice, setNewVariantPrice] = useState('')
  const [newVariantStock, setNewVariantStock] = useState('10')
  const [newVariantSize, setNewVariantSize] = useState('')
  const [newVariantColor, setNewVariantColor] = useState('')
  const [isAddingVariant, setIsAddingVariant] = useState(false)

  // Edit variant modal state
  const [editingVariant, setEditingVariant] = useState<SellerProductVariant | null>(null)
  const [editVariantSku, setEditVariantSku] = useState('')
  const [editVariantTitle, setEditVariantTitle] = useState('')
  const [editVariantPrice, setEditVariantPrice] = useState('')
  const [editVariantStock, setEditVariantStock] = useState('')
  const [editVariantSize, setEditVariantSize] = useState('')
  const [editVariantColor, setEditVariantColor] = useState('')
  const [editVariantIsActive, setEditVariantIsActive] = useState(true)
  const [editVariantImages, setEditVariantImages] = useState<string[]>([])
  const [isUpdatingVariant, setIsUpdatingVariant] = useState(false)
  const [editVariantError, setEditVariantError] = useState<string | null>(null)

  // Lightbox zoom preview state
  const [zoomedImage, setZoomedImage] = useState<{ url: string; name: string } | null>(null)

  // Bulk Price Update modal state
  const [isBulkPriceModalOpen, setIsBulkPriceModalOpen] = useState(false)
  const [bulkCategory, setBulkCategory] = useState<number | 'ALL'>('ALL')
  const [bulkMode, setBulkMode] = useState<'PERCENTAGE' | 'FIXED'>('PERCENTAGE')
  const [bulkValue, setBulkValue] = useState('')
  const [isBulkUpdating, setIsBulkUpdating] = useState(false)
  const [isConfirmingBulk, setIsConfirmingBulk] = useState(false)
  const [bulkError, setBulkError] = useState<string | null>(null)
  const [bulkPreviewResult, setBulkPreviewResult] = useState<BulkPricePreviewResponse | null>(null)
  const [isLoadingBulkPreview, setIsLoadingBulkPreview] = useState(false)

  const handleCloseBulkPriceModal = useCallback(() => {
    if (isBulkUpdating) return
    setIsBulkPriceModalOpen(false)
    setIsConfirmingBulk(false)
    setBulkPreviewResult(null)
    setIsLoadingBulkPreview(false)
    setBulkError(null)
  }, [isBulkUpdating])

  // Fetch full-catalog preview for bulk price update
  useEffect(() => {
    if (!isBulkPriceModalOpen) {
      return
    }

    let active = true
    Promise.resolve().then(() => {
      if (active) setIsLoadingBulkPreview(true)
    })

    const val = parseFloat(bulkValue)
    const isValValid = !isNaN(val) && val !== 0
    const pct = isValValid && bulkMode === 'PERCENTAGE' ? val : undefined
    const fix = isValValid && bulkMode === 'FIXED' ? val : undefined
    const catId = bulkCategory === 'ALL' ? undefined : bulkCategory

    const timer = setTimeout(() => {
      previewBulkPriceUpdate({
        category_id: catId,
        percentage_change: pct,
        fixed_change: fix,
      })
        .then((res) => {
          if (active) {
            setBulkPreviewResult(res)
            setIsLoadingBulkPreview(false)
          }
        })
        .catch((err) => {
          console.error('Failed to preview bulk price update:', err)
          if (active) setIsLoadingBulkPreview(false)
        })
    }, 150)

    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [isBulkPriceModalOpen, bulkCategory, bulkMode, bulkValue])

  // Escape key handler for all product modals
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (zoomedImage) {
          setZoomedImage(null)
        } else if (editingVariant && !isUpdatingVariant) {
          setEditingVariant(null)
          setEditVariantError(null)
        } else if (managingVariantProduct) {
          setManagingVariantProduct(null)
        } else if (isBulkPriceModalOpen && !isBulkUpdating) {
          if (isConfirmingBulk) {
            setIsConfirmingBulk(false)
          } else {
            handleCloseBulkPriceModal()
          }
        } else if (editingProduct && !isSubmitting) {
          setEditingProduct(null)
        } else if (isAddModalOpen && !isSubmitting) {
          setIsAddModalOpen(false)
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [zoomedImage, editingVariant, isUpdatingVariant, managingVariantProduct, isBulkPriceModalOpen, isConfirmingBulk, isBulkUpdating, handleCloseBulkPriceModal, editingProduct, isAddModalOpen, setIsAddModalOpen, isSubmitting])

  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3500)

  // Categories derived strictly from the authenticated seller's listed products
  const sellerCategories = useMemo(() => {
    const map = new Map<number, { id: number; name: string; count: number }>()
    for (const p of products) {
      const existing = map.get(p.category_id)
      const catName = categories.find((c) => c.id === p.category_id)?.name || p.category_name || `Category ${p.category_id}`
      if (existing) {
        existing.count += 1
      } else {
        map.set(p.category_id, { id: p.category_id, name: catName, count: 1 })
      }
    }
    return Array.from(map.values())
  }, [products, categories])

  // Products eligible under currently chosen category
  const affectedProducts = useMemo(() => {
    if (bulkCategory === 'ALL') {
      return products
    }
    return products.filter((p) => p.category_id === bulkCategory)
  }, [products, bulkCategory])

  const parsedBulkValue = parseFloat(bulkValue)
  const isValidBulkValue = !isNaN(parsedBulkValue) && parsedBulkValue !== 0

  // Calculate live preview of old and new prices and validate non-positive prices
  const previewData = useMemo(() => {
    const items = affectedProducts.map((p) => {
      const currentPrice = Number(p.price)
      let newPrice: number
      let diff: number
      let isInvalid = false

      if (isValidBulkValue) {
        if (bulkMode === 'PERCENTAGE') {
          newPrice = Math.round(currentPrice * (1 + parsedBulkValue / 100) * 100) / 100
        } else {
          newPrice = Math.round((currentPrice + parsedBulkValue) * 100) / 100
        }
        diff = Math.round((newPrice - currentPrice) * 100) / 100
        isInvalid = newPrice <= 0
      } else {
        newPrice = currentPrice
        diff = 0
      }

      return {
        id: p.id,
        name: p.name,
        sku: p.sku,
        imageUrl: p.image_url,
        currentPrice,
        newPrice,
        diff,
        isInvalid,
      }
    })
    const invalidItems = items.filter((it) => it.isInvalid)
    return {
      items,
      hasInvalidPrice: invalidItems.length > 0,
      invalidItems,
    }
  }, [affectedProducts, bulkMode, parsedBulkValue, isValidBulkValue])

  // Full catalog preview prioritized over page-limited local state
  const effectivePreview = useMemo(() => {
    if (bulkPreviewResult) {
      const items = bulkPreviewResult.items.map((it) => ({
        id: it.id,
        name: it.name,
        sku: it.sku,
        imageUrl: it.image_url,
        currentPrice: it.current_price,
        newPrice: it.new_price,
        diff: it.diff,
        isInvalid: it.is_invalid,
      }))
      const invalidItems = items.filter((it) => it.isInvalid)
      return {
        totalCount: bulkPreviewResult.total_affected,
        items,
        hasInvalidPrice: bulkPreviewResult.has_invalid_price,
        invalidItems,
      }
    }
    return {
      totalCount: affectedProducts.length,
      items: previewData.items,
      hasInvalidPrice: previewData.hasInvalidPrice,
      invalidItems: previewData.invalidItems,
    }
  }, [bulkPreviewResult, affectedProducts.length, previewData])

  // Handle Bulk Price Update Submission
  const handleBulkPriceSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBulkError(null)

    if (effectivePreview.totalCount === 0) {
      setBulkError('No eligible products found for the selected category.')
      return
    }

    const val = parseFloat(bulkValue)
    if (isNaN(val) || val === 0) {
      setBulkError('Please enter a non-zero adjustment amount.')
      return
    }

    if (effectivePreview.hasInvalidPrice) {
      const sample = effectivePreview.invalidItems[0]
      setBulkError(
        `Price adjustment results in invalid price (<= ₹0) for "${sample?.name || 'product'}". Prices must remain at least ₹0.01.`
      )
      return
    }

    if (!isConfirmingBulk) {
      setIsConfirmingBulk(true)
      return
    }

    setIsBulkUpdating(true)
    try {
      const res = await bulkUpdateProductPrices({
        category_id: bulkCategory === 'ALL' ? undefined : bulkCategory,
        percentage_change: bulkMode === 'PERCENTAGE' ? val : undefined,
        fixed_change: bulkMode === 'FIXED' ? val : undefined,
      })
      showSuccess(res.message || `Updated prices for ${res.updated_count} products.`)
      handleCloseBulkPriceModal()
      setBulkValue('')
      if (onRefreshProducts) {
        await onRefreshProducts()
      }
    } catch (err) {
      setBulkError(err instanceof Error ? err.message : 'Failed to update prices.')
      setIsConfirmingBulk(false)
    } finally {
      setIsBulkUpdating(false)
    }
  }

  const handleOpenVariantsModal = async (product: SellerProduct) => {
    setManagingVariantProduct(product)
    setVariantModalError(null)
    setVariantModalSuccess(null)
    setNewVariantSku(product.sku ? `${product.sku}-VAR` : '')
    setNewVariantTitle('')
    setNewVariantPrice(String(product.price))
    setNewVariantStock('10')
    setNewVariantSize('')
    setNewVariantColor('')
    setIsLoadingVariants(true)

    try {
      const vars = await getSellerProductVariants(product.id)
      setProductVariants(vars)
    } catch (err) {
      setVariantModalError(err instanceof Error ? err.message : 'Failed to load product variants.')
    } finally {
      setIsLoadingVariants(false)
    }
  }

  const handleCreateVariant = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!managingVariantProduct) return
    setVariantModalError(null)
    setVariantModalSuccess(null)

    if (!newVariantSku.trim() || !newVariantTitle.trim()) {
      setVariantModalError('SKU and variant title are required.')
      return
    }
    const priceNum = parseFloat(newVariantPrice)
    if (isNaN(priceNum) || priceNum <= 0) {
      setVariantModalError('Price must be greater than 0.')
      return
    }
    const stockNum = parseInt(newVariantStock, 10)
    if (isNaN(stockNum) || stockNum < 0) {
      setVariantModalError('Stock quantity cannot be negative.')
      return
    }

    const attributes: Record<string, string> = {}
    if (newVariantSize.trim()) attributes.size = newVariantSize.trim()
    if (newVariantColor.trim()) attributes.color = newVariantColor.trim()

    setIsAddingVariant(true)
    try {
      const created = await createSellerProductVariant(managingVariantProduct.id, {
        sku: newVariantSku.trim(),
        title: newVariantTitle.trim(),
        price: priceNum,
        stock_quantity: stockNum,
        attributes: Object.keys(attributes).length > 0 ? attributes : undefined,
        is_active: true,
      })
      setProductVariants((prev) => [...prev, created])
      setVariantModalSuccess(`Variant "${created.title}" added successfully!`)
      setNewVariantSku(managingVariantProduct.sku ? `${managingVariantProduct.sku}-VAR` : '')
      setNewVariantTitle('')
      setNewVariantStock('10')
      setNewVariantSize('')
      setNewVariantColor('')
      if (managingVariantProduct) {
        const updatedProd = await getSellerProduct(managingVariantProduct.id).catch(() => null)
        if (updatedProd) setManagingVariantProduct(updatedProd)
      }
      if (onRefreshProducts) await onRefreshProducts()
    } catch (err) {
      setVariantModalError(err instanceof Error ? err.message : 'Failed to create variant.')
    } finally {
      setIsAddingVariant(false)
    }
  }

  const handleStartEditVariant = (variant: SellerProductVariant) => {
    setEditingVariant(variant)
    setEditVariantSku(variant.sku || '')
    setEditVariantTitle(variant.title || '')
    setEditVariantPrice(String(variant.price ?? ''))
    setEditVariantStock(String(variant.stock_quantity ?? '0'))
    const attrs = (variant.attributes || {}) as Record<string, unknown>
    const sizeVal = attrs.size ?? attrs.Size ?? ''
    const colorVal = attrs.color ?? attrs.Color ?? ''
    setEditVariantSize(String(sizeVal || ''))
    setEditVariantColor(String(colorVal || ''))
    setEditVariantIsActive(Boolean(variant.is_active))

    // Resolve variant images: check variant.images array, then attrs.images, then attrs.image_url / attrs.image
    let existingImgs: string[] = []
    if (variant.images && Array.isArray(variant.images) && variant.images.length > 0) {
      existingImgs = [...variant.images]
    } else if (attrs.images && Array.isArray(attrs.images) && attrs.images.length > 0) {
      existingImgs = [...(attrs.images as string[])]
    } else if (attrs.image_url || attrs.image) {
      existingImgs = [String(attrs.image_url || attrs.image)]
    }
    setEditVariantImages(existingImgs)
    setEditVariantError(null)
  }

  const handleCloseEditVariant = () => {
    setEditingVariant(null)
    setEditVariantImages([])
    setEditVariantError(null)
  }

  const handleUpdateVariant = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editingVariant || !managingVariantProduct) return
    setEditVariantError(null)

    if (!editVariantSku.trim() || !editVariantTitle.trim()) {
      setEditVariantError('SKU and variant title are required.')
      return
    }
    const priceNum = parseFloat(editVariantPrice)
    if (isNaN(priceNum) || priceNum <= 0) {
      setEditVariantError('Price must be greater than 0.')
      return
    }
    const stockNum = parseInt(editVariantStock, 10)
    if (isNaN(stockNum) || stockNum < 0) {
      setEditVariantError('Stock quantity cannot be negative.')
      return
    }

    // Preserve existing extra attributes and update size & color
    const attributes: Record<string, unknown> = { ...(editingVariant.attributes || {}) }
    if (editVariantSize.trim()) {
      attributes.size = editVariantSize.trim()
    } else {
      delete attributes.size
      delete attributes.Size
    }
    if (editVariantColor.trim()) {
      attributes.color = editVariantColor.trim()
    } else {
      delete attributes.color
      delete attributes.Color
    }

    setIsUpdatingVariant(true)
    try {
      const updated = await updateSellerProductVariant(editingVariant.id, {
        sku: editVariantSku.trim(),
        title: editVariantTitle.trim(),
        price: priceNum,
        stock_quantity: stockNum,
        attributes: Object.keys(attributes).length > 0 ? attributes : undefined,
        is_active: editVariantIsActive,
        images: editVariantImages,
      })

      // Update in local state with guaranteed saved images
      const savedVariant: SellerProductVariant = {
        ...updated,
        images: updated.images && updated.images.length > 0 ? updated.images : editVariantImages,
      }
      setProductVariants((prev) => prev.map((v) => (v.id === updated.id ? savedVariant : v)))
      setVariantModalSuccess(`Variant "${updated.title}" updated successfully!`)
      setEditingVariant(null)
      setEditVariantImages([])

      // Re-fetch all variants from server for absolute synchronization
      if (managingVariantProduct) {
        getSellerProductVariants(managingVariantProduct.id)
          .then((freshVars) => {
            if (freshVars && Array.isArray(freshVars)) {
              setProductVariants(freshVars)
            }
          })
          .catch(() => { })
        const updatedProd = await getSellerProduct(managingVariantProduct.id).catch(() => null)
        if (updatedProd) setManagingVariantProduct(updatedProd)
      }
      if (onRefreshProducts) await onRefreshProducts()
    } catch (err) {
      setEditVariantError(err instanceof Error ? err.message : 'Failed to update variant.')
    } finally {
      setIsUpdatingVariant(false)
    }
  }

  const handleToggleVariantActive = async (variant: SellerProductVariant) => {
    try {
      const updated = await updateSellerProductVariant(variant.id, { is_active: !variant.is_active })
      setProductVariants((prev) => prev.map((v) => (v.id === variant.id ? updated : v)))
      if (managingVariantProduct) {
        const updatedProd = await getSellerProduct(managingVariantProduct.id).catch(() => null)
        if (updatedProd) setManagingVariantProduct(updatedProd)
      }
      if (onRefreshProducts) await onRefreshProducts()
    } catch (err) {
      setVariantModalError(err instanceof Error ? err.message : 'Failed to update variant status.')
    }
  }

  const handleDeleteVariant = async (variantId: number, title: string) => {
    if (!window.confirm(`Delete variant "${title}"?`)) return
    try {
      await deleteSellerProductVariant(variantId)
      setProductVariants((prev) => prev.filter((v) => v.id !== variantId))
      setVariantModalSuccess(`Variant "${title}" removed.`)
      if (managingVariantProduct) {
        const updatedProd = await getSellerProduct(managingVariantProduct.id).catch(() => null)
        if (updatedProd) setManagingVariantProduct(updatedProd)
      }
      if (onRefreshProducts) await onRefreshProducts()
    } catch (err) {
      setVariantModalError(err instanceof Error ? err.message : 'Failed to delete variant.')
    }
  }

  // Accessible unique IDs for form elements
  const addNameId = useId()
  const addCategoryId = useId()
  const addPriceId = useId()
  const addCostPriceId = useId()
  const addStockId = useId()
  const addSkuId = useId()
  const addDescId = useId()
  const addActiveId = useId()

  const editNameId = useId()
  const editCategoryId = useId()
  const editPriceId = useId()
  const editCostPriceId = useId()
  const editStockId = useId()
  const editSkuId = useId()
  const editDescId = useId()
  const editActiveId = useId()

  const handleOpenAddModal = () => {
    setFormName('')
    setFormDesc('')
    setFormSpecs([])
    setFormPrice('')
    setFormCostPrice('')
    setFormCategory(categories[0]?.id || 1)
    setFormSku('')
    setFormImage('')
    setFormImages([])
    setFormStock('10')
    setFormIsActive(true)
    setFormError(null)
    setIsAddModalOpen(true)
  }

  const handleOpenEditModal = (product: SellerProduct) => {
    setEditingProduct(product)
    setFormName(product.name)
    setFormDesc(product.description || '')
    const initialSpecs: SpecEntry[] =
      product.specifications && typeof product.specifications === 'object'
        ? Object.entries(product.specifications).map(([key, value]) => ({
            key,
            value: String(value),
          }))
        : []
    setFormSpecs(initialSpecs)
    setFormPrice(String(product.price))
    setFormCostPrice(product.cost_price !== undefined && product.cost_price !== null ? String(product.cost_price) : '')
    setFormCategory(product.category_id)
    setFormSku(product.sku || '')
    setFormImage(product.image_url || '')
    const initialImages = Array.isArray(product.images) && product.images.length > 0
      ? [...product.images]
      : product.image_url
        ? [product.image_url]
        : []
    setFormImages(initialImages)
    setFormStock(String(product.stock_quantity))
    setFormIsActive(product.is_active)
    setFormError(null)
  }

  const handleSubmitAdd = async (e: React.FormEvent) => {
    e.preventDefault()
    setFormError(null)

    if (!formName.trim()) {
      setFormError('Product name is required.')
      return
    }
    const priceNum = parseFloat(formPrice)
    if (isNaN(priceNum) || priceNum <= 0) {
      setFormError('Price must be a positive number greater than 0.')
      return
    }
    const costNum = formCostPrice ? parseFloat(formCostPrice) : undefined
    if (costNum !== undefined && (isNaN(costNum) || costNum < 0)) {
      setFormError('Cost price cannot be negative.')
      return
    }
    const stockNum = parseInt(formStock, 10)
    if (isNaN(stockNum) || stockNum < 0) {
      setFormError('Stock quantity cannot be negative.')
      return
    }
    if (formImage.trim() && !isValidProductImageUrl(formImage)) {
      setFormError('Please enter a valid image URL (http:// or https://) or upload an image file.')
      return
    }

    setIsSubmitting(true)
    try {
      const specsPayload: Record<string, string> = {}
      for (const item of formSpecs) {
        if (item.key.trim() && item.value.trim()) {
          specsPayload[item.key.trim()] = item.value.trim()
        }
      }
      const primaryImg = formImages[0] || (formImage.trim() || undefined)
      await onCreateProduct({
        name: formName.trim(),
        description: formDesc.trim() || undefined,
        price: priceNum,
        cost_price: costNum,
        category_id: formCategory,
        sku: formSku.trim() || undefined,
        image_url: primaryImg,
        images: formImages.length > 0 ? formImages : undefined,
        stock_quantity: stockNum,
        specifications: Object.keys(specsPayload).length > 0 ? specsPayload : undefined,
        is_active: formIsActive,
      })
      setIsAddModalOpen(false)
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Could not create product.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleSubmitEdit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editingProduct) return
    setFormError(null)

    if (!formName.trim()) {
      setFormError('Product name is required.')
      return
    }
    const priceNum = parseFloat(formPrice)
    if (isNaN(priceNum) || priceNum <= 0) {
      setFormError('Price must be greater than 0.')
      return
    }
    const costNum = formCostPrice ? parseFloat(formCostPrice) : null
    if (costNum !== null && (isNaN(costNum) || costNum < 0)) {
      setFormError('Cost price cannot be negative.')
      return
    }
    const hasVariants = Boolean(
      (editingProduct.variants_count && editingProduct.variants_count > 0) ||
      (editingProduct.variants && editingProduct.variants.length > 0)
    )
    const stockNum = parseInt(formStock, 10)
    if (!hasVariants && (isNaN(stockNum) || stockNum < 0)) {
      setFormError('Stock quantity cannot be negative.')
      return
    }
    if (formImage.trim() && !isValidProductImageUrl(formImage)) {
      setFormError('Please enter a valid image URL (http:// or https://) or upload an image file.')
      return
    }

    setIsSubmitting(true)
    try {
      const specsPayload: Record<string, string> = {}
      for (const item of formSpecs) {
        if (item.key.trim() && item.value.trim()) {
          specsPayload[item.key.trim()] = item.value.trim()
        }
      }
      const primaryImg = formImages[0] || (formImage.trim() || undefined)
      await onUpdateProduct(editingProduct.id, {
        name: formName.trim(),
        description: formDesc.trim() || undefined,
        price: priceNum,
        cost_price: costNum,
        category_id: formCategory,
        sku: formSku.trim() || undefined,
        image_url: primaryImg,
        images: formImages,
        stock_quantity: hasVariants ? undefined : stockNum,
        specifications: specsPayload,
        is_active: formIsActive,
      })
      setEditingProduct(null)
      if (onRefreshProducts) await onRefreshProducts()
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Could not update product.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleToggleActive = async (product: SellerProduct) => {
    if (!product.is_active && product.moderation_status === 'SUSPENDED') {
      showError(`Cannot activate listing: This product was suspended by administrators.${product.moderation_reason ? ` Reason: ${product.moderation_reason}` : ''}`)
      return
    }
    await onUpdateProduct(product.id, { is_active: !product.is_active })
  }

  // Filter products locally for instantaneous responsiveness when onProductsQuery is not provided
  const filteredProducts = useMemo(() => {
    if (onProductsQuery) return products
    return products.filter((p) => {
      if (selectedCategory !== 'ALL' && p.category_id !== selectedCategory) {
        return false
      }
      if (statusFilter === 'ACTIVE' && !p.is_active) return false
      if (statusFilter === 'INACTIVE' && p.is_active) return false
      if (searchTerm.trim()) {
        const q = searchTerm.toLowerCase()
        const matchesName = p.name.toLowerCase().includes(q)
        const matchesSku = p.sku ? p.sku.toLowerCase().includes(q) : false
        const matchesDesc = p.description ? p.description.toLowerCase().includes(q) : false
        const matchesCat = p.category_name ? p.category_name.toLowerCase().includes(q) : false
        if (!matchesName && !matchesSku && !matchesDesc && !matchesCat) return false
      }
      return true
    })
  }, [onProductsQuery, products, selectedCategory, statusFilter, searchTerm])

  const totalCount = onProductsQuery ? (totalProducts ?? products.length) : filteredProducts.length

  const editingHasVariants = Boolean(
    editingProduct &&
    ((editingProduct.variants_count && editingProduct.variants_count > 0) ||
      (editingProduct.variants && editingProduct.variants.length > 0))
  )

  return (
    <div className="seller-products">
      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />
      {/* Action / Filter Bar */}
      <div className="seller-card">
        <div className="seller-filter-bar">
          <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'center' }}>
            {/* Search Box */}
            <div className="seller-search-box">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#8D9088" strokeWidth="2">
                <circle cx="11" cy="11" r="8" />
                <path d="m21 21-4.3-4.3" />
              </svg>
              <input
                type="text"
                placeholder="Search products by title or SKU..."
                value={searchTerm}
                onChange={(e) => {
                  setSearchTerm(e.target.value)
                  setCurrentPage(1)
                }}
              />
            </div>

            {/* Category Dropdown */}
            <select
              className="seller-form-select"
              value={selectedCategory}
              onChange={(e) => {
                setSelectedCategory(e.target.value === 'ALL' ? 'ALL' : Number(e.target.value))
                setCurrentPage(1)
              }}
              style={{ padding: '0.42rem 0.8rem', fontSize: '0.8rem' }}
            >
              <option value="ALL">All Categories</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          </div>

          <div style={{ display: 'flex', gap: '0.6rem', alignItems: 'center', flexWrap: 'wrap' }}>
            {/* Status Pills */}
            <div className="seller-filter-tabs">
              <button
                type="button"
                className={`seller-filter-tab ${statusFilter === 'ALL' ? 'is-active' : ''}`}
                onClick={() => {
                  setStatusFilter('ALL')
                  setCurrentPage(1)
                }}
              >
                All
              </button>
              <button
                type="button"
                className={`seller-filter-tab ${statusFilter === 'ACTIVE' ? 'is-active' : ''}`}
                onClick={() => {
                  setStatusFilter('ACTIVE')
                  setCurrentPage(1)
                }}
              >
                Active
              </button>
              <button
                type="button"
                className={`seller-filter-tab ${statusFilter === 'INACTIVE' ? 'is-active' : ''}`}
                onClick={() => {
                  setStatusFilter('INACTIVE')
                  setCurrentPage(1)
                }}
              >
                Inactive
              </button>
            </div>

            <button
              type="button"
              className="seller-btn-secondary"
              onClick={() => setIsBulkPriceModalOpen(true)}
              title="Bulk update prices by percentage or fixed amount"
              style={{ fontSize: '0.8rem', padding: '0.45rem 0.75rem' }}
            >
              Bulk Price
            </button>

            <button
              type="button"
              className="seller-btn-primary"
              onClick={handleOpenAddModal}
              style={{ fontSize: '0.8rem', padding: '0.45rem 0.85rem' }}
            >
              <span>+</span> Add Product
            </button>
          </div>
        </div>

        {/* Product Table */}
        {isLoading ? (
          <div className="seller-loading-state">
            <div className="seller-spinner" />
            <p>Loading catalog items...</p>
          </div>
        ) : error ? (
          <div className="seller-empty-state">
            <p style={{ color: 'var(--status-danger-text, #EF4444)' }}>{error}</p>
          </div>
        ) : filteredProducts.length === 0 ? (
          <div className="seller-empty-state">
            <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#8D9088" strokeWidth="1.5">
              <path d="m7.5 4.27 9 5.15" />
              <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
            </svg>
            <h3>No products found</h3>
            <p>
              {products.length === 0
                ? "Your boutique doesn't have any products yet. Click 'Add Product' to get started."
                : 'No products match your search or filter criteria.'}
            </p>
            {products.length === 0 && (
              <button
                type="button"
                className="seller-btn-primary"
                onClick={handleOpenAddModal}
                style={{ marginTop: '0.5rem' }}
              >
                + Add First Product
              </button>
            )}
          </div>
        ) : (
          <div className="seller-table-container">
            <table className="seller-table">
              <thead>
                <tr>
                  <th>Product</th>
                  <th>Category</th>
                  <th>SKU</th>
                  <th>Price</th>
                  <th>Inventory</th>
                  <th>Status</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredProducts.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                        {p.image_url ? (
                          <img
                            src={resolveImageUrl(p.image_url)}
                            alt={p.name}
                            onClick={() => setZoomedImage({ url: resolveImageUrl(p.image_url), name: p.name })}
                            title="Click to zoom image"
                            style={{
                              width: '40px',
                              height: '40px',
                              borderRadius: '6px',
                              objectFit: 'cover',
                              cursor: 'pointer',
                              border: '1px solid var(--border-subtle, rgba(0,0,0,0.1))',
                            }}
                            onError={(e) => {
                              (e.target as HTMLElement).style.display = 'none'
                            }}
                          />
                        ) : (
                          <div
                            style={{
                              width: '40px',
                              height: '40px',
                              borderRadius: '6px',
                              backgroundColor: '#242522',
                              display: 'flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              color: 'var(--text-muted)',
                              fontSize: '0.75rem',
                            }}
                          >
                            IMG
                          </div>
                        )}
                        <div>
                          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{p.name}</div>
                          {Boolean(p.variants_count && p.variants_count > 0) && (
                            <span className="status-pill neutral" style={{ fontSize: '0.68rem', padding: '0.1rem 0.4rem', marginTop: '0.2rem', display: 'inline-block' }}>
                              {p.variants_count} {p.variants_count === 1 ? 'variant' : 'variants'}
                            </span>
                          )}
                          {p.description && (
                            <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: '220px' }}>
                              {p.description}
                            </div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td style={{ color: 'var(--text-secondary)' }}>{p.category_name || 'N/A'}</td>
                    <td style={{ color: 'var(--text-muted)', fontSize: '0.78rem' }}>{p.sku || '—'}</td>
                    <td style={{ fontWeight: 700, color: 'var(--color-primary-dark)' }}>
                      {p.variants_count && p.variants_count > 0 && p.min_variant_price != null
                        ? p.min_variant_price !== p.max_variant_price
                          ? `${formatPrice(p.min_variant_price)} – ${formatPrice(p.max_variant_price!)}`
                          : formatPrice(p.min_variant_price)
                        : formatPrice(p.price)}
                    </td>
                    <td>
                      <span
                        className={`status-pill ${p.stock_quantity === 0 ? 'danger' : p.stock_quantity <= 5 ? 'warning' : 'neutral'
                          }`}
                      >
                        {p.stock_quantity} in stock
                      </span>
                    </td>
                    <td>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem', alignItems: 'flex-start' }}>
                        <span className={`status-pill ${p.is_active ? 'success' : 'neutral'}`}>
                          {p.is_active ? 'Active' : 'Draft'}
                        </span>
                        {p.moderation_status === 'SUSPENDED' && (
                          <span
                            className="status-pill danger"
                            title={p.moderation_reason || 'Listing suspended by admin'}
                            style={{ fontSize: '0.7rem', padding: '0.15rem 0.4rem' }}
                          >
                            Suspended
                          </span>
                        )}
                      </div>
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      <div style={{ display: 'inline-flex', gap: '0.4rem', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                        <button
                          type="button"
                          className="seller-btn-secondary seller-btn-sm"
                          onClick={() => handleOpenVariantsModal(p)}
                          title="Manage SKU variants"
                        >
                          Variants {p.variants_count ? `(${p.variants_count})` : ''}
                        </button>
                        <button
                          type="button"
                          className="seller-btn-secondary seller-btn-sm"
                          onClick={() => handleOpenEditModal(p)}
                          title="Edit details"
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="seller-btn-secondary seller-btn-sm"
                          onClick={() => handleToggleActive(p)}
                          title={p.is_active ? 'Deactivate' : 'Publish'}
                        >
                          {p.is_active ? 'Deactivate' : 'Activate'}
                        </button>
                        <button
                          type="button"
                          className="seller-btn-secondary seller-btn-sm seller-btn-danger"
                          onClick={() => {
                            if (window.confirm(`Are you sure you want to delete "${p.name}"?`)) {
                              onDeleteProduct(p.id)
                            }
                          }}
                          title="Delete product"
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {totalCount > 0 && (
          <SellerPagination
            currentPage={currentPage}
            totalCount={totalCount}
            pageSize={pageSize}
            onPageChange={(page) => setCurrentPage(page)}
            itemLabel="products"
          />
        )}
      </div>

      {/* Add Product Modal */}
      {isAddModalOpen && (
        <div className="seller-modal-overlay">
          <div className="seller-modal-dialog">
            <div className="seller-modal-header">
              <h3 className="seller-modal-title">Add New Product</h3>
              <button
                type="button"
                className="seller-modal-close"
                onClick={() => setIsAddModalOpen(false)}
              >
                &times;
              </button>
            </div>

            <form onSubmit={handleSubmitAdd}>
              <div className="seller-modal-body">
                {formError && (
                  <div style={{ padding: '0.6rem 0.8rem', backgroundColor: 'var(--status-danger-bg, rgba(239, 68, 68, 0.15))', color: 'var(--status-danger-text, #F87171)', borderRadius: '6px', fontSize: '0.8rem' }}>
                    {formError}
                  </div>
                )}

                <div className="seller-form-group">
                  <label htmlFor={addNameId} className="seller-form-label">Product Name *</label>
                  <input
                    id={addNameId}
                    type="text"
                    className="seller-form-input"
                    placeholder="e.g. Handmade Ceramic Vase"
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    required
                  />
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                  <div className="seller-form-group">
                    <label htmlFor={addCategoryId} className="seller-form-label">Category *</label>
                    <select
                      id={addCategoryId}
                      className="seller-form-select"
                      value={formCategory}
                      onChange={(e) => setFormCategory(Number(e.target.value))}
                    >
                      {categories.map((c) => (
                        <option key={c.id} value={c.id}>{c.name}</option>
                      ))}
                    </select>
                  </div>

                  <div className="seller-form-group">
                    <label htmlFor={addPriceId} className="seller-form-label">Price (₹ INR) *</label>
                    <input
                      id={addPriceId}
                      type="number"
                      step="0.01"
                      min="0.01"
                      className="seller-form-input"
                      placeholder="29.99"
                      value={formPrice}
                      onChange={(e) => setFormPrice(e.target.value)}
                      required
                    />
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                  <div className="seller-form-group">
                    <label htmlFor={addCostPriceId} className="seller-form-label">Cost Price (₹ INR)</label>
                    <input
                      id={addCostPriceId}
                      type="number"
                      step="0.01"
                      min="0"
                      className="seller-form-input"
                      placeholder="Optional cost price"
                      value={formCostPrice}
                      onChange={(e) => setFormCostPrice(e.target.value)}
                    />
                  </div>

                  <div className="seller-form-group">
                    <label htmlFor={addStockId} className="seller-form-label">Initial Stock *</label>
                    <input
                      id={addStockId}
                      type="number"
                      min="0"
                      className="seller-form-input"
                      placeholder="10"
                      value={formStock}
                      onChange={(e) => setFormStock(e.target.value)}
                      required
                    />
                  </div>
                </div>

                <div className="seller-form-group">
                  <label htmlFor={addSkuId} className="seller-form-label">SKU (Stock Identifier)</label>
                  <input
                    id={addSkuId}
                    type="text"
                    className="seller-form-input"
                    placeholder="ART-VASE-01"
                    value={formSku}
                    onChange={(e) => setFormSku(e.target.value)}
                  />
                </div>

                <div className="seller-form-group">
                  <MultipleImageManager
                    label="Product Images"
                    images={formImages}
                    onChange={(imgs) => {
                      setFormImages(imgs)
                      if (imgs.length > 0) {
                        setFormImage(imgs[0])
                      } else {
                        setFormImage('')
                      }
                    }}
                    maxImages={10}
                    helpText="First image is the primary storefront & search image"
                  />
                </div>

                <AIListingGeneratorSection
                  descInputId={addDescId}
                  productTitle={formName}
                  categoryId={formCategory}
                  categoryName={categories.find((c) => c.id === formCategory)?.name}
                  description={formDesc}
                  onDescriptionChange={setFormDesc}
                  specs={formSpecs}
                  onSpecsChange={setFormSpecs}
                  disabled={isSubmitting}
                />

                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <input
                    id={addActiveId}
                    type="checkbox"
                    checked={formIsActive}
                    onChange={(e) => setFormIsActive(e.target.checked)}
                  />
                  <label htmlFor={addActiveId} style={{ fontSize: '0.84rem', color: 'var(--text-primary)', cursor: 'pointer' }}>
                    Publish product immediately to storefront
                  </label>
                </div>
              </div>

              <div className="seller-modal-footer">
                <button
                  type="button"
                  className="seller-btn-secondary"
                  onClick={() => setIsAddModalOpen(false)}
                  disabled={isSubmitting}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="seller-btn-primary"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? 'Creating...' : 'Create Product'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Product Modal */}
      {editingProduct && (
        <div className="seller-modal-overlay">
          <div className="seller-modal-dialog">
            <div className="seller-modal-header">
              <h3 className="seller-modal-title">Edit Product {editingProduct.id}</h3>
              <button
                type="button"
                className="seller-modal-close"
                onClick={() => setEditingProduct(null)}
              >
                &times;
              </button>
            </div>

            <form onSubmit={handleSubmitEdit}>
              <div className="seller-modal-body">
                {formError && (
                  <div style={{ padding: '0.6rem 0.8rem', backgroundColor: 'var(--status-danger-bg, rgba(239, 68, 68, 0.15))', color: 'var(--status-danger-text, #F87171)', borderRadius: '6px', fontSize: '0.8rem' }}>
                    {formError}
                  </div>
                )}

                <div className="seller-form-group">
                  <label htmlFor={editNameId} className="seller-form-label">Product Name *</label>
                  <input
                    id={editNameId}
                    type="text"
                    className="seller-form-input"
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    required
                  />
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                  <div className="seller-form-group">
                    <label htmlFor={editCategoryId} className="seller-form-label">Category *</label>
                    <select
                      id={editCategoryId}
                      className="seller-form-select"
                      value={formCategory}
                      onChange={(e) => setFormCategory(Number(e.target.value))}
                    >
                      {categories.map((c) => (
                        <option key={c.id} value={c.id}>{c.name}</option>
                      ))}
                    </select>
                  </div>

                  <div className="seller-form-group">
                    <label htmlFor={editPriceId} className="seller-form-label">Price (₹ INR) *</label>
                    <input
                      id={editPriceId}
                      type="number"
                      step="0.01"
                      min="0.01"
                      className="seller-form-input"
                      value={formPrice}
                      onChange={(e) => setFormPrice(e.target.value)}
                      required
                    />
                    {editingHasVariants && (
                      <p style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginTop: '0.25rem', marginBottom: 0 }}>
                        Parent base price. Modifying this will not alter variant-specific prices.
                      </p>
                    )}
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                  <div className="seller-form-group">
                    <label htmlFor={editCostPriceId} className="seller-form-label">Cost Price (₹ INR)</label>
                    <input
                      id={editCostPriceId}
                      type="number"
                      step="0.01"
                      min="0"
                      className="seller-form-input"
                      placeholder="Optional cost price"
                      value={formCostPrice}
                      onChange={(e) => setFormCostPrice(e.target.value)}
                    />
                  </div>

                  <div className="seller-form-group">
                    <label htmlFor={editStockId} className="seller-form-label">
                      Stock Quantity *
                      {editingHasVariants && (
                        <span style={{ marginLeft: '0.4rem', fontSize: '0.72rem', color: 'var(--text-muted)', fontWeight: 400 }}>
                          (Managed via Variants)
                        </span>
                      )}
                    </label>
                    <input
                      id={editStockId}
                      type="number"
                      min="0"
                      className="seller-form-input"
                      value={formStock}
                      onChange={(e) => setFormStock(e.target.value)}
                      required={!editingHasVariants}
                      disabled={editingHasVariants}
                      style={
                        editingHasVariants
                          ? { opacity: 0.7, cursor: 'not-allowed', backgroundColor: 'var(--bg-muted)' }
                          : undefined
                      }
                    />
                    {editingHasVariants && (
                      <p style={{ fontSize: '0.72rem', color: 'var(--text-muted)', marginTop: '0.25rem', marginBottom: 0 }}>
                        Total inventory ({formStock} units) is automatically synced from active variants. Edit variants directly to adjust stock.
                      </p>
                    )}
                  </div>
                </div>

                <div className="seller-form-group">
                  <label htmlFor={editSkuId} className="seller-form-label">SKU</label>
                  <input
                    id={editSkuId}
                    type="text"
                    className="seller-form-input"
                    value={formSku}
                    onChange={(e) => setFormSku(e.target.value)}
                  />
                </div>

                <div className="seller-form-group">
                  <MultipleImageManager
                    label="Product Images"
                    images={formImages}
                    onChange={(imgs) => {
                      setFormImages(imgs)
                      if (imgs.length > 0) {
                        setFormImage(imgs[0])
                      } else {
                        setFormImage('')
                      }
                    }}
                    maxImages={10}
                    helpText="First image is the primary storefront & search image"
                  />
                </div>

                <AIListingGeneratorSection
                  descInputId={editDescId}
                  productTitle={formName}
                  categoryId={formCategory}
                  categoryName={categories.find((c) => c.id === formCategory)?.name}
                  description={formDesc}
                  onDescriptionChange={setFormDesc}
                  specs={formSpecs}
                  onSpecsChange={setFormSpecs}
                  disabled={isSubmitting}
                />

                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <input
                    id={editActiveId}
                    type="checkbox"
                    checked={formIsActive}
                    onChange={(e) => setFormIsActive(e.target.checked)}
                  />
                  <label htmlFor={editActiveId} style={{ fontSize: '0.84rem', color: 'var(--text-primary)', cursor: 'pointer' }}>
                    Active on storefront
                  </label>
                </div>
              </div>

              <div className="seller-modal-footer">
                <button
                  type="button"
                  className="seller-btn-secondary"
                  onClick={() => setEditingProduct(null)}
                  disabled={isSubmitting}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="seller-btn-primary"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? 'Saving Changes...' : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Variants Modal */}
      {managingVariantProduct && (
        <div className="seller-modal-overlay">
          <div className="seller-modal-dialog" style={{ maxWidth: '780px', width: '92%' }}>
            <div className="seller-modal-header">
              <div>
                <h3 className="seller-modal-title">Product Variants — {managingVariantProduct.name}</h3>
                <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: 0, marginTop: '0.2rem' }}>
                  Manage individual sizes, colors, and SKU stocks for this listing.
                </p>
              </div>
              <button
                type="button"
                className="seller-modal-close"
                onClick={() => setManagingVariantProduct(null)}
              >
                &times;
              </button>
            </div>

            <div className="seller-modal-body" style={{ maxHeight: '70vh', overflowY: 'auto' }}>
              {variantModalError && (
                <div style={{ padding: '0.65rem 0.9rem', backgroundColor: 'rgba(239, 68, 68, 0.15)', color: '#F87171', borderRadius: '6px', fontSize: '0.82rem', marginBottom: '1rem' }}>
                  {variantModalError}
                </div>
              )}
              {variantModalSuccess && (
                <div style={{ padding: '0.65rem 0.9rem', backgroundColor: 'rgba(16, 185, 129, 0.15)', color: '#34D399', borderRadius: '6px', fontSize: '0.82rem', marginBottom: '1rem' }}>
                  {variantModalSuccess}
                </div>
              )}

              {/* Existing Variants Table */}
              <div style={{ marginBottom: '1.5rem' }}>
                <h4 style={{ fontSize: '0.9rem', fontWeight: 700, color: 'var(--text-primary)', marginBottom: '0.6rem' }}>
                  Configured Variants ({productVariants.length})
                </h4>

                {isLoadingVariants ? (
                  <div className="seller-loading-state" style={{ minHeight: '120px' }}>
                    <div className="seller-spinner" />
                    <p style={{ fontSize: '0.82rem' }}>Loading product variants...</p>
                  </div>
                ) : productVariants.length === 0 ? (
                  <div style={{ padding: '1.5rem', textAlign: 'center', backgroundColor: 'var(--bg-muted)', borderRadius: '8px', border: '1px solid var(--border-subtle)', color: 'var(--text-muted)', fontSize: '0.84rem' }}>
                    No variants created yet. This product currently uses standalone inventory ({managingVariantProduct.stock_quantity} units).
                  </div>
                ) : (
                  <div className="seller-table-container">
                    <table className="seller-table">
                      <thead>
                        <tr>
                          <th>Image</th>
                          <th>SKU</th>
                          <th>Title</th>
                          <th>Price</th>
                          <th>Stock</th>
                          <th>Status</th>
                          <th style={{ textAlign: 'right' }}>Actions</th>
                        </tr>
                      </thead>
                      <tbody>
                        {productVariants.map((v) => {
                          const vImgs = (v.images && v.images.length > 0)
                            ? v.images
                            : (Array.isArray(v.attributes?.images) && (v.attributes.images as string[]).length > 0)
                              ? (v.attributes.images as string[])
                              : []
                          const primaryImg = vImgs[0] || (v.attributes?.image_url as string) || (v.attributes?.image as string)
                          return (
                            <tr key={v.id}>
                              <td style={{ width: '48px', padding: '0.4rem' }}>
                                {primaryImg ? (
                                  <div style={{ position: 'relative', width: '36px', height: '36px' }}>
                                    <img
                                      src={resolveImageUrl(primaryImg)}
                                      alt={v.title}
                                      style={{
                                        width: '36px',
                                        height: '36px',
                                        objectFit: 'contain',
                                        borderRadius: '4px',
                                        border: '1px solid var(--border-subtle)',
                                        backgroundColor: 'var(--bg-surface)',
                                      }}
                                    />
                                    {vImgs.length > 1 && (
                                      <span
                                        style={{
                                          position: 'absolute',
                                          bottom: '-2px',
                                          right: '-2px',
                                          backgroundColor: 'var(--color-primary, #0284c7)',
                                          color: '#fff',
                                          fontSize: '0.6rem',
                                          fontWeight: 700,
                                          borderRadius: '6px',
                                          padding: '0 3px',
                                          lineHeight: '1.2',
                                        }}
                                      >
                                        +{vImgs.length}
                                      </span>
                                    )}
                                  </div>
                                ) : (
                                  <div
                                    style={{
                                      width: '36px',
                                      height: '36px',
                                      borderRadius: '4px',
                                      border: '1px dashed var(--border-subtle)',
                                      display: 'flex',
                                      alignItems: 'center',
                                      justifyContent: 'center',
                                      color: 'var(--text-muted)',
                                      fontSize: '0.65rem',
                                    }}
                                  >
                                    None
                                  </div>
                                )}
                              </td>
                              <td style={{ fontFamily: 'monospace', fontSize: '0.8rem', color: 'var(--text-muted)' }}>{v.sku}</td>
                              <td style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{v.title}</td>
                              <td style={{ color: 'var(--color-primary-dark)', fontWeight: 700 }}>{formatPrice(v.price)}</td>
                              <td>
                                <span className={`status-pill ${v.stock_quantity === 0 ? 'danger' : v.stock_quantity <= 5 ? 'warning' : 'neutral'}`}>
                                  {v.stock_quantity} units
                                </span>
                              </td>
                              <td>
                                <span className={`status-pill ${v.is_active ? 'success' : 'neutral'}`}>
                                  {v.is_active ? 'Active' : 'Disabled'}
                                </span>
                              </td>
                              <td style={{ textAlign: 'right' }}>
                                <div style={{ display: 'inline-flex', gap: '0.4rem' }}>
                                  <button
                                    type="button"
                                    className="seller-btn-secondary seller-btn-sm"
                                    onClick={() => handleStartEditVariant(v)}
                                    title="Edit variant details"
                                  >
                                    Edit
                                  </button>
                                  <button
                                    type="button"
                                    className="seller-btn-secondary seller-btn-sm"
                                    onClick={() => handleToggleVariantActive(v)}
                                    title={v.is_active ? 'Disable variant' : 'Enable variant'}
                                  >
                                    {v.is_active ? 'Disable' : 'Enable'}
                                  </button>
                                  <button
                                    type="button"
                                    className="seller-btn-secondary seller-btn-sm seller-btn-danger"
                                    onClick={() => handleDeleteVariant(v.id, v.title)}
                                    title="Delete variant"
                                  >
                                    Delete
                                  </button>
                                </div>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Add Variant Form */}
              <div style={{ padding: '1rem', backgroundColor: 'var(--bg-muted)', borderRadius: '8px', border: '1px solid var(--border-subtle)' }}>
                <h4 style={{ fontSize: '0.88rem', fontWeight: 700, color: 'var(--text-primary)', marginBottom: '0.75rem' }}>
                  + Add New Variant
                </h4>

                <form onSubmit={handleCreateVariant}>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.75rem', marginBottom: '0.75rem' }}>
                    <div>
                      <label className="seller-form-label" style={{ fontSize: '0.75rem' }}>Variant SKU *</label>
                      <input
                        type="text"
                        className="seller-form-input"
                        placeholder="e.g. TSHIRT-BLK-L"
                        value={newVariantSku}
                        onChange={(e) => setNewVariantSku(e.target.value)}
                        required
                        style={{ fontSize: '0.8rem' }}
                      />
                    </div>
                    <div>
                      <label className="seller-form-label" style={{ fontSize: '0.75rem' }}>Variant Title *</label>
                      <input
                        type="text"
                        className="seller-form-input"
                        placeholder="e.g. Large / Jet Black"
                        value={newVariantTitle}
                        onChange={(e) => setNewVariantTitle(e.target.value)}
                        required
                        style={{ fontSize: '0.8rem' }}
                      />
                    </div>
                    <div>
                      <label className="seller-form-label" style={{ fontSize: '0.75rem' }}>Price (₹ INR) *</label>
                      <input
                        type="number"
                        step="0.01"
                        min="0.01"
                        className="seller-form-input"
                        value={newVariantPrice}
                        onChange={(e) => setNewVariantPrice(e.target.value)}
                        required
                        style={{ fontSize: '0.8rem' }}
                      />
                    </div>
                    <div>
                      <label className="seller-form-label" style={{ fontSize: '0.75rem' }}>Initial Stock *</label>
                      <input
                        type="number"
                        min="0"
                        className="seller-form-input"
                        value={newVariantStock}
                        onChange={(e) => setNewVariantStock(e.target.value)}
                        required
                        style={{ fontSize: '0.8rem' }}
                      />
                    </div>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
                    <div>
                      <label className="seller-form-label" style={{ fontSize: '0.75rem' }}>Size (Optional)</label>
                      <input
                        type="text"
                        className="seller-form-input"
                        placeholder="e.g. S, M, L, XL, 42"
                        value={newVariantSize}
                        onChange={(e) => setNewVariantSize(e.target.value)}
                        style={{ fontSize: '0.8rem' }}
                      />
                    </div>
                    <div>
                      <label className="seller-form-label" style={{ fontSize: '0.75rem' }}>Color (Optional)</label>
                      <input
                        type="text"
                        className="seller-form-input"
                        placeholder="e.g. Onyx, Olive, Ivory"
                        value={newVariantColor}
                        onChange={(e) => setNewVariantColor(e.target.value)}
                        style={{ fontSize: '0.8rem' }}
                      />
                    </div>
                  </div>

                  <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '0.5rem' }}>
                    <button
                      type="submit"
                      className="seller-btn-primary seller-btn-sm"
                      disabled={isAddingVariant}
                    >
                      {isAddingVariant ? 'Adding...' : '+ Add Variant'}
                    </button>
                  </div>
                </form>
              </div>
            </div>

            <div className="seller-modal-footer">
              <button
                type="button"
                className="seller-btn-secondary"
                onClick={() => setManagingVariantProduct(null)}
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Edit Variant Modal */}
      {editingVariant && (
        <div
          className="seller-modal-overlay"
          style={{ zIndex: 1100 }}
          onClick={(e) => {
            if (e.target === e.currentTarget && !isUpdatingVariant) {
              handleCloseEditVariant()
            }
          }}
        >
          <div className="seller-modal-dialog" style={{ maxWidth: '580px' }}>
            <div className="seller-modal-header">
              <h3 className="seller-modal-title">Edit Variant: {editingVariant.title}</h3>
              <button
                type="button"
                className="seller-modal-close"
                onClick={handleCloseEditVariant}
                disabled={isUpdatingVariant}
                aria-label="Close edit variant modal"
              >
                &times;
              </button>
            </div>

            <form onSubmit={handleUpdateVariant}>
              <div className="seller-modal-body" style={{ gap: '0.85rem' }}>
                {editVariantError && (
                  <div className="seller-form-error" role="alert" style={{ margin: 0 }}>
                    {editVariantError}
                  </div>
                )}

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                  <div>
                    <label className="seller-form-label" style={{ fontSize: '0.78rem' }}>Variant SKU *</label>
                    <input
                      type="text"
                      className="seller-form-input"
                      value={editVariantSku}
                      onChange={(e) => setEditVariantSku(e.target.value)}
                      required
                      style={{ fontSize: '0.82rem' }}
                    />
                  </div>
                  <div>
                    <label className="seller-form-label" style={{ fontSize: '0.78rem' }}>Variant Title *</label>
                    <input
                      type="text"
                      className="seller-form-input"
                      value={editVariantTitle}
                      onChange={(e) => setEditVariantTitle(e.target.value)}
                      required
                      style={{ fontSize: '0.82rem' }}
                    />
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                  <div>
                    <label className="seller-form-label" style={{ fontSize: '0.78rem' }}>Price (₹ INR) *</label>
                    <input
                      type="number"
                      step="0.01"
                      min="0.01"
                      className="seller-form-input"
                      value={editVariantPrice}
                      onChange={(e) => setEditVariantPrice(e.target.value)}
                      required
                      style={{ fontSize: '0.82rem' }}
                    />
                  </div>
                  <div>
                    <label className="seller-form-label" style={{ fontSize: '0.78rem' }}>Stock Quantity *</label>
                    <input
                      type="number"
                      min="0"
                      className="seller-form-input"
                      value={editVariantStock}
                      onChange={(e) => setEditVariantStock(e.target.value)}
                      required
                      style={{ fontSize: '0.82rem' }}
                    />
                  </div>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                  <div>
                    <label className="seller-form-label" style={{ fontSize: '0.78rem' }}>Size (Optional)</label>
                    <input
                      type="text"
                      className="seller-form-input"
                      placeholder="e.g. S, M, L, XL, 42"
                      value={editVariantSize}
                      onChange={(e) => setEditVariantSize(e.target.value)}
                      style={{ fontSize: '0.82rem' }}
                    />
                  </div>
                  <div>
                    <label className="seller-form-label" style={{ fontSize: '0.78rem' }}>Color (Optional)</label>
                    <input
                      type="text"
                      className="seller-form-input"
                      placeholder="e.g. Onyx, Olive, Ivory"
                      value={editVariantColor}
                      onChange={(e) => setEditVariantColor(e.target.value)}
                      style={{ fontSize: '0.82rem' }}
                    />
                  </div>
                </div>

                {/* Variant Images Section */}
                  <MultipleImageManager
                    label="Variant Images"
                    images={editVariantImages}
                    onChange={(imgs) => setEditVariantImages(imgs)}
                    maxImages={6}
                    helpText="First image is the primary variant view"
                  />

                <div>
                  <label className="seller-form-label" style={{ fontSize: '0.78rem', marginBottom: '0.35rem' }}>Status</label>
                  <div style={{ display: 'flex', gap: '1.25rem', alignItems: 'center' }}>
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.82rem', cursor: 'pointer' }}>
                      <input
                        type="radio"
                        name="editVariantActive"
                        checked={editVariantIsActive}
                        onChange={() => setEditVariantIsActive(true)}
                      />
                      Active
                    </label>
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.82rem', cursor: 'pointer' }}>
                      <input
                        type="radio"
                        name="editVariantActive"
                        checked={!editVariantIsActive}
                        onChange={() => setEditVariantIsActive(false)}
                      />
                      Disabled (Inactive)
                    </label>
                  </div>
                </div>
              </div>

              <div className="seller-modal-footer">
                <button
                  type="button"
                  className="seller-btn-secondary"
                  onClick={handleCloseEditVariant}
                  disabled={isUpdatingVariant}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="seller-btn-primary"
                  disabled={isUpdatingVariant}
                >
                  {isUpdatingVariant ? 'Saving...' : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Lightbox Zoom Modal */}
      {zoomedImage && (
        <div
          className="seller-modal-overlay"
          onClick={() => setZoomedImage(null)}
          style={{ zIndex: 9999, display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(0,0,0,0.75)' }}
        >
          <div
            style={{
              position: 'relative',
              maxWidth: '90vw',
              maxHeight: '90vh',
              backgroundColor: 'var(--bg-surface, #ffffff)',
              borderRadius: '12px',
              overflow: 'hidden',
              boxShadow: 'var(--shadow-xl, 0 20px 25px -5px rgba(0,0,0,0.3))',
              display: 'flex',
              flexDirection: 'column',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.85rem 1.25rem', borderBottom: '1px solid var(--border-subtle)' }}>
              <div style={{ fontWeight: 700, fontSize: '0.92rem', color: 'var(--text-primary)' }}>
                {zoomedImage.name}
              </div>
              <button
                type="button"
                className="seller-modal-close"
                onClick={() => setZoomedImage(null)}
                style={{ fontSize: '1.25rem', lineHeight: 1, border: 'none', background: 'none', cursor: 'pointer', color: 'var(--text-muted)' }}
              >
                &times;
              </button>
            </div>
            <div style={{ padding: '1rem', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <img
                src={zoomedImage.url}
                alt={zoomedImage.name}
                style={{ maxWidth: '80vw', maxHeight: '70vh', objectFit: 'contain', borderRadius: '8px' }}
              />
            </div>
          </div>
        </div>
      )}

      {/* Bulk Price Update Modal */}
      {isBulkPriceModalOpen && (
        <div
          className="seller-modal-overlay"
          onClick={() => {
            if (!isBulkUpdating) {
              handleCloseBulkPriceModal()
            }
          }}
        >
          <div
            className="seller-modal-dialog"
            onClick={(e) => e.stopPropagation()}
            style={{
              maxWidth: '515px',
              width: '100%',
              backgroundColor: 'var(--seller-surface-bg, #FFFFFF)',
              borderRadius: '12px',
              padding: '1.5rem',
              boxShadow: '0 20px 25px -5px rgba(0, 0, 0, 0.1), 0 8px 10px -6px rgba(0, 0, 0, 0.1)',
              display: 'flex',
              flexDirection: 'column',
              boxSizing: 'border-box',
              border: '1px solid var(--seller-border-subtle, #E2E8F0)',
            }}
          >
            {/* Header matching reference screenshot */}
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                marginBottom: '1.25rem',
              }}
            >
              <h3
                style={{
                  margin: 0,
                  fontSize: '1.15rem',
                  fontWeight: 700,
                  color: 'var(--seller-text-primary, #0F172A)',
                  letterSpacing: '-0.01em',
                }}
              >
                {isConfirmingBulk ? 'Confirm Price Changes' : 'Bulk Price Update'}
              </h3>
              <button
                type="button"
                onClick={() => {
                  if (!isBulkUpdating) {
                    handleCloseBulkPriceModal()
                  }
                }}
                disabled={isBulkUpdating}
                aria-label="Close modal"
                style={{
                  background: 'none',
                  border: 'none',
                  color: 'var(--seller-text-muted, #94A3B8)',
                  fontSize: '1.15rem',
                  lineHeight: 1,
                  cursor: 'pointer',
                  padding: '0.2rem',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                &times;
              </button>
            </div>

            <form onSubmit={handleBulkPriceSubmit} style={{ display: 'flex', flexDirection: 'column' }}>
              {bulkError && (
                <div
                  style={{
                    padding: '0.5rem 0.75rem',
                    backgroundColor: '#FEF2F2',
                    color: '#EF4444',
                    borderRadius: '6px',
                    fontSize: '0.75rem',
                    marginBottom: '1rem',
                  }}
                >
                  {bulkError}
                </div>
              )}

              {isConfirmingBulk ? (
                /* Confirmation Step */
                <div style={{ display: 'flex', flexDirection: 'column' }}>
                  <div
                    style={{
                      padding: '0.65rem 0.85rem',
                      borderRadius: '8px',
                      backgroundColor: 'var(--seller-surface-hover, #F8FAFC)',
                      border: '1px solid var(--seller-border-subtle, #E2E8F0)',
                      fontSize: '0.8rem',
                      lineHeight: 1.45,
                      color: 'var(--seller-text-secondary, #334155)',
                      marginBottom: '1rem',
                    }}
                  >
                    You are about to update prices for <strong>{effectivePreview.totalCount}</strong> product
                    {effectivePreview.totalCount !== 1 ? 's' : ''} in{' '}
                    <strong>
                      {bulkCategory === 'ALL'
                        ? 'All Categories'
                        : sellerCategories.find((c) => c.id === bulkCategory)?.name || 'Selected Category'}
                    </strong>{' '}
                    by{' '}
                    <strong style={{ color: parsedBulkValue > 0 ? 'var(--status-success-text, #10B981)' : 'var(--status-danger-text, #EF4444)' }}>
                      {parsedBulkValue > 0 ? `+${parsedBulkValue}` : parsedBulkValue}
                      {bulkMode === 'PERCENTAGE' ? '%' : ' ₹'}
                    </strong>
                    . All changes will be executed in a single atomic database transaction across your full catalog.
                  </div>

                  <div
                    style={{
                      backgroundColor: 'var(--seller-surface-hover, #F4F3EE)',
                      borderRadius: '8px',
                      padding: '0.75rem 0.9rem',
                      marginBottom: '1.25rem',
                      border: '1px solid var(--seller-border-subtle, rgba(0,0,0,0.06))',
                    }}
                  >
                    <div
                      style={{
                        fontSize: '0.78rem',
                        fontWeight: 600,
                        color: 'var(--seller-text-primary, #334155)',
                        marginBottom: '0.45rem',
                      }}
                    >
                      Price Preview ({effectivePreview.totalCount} product{effectivePreview.totalCount !== 1 ? 's' : ''} eligible):
                    </div>
                    <div
                      style={{
                        maxHeight: '130px',
                        overflowY: 'auto',
                        paddingRight: '0.25rem',
                      }}
                    >
                      {effectivePreview.items.map((item) => (
                        <div
                          key={item.id}
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            padding: '0.22rem 0',
                            fontSize: '0.78rem',
                          }}
                        >
                          <span
                            style={{
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                              maxWidth: '240px',
                              color: 'var(--seller-text-secondary, #334155)',
                            }}
                            title={item.name}
                          >
                            {item.name}
                          </span>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexShrink: 0 }}>
                            <span style={{ textDecoration: 'line-through', color: 'var(--seller-text-muted, #94A3B8)', fontSize: '0.75rem' }}>
                              {formatPrice(item.currentPrice)}
                            </span>
                            <span
                              style={{
                                fontWeight: 700,
                                color: item.isInvalid ? 'var(--status-danger-text, #EF4444)' : 'var(--seller-text-primary, #0F172A)',
                                fontSize: '0.78rem',
                              }}
                            >
                              {formatPrice(item.newPrice)}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Confirmation Footer */}
                  <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '0.65rem' }}>
                    <button
                      type="button"
                      style={{
                        padding: '0.45rem 1.15rem',
                        fontSize: '0.8125rem',
                        fontWeight: 500,
                        color: 'var(--seller-text-secondary, #334155)',
                        backgroundColor: 'var(--seller-surface-bg, #FFFFFF)',
                        border: '1px solid var(--seller-border-subtle, #CBD5E1)',
                        borderRadius: '6px',
                        cursor: 'pointer',
                      }}
                      onClick={() => setIsConfirmingBulk(false)}
                      disabled={isBulkUpdating}
                    >
                      &larr; Back to Edit
                    </button>
                    <button
                      type="submit"
                      style={{
                        padding: '0.45rem 1.15rem',
                        fontSize: '0.8125rem',
                        fontWeight: 500,
                        color: 'var(--seller-primary-btn-text, #FFFFFF)',
                        backgroundColor: 'var(--seller-primary-btn-bg, #0F172A)',
                        border: 'none',
                        borderRadius: '6px',
                        cursor: isBulkUpdating ? 'not-allowed' : 'pointer',
                      }}
                      disabled={isBulkUpdating}
                    >
                      {isBulkUpdating ? 'Updating Prices...' : 'Confirm & Apply Updates'}
                    </button>
                  </div>
                </div>
              ) : (
                /* Configuration Form matching screenshot */
                <div style={{ display: 'flex', flexDirection: 'column' }}>
                  {/* 1. Target Category */}
                  <div style={{ marginBottom: '1rem' }}>
                    <label
                      style={{
                        display: 'block',
                        fontSize: '0.8125rem',
                        fontWeight: 600,
                        color: 'var(--seller-text-primary, #1E293B)',
                        marginBottom: '0.35rem',
                      }}
                    >
                      Target Category
                    </label>
                    <select
                      style={{
                        width: '100%',
                        height: '38px',
                        padding: '0 0.75rem',
                        fontSize: '0.875rem',
                        color: 'var(--seller-text-primary, #1E293B)',
                        backgroundColor: 'var(--seller-surface-bg, #FFFFFF)',
                        border: '1px solid var(--seller-border-subtle, #E2E8F0)',
                        borderRadius: '8px',
                        outline: 'none',
                        cursor: 'pointer',
                        boxSizing: 'border-box',
                      }}
                      value={bulkCategory}
                      onChange={(e) => {
                        setBulkCategory(e.target.value === 'ALL' ? 'ALL' : Number(e.target.value))
                        setBulkError(null)
                      }}
                    >
                      <option value="ALL">All Categories ({products.length} products)</option>
                      {sellerCategories.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name} ({c.count} product{c.count !== 1 ? 's' : ''})
                        </option>
                      ))}
                    </select>
                  </div>

                  {/* 2. Adjustment Type */}
                  <div style={{ marginBottom: '1rem' }}>
                    <label
                      style={{
                        display: 'block',
                        fontSize: '0.8125rem',
                        fontWeight: 600,
                        color: 'var(--seller-text-primary, #1E293B)',
                        marginBottom: '0.35rem',
                      }}
                    >
                      Adjustment Type
                    </label>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.5rem' }}>
                      <button
                        type="button"
                        style={{
                          height: '36px',
                          borderRadius: '6px',
                          fontSize: '0.8125rem',
                          fontWeight: bulkMode === 'PERCENTAGE' ? 600 : 500,
                          backgroundColor: bulkMode === 'PERCENTAGE' ? 'var(--seller-sidebar-active-bg, #0F172A)' : 'var(--seller-surface-bg, #FFFFFF)',
                          color: bulkMode === 'PERCENTAGE' ? 'var(--seller-sidebar-active-text, #FFFFFF)' : 'var(--seller-text-secondary, #334155)',
                          border: bulkMode === 'PERCENTAGE' ? '1px solid var(--seller-sidebar-active-bg, #0F172A)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
                          cursor: 'pointer',
                          transition: 'all 0.15s ease',
                        }}
                        onClick={() => {
                          setBulkMode('PERCENTAGE')
                          setBulkError(null)
                        }}
                      >
                        Percentage (%)
                      </button>
                      <button
                        type="button"
                        style={{
                          height: '36px',
                          borderRadius: '6px',
                          fontSize: '0.8125rem',
                          fontWeight: bulkMode === 'FIXED' ? 600 : 500,
                          backgroundColor: bulkMode === 'FIXED' ? 'var(--seller-sidebar-active-bg, #0F172A)' : 'var(--seller-surface-bg, #FFFFFF)',
                          color: bulkMode === 'FIXED' ? 'var(--seller-sidebar-active-text, #FFFFFF)' : 'var(--seller-text-secondary, #334155)',
                          border: bulkMode === 'FIXED' ? '1px solid var(--seller-sidebar-active-bg, #0F172A)' : '1px solid var(--seller-border-subtle, #E2E8F0)',
                          cursor: 'pointer',
                          transition: 'all 0.15s ease',
                        }}
                        onClick={() => {
                          setBulkMode('FIXED')
                          setBulkError(null)
                        }}
                      >
                        Fixed Amount (₹)
                      </button>
                    </div>
                  </div>

                  {/* 3. Percentage Change (%) / Fixed Amount Change (₹) */}
                  <div style={{ marginBottom: '1rem' }}>
                    <label
                      style={{
                        display: 'block',
                        fontSize: '0.8125rem',
                        fontWeight: 600,
                        color: 'var(--seller-text-primary, #1E293B)',
                        marginBottom: '0.35rem',
                      }}
                    >
                      {bulkMode === 'PERCENTAGE' ? 'Percentage Change (%)' : 'Fixed Amount Change (₹)'}
                    </label>
                    <input
                      type="number"
                      step={bulkMode === 'PERCENTAGE' ? '0.1' : '1'}
                      style={{
                        width: '100%',
                        height: '38px',
                        padding: '0 0.75rem',
                        fontSize: '0.875rem',
                        color: 'var(--seller-text-primary, #1E293B)',
                        backgroundColor: 'var(--seller-surface-bg, #FFFFFF)',
                        border: '1px solid var(--seller-border-subtle, #E2E8F0)',
                        borderRadius: '8px',
                        outline: 'none',
                        boxSizing: 'border-box',
                      }}
                      placeholder={
                        bulkMode === 'PERCENTAGE'
                          ? 'e.g. 5'
                          : 'e.g. 50'
                      }
                      value={bulkValue}
                      onChange={(e) => {
                        setBulkValue(e.target.value)
                        setBulkError(null)
                      }}
                      required
                    />
                    <div style={{ fontSize: '0.72rem', color: 'var(--seller-text-muted, #64748B)', marginTop: '0.35rem' }}>
                      Enter positive numbers to increase prices, or negative numbers to discount prices.
                    </div>
                  </div>

                  {/* Invalid Price Warning */}
                  {effectivePreview.hasInvalidPrice && (
                    <div
                      style={{
                        padding: '0.5rem 0.75rem',
                        backgroundColor: 'var(--status-danger-bg, #FEF2F2)',
                        color: 'var(--status-danger-text, #EF4444)',
                        borderRadius: '6px',
                        fontSize: '0.75rem',
                        lineHeight: 1.4,
                        marginBottom: '0.75rem',
                      }}
                    >
                      ⚠️ Cannot apply: Resulting price for {effectivePreview.invalidItems.length} product(s) would be ₹0.00
                      or negative (e.g. "{effectivePreview.invalidItems[0]?.name}" would become{' '}
                      {formatPrice(effectivePreview.invalidItems[0]?.newPrice ?? 0)}). All prices must remain at least ₹0.01.
                    </div>
                  )}

                  {/* 4. Contained Price Preview panel matching reference screenshot */}
                  <div
                    style={{
                      backgroundColor: 'var(--seller-surface-hover, #F4F3EE)',
                      borderRadius: '8px',
                      padding: '0.75rem 0.9rem',
                      marginBottom: '1.25rem',
                      border: '1px solid var(--seller-border-subtle, rgba(0,0,0,0.06))',
                    }}
                  >
                    <div
                      style={{
                        fontSize: '0.78rem',
                        fontWeight: 600,
                        color: 'var(--seller-text-primary, #334155)',
                        marginBottom: '0.45rem',
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                      }}
                    >
                      <span>Price Preview ({effectivePreview.totalCount} product{effectivePreview.totalCount !== 1 ? 's' : ''} eligible):</span>
                      {isLoadingBulkPreview && (
                        <span style={{ fontSize: '0.7rem', color: 'var(--seller-text-muted, #64748B)', fontWeight: 400 }}>Updating preview...</span>
                      )}
                    </div>

                    {effectivePreview.totalCount === 0 ? (
                      <div
                        style={{
                          padding: '1rem',
                          textAlign: 'center',
                          color: 'var(--seller-text-muted, #94A3B8)',
                          fontSize: '0.78rem',
                        }}
                      >
                        No products found in this category.
                      </div>
                    ) : (
                      <div
                        style={{
                          maxHeight: '130px',
                          overflowY: 'auto',
                          paddingRight: '0.25rem',
                        }}
                      >
                        {effectivePreview.items.map((item) => (
                          <div
                            key={item.id}
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              padding: '0.22rem 0',
                              fontSize: '0.78rem',
                            }}
                          >
                            <span
                              style={{
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                                maxWidth: '240px',
                                color: 'var(--seller-text-secondary, #334155)',
                              }}
                              title={item.name}
                            >
                              {item.name}
                            </span>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexShrink: 0 }}>
                              <span
                                style={{
                                  textDecoration: 'line-through',
                                  color: 'var(--seller-text-muted, #94A3B8)',
                                  fontSize: '0.75rem',
                                }}
                              >
                                {formatPrice(item.currentPrice)}
                              </span>
                              <span
                                style={{
                                  fontWeight: 700,
                                  color: item.isInvalid ? 'var(--status-danger-text, #EF4444)' : 'var(--seller-text-primary, #0F172A)',
                                  fontSize: '0.78rem',
                                }}
                              >
                                {isValidBulkValue ? formatPrice(item.newPrice) : formatPrice(item.currentPrice)}
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* 5. Compact Footer with Cancel and Apply Price Changes buttons */}
                  <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center', gap: '0.65rem' }}>
                    <button
                      type="button"
                      style={{
                        padding: '0.45rem 1.15rem',
                        fontSize: '0.8125rem',
                        fontWeight: 500,
                        color: 'var(--seller-text-secondary, #334155)',
                        backgroundColor: 'var(--seller-surface-bg, #FFFFFF)',
                        border: '1px solid var(--seller-border-subtle, #CBD5E1)',
                        borderRadius: '6px',
                        cursor: 'pointer',
                      }}
                      onClick={handleCloseBulkPriceModal}
                      disabled={isBulkUpdating}
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      style={{
                        padding: '0.45rem 1.15rem',
                        fontSize: '0.8125rem',
                        fontWeight: 500,
                        color: 'var(--seller-primary-btn-text, #FFFFFF)',
                        backgroundColor: 'var(--seller-primary-btn-bg, #0F172A)',
                        border: 'none',
                        borderRadius: '6px',
                        cursor:
                          isBulkUpdating ||
                            !isValidBulkValue ||
                            previewData.hasInvalidPrice ||
                            affectedProducts.length === 0
                            ? 'not-allowed'
                            : 'pointer',
                        opacity:
                          isBulkUpdating ||
                            !isValidBulkValue ||
                            previewData.hasInvalidPrice ||
                            affectedProducts.length === 0
                            ? 0.6
                            : 1,
                      }}
                      disabled={
                        isBulkUpdating ||
                        !isValidBulkValue ||
                        previewData.hasInvalidPrice ||
                        affectedProducts.length === 0
                      }
                    >
                      {isBulkUpdating ? 'Applying...' : 'Apply Price Changes'}
                    </button>
                  </div>
                </div>
              )}
            </form>
          </div>
        </div>
      )}

    </div>
  )
}
