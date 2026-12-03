import type { PublicProduct } from '../types/product'

export interface CompareTrayItem {
  id: number
  name: string
  image_url?: string | null
  price: number
  category_id?: number | null
  category_name?: string | null
  subcategory?: string | null
}

const STORAGE_KEY = 'markethub_compare_items'
export const MAX_COMPARE_ITEMS = 3

function readStorage(): CompareTrayItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter(
      (item): item is CompareTrayItem =>
        Boolean(item) && typeof item.id === 'number' && typeof item.name === 'string'
    )
  } catch {
    return []
  }
}

function writeStorage(items: CompareTrayItem[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(items))
  } catch {
    // Ignore storage quota errors
  }
  window.dispatchEvent(new CustomEvent('markethub:compare-updated', { detail: items }))
}

function emitCompareError(message: string): void {
  window.dispatchEvent(new CustomEvent('markethub:compare-error', { detail: { message } }))
}

export const compareService = {
  getItems(): CompareTrayItem[] {
    return readStorage()
  },

  isInCompare(productId: number): boolean {
    return readStorage().some((item) => item.id === productId)
  },

  toggleCompare(
    product: Pick<PublicProduct, 'id' | 'name' | 'image_url' | 'price' | 'category_id' | 'category_name' | 'category' | 'specifications'>
  ): {
    inCompare: boolean
    items: CompareTrayItem[]
    limitReached?: boolean
    categoryMismatch?: boolean
    errorMessage?: string
  } {
    const current = readStorage()
    const exists = current.some((item) => item.id === product.id)
    if (exists) {
      const next = current.filter((item) => item.id !== product.id)
      writeStorage(next)
      return { inCompare: false, items: next }
    }

    if (current.length >= MAX_COMPARE_ITEMS) {
      const msg = 'You can compare up to 3 products at a time.'
      emitCompareError(msg)
      return { inCompare: false, items: current, limitReached: true, errorMessage: msg }
    }

    const firstCatId = current[0]?.category_id
    if (
      current.length > 0 &&
      firstCatId != null &&
      product.category_id != null &&
      firstCatId !== product.category_id
    ) {
      const expectedCat = current[0]?.category_name || 'the same category'
      const msg = `Only products from ${expectedCat} can be compared together.`
      emitCompareError(msg)
      return { inCompare: false, items: current, categoryMismatch: true, errorMessage: msg }
    }

    const firstSubcat = (current[0]?.subcategory || '').trim()
    const nextSubcat =
      typeof product.specifications?.subcategory === 'string'
        ? product.specifications.subcategory.trim()
        : ''
    if (
      current.length > 0 &&
      firstSubcat &&
      nextSubcat &&
      firstSubcat.toLowerCase() !== nextSubcat.toLowerCase()
    ) {
      const msg = `Cannot compare ${firstSubcat} with ${nextSubcat}. Please select a similar product type.`
      emitCompareError(msg)
      return { inCompare: false, items: current, categoryMismatch: true, errorMessage: msg }
    }

    const priceNum =
      typeof product.price === 'number'
        ? product.price
        : parseFloat(String(product.price)) || 0

    const next: CompareTrayItem[] = [
      ...current,
      {
        id: product.id,
        name: product.name,
        image_url: product.image_url ?? null,
        price: priceNum,
        category_id: product.category_id ?? null,
        category_name: product.category_name || product.category || null,
        subcategory: nextSubcat || null,
      },
    ]
    writeStorage(next)
    return { inCompare: true, items: next }
  },

  removeCompare(productId: number): CompareTrayItem[] {
    const next = readStorage().filter((item) => item.id !== productId)
    writeStorage(next)
    return next
  },

  clearCompare(): void {
    writeStorage([])
  },
}
