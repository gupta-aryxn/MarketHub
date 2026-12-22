"""Database models package re-exporting all declarative models."""

from sqlalchemy import func

from app.db.session import Base
from app.models.admin import (
    AdminAuditLog,
    PlatformSetting,
)
from app.models.cart import (
    Cart,
    CartItem,
)
from app.models.demand_telemetry import (
    ProductDemandEvent,
    SearchDemandEvent,
)
from app.models.homepage import (
    HomepageRankingsCache,
)
from app.models.newsletter import (
    NewsletterSubscriber,
)
from app.models.order import (
    IdempotencyKey,
    Order,
    OrderItem,
    RefundRequest,
    ReturnPickup,
    ReturnRequest,
    ReturnTrackingEvent,
)
from app.models.product import (
    Category,
    InventoryAdjustment,
    Product,
    ProductEmbedding,
    ProductEnrichmentDraft,
    ProductReview,
    ProductReviewVote,
    ProductVariant,
    SearchSyncOutbox,
)
from app.models.seller import (
    SellerAuditLog,
    SellerNotification,
)
from app.models.seller_offer import (
    SellerOffer,
)
from app.models.support import (
    SupportQuery,
    SupportQueryReply,
)
from app.models.trending import (
    TrendingNowCache,
)
from app.models.user import (
    PasswordResetToken,
    RefreshToken,
    RevokedToken,
    SellerApplication,
    User,
    UserAddress,
    VerificationCode,
)
from app.models.wishlist import (
    Wishlist,
    WishlistItem,
)

__all__ = [
    "Base",
    "func",
    "User",
    "SellerApplication",
    "RevokedToken",
    "RefreshToken",
    "PasswordResetToken",
    "VerificationCode",
    "UserAddress",
    "SellerNotification",
    "SellerAuditLog",
    "Category",
    "Product",
    "ProductVariant",
    "ProductReview",
    "ProductReviewVote",
    "InventoryAdjustment",
    "ProductEmbedding",
    "SearchSyncOutbox",
    "ProductEnrichmentDraft",
    "IdempotencyKey",
    "Order",
    "OrderItem",
    "ReturnRequest",
    "ReturnPickup",
    "ReturnTrackingEvent",
    "RefundRequest",
    "Cart",
    "CartItem",
    "Wishlist",
    "WishlistItem",
    "HomepageRankingsCache",
    "NewsletterSubscriber",
    "SupportQuery",
    "SupportQueryReply",
    "AdminAuditLog",
    "PlatformSetting",
    "SellerOffer",
    "ProductDemandEvent",
    "SearchDemandEvent",
    "TrendingNowCache",
]
