"""MarketHub API Route Handler."""

import os
import uuid
import time
import json
import hmac
import ipaddress
import re
import logging
from typing import Optional, List, Dict, Any, Literal
from decimal import Decimal
from datetime import datetime, timezone, timedelta, date, time as dt_time

from fastapi import APIRouter, Depends, HTTPException, status, Query, Header, UploadFile, File
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from starlette.requests import Request
from starlette.responses import Response, FileResponse
from sqlalchemy.orm import Session, aliased, joinedload, selectinload
from sqlalchemy import func, cast, Date, or_, desc, and_, case
import jwt

from app.core.config import *
from app.core.security import *
from app.core.dependencies import *
from app.core.dependencies import (
    _sellable_products_query,
    _get_sellable_product,
    _has_product_variants,
    _get_default_variant,
)
from app.services.product_service import (
    _sync_parent_stock_from_variants,
    detect_image_type,
    cleanup_orphaned_product_image,
)
from app.services.order_service import (
    _restore_order_item_inventory,
    _refresh_order_status,
    format_order_response,
)
from app.services.cart_service import (
    get_or_create_cart,
    build_cart_response,
)
from app.services.wishlist_service import (
    get_or_create_wishlist,
)
from app.services.seller_service import (
    _record_return_event,
    _return_payload,
    _serialize_return,
    _change_replacement_stock,
)
from app.services.homepage_service import (
    init_homepage_sections,
    serialize_public_product_model,
    serialize_category_model,
    serialize_homepage_section,
    check_has_unpublished_changes,
)
from app.db.session import get_db
from app.models import *
from app.schemas import *
from app.integrations.notifications import send_seller_notification, send_support_reply_notification
from app.search.product_visibility import effective_product_stock, homepage_item_limit, public_product_filters
from app.services.offer_service import get_active_offer_for_item, compute_offer_price_for_base
from app.search import search_sync
from app.search import search_service

logger = logging.getLogger(__name__)

router = APIRouter()



