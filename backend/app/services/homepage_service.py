"""Automatic, database-driven homepage service.

All content is dynamically and autonomously generated from genuine catalog data,
the ranking engine (Phase 2 & Phase 4), seller deals (Phase 3), and categories.
Manual curation has been completely deprecated and removed.
"""

import logging
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

from sqlalchemy import func  # noqa: E402
from sqlalchemy.orm import Session, joinedload, selectinload  # noqa: E402

from app.models.product import Category, Product  # noqa: E402
from app.models.user import SellerApplication  # noqa: E402
from app.schemas.homepage import HomepageSectionResponse  # noqa: E402
from app.schemas.product import CategoryResponse, PublicProductItem  # noqa: E402
from app.search.product_visibility import effective_product_stock, public_product_filters  # noqa: E402

AUTOMATIC_HOMEPAGE_SECTIONS_SPEC = [
    {
        "section_key": "categories",
        "title": "Shop by Category",
        "subtitle": "Explore products across our curated departments",
        "display_order": 1,
        "max_items": 16,
    },
    {
        "section_key": "trending",
        "title": "Trending Now",
        "subtitle": "Most popular styles and viral essentials this week",
        "display_order": 2,
        "max_items": 10,
    },
    {
        "section_key": "deals",
        "title": "Deals of the Day",
        "subtitle": "Unbeatable flash discounts and limited-time savings",
        "display_order": 3,
        "max_items": 10,
    },
    {
        "section_key": "featured",
        "title": "Featured Products",
        "subtitle": "Handpicked selections curated by our styling editors",
        "display_order": 4,
        "max_items": 10,
    },
    {
        "section_key": "new_arrivals",
        "title": "New Arrivals",
        "subtitle": "Fresh drops and the latest arrivals added daily",
        "display_order": 5,
        "max_items": 10,
    },
    {
        "section_key": "popular",
        "title": "Popular Picks",
        "subtitle": "Customer favorites with proven track records",
        "display_order": 6,
        "max_items": 10,
    },
]


def serialize_public_product_model(
    p: Product,
    store_names: Optional[Dict[int, str]] = None,
    extra_specs: Optional[Dict[str, Any]] = None,
) -> PublicProductItem:
    """Serializes a Product ORM model into PublicProductItem."""
    cat_name = p.category.name if p.category else ""
    s_name = (store_names.get(p.seller_id) if store_names else None) or "MarketHub Official"

    available_stock = effective_product_stock(p)
    if available_stock <= 0:
        is_in_stock = False
        avail_status = "OUT_OF_STOCK"
    elif available_stock <= 5:
        is_in_stock = True
        avail_status = "LOW_STOCK"
    else:
        is_in_stock = True
        avail_status = "IN_STOCK"

    specs = dict(p.specifications or {})
    if extra_specs:
        specs.update(extra_specs)

    return PublicProductItem(
        id=p.id,
        name=p.name,
        description=p.description,
        price=p.price,
        category_id=p.category_id,
        category_name=cat_name,
        category=cat_name,
        image_url=p.image_url,
        images=p.images or ([] if not p.image_url else [p.image_url]),
        stock_quantity=available_stock,
        is_in_stock=is_in_stock,
        availability_status=avail_status,
        store_name=s_name,
        seller_id=p.seller_id,
        specifications=specs,
        is_cod_eligible=p.is_cod_eligible,
        is_returnable=p.is_returnable,
        return_window_days=p.return_window_days,
        warranty_duration=p.warranty_duration,
        warranty_details=p.warranty_details,
    )


def serialize_category_model(cat: Category, product_counts: Dict[int, int]) -> CategoryResponse:
    """Serializes a Category ORM model into CategoryResponse."""
    return CategoryResponse(
        id=cat.id,
        name=cat.name,
        slug=cat.slug,
        description=cat.description,
        image_url=cat.image_url,
        product_count=product_counts.get(cat.id, 0),
    )


