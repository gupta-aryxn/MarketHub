"""Shared SQL and serialization helpers for publicly discoverable products."""

from __future__ import annotations

from sqlalchemy import and_, exists, func, or_, select

from app.models import Product, ProductVariant, SellerApplication, User


def public_product_filters(*, require_available_stock: bool = True) -> list:
    """Return SQL filters for storefront-visible products.

    A product without variants is discoverable when its parent stock is positive.
    A product with any variant is discoverable only when at least one active
    variant has stock. This deliberately does not trust a potentially stale
    parent stock value for variant-backed products.
    """
    approved_seller = exists(
        select(SellerApplication.id)
        .join(User, User.id == SellerApplication.user_id)
        .where(
            SellerApplication.user_id == Product.seller_id,
            SellerApplication.status == "APPROVED",
            User.role.in_(("SELLER", "ADMIN")),
            User.account_status == "ACTIVE",
            User.deleted_at.is_(None),
        )
    )
    filters = [
        approved_seller,
        Product.is_active.is_(True),
        Product.moderation_status == "APPROVED",
        Product.price > 0,
        Product.name.isnot(None),
        func.length(func.trim(Product.name)) > 0,
    ]

    if require_available_stock:
        has_any_variant = exists(
            select(ProductVariant.id).where(ProductVariant.product_id == Product.id)
        )
        has_available_variant = exists(
            select(ProductVariant.id).where(
                ProductVariant.product_id == Product.id,
                ProductVariant.is_active.is_(True),
                ProductVariant.stock_quantity > 0,
            )
        )
        filters.append(
            or_(
                and_(~has_any_variant, Product.stock_quantity > 0),
                has_available_variant,
            )
        )

    return filters


def effective_product_stock(product: Product, variants: list[ProductVariant] | None = None) -> int:
    """Return available units using active variant stock when variants exist."""
    if variants is None:
        variants = list(product.variants or [])
    if variants:
        return int(sum(max(0, variant.stock_quantity or 0) for variant in variants if variant.is_active))
    return int(max(0, product.stock_quantity or 0))


def homepage_item_limit(configured_limit: int | None) -> int:
    """Enforce the existing homepage editor's supported 1..50 item range."""
    try:
        value = int(configured_limit or 8)
    except (TypeError, ValueError):
        value = 8
    return min(50, max(1, value))