@router.get("/api/products", response_model=PublicProductsListResponse)
def list_public_products(
    category_id: int | None = Query(None, description="Filter by category ID"),
    search: str | None = Query(None, description="Search products by title or description"),
    in_stock_only: bool | None = Query(None, description="Filter only in-stock products"),
    page: int | None = Query(None, ge=1, description="1-based page number"),
    limit: int = Query(12, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """Retrieve active marketplace products published by approved merchants for storefront display.

    Guarantees:
    - Products must belong to approved sellers (User.role in ['SELLER', 'ADMIN'] and approved SellerApplication).
    - Products must be active (is_active == True).
    - Products must not be suspended by administrators (moderation_status == 'APPROVED').
    - Product data must be valid (price > 0, non-empty name).
    - Stock quantity and availability status are calculated and exposed without leaking private seller credentials.
    """
    limit = min(max(limit, 1), 50) if isinstance(limit, int) else 12
    if isinstance(page, int) and page > 0:
        offset = (page - 1) * limit
    elif not isinstance(offset, int):
        offset = 0
    query = (
        db.query(
            Product,
            Category.name.label("category_name"),
            SellerApplication.shop_name.label("store_name"),
        )
        .join(Category, Product.category_id == Category.id)
        .outerjoin(
            SellerApplication,
            (SellerApplication.user_id == Product.seller_id) & (SellerApplication.status == "APPROVED"),
        )
        .filter(
            *public_product_filters(),
            ~Category.name.ilike("%test%"),
            ~Category.slug.ilike("%test%"),
        )
    )

    if isinstance(category_id, int):
        query = query.filter(Product.category_id == category_id)

    if isinstance(in_stock_only, bool) and in_stock_only:
        query = query.filter(Product.stock_quantity > 0)

    if isinstance(search, str) and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(or_(Product.name.ilike(term), Product.description.ilike(term)))

    total = query.count()
    if (not isinstance(category_id, int)) and (not isinstance(search, str) or not search.strip()):
        # Balanced category distribution for public catalog:
        # Partitions by category_id and sorts by rn to interleave all active categories
        subq = (
            db.query(
                Product.id.label("p_id"),
                func.row_number()
                .over(
                    partition_by=Product.category_id,
                    order_by=desc(Product.id),
                )
                .label("rn"),
            )
            .join(Category, Product.category_id == Category.id)
            .filter(
                *public_product_filters(),
                ~Category.name.ilike("%test%"),
                ~Category.slug.ilike("%test%"),
            )
        )
        if in_stock_only:
            subq = subq.filter(Product.stock_quantity > 0)
        subq_alias = subq.subquery()

        rows = (
            query.join(subq_alias, Product.id == subq_alias.c.p_id)
            .order_by(subq_alias.c.rn.asc(), Product.category_id.asc())
            .offset(offset)
            .limit(limit)
            .all()
        )
    else:
        rows = query.order_by(desc(Product.id)).offset(offset).limit(limit).all()

    items = []
    product_ids = [p.id for p, _, _ in rows]
    now = datetime.now(timezone.utc)
    offers_by_item: dict[tuple[int, int | None], SellerOffer] = {}
    if product_ids:
        active_offers = (
            db.query(SellerOffer)
            .filter(
                SellerOffer.product_id.in_(product_ids),
                SellerOffer.status.in_(["APPROVED", "ACTIVE"]),
                SellerOffer.start_date <= now,
                SellerOffer.end_date >= now,
            )
            .all()
        )
        for off in active_offers:
            offers_by_item[(off.product_id, off.variant_id)] = off

    variants_by_product: dict[int, list[ProductVariantItem]] = {}
    if product_ids:
        db_variants = (
            db.query(ProductVariant)
            .filter(ProductVariant.product_id.in_(product_ids), ProductVariant.is_active == True)
            .order_by(ProductVariant.id.asc())
            .all()
        )
        for v in db_variants:
            v_off = offers_by_item.get((v.product_id, v.id)) or offers_by_item.get((v.product_id, None))
            v_orig = Decimal(str(v.price))
            v_price = compute_offer_price_for_base(v_orig, v_off) if v_off else v_orig
            v_attrs = dict(v.attributes or {})
            if v_off and v_price < v_orig:
                v_attrs["original_price"] = float(v_orig)
                v_attrs["offer_price"] = float(v_price)
                if float(v_orig) > 0:
                    v_attrs["discount_percent"] = round(((float(v_orig) - float(v_price)) / float(v_orig)) * 100, 2)
                v_attrs["badge"] = v_off.title or "DEAL"

            v_imgs = list(v.attributes.get("images") or []) if isinstance(v.attributes, dict) else []
            if not v_imgs and isinstance(v.attributes, dict):
                single_v_img = v.attributes.get("image_url") or v.attributes.get("image")
                if single_v_img:
                    v_imgs = [str(single_v_img)]

            variants_by_product.setdefault(v.product_id, []).append(
                ProductVariantItem(
                    id=v.id,
                    product_id=v.product_id,
                    sku=v.sku,
                    title=v.title,
                    attributes=v_attrs,
                    price=v_price,
                    stock_quantity=v.stock_quantity,
                    is_active=v.is_active,
                    is_in_stock=v.stock_quantity > 0,
                    images=v_imgs,
                )
            )

    for p, cat_name, s_name in rows:
        p_vars = variants_by_product.get(p.id, [])
        p_off = offers_by_item.get((p.id, None))
        specs = dict(p.specifications or {})

        if len(p_vars) > 1:
            var_prices = [Decimal(str(v.price)) for v in p_vars]
            min_p = min(var_prices)
            max_p = max(var_prices)
            p_price = min_p
            min_price = min_p
            max_price = max_p
            has_variants = True
            variant_count = len(p_vars)
            effective_stock = sum(v.stock_quantity for v in p_vars)
            deal_vars = [v for v in p_vars if "offer_price" in (v.attributes or {})]
            if deal_vars:
                best_deal_v = min(deal_vars, key=lambda v: float(v.price))
                specs["has_deal"] = True
                specs["original_price"] = best_deal_v.attributes.get("original_price")
                specs["deal_price"] = float(best_deal_v.price)
                specs["discount_percent"] = best_deal_v.attributes.get("discount_percent")
                specs["badge"] = best_deal_v.attributes.get("badge") or "LIMITED DEAL"
        elif len(p_vars) == 1:
            v1 = p_vars[0]
            v1_p = Decimal(str(v1.price))
            p_price = v1_p
            min_price = v1_p
            max_price = v1_p
            has_variants = False
            variant_count = 1
            effective_stock = v1.stock_quantity
            if "offer_price" in (v1.attributes or {}):
                specs["has_deal"] = True
                specs["badge"] = v1.attributes.get("badge") or "DEAL"
        elif p_off:
            p_price = p_off.offer_price
            min_price = p_price
            max_price = p_price
            has_variants = False
            variant_count = 0
            effective_stock = p.stock_quantity
            specs["original_price"] = float(p.price)
            specs["has_deal"] = True
            specs["deal_price"] = float(p_off.offer_price)
            if float(p.price) > 0:
                specs["discount_percent"] = round(((float(p.price) - float(p_off.offer_price)) / float(p.price)) * 100, 2)
            specs["badge"] = p_off.title or "DEAL"
        else:
            p_price = p.price
            min_price = p.price
            max_price = p.price
            has_variants = False
            variant_count = 0
            effective_stock = p.stock_quantity

        is_in_stock = effective_stock > 0
        if effective_stock <= 0:
            avail_status = "OUT_OF_STOCK"
        elif effective_stock <= 5:
            avail_status = "LOW_STOCK"
        else:
            avail_status = "IN_STOCK"

        items.append(
            PublicProductItem(
                id=p.id,
                name=p.name,
                description=p.description,
                price=p_price,
                category_id=p.category_id,
                category_name=cat_name,
                category=cat_name,
                image_url=p.image_url,
                images=p.images or ([] if not p.image_url else [p.image_url]),
                stock_quantity=effective_stock,
                is_in_stock=is_in_stock,
                availability_status=avail_status,
                store_name=s_name,
                store_slug=re.sub(r'[^a-zA-Z0-9]+', '-', s_name.lower()).strip('-') if s_name else (str(p.seller_id) if p.seller_id else None),
                seller_id=p.seller_id,
                specifications=specs,
                is_cod_eligible=p.is_cod_eligible,
                is_returnable=p.is_returnable,
                return_window_days=p.return_window_days,
                warranty_duration=p.warranty_duration,
                warranty_details=p.warranty_details,
                min_price=min_price,
                max_price=max_price,
                has_variants=has_variants,
                variant_count=variant_count,
                variants=p_vars,
            )
        )

    current_page = (offset // limit) + 1 if limit > 0 else 1
    total_pages = max(1, (total + limit - 1) // limit) if limit > 0 else 1

    return PublicProductsListResponse(
        total=total,
        total_count=total,
        current_page=current_page,
        page_size=limit,
        total_pages=total_pages,
        products=items,
    )


@router.get("/api/products/{product_id}", response_model=PublicProductItem)
def get_public_product(
    product_id: int,
    db: Session = Depends(get_db),
):
    """Retrieve public product details for a single approved, active product by ID.

    Guarantees:
    - Product must belong to an approved seller (User.role in ['SELLER', 'ADMIN'] and approved SellerApplication).
    - Product must be active (is_active == True) and approved by moderation (moderation_status == 'APPROVED').
    - Product must have a valid name and price > 0.
    - If unavailable or nonexistent, raises 404 NOT FOUND.
    - Safe for storefront visitors (no private seller emails, hashes, or contact data exposed).
    """
    row = (
        db.query(
            Product,
            Category.name.label("category_name"),
            SellerApplication.shop_name.label("store_name"),
        )
        .join(Category, Product.category_id == Category.id)
        .outerjoin(
            SellerApplication,
            (SellerApplication.user_id == Product.seller_id) & (SellerApplication.status == "APPROVED"),
        )
        .filter(
            Product.id == product_id,
            *public_product_filters(require_available_stock=False),
        )
        .first()
    )

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product #{product_id} not found or is currently unavailable",
        )

    p, cat_name, s_name = row

    db_variants = (
        db.query(ProductVariant)
        .filter(ProductVariant.product_id == p.id, ProductVariant.is_active == True)
        .order_by(ProductVariant.id.asc())
        .all()
    )
    effective_stock = effective_product_stock(p, db_variants)
    is_in_stock = effective_stock > 0
    if effective_stock <= 0:
        avail_status = "OUT_OF_STOCK"
    elif effective_stock <= 5:
        avail_status = "LOW_STOCK"
    else:
        avail_status = "IN_STOCK"

    # Database-backed Product Variants & Promotional Offers
    now = datetime.now(timezone.utc)
    p_off = get_active_offer_for_item(db, p.id, variant_id=None, now=now)
    variants_list = []
    for v in db_variants:
        v_off = get_active_offer_for_item(db, p.id, variant_id=v.id, now=now) or p_off
        v_orig = Decimal(str(v.price))
        v_price = compute_offer_price_for_base(v_orig, v_off) if v_off else v_orig
        v_attrs = dict(v.attributes or {})
        if v_off and v_price < v_orig:
            v_attrs["original_price"] = float(v_orig)
            v_attrs["offer_price"] = float(v_price)
            if float(v_orig) > 0:
                v_attrs["discount_percent"] = round(((float(v_orig) - float(v_price)) / float(v_orig)) * 100, 2)
            v_attrs["badge"] = v_off.title or "DEAL"

        v_imgs = list(v.attributes.get("images") or []) if isinstance(v.attributes, dict) else []
        if not v_imgs and isinstance(v.attributes, dict):
            single_v_img = v.attributes.get("image_url") or v.attributes.get("image")
            if single_v_img:
                v_imgs = [str(single_v_img)]

        variants_list.append(
            ProductVariantItem(
                id=v.id,
                product_id=v.product_id,
                sku=v.sku,
                title=v.title,
                attributes=v_attrs,
                price=v_price,
                stock_quantity=v.stock_quantity,
                is_active=v.is_active,
                is_in_stock=(v.stock_quantity > 0),
                images=v_imgs,
            )
        )

    specs = dict(p.specifications or {})
    if len(variants_list) > 1:
        var_prices = [Decimal(str(v.price)) for v in variants_list]
        min_p = min(var_prices)
        max_p = max(var_prices)
        p_price = min_p
        min_price = min_p
        max_price = max_p
        has_variants = True
        variant_count = len(variants_list)
        effective_stock = sum(v.stock_quantity for v in variants_list)
        specs["min_price"] = float(min_p)
        specs["max_price"] = float(max_p)
        specs["price_range"] = f"₹{min_p:.2f} - ₹{max_p:.2f}"
        deal_vars = [v for v in variants_list if "offer_price" in (v.attributes or {})]
        if deal_vars:
            best_deal_v = min(deal_vars, key=lambda v: float(v.price))
            specs["has_deal"] = True
            specs["original_price"] = best_deal_v.attributes.get("original_price")
            specs["deal_price"] = float(best_deal_v.price)
            specs["discount_percent"] = best_deal_v.attributes.get("discount_percent")
            specs["badge"] = best_deal_v.attributes.get("badge") or "LIMITED DEAL"
    elif len(variants_list) == 1:
        v1 = variants_list[0]
        v1_p = Decimal(str(v1.price))
        p_price = v1_p
        min_price = v1_p
        max_price = v1_p
        has_variants = False
        variant_count = 1
        effective_stock = v1.stock_quantity
        if "offer_price" in (v1.attributes or {}):
            specs["has_deal"] = True
            specs["badge"] = v1.attributes.get("badge") or "DEAL"
    elif p_off:
        p_price = p_off.offer_price
        min_price = p_price
        max_price = p_price
        has_variants = False
        variant_count = 0
        effective_stock = p.stock_quantity
        specs["original_price"] = float(p.price)
        specs["has_deal"] = True
        specs["deal_price"] = float(p_off.offer_price)
        if float(p.price) > 0:
            specs["discount_percent"] = round(((float(p.price) - float(p_off.offer_price)) / float(p.price)) * 100, 2)
        specs["badge"] = p_off.title or "DEAL"
    else:
        p_price = p.price
        min_price = p.price
        max_price = p.price
        has_variants = False
        variant_count = 0
        effective_stock = p.stock_quantity

    is_in_stock = effective_stock > 0
    if effective_stock <= 0:
        avail_status = "OUT_OF_STOCK"
    elif effective_stock <= 5:
        avail_status = "LOW_STOCK"
    else:
        avail_status = "IN_STOCK"

    from app.services.offer_service import apply_active_offers_to_public_items

    # Genuine Seller Rating Calculation across all products by this seller (excluding hidden reviews)
    seller_ratings = (
        db.query(ProductReview.rating)
        .join(Product, Product.id == ProductReview.product_id)
        .filter(
            Product.seller_id == p.seller_id,
            Product.is_active == True,
            or_(
                ProductReview.comment.is_(None),
                ~ProductReview.comment.startswith("[This review has been removed"),
            ),
        )
        .all()
    )
    total_seller_revs = len(seller_ratings)
    if total_seller_revs >= 3:
        avg_seller_rating = round(sum(r[0] for r in seller_ratings) / total_seller_revs, 1)
        has_sufficient = True
    else:
        avg_seller_rating = None
        has_sufficient = False

    # Other products from the same merchant
    other_prods_query = (
        db.query(
            Product,
            Category.name.label("category_name"),
            SellerApplication.shop_name.label("store_name"),
        )
        .join(Category, Product.category_id == Category.id)
        .outerjoin(
            SellerApplication,
            (SellerApplication.user_id == Product.seller_id) & (SellerApplication.status == "APPROVED"),
        )
        .filter(
            Product.seller_id == p.seller_id,
            Product.id != p.id,
            *public_product_filters(),
        )
        .limit(4)
        .all()
    )
    other_prods_list = []
    for op, op_cat, op_store in other_prods_query:
        op_stock = effective_product_stock(op)
        op_vars = [v for v in (op.variants or []) if v.is_active]
        op_price = min((float(v.price) for v in op_vars), default=float(op.price))
        op_in_stock = op_stock > 0
        op_status = "OUT_OF_STOCK" if op_stock <= 0 else ("LOW_STOCK" if op_stock <= 5 else "IN_STOCK")
        other_prods_list.append(
            PublicProductItem(
                id=op.id,
                name=op.name,
                description=op.description,
                price=round(op_price, 2),
                category_id=op.category_id,
                category_name=op_cat,
                category=op_cat,
                image_url=op.image_url,
                stock_quantity=op_stock,
                is_in_stock=op_in_stock,
                availability_status=op_status,
                store_name=op_store,
                seller_id=op.seller_id,
                specifications=op.specifications or {},
            )
        )
    apply_active_offers_to_public_items(db, other_prods_list)

    # Seller Public Details
    seller_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == p.seller_id, SellerApplication.status == "APPROVED")
        .first()
    )
    effective_shop_name = s_name or (seller_app.shop_name if seller_app else "MarketHub Boutique")
    seller_slug = re.sub(r'[^a-zA-Z0-9]+', '-', effective_shop_name.lower()).strip('-') if effective_shop_name else str(p.seller_id)
    seller_info = SellerPublicInfo(
        seller_id=p.seller_id,
        shop_name=effective_shop_name,
        slug=seller_slug,
        business_description=seller_app.business_description if seller_app else None,
        city=seller_app.city if seller_app else None,
        state=seller_app.state if seller_app else None,
        is_verified=True,
        member_since=seller_app.created_at.strftime("%B %Y") if seller_app and seller_app.created_at else None,
        average_rating=avg_seller_rating,
        total_reviews=total_seller_revs,
        has_sufficient_ratings=has_sufficient,
        other_products=other_prods_list,
    )

    # Multi-image list resolution
    product_images = []
    if p.images and isinstance(p.images, list) and len(p.images) > 0:
        product_images = [img for img in p.images if img and str(img).strip()]
    if not product_images and p.image_url:
        product_images = [p.image_url]

    return PublicProductItem(
        id=p.id,
        name=p.name,
        description=p.description,
        price=p_price,
        category_id=p.category_id,
        category_name=cat_name,
        category=cat_name,
        image_url=p.image_url,
        images=product_images,
        stock_quantity=effective_stock,
        is_in_stock=is_in_stock,
        availability_status=avail_status,
        store_name=s_name,
        store_slug=seller_slug,
        seller_id=p.seller_id,
        specifications=specs,
        is_cod_eligible=p.is_cod_eligible if p.is_cod_eligible is not None else True,
        is_returnable=p.is_returnable if p.is_returnable is not None else True,
        return_window_days=p.return_window_days or 7,
        warranty_duration=p.warranty_duration,
        warranty_details=p.warranty_details,
        min_price=min_price,
        max_price=max_price,
        has_variants=has_variants,
        variant_count=variant_count,
        variants=variants_list,
        seller_info=seller_info,
    )


@router.get("/api/products/{product_id}/similar", response_model=SimilarProductsResponse)
def get_similar_products_endpoint(
    product_id: int,
    limit: int = Query(8, ge=1, le=30, description="Maximum number of similar products to return"),
    min_similarity: float | None = Query(None, ge=-1.0, le=1.0, description="Minimum cosine similarity threshold"),
    db: Session = Depends(get_db),
):
    """Retrieve semantically similar products for a given source product.

    Guarantees:
    - Pure local semantic similarity powered by Ollama nomic-embed-text.
    - Excludes the source product.
    - Applies public eligibility filters (approved merchant, active, in stock).
    - Falls back gracefully to category recommendations if embeddings are unpopulated,
      transparently reporting is_semantic=False and similarity_score=None.
    """
    from app.services.similarity_service import get_similar_products
    return get_similar_products(db, product_id, limit=limit, min_similarity=min_similarity)


@router.get("/api/products/{product_id}/ai-compare", response_model=AICompareResponse)
def get_product_ai_compare_endpoint(
    product_id: int,
    compare_ids: str | None = Query(None, description="Optional comma-separated product IDs to compare against (max 2)"),
    db: Session = Depends(get_db),
):
    """Compare a product side-by-side with chosen products or top 2 semantically similar items."""
    from app.services.pdp_ai_service import get_ai_product_comparison
    parsed_ids: list[int] | None = None
    if compare_ids:
        parsed_ids = []
        for part in compare_ids.split(","):
            part = part.strip()
            if part.isdigit():
                val = int(part)
                if val > 0 and val not in parsed_ids:
                    parsed_ids.append(val)
    return get_ai_product_comparison(db, product_id, compare_ids=parsed_ids)


@router.post("/api/products/{product_id}/ask-ai", response_model=ProductAskAIResponse)
def ask_product_ai_endpoint(
    product_id: int,
    payload: ProductAskAIRequest,
    db: Session = Depends(get_db),
):
    """Answer a customer question grounded strictly in product catalog details & buyer reviews."""
    from app.services.pdp_ai_service import ask_product_ai
    return ask_product_ai(db, product_id, payload.question)


@router.get("/api/products/recommendations/picked-for-you")
def get_picked_for_you_recommendations(
    recent_ids: str | None = Query(None, description="Comma-separated recently viewed product IDs"),
    exclude_id: int | None = Query(None, description="Current product ID to exclude"),
    limit: int = Query(10, ge=1, le=20, description="Max recommended products"),
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
):
    """Return personalized 'Picked For You' products using Recent Views + Cart/Wishlist/Orders embeddings."""
    from app.services.homepage_service import _get_cached_homepage_metadata
    from app.services.personalized_homepage_service import get_picked_for_you_products

    parsed_recent: list[int] = []
    if recent_ids:
        for part in recent_ids.split(","):
            part = part.strip()
            if part.isdigit():
                parsed_recent.append(int(part))

    user = get_optional_current_user(credentials, db)
    user_id = user.id if user else None

    prods, source_label, is_semantic = get_picked_for_you_products(
        db=db,
        user_id=user_id,
        recent_product_ids=parsed_recent,
        exclude_product_id=exclude_id,
        limit=limit,
    )
    _, store_names = _get_cached_homepage_metadata(db)
    items = [serialize_public_product_model(p, store_names=store_names) for p in prods]
    from app.services.offer_service import apply_active_offers_to_public_items
    apply_active_offers_to_public_items(db, items)
    return {
        "items": items,
        "source": source_label,
        "is_semantic": is_semantic,
    }


@router.get("/api/products/{product_id}/reviews", response_model=ProductReviewsSummaryResponse)
def get_product_reviews(
    product_id: int,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
):
    """Retrieve customer ratings breakdown and verified reviews for a product."""
    prod = (
        db.query(Product)
        .filter(Product.id == product_id, *public_product_filters(require_available_stock=False))
        .first()
    )
    if not prod:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found or is currently unavailable",
        )

    # Optional current authenticated user
    user = get_optional_current_user(credentials, db)

    reviews = (
        db.query(ProductReview)
        .filter(ProductReview.product_id == product_id)
        .order_by(ProductReview.created_at.desc())
        .all()
    )

    # Track helpful votes cast by the current user
    user_voted_ids = set()
    if user:
        votes = (
            db.query(ProductReviewVote.review_id)
            .filter(ProductReviewVote.user_id == user.id)
            .all()
        )
        user_voted_ids = {v[0] for v in votes}

    total_reviews = len(reviews)
    distribution = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
    sum_ratings = 0
    user_review_item = None

    review_items = []
    has_any_user_review = False
    for r in reviews:
        if user and r.user_id == user.id:
            has_any_user_review = True
        # Exclude reviews hidden by platform moderation from public storefront
        if r.comment and r.comment.startswith("[This review has been removed"):
            continue

        star = max(1, min(5, r.rating))
        distribution[star] += 1
        sum_ratings += star
        has_voted = r.id in user_voted_ids

        item = ProductReviewItem(
            id=r.id,
            product_id=r.product_id,
            user_id=r.user_id,
            user_name=r.user_name,
            rating=r.rating,
            title=r.title,
            comment=r.comment,
            verified_purchase=r.verified_purchase,
            helpful_count=r.helpful_count,
            has_voted_helpful=has_voted,
            seller_response=r.seller_response,
            seller_response_at=r.seller_response_at.isoformat() if r.seller_response_at else None,
            created_at=r.created_at.isoformat() if r.created_at else None,
            updated_at=r.updated_at.isoformat() if r.updated_at else None,
        )
        review_items.append(item)
        if user and r.user_id == user.id:
            user_review_item = item

    visible_count = len(review_items)
    avg_rating = round(sum_ratings / visible_count, 1) if visible_count > 0 else 0.0

    # Verified purchase check for the authenticated user
    is_verified_purchaser = False
    if user:
        is_verified_purchaser = (
            db.query(OrderItem.id)
            .join(Order, Order.id == OrderItem.order_id)
            .filter(
                Order.buyer_id == user.id,
                OrderItem.product_id == product_id,
                OrderItem.fulfillment_status.in_(["DELIVERED", "COMPLETED"]),
            )
            .first()
            is not None
        )

    can_review = bool(user and not has_any_user_review)

    return ProductReviewsSummaryResponse(
        product_id=product_id,
        average_rating=avg_rating,
        total_reviews=visible_count,
        rating_distribution=distribution,
        user_review=user_review_item,
        can_review=can_review,
        is_verified_purchaser=is_verified_purchaser,
        reviews=review_items,
    )


