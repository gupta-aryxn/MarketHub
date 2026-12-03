"""MarketHub Product Document Builder for Meilisearch Indexing.

Converts eligible PostgreSQL product entities into structured, sanitized JSON documents
optimized for Meilisearch search, filtering, and sorting.

Guarantees:
- Strictly enforces MarketHub product eligibility business rules.
- Prevents N+1 database queries via optimized bulk joins.
- Eliminates sensitive merchant/user information (passwords, emails, phone numbers, addresses, GSTIN, PAN).
- Formats monetary prices to floats and datetimes to Unix integer timestamps.
- Provides fallback resolution for seller shop names.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func
from sqlalchemy.orm import Query, Session

from app.models import Category, Product, ProductVariant, SellerApplication, SellerOffer, User
from app.search.product_visibility import public_product_filters

logger = logging.getLogger("markethub.product_document")


def format_price(price: Any) -> float:
    """Convert monetary Decimal or numeric value to standard JSON float with 2 decimal places."""
    if price is None:
        return 0.0
    if isinstance(price, (int, float)):
        return round(float(price), 2)
    if isinstance(price, Decimal):
        return round(float(price), 2)
    try:
        return round(float(str(price).strip()), 2)
    except (ValueError, TypeError):
        return 0.0


def datetime_to_timestamp(dt: datetime | None) -> int | None:
    """Convert datetime object to integer Unix epoch timestamp."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def compute_availability_status(stock_quantity: int) -> tuple[bool, str]:
    """Calculate is_in_stock flag and availability status string matching storefront rules."""
    is_in_stock = stock_quantity > 0
    if stock_quantity <= 0:
        status_str = "OUT_OF_STOCK"
    elif stock_quantity <= 5:
        status_str = "LOW_STOCK"
    else:
        status_str = "IN_STOCK"
    return is_in_stock, status_str


def resolve_seller_name(
    shop_name: str | None,
    user_name: str | None,
    seller_id: int,
) -> str:
    """Resolve public boutique merchant name following MarketHub fallback priority:
    1. Approved SellerApplication.shop_name
    2. User.name
    3. 'Merchant #{seller_id}'
    """
    if shop_name and isinstance(shop_name, str) and shop_name.strip():
        return shop_name.strip()
    if user_name and isinstance(user_name, str) and user_name.strip():
        return user_name.strip()
    return f"Merchant #{seller_id}"


def get_eligible_products_query(
    db: Session,
    product_ids: list[int] | None = None,
) -> Query:
    """Build a single optimized SQLAlchemy query returning eligible products and related attributes.

    Eligibility Rules:
    - Product.is_active == True
    - Product.moderation_status == 'APPROVED'
    - Product.price > 0
    - Product.name is non-empty string
    - Category exists in database
    - Seller User exists and has role in ('SELLER', 'ADMIN')
    - Seller has at least one approved SellerApplication (status == 'APPROVED')

    Guarantees:
    - Prevents N+1 queries by joining Category, User, and the latest approved SellerApplication.
    - Resolves the most recent approved SellerApplication using a MAX(id) subquery per user.
    """
    # Subquery: Resolves the latest APPROVED application per merchant to avoid duplicate rows
    latest_approved_app = (
        db.query(
            SellerApplication.user_id.label("user_id"),
            func.max(SellerApplication.id).label("max_app_id"),
        )
        .filter(SellerApplication.status == "APPROVED")
        .group_by(SellerApplication.user_id)
        .subquery()
    )

    variant_inventory = (
        db.query(
            ProductVariant.product_id.label("product_id"),
            func.count(ProductVariant.id).label("variant_count"),
            func.coalesce(
                func.sum(
                    case(
                        (ProductVariant.is_active.is_(True), ProductVariant.stock_quantity),
                        else_=0,
                    )
                ),
                0,
            ).label("active_variant_stock"),
            func.min(
                case(
                    ((ProductVariant.is_active.is_(True)) & (ProductVariant.price > 0), ProductVariant.price),
                    else_=None,
                )
            ).label("min_variant_price"),
            func.max(
                case(
                    ((ProductVariant.is_active.is_(True)) & (ProductVariant.price > 0), ProductVariant.price),
                    else_=None,
                )
            ).label("max_variant_price"),
        )
        .group_by(ProductVariant.product_id)
        .subquery()
    )

    query = (
        db.query(
            Product,
            Category.id.label("category_id"),
            Category.name.label("category_name"),
            Category.slug.label("category_slug"),
            User.id.label("user_id"),
            User.name.label("user_name"),
            SellerApplication.shop_name.label("shop_name"),
            variant_inventory.c.variant_count,
            variant_inventory.c.active_variant_stock,
            variant_inventory.c.min_variant_price,
            variant_inventory.c.max_variant_price,
        )
        .join(Category, Product.category_id == Category.id)
        .join(User, Product.seller_id == User.id)
        .join(latest_approved_app, Product.seller_id == latest_approved_app.c.user_id)
        .join(SellerApplication, SellerApplication.id == latest_approved_app.c.max_app_id)
        .outerjoin(variant_inventory, variant_inventory.c.product_id == Product.id)
        .filter(
            User.role.in_(["SELLER", "ADMIN"]),
            Product.is_active.is_(True),
            Product.moderation_status == "APPROVED",
            Product.price > 0,
            Product.name.isnot(None),
            func.length(func.trim(Product.name)) > 0,
            *public_product_filters(),
        )
    )

    if product_ids is not None:
        query = query.filter(Product.id.in_(product_ids))

    return query