def serialize_deal_to_public_product(
    db: Optional[Session],
    deal_dict: Dict[str, Any],
    store_names: Optional[Dict[int, str]] = None,
    p: Optional[Product] = None,
) -> Optional[PublicProductItem]:
    """Serializes an eligible published seller deal into a PublicProductItem for the storefront homepage."""
    if p is None:
        if db is None:
            return None
        prod_id = deal_dict["product_id"]
        p = (
            db.query(Product)
            .options(joinedload(Product.category), selectinload(Product.variants))
            .filter(Product.id == prod_id)
            .first()
        )
    if not p:
        return None

    # Guard against invalid or sub-10% discounts for homepage Deals
    disc_percentage = float(deal_dict.get("discount_percentage") or 0.0)
    if disc_percentage < 10.0:
        return None

    # Guard against invalid negative discounts where offer price exceeds base catalog price
    off_price = float(deal_dict.get("offer_price") or 0.0)
    if p.price is not None and float(p.price) > 0 and off_price > float(p.price):
        logger.warning(
            "Excluding deal for product %d: offer price %.2f exceeds catalog base price %.2f",
            p.id, off_price, float(p.price)
        )
        return None

    cat_name = p.category.name if p.category else ""
    s_name = (store_names.get(p.seller_id) if store_names else None) or deal_dict.get("seller_shop_name") or "MarketHub Merchant"

    stock_val = deal_dict.get("available_stock") or 0
    is_in_stock = stock_val > 0
    avail_status = "OUT_OF_STOCK" if stock_val <= 0 else ("LOW_STOCK" if stock_val <= 5 else "IN_STOCK")

    specs = dict(p.specifications or {})
    specs["original_price"] = deal_dict["original_price"]
    specs["mrp"] = deal_dict["original_price"]
    specs["deal_price"] = deal_dict["offer_price"]
    specs["discount_percent"] = deal_dict["discount_percentage"]
    specs["discount_percentage"] = deal_dict["discount_percentage"]
    specs["badge"] = f"{int(deal_dict['discount_percentage'])}% OFF" if deal_dict.get('discount_percentage') else "FLASH DEAL"
    specs["deal_offer_id"] = deal_dict["id"]
    if deal_dict.get("variant_id"):
        specs["deal_variant_id"] = deal_dict["variant_id"]
        specs["deal_variant_title"] = deal_dict.get("variant_title")

    return PublicProductItem(
        id=p.id,
        name=p.name,
        description=p.description,
        price=deal_dict["offer_price"],
        category_id=p.category_id,
        category_name=cat_name,
        category=cat_name,
        image_url=p.image_url,
        images=p.images or ([] if not p.image_url else [p.image_url]),
        stock_quantity=stock_val,
        is_in_stock=is_in_stock,
        availability_status=avail_status,
        store_name=s_name,
        seller_id=p.seller_id,
        specifications=specs,
        is_cod_eligible=p.is_cod_eligible,
        is_returnable=p.is_returnable,
        return_window_days=p.return_window_days,
        warranty_duration=p.warranty_duration,
        warranty_details=p.warranty_details,
    )


# Phase 4 P2: Thread-safe in-memory 5-minute TTL caching for homepage metadata
_METADATA_CACHE: Dict[str, Any] = {
    "cat_counts": None,
    "store_names": None,
    "last_updated": 0.0,
}
_METADATA_CACHE_TTL_SECONDS = 300.0  # 5 minutes


def invalidate_homepage_metadata_cache() -> None:
    """Clear homepage metadata cache for testing or immediate invalidation."""
    _METADATA_CACHE["cat_counts"] = None
    _METADATA_CACHE["store_names"] = None
    _METADATA_CACHE["last_updated"] = 0.0
    try:
        from app.core.cache import invalidate_public_catalog_caches

        invalidate_public_catalog_caches()
    except Exception:
        pass


def _get_cached_homepage_metadata(db: Session) -> tuple[Dict[int, int], Dict[int, str]]:
    """Retrieve pre-fetched category counts and approved store names with 5-minute TTL caching."""
    now_ts = time.time()
    if (
        _METADATA_CACHE["cat_counts"] is not None
        and _METADATA_CACHE["store_names"] is not None
        and (now_ts - _METADATA_CACHE["last_updated"]) < _METADATA_CACHE_TTL_SECONDS
    ):
        return _METADATA_CACHE["cat_counts"], _METADATA_CACHE["store_names"]

    cat_counts = dict(
        db.query(Product.category_id, func.count(Product.id))
        .filter(*public_product_filters())
        .group_by(Product.category_id)
        .all()
    )
    store_names = dict(
        db.query(SellerApplication.user_id, SellerApplication.shop_name)
        .filter(SellerApplication.status == "APPROVED")
        .all()
    )

    _METADATA_CACHE["cat_counts"] = cat_counts
    _METADATA_CACHE["store_names"] = store_names
    _METADATA_CACHE["last_updated"] = now_ts

    return cat_counts, store_names