@router.post("/api/products/{product_id}/reviews", response_model=ProductReviewItem, status_code=status.HTTP_201_CREATED)
def submit_product_review(
    product_id: int,
    review_data: ProductReviewCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Submit a verified customer review and rating for a product (Auth required, 1 review per buyer)."""
    prod = (
        db.query(Product)
        .filter(Product.id == product_id, *public_product_filters(require_available_stock=False))
        .first()
    )
    if not prod:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found or is currently unavailable",
        )

    # 1 review per buyer per product check
    if prod.seller_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Sellers cannot submit reviews on their own products.",
        )

    existing_review = (
        db.query(ProductReview)
        .filter(ProductReview.product_id == product_id, ProductReview.user_id == current_user.id)
        .first()
    )
    if existing_review:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You have already submitted a review for this product. You can update your existing review.",
        )

    # Validate rating
    if review_data.rating < 1 or review_data.rating > 5:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Rating must be between 1 and 5 stars.",
        )

    # Check verified purchase against actual completed/delivered orders
    is_verified = (
        db.query(OrderItem.id)
        .join(Order, Order.id == OrderItem.order_id)
        .filter(
            Order.buyer_id == current_user.id,
            OrderItem.product_id == product_id,
            OrderItem.fulfillment_status.in_(["DELIVERED", "COMPLETED"]),
        )
        .first()
        is not None
    )

    new_review = ProductReview(
        product_id=product_id,
        user_id=current_user.id,
        user_name=current_user.name or "MarketHub Customer",
        rating=review_data.rating,
        title=review_data.title.strip(),
        comment=review_data.comment.strip(),
        verified_purchase=is_verified,
        helpful_count=0,
    )
    db.add(new_review)
    db.commit()
    db.refresh(new_review)

    return ProductReviewItem(
        id=new_review.id,
        product_id=new_review.product_id,
        user_id=new_review.user_id,
        user_name=new_review.user_name,
        rating=new_review.rating,
        title=new_review.title,
        comment=new_review.comment,
        verified_purchase=new_review.verified_purchase,
        helpful_count=0,
        has_voted_helpful=False,
        created_at=new_review.created_at.isoformat() if new_review.created_at else None,
        updated_at=None,
    )


@router.put("/api/products/{product_id}/reviews/{review_id}", response_model=ProductReviewItem)
def update_product_review(
    product_id: int,
    review_id: int,
    review_data: ProductReviewUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update an existing customer review (Author or Admin only)."""
    rev = (
        db.query(ProductReview)
        .filter(ProductReview.id == review_id, ProductReview.product_id == product_id)
        .first()
    )
    if not rev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    if rev.user_id != current_user.id and current_user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to edit this review",
        )

    if review_data.rating is not None:
        if review_data.rating < 1 or review_data.rating > 5:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Rating must be between 1 and 5 stars.",
            )
        rev.rating = review_data.rating

    if review_data.title is not None and review_data.title.strip():
        rev.title = review_data.title.strip()

    if review_data.comment is not None and review_data.comment.strip():
        rev.comment = review_data.comment.strip()

    rev.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(rev)

    # Check if current user voted
    has_voted = (
        db.query(ProductReviewVote.id)
        .filter(ProductReviewVote.review_id == rev.id, ProductReviewVote.user_id == current_user.id)
        .first()
        is not None
    )

    return ProductReviewItem(
        id=rev.id,
        product_id=rev.product_id,
        user_id=rev.user_id,
        user_name=rev.user_name,
        rating=rev.rating,
        title=rev.title,
        comment=rev.comment,
        verified_purchase=rev.verified_purchase,
        helpful_count=rev.helpful_count,
        has_voted_helpful=has_voted,
        created_at=rev.created_at.isoformat() if rev.created_at else None,
        updated_at=rev.updated_at.isoformat() if rev.updated_at else None,
    )


