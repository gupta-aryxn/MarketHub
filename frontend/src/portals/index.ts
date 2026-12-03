/**
 * MarketHub Frontend Application Modules
 *
 * Clearly separated into three distinct application experiences:
 * 1. Storefront (Buyer)
 * 2. Seller Dashboard
 * 3. Admin Dashboard
 * Along with a shared common layer for reusable utilities, context, and components.
 */

export * as StorefrontModule from './storefront'
export * as SellerModule from './seller'
export * as AdminModule from './admin'
export * as SharedModule from '../shared'

