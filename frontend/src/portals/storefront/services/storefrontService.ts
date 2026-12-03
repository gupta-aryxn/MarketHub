import * as productService from './productService'
import * as homepageService from './homepageService'
import * as cartService from './cartService'
import * as orderService from './orderService'
import * as wishlistService from './wishlistService'
import * as storeService from './storeService'
import * as addressService from './addressService'
import * as reviewService from './reviewService'

export const storefrontService = {
  products: productService,
  homepage: homepageService,
  cart: cartService.cartService,
  order: orderService,
  wishlist: wishlistService.wishlistService,
  store: storeService,
  address: addressService,
  review: reviewService,
}

export default storefrontService