@router.delete("/api/products/{product_id}/reviews/{review_id}")
def delete_product_review(
    product_id: int,
    review_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a customer review (Author or Admin only)."""
    rev = (
        db.query(ProductReview)
        .filter(ProductReview.id == review_id, ProductReview.product_id == product_id)
        .first()
    )
    if not rev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    if rev.user_id != current_user.id and current_user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to delete this review",
        )

    db.delete(rev)
    db.commit()
    return {"message": "Review deleted successfully"}


@router.post("/api/products/{product_id}/reviews/{review_id}/helpful", response_model=ReviewHelpfulVoteResponse)
def vote_review_helpful(
    product_id: int,
    review_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Toggle a helpful vote on a customer review (Auth required, 1 vote per user)."""
    rev = db.query(ProductReview).filter(ProductReview.id == review_id, ProductReview.product_id == product_id).first()
    if not rev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    if rev.user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authors cannot vote their own reviews as helpful.",
        )

    existing_vote = (
        db.query(ProductReviewVote)
        .filter(ProductReviewVote.review_id == review_id, ProductReviewVote.user_id == current_user.id)
        .first()
    )

    if existing_vote:
        # Toggle off / remove vote
        db.delete(existing_vote)
        rev.helpful_count = max(0, rev.helpful_count - 1)
        db.commit()
        return ReviewHelpfulVoteResponse(
            message="Helpful vote removed",
            helpful_count=rev.helpful_count,
            voted=False,
            has_voted=False,
        )
    else:
        # Register vote
        new_vote = ProductReviewVote(review_id=review_id, user_id=current_user.id)
        db.add(new_vote)
        rev.helpful_count += 1
        db.commit()
        return ReviewHelpfulVoteResponse(
            message="Helpful vote recorded",
            helpful_count=rev.helpful_count,
            voted=True,
            has_voted=True,
        )


