import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { CartDrawer } from '../../src/portals/storefront/components/cart/CartDrawer'
import { cartService } from '../../src/portals/storefront/services/cartService'

describe('CartDrawer', () => {
  it('renders empty state when cart has no items', () => {
    vi.spyOn(cartService, 'getCart').mockReturnValue([])
    render(
      <CartDrawer
        isOpen={true}
        onClose={vi.fn()}
        onOpenCheckout={vi.fn()}
      />
    )
    expect(screen.getByText(/your bag is empty|your cart is empty/i)).toBeInTheDocument()
  })

  it('renders cart items and triggers checkout callback', () => {
    vi.spyOn(cartService, 'getCart').mockReturnValue([
      {
        productId: 42,
        name: 'Mechanical Keyboard',
        price: 3500,
        quantity: 2,
        imageUrl: null,
        stockQuantity: 10,
      } as never,
    ])
    vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({ items: [] }),
    } as Response)

    const onOpenCheckout = vi.fn()
    render(
      <CartDrawer
        isOpen={true}
        onClose={vi.fn()}
        onOpenCheckout={onOpenCheckout}
      />
    )

    expect(screen.getByText('Mechanical Keyboard')).toBeInTheDocument()
    const checkoutBtn = screen.getByRole('button', { name: /checkout/i })
    fireEvent.click(checkoutBtn)
    expect(onOpenCheckout).toHaveBeenCalledTimes(1)
  })
})