def _format_row_to_document(
    product: Product,
    category_id: int,
    category_name: str,
    category_slug: str,
    user_id: int,
    user_name: str,
    shop_name: str | None,
    variant_count: int | None,
    active_variant_stock: int | None,
    min_variant_price: Any = None,
    max_variant_price: Any = None,
    effective_price: float | None = None,
    has_deal: bool = False,
    original_price: float | None = None,
) -> dict[str, Any]:
    """Transform an unpacked database query row into a Meilisearch product document."""
    stock = (
        int(active_variant_stock or 0)
        if variant_count
        else int(product.stock_quantity or 0)
    )
    is_in_stock, availability_status = compute_availability_status(stock)

    seller_name = resolve_seller_name(shop_name, user_name, user_id)

    created_at_ts = datetime_to_timestamp(product.created_at)
    updated_at_ts = datetime_to_timestamp(product.updated_at) or created_at_ts

    clean_desc = product.description.strip() if product.description and product.description.strip() else None
    clean_sku = product.sku.strip() if product.sku and product.sku.strip() else None
    clean_image = product.image_url.strip() if product.image_url and product.image_url.strip() else None

    v_count = int(variant_count or 0)
    if v_count > 0 and min_variant_price is not None:
        min_p = format_price(min_variant_price)
        max_p = format_price(max_variant_price)
        doc_price = min(min_p, effective_price) if effective_price is not None else min_p
        if effective_price is not None and effective_price < min_p:
            min_p = doc_price
        has_vars = (v_count > 1)
    else:
        min_p = format_price(product.price)
        max_p = format_price(product.price)
        doc_price = effective_price if effective_price is not None else min_p
        has_vars = False

    doc = {
        "id": int(product.id),
        "name": str(product.name).strip(),
        "description": clean_desc,
        "price": doc_price,
        "min_price": min_p,
        "max_price": max_p,
        "has_variants": has_vars,
        "variant_count": v_count,
        "category_id": int(category_id),
        "category_name": str(category_name),
        "category_slug": str(category_slug),
        "seller_id": int(user_id),
        "seller_name": seller_name,
        "sku": clean_sku,
        "image_url": clean_image,
        "stock_quantity": stock,
        "is_in_stock": is_in_stock,
        "availability_status": availability_status,
        "created_at": created_at_ts,
        "updated_at": updated_at_ts,
    }

    if has_deal and original_price is not None:
        doc["has_deal"] = True
        doc["original_price"] = format_price(original_price)

    return doc