@router.post("/api/products/{product_id}/check-delivery", response_model=ProductDeliveryCheckResponse)
def check_product_delivery_serviceability(
    product_id: int,
    payload: ProductDeliveryCheckRequest,
    db: Session = Depends(get_db),
):
    """Verify Indian postal pincode serviceability, estimated delivery timeframe, and COD eligibility."""
    prod = (
        db.query(Product)
        .filter(Product.id == product_id, *public_product_filters(require_available_stock=False))
        .first()
    )
    if not prod:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found or is currently unavailable",
        )

    code = payload.pincode.strip()
    if code in ("999999", "000000"):
        return ProductDeliveryCheckResponse(
            pincode=code,
            is_serviceable=False,
            estimated_delivery_days=0,
            estimated_delivery_date="",
            shipping_fee=0.0,
            cod_available=False,
            message=f"Delivery is currently unserviceable to PIN code {code}.",
        )

    prefix2 = code[:2]
    # Metro Zones: Delhi NCR (11), Mumbai (40), Bengaluru (56), Chennai (60), Kolkata (70), Hyderabad (50), Ahmedabad (38), Pune (41)
    metro_prefixes = {"11", "40", "56", "60", "70", "50", "38", "41"}
    remote_prefixes = {"19", "79"}

    now = datetime.now(timezone.utc)
    if prefix2 in metro_prefixes:
        days = 2
        zone_label = "Metro Express Zone"
    elif prefix2 in remote_prefixes:
        days = 6
        zone_label = "Special Transit Zone"
    else:
        days = 4
        zone_label = "Standard Postal Zone"

    delivery_date = now + timedelta(days=days)
    date_str = delivery_date.strftime("%A, %b %d")

    cod_available = bool(prod.is_cod_eligible)

    msg = f"Delivery available by {date_str} ({zone_label}). Free Shipping."
    if cod_available:
        msg += " Cash on Delivery (COD) available."
    else:
        msg += " Prepaid orders only (COD not available for this item)."

    return ProductDeliveryCheckResponse(
        pincode=code,
        is_serviceable=True,
        estimated_delivery_days=days,
        estimated_delivery_date=date_str,
        shipping_fee=0.0,
        cod_available=cod_available,
        message=msg,
    )


