import { test, expect } from '@playwright/test'

test.describe('MarketHub End-to-End Critical User Journeys', () => {
  test('Customer signup, search, PDP, cart, COD checkout, and order tracking', async ({ page }) => {
    const uniqueEmail = `e2e-buyer-${Date.now()}@example.com`

    // 1. Load storefront & verify seeded product listing
    await page.goto('/')
    await expect(page.getByText('E2E Studio Headphones').first()).toBeVisible({ timeout: 15000 })

    // 2. Customer registration
    await page.getByRole('button', { name: 'User Profile' }).click()
    await page.getByText(/login \/ sign up/i).click()
    await page.getByRole('tab', { name: /create account/i }).click()
    await page.locator('#auth-name').fill('E2E Buyer')
    await page.locator('#auth-email').fill(uniqueEmail)
    await page.locator('#auth-password').fill('BuyerPass123!')
    await page.getByRole('button', { name: /create.*account/i }).click()
    await expect(page.getByRole('dialog')).toBeHidden({ timeout: 15000 })

    // 3. Search & Product Details Page (PDP)
    const searchInput = page.getByPlaceholder(/search/i).first()
    await searchInput.fill('Headphones')
    await searchInput.press('Enter')
    await expect(page.getByRole('heading', { name: /Search results for/i })).toBeVisible({ timeout: 10000 })
    await page.getByRole('button', { name: 'Return to all products', exact: true }).click()
    const visibleProduct = page.getByText('E2E Studio Headphones').first()
    await expect(visibleProduct).toBeVisible({ timeout: 15000 })
    await visibleProduct.click()
    await expect(page.getByText(/₹2,499/).first()).toBeVisible({ timeout: 10000 })

    // 4. Add to cart & open Cart Drawer
    await page.getByRole('button', { name: /add to bag|add to cart/i }).first().click()
    await page.getByRole('button', { name: /bag|cart/i }).first().click()
    await expect(page.getByText('E2E Studio Headphones').first()).toBeVisible()

    // 5. COD Checkout & Order Placement
    await page.getByRole('button', { name: /proceed to checkout|checkout/i }).first().click()
    await expect(page.getByText(/Shipping Address/i)).toBeVisible({ timeout: 10000 })

    const shippingRegion = page.getByRole('region', { name: 'Shipping Address' })
    const addrInputs = shippingRegion.locator('input:not([type="checkbox"])')
    await addrInputs.nth(0).fill('E2E Buyer')
    await addrInputs.nth(1).fill('9876543210')
    await addrInputs.nth(2).fill('42 Residency Road')
    await addrInputs.nth(4).fill('Bengaluru')
    await addrInputs.nth(5).fill('Karnataka')
    await addrInputs.nth(6).fill('560001')
    await shippingRegion.getByRole('button', { name: /save & use address/i }).click()

    await expect(page.getByRole('button', { name: /Cash on Delivery \(COD\)/i })).toBeVisible({ timeout: 10000 })
    await page.getByRole('button', { name: /place.*order|confirm.*order/i }).click()

    // 6. Order Confirmation & Order Tracking
    await expect(page.getByText(/order confirmed|thank you|placed/i).first()).toBeVisible({ timeout: 15000 })
    await page.getByRole('button', { name: /view.*orders|track.*order|my orders/i }).first().click()
    await expect(page.getByText(/E2E Studio Headphones/i).first()).toBeVisible({ timeout: 10000 })
  })

  test('Seller login, dashboard overview, and order management', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: /become a seller/i }).first().click()
    await page.getByRole('button', { name: 'Log In' }).click()

    await page.locator('#seller-auth-email').fill('e2e-seller@example.com')
    await page.locator('#seller-auth-password').fill('SellerPass123!')
    await page.getByRole('button', { name: 'Sign In to MarketHub' }).click()

    await expect(page.getByText(/Seller Dashboard Overview/i)).toBeVisible({ timeout: 15000 })
    await page.getByRole('button', { name: /\bOrders\b/i }).first().click()
    await expect(page.getByText(/E2E Studio Headphones|Orders/i).first()).toBeVisible({ timeout: 10000 })
  })

  test('Admin login, dashboard overview, and marketplace orders', async ({ page }) => {
    await page.goto('/')
    await page.getByRole('button', { name: 'User Profile' }).click()
    await page.getByText(/login \/ sign up/i).click()
    await page.locator('#auth-email').fill('e2e-admin@example.com')
    await page.locator('#auth-password').fill('AdminPass123!')
    await page.getByRole('button', { name: 'Sign In to MarketHub' }).click()

    await expect(page.getByRole('heading', { name: 'Dashboard Overview' })).toBeVisible({ timeout: 15000 })
    await page.getByRole('navigation', { name: 'Admin Navigation' }).getByRole('button', { name: 'Orders' }).click()
    await expect(page.getByRole('heading', { name: 'Marketplace Orders' })).toBeVisible({ timeout: 10000 })
    await page.getByRole('navigation', { name: 'Admin Navigation' }).getByRole('button', { name: /Seller Applications/i }).click()
    await expect(page.getByText(/E2E Audio Boutique/i).first()).toBeVisible({ timeout: 10000 })
  })
})