def build_product_document(db: Session, product_id: int) -> dict[str, Any] | None:
    """Build a search document for a single product if it satisfies all eligibility criteria.

    Returns:
        dict: The formatted Meilisearch document if eligible.
        None: If the product does not exist, is inactive, suspended, or owned by an unapproved seller.
    """
    row = get_eligible_products_query(db, product_ids=[product_id]).first()
    if not row:
        return None

    product, cat_id, cat_name, cat_slug, user_id, user_name, shop_name, variant_count, active_variant_stock, min_var_price, max_var_price = row

    # Check for active promotional offer (ignore offers on deactivated variants)
    now = datetime.now(timezone.utc)
    active_var_ids = {
        vid
        for (vid,) in db.query(ProductVariant.id).filter(
            ProductVariant.product_id == product.id,
            ProductVariant.is_active.is_(True),
        ).all()
    }
    candidate_offers = (
        db.query(SellerOffer)
        .filter(
            SellerOffer.product_id == product.id,
            SellerOffer.status.in_(["APPROVED", "ACTIVE"]),
            SellerOffer.start_date <= now,
            SellerOffer.end_date >= now,
        )
        .order_by(SellerOffer.offer_price.asc())
        .all()
    )
    active_offer = next(
        (o for o in candidate_offers if o.variant_id is None or o.variant_id in active_var_ids),
        None,
    )

    eff_price = None
    has_deal = False
    orig_price = None
    if active_offer:
        v_count = int(variant_count or 0)
        if v_count > 0 and min_var_price is not None and active_offer.variant_id is None:
            from app.services.offer_service import compute_offer_price_for_base
            base_dec = Decimal(str(min_var_price))
            eff_price = format_price(compute_offer_price_for_base(base_dec, active_offer))
            orig_price = format_price(base_dec)
        else:
            eff_price = format_price(active_offer.offer_price)
            orig_price = format_price(active_offer.original_price)
        has_deal = True

    return _format_row_to_document(
        product=product,
        category_id=cat_id,
        category_name=cat_name,
        category_slug=cat_slug,
        user_id=user_id,
        user_name=user_name,
        shop_name=shop_name,
        variant_count=variant_count,
        active_variant_stock=active_variant_stock,
        min_variant_price=min_var_price,
        max_variant_price=max_var_price,
        effective_price=eff_price,
        has_deal=has_deal,
        original_price=orig_price,
    )


def build_product_documents(
    db: Session,
    product_ids: list[int] | None = None,
    limit: int | None = None,
    offset: int | None = None,
) -> list[dict[str, Any]]:
    """Build search documents for all matching eligible products in a single bulk query.

    Guarantees:
    - Zero N+1 queries.
    - Only returns documents for products satisfying all public marketplace eligibility rules.

    Args:
        db: Active SQLAlchemy database session.
        product_ids: Optional list of product IDs to filter by.
        limit: Optional maximum number of documents to return.
        offset: Optional offset for chunked batching.

    Returns:
        list[dict]: List of formatted JSON-serializable Meilisearch product documents.
    """
    if product_ids is not None and len(product_ids) == 0:
        return []

    query = get_eligible_products_query(db, product_ids=product_ids)
    query = query.order_by(Product.id.asc())

    if offset is not None:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)

    rows = query.all()
    if not rows:
        return []

    p_ids = [r[0].id for r in rows]
    now = datetime.now(timezone.utc)
    active_offers = (
        db.query(SellerOffer)
        .filter(
            SellerOffer.product_id.in_(p_ids),
            SellerOffer.status.in_(["APPROVED", "ACTIVE"]),
            SellerOffer.start_date <= now,
            SellerOffer.end_date >= now,
        )
        .all()
    )
    active_var_ids = {
        vid
        for (vid,) in db.query(ProductVariant.id).filter(
            ProductVariant.product_id.in_(p_ids),
            ProductVariant.is_active.is_(True),
        ).all()
    }
    offers_by_product: dict[int, SellerOffer] = {}
    for off in active_offers:
        if off.variant_id is not None and off.variant_id not in active_var_ids:
            continue
        curr = offers_by_product.get(off.product_id)
        if curr is None or off.offer_price < curr.offer_price:
            offers_by_product[off.product_id] = off

    documents: list[dict[str, Any]] = []

    for product, cat_id, cat_name, cat_slug, user_id, user_name, shop_name, variant_count, active_variant_stock, min_var_price, max_var_price in rows:
        off = offers_by_product.get(product.id)
        if off:
            v_count = int(variant_count or 0)
            if v_count > 0 and min_var_price is not None and off.variant_id is None:
                from app.services.offer_service import compute_offer_price_for_base
                base_dec = Decimal(str(min_var_price))
                eff_price = format_price(compute_offer_price_for_base(base_dec, off))
                orig_price = format_price(base_dec)
            else:
                eff_price = format_price(off.offer_price)
                orig_price = format_price(off.original_price)
            has_deal = True
        else:
            eff_price = None
            has_deal = False
            orig_price = None

        doc = _format_row_to_document(
            product=product,
            category_id=cat_id,
            category_name=cat_name,
            category_slug=cat_slug,
            user_id=user_id,
            user_name=user_name,
            shop_name=shop_name,
            variant_count=variant_count,
            active_variant_stock=active_variant_stock,
            min_variant_price=min_var_price,
            max_variant_price=max_var_price,
            effective_price=eff_price,
            has_deal=has_deal,
            original_price=orig_price,
        )
        documents.append(doc)

    return documents
