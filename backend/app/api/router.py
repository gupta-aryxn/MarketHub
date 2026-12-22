"""MarketHub centralized API router aggregating all 16 domain sub-routers."""

from fastapi import APIRouter

from app.api.routes import (
    addresses,
    admin,
    auth,
    cart,
    categories,
    checkout,
    deals,
    events,
    homepage,
    newsletter,
    orders,
    products,
    search,
    seller,
    stores,
    support,
    system,
    telemetry,
    user,
    webhooks,
    wishlist,
)

api_router = APIRouter()

api_router.include_router(system.router, tags=["System"])
api_router.include_router(auth.router, tags=["Authentication"])
api_router.include_router(user.router, tags=["User"])
api_router.include_router(products.router, tags=["Products"])
api_router.include_router(categories.router, tags=["Categories"])
api_router.include_router(search.router, tags=["Search"])
api_router.include_router(cart.router, tags=["Cart"])
api_router.include_router(wishlist.router, tags=["Wishlist"])
api_router.include_router(addresses.router, tags=["Addresses"])
api_router.include_router(orders.router, tags=["Orders"])
api_router.include_router(checkout.router, tags=["Checkout"])
api_router.include_router(seller.router, tags=["Seller"])
api_router.include_router(admin.router, tags=["Admin"])
api_router.include_router(stores.router, tags=["Stores"])
api_router.include_router(homepage.router, tags=["Homepage"])
api_router.include_router(deals.router, tags=["Deals"])
api_router.include_router(support.router, tags=["Support"])
api_router.include_router(webhooks.router, tags=["Webhooks"])
api_router.include_router(telemetry.router, tags=["Telemetry"])
api_router.include_router(events.router, tags=["Events"])
api_router.include_router(newsletter.router, tags=["Newsletter"])