def get_automatic_homepage_sections(
    db: Session,
    current_user_id: Optional[int] = None,
) -> List[HomepageSectionResponse]:
    """Generates all 6 autonomous homepage sections dynamically from database and ranking cache."""
    now = datetime.now(timezone.utc)

    # Pre-fetch category counts and store names using 5-minute TTL cache
    cat_counts, store_names = _get_cached_homepage_metadata(db)

    sections_response: List[HomepageSectionResponse] = []

    for idx, spec in enumerate(AUTOMATIC_HOMEPAGE_SECTIONS_SPEC, start=1):
        sec_key = spec["section_key"]
        limit = spec["max_items"]

        products_resp: List[PublicProductItem] = []
        categories_resp: List[CategoryResponse] = []
        subtitle_override: Optional[str] = None

        if sec_key == "categories":
            all_cats = (
                db.query(Category)
                .filter(
                    ~Category.name.ilike("%test%"),
                    ~Category.slug.ilike("%test%"),
                    ~Category.name.ilike("%audit%"),
                    ~Category.slug.ilike("%audit%"),
                )
                .order_by(Category.name.asc())
                .limit(limit)
                .all()
            )
            categories_resp = [serialize_category_model(c, cat_counts) for c in all_cats]

        elif sec_key == "trending":
            from app.models.trending import TrendingNowCache
            target_limit = max(10, limit)
            latest_t_ver = db.query(func.max(TrendingNowCache.version)).scalar()
            trending_rows: List[TrendingNowCache] = []
            if latest_t_ver:
                trending_rows = (
                    db.query(TrendingNowCache)
                    .filter(TrendingNowCache.version == latest_t_ver, TrendingNowCache.is_active.is_(True))
                    .order_by(TrendingNowCache.rank.asc())
                    .limit(30)
                    .all()
                )

            if trending_rows:
                t_pids = [r.product_id for r in trending_rows]
                eligible_prods = (
                    db.query(Product)
                    .options(joinedload(Product.category), selectinload(Product.variants))
                    .filter(Product.id.in_(t_pids), *public_product_filters(require_available_stock=True))
                    .all()
                )
                prod_map = {p.id: p for p in eligible_prods}

                # Phase 4 P0 & P1: Attrition backfill with Category (max 3) & Seller (max 2) diversity
                cat_counts_top: Dict[int, int] = defaultdict(int)
                seller_counts_top: Dict[int, int] = defaultdict(int)
                selected_rows: List[TrendingNowCache] = []
                deferred_rows: List[TrendingNowCache] = []
                seen_pids = set()

                # Pass 1: Strict diversity enforcement (in rank order): cat < 3 AND seller < 2
                for r in trending_rows:
                    pid = r.product_id
                    if pid in prod_map and pid not in seen_pids:
                        p_obj = prod_map[pid]
                        c_id = p_obj.category_id
                        s_id = p_obj.seller_id
                        if (c_id is None or cat_counts_top[c_id] < 3) and (s_id is None or seller_counts_top[s_id] < 2):
                            if c_id is not None:
                                cat_counts_top[c_id] += 1
                            if s_id is not None:
                                seller_counts_top[s_id] += 1
                            selected_rows.append(r)
                            seen_pids.add(pid)
                            if len(selected_rows) >= target_limit:
                                break
                        else:
                            deferred_rows.append(r)

                # Pass 2: Progressive backfill - if under target_limit, relax seller cap while preserving category cap < 3
                if len(selected_rows) < target_limit:
                    remaining_deferred = []
                    for r in deferred_rows:
                        pid = r.product_id
                        if pid not in seen_pids:
                            p_obj = prod_map[pid]
                            c_id = p_obj.category_id
                            if c_id is None or cat_counts_top[c_id] < 3:
                                if c_id is not None:
                                    cat_counts_top[c_id] += 1
                                selected_rows.append(r)
                                seen_pids.add(pid)
                                if len(selected_rows) >= target_limit:
                                    break
                            else:
                                remaining_deferred.append(r)
                    deferred_rows = remaining_deferred

                # Pass 3: Final backfill - relax category cap only if insufficient categories exist in candidate pool
                if len(selected_rows) < target_limit:
                    for r in deferred_rows:
                        pid = r.product_id
                        if pid not in seen_pids:
                            seen_pids.add(pid)
                            selected_rows.append(r)
                            if len(selected_rows) >= target_limit:
                                break

                for r in selected_rows:
                    p_obj = prod_map[r.product_id]
                    badge_label = "Trending Now"
                    if r.classification == "EMERGING_TREND":
                        badge_label = "Emerging Trend"
                    elif r.classification == "SEASONAL_CONTEXT":
                        badge_label = "Seasonal Pick"

                    extra = {
                        "badge": badge_label,
                        "trend_reason": r.trend_reason or "Trending Now",
                        "trending_classification": r.classification,
                        "trending_score": float(r.score),
                    }
                    products_resp.append(serialize_public_product_model(p_obj, store_names=store_names, extra_specs=extra))
            else:
                from app.services.ranking_service import get_cached_ranking_products
                auto_prods = get_cached_ranking_products(db, "trending", limit=target_limit)
                products_resp = [serialize_public_product_model(p, store_names=store_names) for p in auto_prods]

        elif sec_key == "deals":
            from app.services.offer_service import get_eligible_deals
            eligible_deals_data = get_eligible_deals(db, limit=limit, enforce_diversity=True, min_discount=10.0)
            deal_items = eligible_deals_data.get("items", [])
            deal_pids = [d["product_id"] for d in deal_items if "product_id" in d]
            deal_prods_map: Dict[int, Product] = {}
            if deal_pids:
                found_deal_prods = (
                    db.query(Product)
                    .options(joinedload(Product.category), selectinload(Product.variants))
                    .filter(Product.id.in_(deal_pids))
                    .all()
                )
                deal_prods_map = {p.id: p for p in found_deal_prods}

            for d in deal_items:
                serialized_p = serialize_deal_to_public_product(
                    db,
                    d,
                    store_names=store_names,
                    p=deal_prods_map.get(d["product_id"]),
                )
                if serialized_p:
                    products_resp.append(serialized_p)

        elif sec_key == "featured":
            from app.services.personalized_homepage_service import get_personalized_featured_products_with_meta
            auto_prods, is_personalized = get_personalized_featured_products_with_meta(
                db, user_id=current_user_id, limit=limit
            )
            products_resp = [serialize_public_product_model(p, store_names=store_names) for p in auto_prods]
            if is_personalized:
                subtitle_override = "Personalized for your taste • Based on your bag, wishlist & orders"

        elif sec_key == "new_arrivals":
            auto_prods = (
                db.query(Product)
                .options(joinedload(Product.category), selectinload(Product.variants))
                .filter(*public_product_filters())
                .order_by(Product.created_at.desc(), Product.id.desc())
                .limit(limit)
                .all()
            )
            products_resp = [serialize_public_product_model(p, store_names=store_names) for p in auto_prods]

        elif sec_key == "popular":
            from app.services.ranking_service import get_cached_ranking_products
            auto_prods = get_cached_ranking_products(db, "popular", limit=limit)
            products_resp = [serialize_public_product_model(p, store_names=store_names) for p in auto_prods]

        if sec_key in ("trending", "featured", "new_arrivals", "popular") and products_resp:
            from app.services.offer_service import apply_active_offers_to_public_items
            apply_active_offers_to_public_items(db, products_resp, now=now)

        sections_response.append(
            HomepageSectionResponse(
                id=idx,
                section_key=sec_key,
                title=spec["title"],
                subtitle=subtitle_override or spec["subtitle"],
                is_enabled=True,
                display_order=spec["display_order"],
                mode="AUTOMATIC",
                max_items=limit,
                is_published=True,
                updated_at=now,
                items=[],
                products=products_resp,
                categories=categories_resp,
            )
        )

    return sections_response


def init_homepage_sections(db: Optional[Session] = None):
    """Backwards-compatible no-op: homepage sections are now fully automatic."""
    pass


def serialize_homepage_section(*args, **kwargs):
    """Backwards-compatible stub."""
    return {}


def check_has_unpublished_changes(*args, **kwargs):
    """Backwards-compatible stub."""
    return False


def _homepage_serialization_batch(*args, **kwargs):
    """Backwards-compatible stub."""
    return {}


__all__ = [
    "AUTOMATIC_HOMEPAGE_SECTIONS_SPEC",
    "serialize_public_product_model",
    "serialize_category_model",
    "serialize_deal_to_public_product",
    "get_automatic_homepage_sections",
    "init_homepage_sections",
    "serialize_homepage_section",
    "check_has_unpublished_changes",
    "_homepage_serialization_batch",
]

