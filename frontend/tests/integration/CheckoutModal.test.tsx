import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { CheckoutModal } from '../../src/portals/storefront/components/checkout/CheckoutModal'
import { addressService } from '../../src/portals/storefront/services/addressService'
import { orderService } from '../../src/portals/storefront/services/orderService'

describe('CheckoutModal', () => {
  it('gates unauthenticated users with sign-in prompt', () => {
    const onOpenAuthModal = vi.fn()
    render(
      <CheckoutModal
        isOpen={true}
        onClose={vi.fn()}
        currentUser={null}
        onOpenAuthModal={onOpenAuthModal}
      />
    )
    expect(screen.getByText(/Sign in to Checkout/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }))
    expect(onOpenAuthModal).toHaveBeenCalledTimes(1)
  })

  it('loads summary and supports COD checkout without online payment gateway', async () => {
    vi.spyOn(addressService, 'getAddresses').mockResolvedValue([
      {
        id: 1,
        full_name: 'Buyer One',
        phone: '9876543210',
        street_address: '10 MG Road',
        apartment: '',
        city: 'Bengaluru',
        state: 'Karnataka',
        pincode: '560001',
        is_default: true,
        address_type: 'HOME',
      },
    ])
    vi.spyOn(orderService, 'getCheckoutSummary').mockResolvedValue({
      groups: [
        {
          seller_id: 5,
          store_name: 'Boutique Store',
          group_subtotal: 1200,
          items: [
            {
              product_id: 9,
              product_name: 'Ceramic Pour-Over',
              variant_id: null,
              variant_title: null,
              sku: 'CPO-1',
              image_url: null,
              unit_price: 1200,
              quantity: 1,
              subtotal: 1200,
              is_available: true,
              seller_id: 5,
              store_name: 'Boutique Store',
            },
          ],
        },
      ],
      subtotal: 1200,
      shipping_fee: 0,
      discount_amount: 0,
      total_amount: 1200,
      total_items: 1,
      cod_eligible_all: true,
    } as never)

    render(
      <CheckoutModal
        isOpen={true}
        onClose={vi.fn()}
        currentUser={{ id: 1, name: 'Buyer One', email: 'buyer@example.com', role: 'BUYER' } as never}
        onOpenAuthModal={vi.fn()}
      />
    )

    await waitFor(() => {
      expect(screen.getByText('Ceramic Pour-Over')).toBeInTheDocument()
    })
    expect(screen.getByText(/Cash on Delivery \(COD\)/i)).toBeInTheDocument()
  })
})
