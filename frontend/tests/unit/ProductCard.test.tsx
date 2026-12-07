import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { ProductCard } from '../../src/portals/storefront/components/catalog/ProductCard'
import type { PublicProduct } from '../../src/portals/storefront/types/product'

const baseProduct: PublicProduct = {
  id: 101,
  name: 'Wireless Noise-Cancelling Headphones',
  description: 'Studio grade wireless audio',
  price: 4999,
  stock_quantity: 12,
  category_id: 1,
  category_name: 'Electronics',
  seller_id: 5,
  store_name: 'AudioCraft',
  image_url: null,
  is_active: true,
}

describe('ProductCard', () => {
  it('renders product name, store, and INR formatted price', () => {
    render(<ProductCard product={baseProduct} />)
    expect(screen.getByText('Wireless Noise-Cancelling Headphones')).toBeInTheDocument()
    expect(screen.getByText(/₹4,999/)).toBeInTheDocument()
  })

  it('invokes onSelectProduct when clicked', () => {
    const onSelectProduct = vi.fn()
    render(<ProductCard product={baseProduct} onSelectProduct={onSelectProduct} />)
    fireEvent.click(screen.getByText('Wireless Noise-Cancelling Headphones'))
    expect(onSelectProduct).toHaveBeenCalledWith(baseProduct)
  })

  it('shows out-of-stock state when stock_quantity is 0', () => {
    render(<ProductCard product={{ ...baseProduct, stock_quantity: 0 }} />)
    expect(screen.getByText(/out of stock/i)).toBeInTheDocument()
  })
})