@router.get("/api/products/{product_id}/inquiries", response_model=ProductInquiriesResponse)
def get_product_inquiries(
    product_id: int,
    db: Session = Depends(get_db),
):
    """Retrieve public customer questions and merchant responses for a product."""
    prod = (
        db.query(Product)
        .filter(Product.id == product_id, *public_product_filters(require_available_stock=False))
        .first()
    )
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    queries = (
        db.query(SupportQuery)
        .filter(SupportQuery.product_id == product_id, SupportQuery.is_public == True)
        .order_by(SupportQuery.created_at.desc())
        .all()
    )

    inquiry_items = []
    for q in queries:
        reply_items = []
        for rep in q.replies:
            sender_name = "MarketHub Support"
            if rep.sender_role == "SELLER":
                sender_name = "Merchant Partner"
                if rep.sender:
                    s_app = db.query(SellerApplication).filter(SellerApplication.user_id == rep.sender_id).first()
                    if s_app and s_app.shop_name:
                        sender_name = f"{s_app.shop_name} (Seller)"
            elif rep.admin:
                sender_name = f"{rep.admin.name} (MarketHub Support)"

            reply_items.append(
                ProductInquiryReplyItem(
                    id=rep.id,
                    query_id=rep.query_id,
                    sender_id=rep.sender_id or rep.admin_id,
                    sender_role=rep.sender_role,
                    sender_name=sender_name,
                    message=rep.message,
                    created_at=rep.created_at.isoformat() if rep.created_at else None,
                )
            )

        inquiry_items.append(
            ProductInquiryItem(
                id=q.id,
                product_id=q.product_id,
                seller_id=q.seller_id,
                user_id=q.user_id,
                name=q.name,
                question=q.message,
                subject=q.subject,
                status=q.status,
                created_at=q.created_at.isoformat() if q.created_at else None,
                replies=reply_items,
            )
        )

    return ProductInquiriesResponse(
        product_id=product_id,
        total=len(inquiry_items),
        inquiries=inquiry_items,
    )
