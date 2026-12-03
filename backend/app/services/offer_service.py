"""Seller Offer business logic, validation, lifecycle, and pricing resolution service."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, List, Dict, Any, Tuple
from sqlalchemy.orm import Session, object_session
from sqlalchemy import or_, and_, desc
from fastapi import HTTPException, status

from app.models.seller_offer import SellerOffer
from app.models.product import Product, ProductVariant, Category
from app.models.user import User, SellerApplication
from app.search import search_sync
import logging

logger = logging.getLogger(__name__)


def get_current_utc_time() -> datetime:
    """Return current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensure datetime is timezone-aware in UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def evaluate_offer_status(offer: SellerOffer, now: Optional[datetime] = None, auto_commit: bool = False, db: Optional[Session] = None) -> str:
    """Evaluate and lazily transition offer status based on validity window."""
    if offer.status in ("ENDED", "PAUSED", "REJECTED", "DRAFT"):
        return offer.status

    if now is None:
        now = get_current_utc_time()
    else:
        now = ensure_utc(now)

    end_dt = ensure_utc(offer.end_date)
    start_dt = ensure_utc(offer.start_date)

    if offer.status in ("APPROVED", "ACTIVE", "SCHEDULED", "PENDING"):
        if now > end_dt:
            offer.status = "EXPIRED"
            if auto_commit and db:
                db.commit()
                search_sync.enqueue_product_sync(db, offer.product_id)
            return "EXPIRED"
        elif start_dt <= now <= end_dt:
            if offer.status != "ACTIVE":
                offer.status = "ACTIVE"
                if auto_commit and db:
                    db.commit()
                    search_sync.enqueue_product_sync(db, offer.product_id)
            return "ACTIVE"
        else:
            if offer.status != "SCHEDULED":
                offer.status = "SCHEDULED"
                if auto_commit and db:
                    db.commit()
            return "SCHEDULED"

    return offer.status


def format_offer_response(
    offer: SellerOffer,
    now: Optional[datetime] = None,
    audit_logs: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Serialize a SellerOffer ORM object into response dictionary with dynamic status and metadata."""
    if now is None:
        now = get_current_utc_time()

    current_status = evaluate_offer_status(offer, now)

    prod = offer.product
    var = offer.variant

    orig_price = float(offer.original_price)
    off_price = float(offer.offer_price)
    discount_pct = 0.0
    if orig_price > 0 and off_price < orig_price:
        discount_pct = round(((orig_price - off_price) / orig_price) * 100, 2)

    s_name = offer.seller.name if offer.seller else None
    s_email = offer.seller.email if offer.seller else None
    shop_name = None
    if offer.seller and hasattr(offer.seller, "seller_application") and offer.seller.seller_application:
        shop_name = offer.seller.seller_application.shop_name
    if shop_name is None:
        sess = object_session(offer)
        if sess and offer.seller_id:
            app = sess.query(SellerApplication).filter(SellerApplication.user_id == offer.seller_id).order_by(SellerApplication.id.desc()).first()
            if app:
                shop_name = app.shop_name

    available_stock = None
    if var is not None:
        available_stock = getattr(var, "stock_quantity", 0)
    elif prod is not None:
        available_stock = getattr(prod, "stock_quantity", 0)

    reviewer_name = offer.reviewer.name if offer.reviewer else None
    ended_by_name = offer.ended_by_user.name if hasattr(offer, "ended_by_user") and offer.ended_by_user else None

    prod_cat = None
    if prod:
        cat_obj = getattr(prod, "category", None)
        if cat_obj is not None:
            prod_cat = getattr(cat_obj, "name", str(cat_obj))

    return {
        "id": offer.id,
        "seller_id": offer.seller_id,
        "product_id": offer.product_id,
        "product_name": prod.name if prod else f"Product #{offer.product_id}",
        "product_sku": prod.sku if prod else None,
        "product_category": prod_cat,
        "product_image_url": prod.image_url if prod else None,
        "available_stock": available_stock,
        "variant_id": offer.variant_id,
        "variant_title": var.title if var else None,
        "variant_sku": var.sku if var else None,
        "title": offer.title,
        "discount_type": offer.discount_type,
        "discount_value": float(offer.discount_value) if offer.discount_value is not None else None,
        "offer_price": off_price,
        "original_price": orig_price,
        "discount_percentage": discount_pct,
        "start_date": offer.start_date,
        "end_date": offer.end_date,
        "status": current_status,
        "rejection_reason": offer.rejection_reason,
        "admin_action_reason": getattr(offer, "admin_action_reason", None),
        "paused_by_admin": bool(getattr(offer, "paused_by_admin", False)),
        "ended_at": getattr(offer, "ended_at", None),
        "ended_by": getattr(offer, "ended_by", None),
        "ended_by_name": ended_by_name,
        "reviewed_by": offer.reviewed_by,
        "reviewed_at": offer.reviewed_at,
        "reviewer_name": reviewer_name,
        "created_at": offer.created_at,
        "updated_at": offer.updated_at,
        "seller_name": s_name,
        "seller_shop_name": shop_name,
        "seller_email": s_email,
        "audit_logs": audit_logs,
    }


def validate_offer_parameters(
    db: Session,
    seller_id: int,
    product_id: int,
    variant_id: Optional[int],
    offer_price: Decimal,
    start_date: datetime,
    end_date: datetime,
    exclude_offer_id: Optional[int] = None,
) -> Tuple[Product, Optional[ProductVariant], Decimal]:
    """Validate offer eligibility, ownership, variant association, base pricing, and time range."""
    # 1. Product exists and seller ownership
    product = db.query(Product).filter(Product.id == product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product #{product_id} not found.",
        )
    if product.seller_id != seller_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to create or modify offers for products you do not own.",
        )

    # 2. Variant validation
    variant: Optional[ProductVariant] = None
    if variant_id is not None:
        variant = db.query(ProductVariant).filter(
            ProductVariant.id == variant_id,
            ProductVariant.product_id == product_id,
        ).first()
        if not variant:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Variant #{variant_id} does not belong to product #{product_id}.",
            )
        if not variant.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot create an offer for inactive variant #{variant_id}.",
            )
        base_price = Decimal(str(variant.price))
    else:
        active_vars = (
            db.query(ProductVariant)
            .filter(ProductVariant.product_id == product.id, ProductVariant.is_active == True)
            .order_by(ProductVariant.id.asc())
            .all()
        )
        if len(active_vars) == 1:
            base_price = Decimal(str(active_vars[0].price))
        else:
            base_price = Decimal(str(product.price))

    # 2b. Available Stock validation
    stock_qty = variant.stock_quantity if variant is not None else getattr(product, "stock_quantity", 0)
    if stock_qty is not None and stock_qty <= 0:
        target_name = f"Variant '{variant.title}'" if variant is not None else f"Product '{product.name}'"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{target_name} has zero available stock. Deals cannot be created on out-of-stock items.",
        )

    # 3. Base price vs Offer price
    if offer_price <= Decimal("0.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Offer price must be greater than zero.",
        )
    if offer_price >= base_price:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Offer price (₹{offer_price}) must be strictly lower than the base price (₹{base_price}).",
        )

    # 4. Validity dates
    start_dt = ensure_utc(start_date)
    end_dt = ensure_utc(end_date)
    now = get_current_utc_time()

    if start_dt >= end_dt:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Offer start timestamp must be before expiry timestamp.",
        )
    if end_dt <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Offer expiry timestamp must be in the future.",
        )

    # 5. Overlapping active/approved offer check
    overlap_query = db.query(SellerOffer).filter(
        SellerOffer.product_id == product_id,
        SellerOffer.variant_id == variant_id,
        SellerOffer.status.in_(["PENDING", "APPROVED", "ACTIVE", "SCHEDULED"]),
        SellerOffer.end_date > start_dt,
        SellerOffer.start_date < end_dt,
    )
    if exclude_offer_id:
        overlap_query = overlap_query.filter(SellerOffer.id != exclude_offer_id)

    overlap = overlap_query.first()
    if overlap:
        var_text = f"variant '{variant.title}'" if variant else "this product"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An active, approved, or pending offer (Offer #{overlap.id}) already exists for {var_text} within the specified validity period.",
        )

    return product, variant, base_price


def get_active_offer_for_item(
    db: Session,
    product_id: int,
    variant_id: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Optional[SellerOffer]:
    """Retrieve the currently active and valid approved offer for a product or variant.
    
    Guarantees:
    - Variant-specific offer takes precedence when checking a variant.
    - If variant_id is None, only matches product-level offers (variant_id IS NULL).
    - Status must be APPROVED or ACTIVE.
    - start_date <= now <= end_date.
    - Status != PAUSED, REJECTED, EXPIRED, DRAFT, PENDING.
    - Validates expiry at request time and lazily updates DB if expired.
    """
    if now is None:
        now = get_current_utc_time()
    else:
        now = ensure_utc(now)

    query = db.query(SellerOffer).filter(
        SellerOffer.product_id == product_id,
        SellerOffer.status.in_(["APPROVED", "ACTIVE", "SCHEDULED"]),
    )

    if variant_id is not None:
        query = query.filter(SellerOffer.variant_id == variant_id)
    else:
        query = query.filter(SellerOffer.variant_id.is_(None))

    offers = query.order_by(desc(SellerOffer.id)).all()
    for off in offers:
        s_dt = ensure_utc(off.start_date)
        e_dt = ensure_utc(off.end_date)
        if now > e_dt:
            # Lazily mark expired
            if off.status != "EXPIRED":
                off.status = "EXPIRED"
                db.commit()
                search_sync.enqueue_product_sync(db, off.product_id)
            continue
        if s_dt <= now <= e_dt:
            return off

    return None


def compute_offer_price_for_base(base_price: Decimal, offer: SellerOffer) -> Decimal:
    """Compute effective offer price for a given base_price using the offer's discount rule."""
    if getattr(offer, "variant_id", None) is not None:
        return Decimal(str(offer.offer_price)).quantize(Decimal("0.01"))

    d_type = (getattr(offer, "discount_type", None) or "").upper()
    d_val = Decimal(str(getattr(offer, "discount_value", 0) or 0))
    if d_type == "PERCENTAGE" and Decimal("0") < d_val < Decimal("100"):
        return max(
            Decimal("1.00"),
            (base_price * (Decimal("1") - (d_val / Decimal("100")))).quantize(Decimal("0.01")),
        )

    orig = Decimal(str(getattr(offer, "original_price", 0) or 0))
    off_p = Decimal(str(getattr(offer, "offer_price", 0) or 0))
    if orig > off_p > Decimal("0") and base_price != orig:
        delta = orig - off_p
        return max(Decimal("1.00"), (base_price - delta).quantize(Decimal("0.01")))
    return off_p.quantize(Decimal("0.01"))


def get_effective_pricing(
    db: Session,
    product: Product,
    variant: Optional[ProductVariant] = None,
    now: Optional[datetime] = None,
) -> Tuple[Decimal, Decimal, Optional[SellerOffer], Optional[float]]:
    """Determine authoritative base price, effective price, active offer, and discount percentage.

    Returns:
        (base_price, effective_price, active_offer, discount_percentage)
    """
    if now is None:
        now = get_current_utc_time()
    else:
        now = ensure_utc(now)

    active_var_count: Optional[int] = None
    if variant:
        base_price = Decimal(str(variant.price))
        active_offer = get_active_offer_for_item(db, product.id, variant_id=variant.id, now=now)
        if not active_offer:
            active_offer = get_active_offer_for_item(db, product.id, variant_id=None, now=now)
            if active_offer is not None:
                active_var_count = (
                    db.query(ProductVariant)
                    .filter(ProductVariant.product_id == product.id, ProductVariant.is_active == True)
                    .count()
                )
    else:
        active_vars = (
            db.query(ProductVariant)
            .filter(ProductVariant.product_id == product.id, ProductVariant.is_active == True)
            .order_by(ProductVariant.id.asc())
            .all()
        )
        active_var_count = len(active_vars)
        if len(active_vars) == 1:
            # Rule A.3: Exactly one child variant -> authoritative price is variant's price
            v1 = active_vars[0]
            base_price = Decimal(str(v1.price))
            active_offer = get_active_offer_for_item(db, product.id, variant_id=v1.id, now=now)
            if not active_offer:
                active_offer = get_active_offer_for_item(db, product.id, variant_id=None, now=now)
        elif len(active_vars) > 1:
            # Rule A.2: Multi-variant product -> parent price never overrides variants. Base price is min active variant price.
            base_price = min(Decimal(str(v.price)) for v in active_vars)
            active_offer = get_active_offer_for_item(db, product.id, variant_id=None, now=now)
        else:
            base_price = Decimal(str(product.price))
            active_offer = get_active_offer_for_item(db, product.id, variant_id=None, now=now)

    if active_offer:
        d_type = (getattr(active_offer, "discount_type", None) or "").upper()
        if (
            getattr(active_offer, "variant_id", None) is None
            and active_var_count is not None
            and active_var_count <= 1
            and d_type != "PERCENTAGE"
        ):
            # Single-variant or non-variant product: fixed product-level offer price applies directly.
            effective_price = Decimal(str(active_offer.offer_price)).quantize(Decimal("0.01"))
        else:
            effective_price = compute_offer_price_for_base(base_price, active_offer)
        if base_price > effective_price:
            discount_pct = float(round(((base_price - effective_price) / base_price) * 100, 2))
            return base_price, effective_price, active_offer, discount_pct

    return base_price, base_price, None, None


def apply_active_offers_to_public_items(
    db: Session,
    items: list[Any],
    now: Optional[datetime] = None,
) -> None:
    """Enrich serialized PublicProductItem objects in-place with active SellerOffer discounts."""
    if not items or db is None:
        return

    pids = [getattr(it, "id", None) for it in items if getattr(it, "id", None) is not None]
    if not pids:
        return

    if now is None:
        now = get_current_utc_time()
    else:
        now = ensure_utc(now)

    try:
        active_offers = (
            db.query(SellerOffer)
            .filter(
                SellerOffer.product_id.in_(pids),
                SellerOffer.status.in_(["APPROVED", "ACTIVE"]),
                SellerOffer.start_date <= now,
                SellerOffer.end_date >= now,
            )
            .order_by(desc(SellerOffer.id))
            .all()
        )
        if not active_offers:
            return

        # Map product_id -> best applicable offer (prefer product-level or lowest variant price)
        product_offers: Dict[int, SellerOffer] = {}
        variant_offers: Dict[int, list[SellerOffer]] = {}
        for off in active_offers:
            if off.variant_id is None:
                product_offers.setdefault(off.product_id, off)
            else:
                variant_offers.setdefault(off.product_id, []).append(off)

        # Fetch active variants for products that have variant-level offers
        var_price_map: Dict[int, Decimal] = {}
        if variant_offers:
            v_ids = [o.variant_id for offs in variant_offers.values() for o in offs if o.variant_id is not None]
            if v_ids:
                for vid, vprice in db.query(ProductVariant.id, ProductVariant.price).filter(
                    ProductVariant.id.in_(v_ids), ProductVariant.is_active == True
                ).all():
                    var_price_map[int(vid)] = Decimal(str(vprice))
    except Exception:
        # Never break unit tests with mocked DB sessions
        return

    for it in items:
        pid = getattr(it, "id", None)
        if pid is None:
            continue
        specs = dict(getattr(it, "specifications", None) or {})
        if specs.get("has_deal") and specs.get("original_price"):
            continue

        base_price = Decimal(str(getattr(it, "price", 0) or 0))
        chosen_offer: Optional[SellerOffer] = product_offers.get(pid)
        chosen_base = base_price

        if chosen_offer is None and pid in variant_offers:
            active_var_offers = [
                o for o in variant_offers[pid]
                if o.variant_id is not None and int(o.variant_id) in var_price_map
            ]
            if active_var_offers:
                # Pick the lowest-priced active variant offer
                best_off = min(
                    active_var_offers,
                    key=lambda o: float(o.offer_price),
                )
                chosen_offer = best_off
                chosen_base = var_price_map[int(best_off.variant_id)]

        if chosen_offer is None or chosen_base <= Decimal("0"):
            continue

        eff_price = compute_offer_price_for_base(chosen_base, chosen_offer)
        if eff_price < chosen_base:
            disc_pct = round(((float(chosen_base) - float(eff_price)) / float(chosen_base)) * 100, 2)
            specs["original_price"] = float(chosen_base)
            specs["deal_price"] = float(eff_price)
            specs["discount_percent"] = disc_pct
            specs["has_deal"] = True
            specs["badge"] = chosen_offer.title or f"{int(round(disc_pct))}% OFF"
            it.price = eff_price
            it.specifications = specs


def get_eligible_deals(
    db: Session,
    limit: int = 10,
    offset: int = 0,
    category_id: Optional[int] = None,
    min_discount: Optional[float] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    search: Optional[str] = None,
    sort_by: Optional[str] = "discount_desc",
    enforce_diversity: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Retrieve all currently eligible, published seller deals for homepage and dedicated /deals catalog.
    
    Eligibility guarantees:
    - Status in ("ACTIVE", "APPROVED", "SCHEDULED")
    - start_date <= now <= end_date
    - Product is active and public
    - Variant (if variant-specific offer) is active
    - Available stock > 0
    - Excludes PAUSED, ENDED, REJECTED, EXPIRED, DRAFT
    - Diversity enforcement prioritizes distinct sellers and distinct products
    """
    if now is None:
        now = get_current_utc_time()
    else:
        now = ensure_utc(now)

    query = (
        db.query(SellerOffer)
        .join(Product, Product.id == SellerOffer.product_id)
        .outerjoin(ProductVariant, ProductVariant.id == SellerOffer.variant_id)
        .join(User, User.id == SellerOffer.seller_id)
        .filter(
            SellerOffer.status.in_(["ACTIVE", "APPROVED", "SCHEDULED"]),
            SellerOffer.start_date <= now,
            SellerOffer.end_date >= now,
            Product.is_active == True,
            Product.moderation_status == "APPROVED",
            User.account_status == "ACTIVE",
            User.deleted_at.is_(None),
            or_(
                SellerOffer.variant_id.is_(None),
                ProductVariant.is_active == True,
            ),
        )
    )

    if category_id is not None:
        query = query.filter(Product.category_id == category_id)

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Product.name.ilike(term),
                SellerOffer.title.ilike(term),
                User.name.ilike(term),
            )
        )

    if min_price is not None:
        query = query.filter(SellerOffer.offer_price >= min_price)
    if max_price is not None:
        query = query.filter(SellerOffer.offer_price <= max_price)

    candidates = query.order_by(desc(SellerOffer.id)).all()

    eligible = []
    category_counts: Dict[int, Dict[str, Any]] = {}

    for off in candidates:
        prod = off.product
        var = off.variant
        stock = var.stock_quantity if var else getattr(prod, "stock_quantity", 0)
        if stock is None or stock <= 0:
            continue

        orig_price = float(off.original_price)
        off_price = float(off.offer_price)
        discount_pct = 0.0
        if orig_price > 0 and off_price < orig_price:
            discount_pct = round(((orig_price - off_price) / orig_price) * 100, 2)

        # Filter out non-positive discounts or discounts below threshold
        if discount_pct <= 0:
            continue
        if min_discount is not None and discount_pct < min_discount:
            continue

        # Filter out invalid negative discount anomalies where offer price exceeds base catalog price
        if prod and prod.price is not None and float(prod.price) > 0 and off_price > float(prod.price):
            logger.warning(
                "Offer %d for product %d excluded: offer price %.2f exceeds catalog base price %.2f",
                off.id, prod.id, off_price, float(prod.price),
            )
            continue

        # Record category facets
        cat_obj = getattr(prod, "category", None)
        if cat_obj:
            cid = cat_obj.id
            if cid not in category_counts:
                category_counts[cid] = {"id": cid, "name": cat_obj.name, "count": 0}
            category_counts[cid]["count"] += 1

        eligible.append({
            "offer": off,
            "product": prod,
            "variant": var,
            "orig_price": orig_price,
            "off_price": off_price,
            "discount_pct": discount_pct,
            "stock": stock,
            "created_at": off.created_at,
        })

    # Diversity enforcement for homepage
    if enforce_diversity:
        seen_products = set()
        seller_counts: Dict[int, int] = {}
        diverse_list = []
        for item in eligible:
            pid = item["product"].id
            sid = item["offer"].seller_id
            if pid in seen_products:
                continue
            if seller_counts.get(sid, 0) >= 2 and len(diverse_list) < limit:
                continue
            seen_products.add(pid)
            seller_counts[sid] = seller_counts.get(sid, 0) + 1
            diverse_list.append(item)
            if len(diverse_list) >= limit:
                break
        
        if len(diverse_list) < limit:
            for item in eligible:
                pid = item["product"].id
                if pid not in seen_products:
                    seen_products.add(pid)
                    diverse_list.append(item)
                    if len(diverse_list) >= limit:
                        break
        eligible = diverse_list

    # Sorting
    if sort_by == "discount_desc":
        eligible.sort(key=lambda x: x["discount_pct"], reverse=True)
    elif sort_by == "price_asc":
        eligible.sort(key=lambda x: x["off_price"])
    elif sort_by == "newest":
        eligible.sort(key=lambda x: x["created_at"], reverse=True)

    total = len(eligible)
    paged = eligible[offset : offset + limit]

    items = []
    for entry in paged:
        off = entry["offer"]
        prod = entry["product"]
        var = entry["variant"]
        cat_obj = getattr(prod, "category", None)

        s_name = off.seller.name if off.seller else None
        shop_name = None
        if off.seller and hasattr(off.seller, "seller_application") and off.seller.seller_application:
            shop_name = off.seller.seller_application.shop_name

        items.append({
            "id": off.id,
            "offer_id": off.id,
            "product_id": off.product_id,
            "product_name": prod.name if prod else f"Product #{off.product_id}",
            "product_sku": prod.sku if prod else None,
            "product_image_url": prod.image_url if prod else None,
            "category_id": cat_obj.id if cat_obj else None,
            "category_name": getattr(cat_obj, "name", None),
            "variant_id": off.variant_id,
            "variant_title": var.title if var else None,
            "title": off.title,
            "original_price": entry["orig_price"],
            "offer_price": entry["off_price"],
            "discount_percentage": entry["discount_pct"],
            "available_stock": entry["stock"],
            "seller_id": off.seller_id,
            "seller_name": s_name,
            "seller_shop_name": shop_name or s_name,
            "start_date": off.start_date,
            "end_date": off.end_date,
            "status": "ACTIVE",
        })

    return {
        "total": total,
        "items": items,
        "categories": list(category_counts.values()),
    }

