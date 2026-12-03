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
from app.search import search_sync
from app.search import search_service

logger = logging.getLogger(__name__)

router = APIRouter()






@router.get("/api/cart", response_model=CartResponse)
def get_user_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve the authenticated buyer's persistent shopping cart."""
    cart = get_or_create_cart(current_user.id, db)
    return build_cart_response(cart, db)


@router.post("/api/cart", response_model=CartResponse)
@router.post("/api/cart/items", response_model=CartResponse)
def add_to_cart(
    payload: CartItemAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a product or variant to the buyer's persistent shopping cart."""
    prod = _get_sellable_product(db, payload.product_id)
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found or unavailable")

    var = None
    if payload.variant_id:
        var = db.query(ProductVariant).filter(
            ProductVariant.id == payload.variant_id,
            ProductVariant.product_id == prod.id,
            ProductVariant.is_active == True,
        ).first()
        if not var:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found")
    elif _has_product_variants(db, prod.id):
        var = _get_default_variant(db, prod.id)
        if not var:
            raise HTTPException(status_code=409, detail="This product has no active variants available for purchase")

    available_stock = var.stock_quantity if var else prod.stock_quantity
    if available_stock < payload.quantity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Requested quantity ({payload.quantity}) exceeds available stock ({available_stock})",
        )

    cart = get_or_create_cart(current_user.id, db)
    # Lock the cart row to serialize concurrent additions and avoid duplicate rows
    db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()

    target_variant_id = var.id if var else None
    existing_items = (
        db.query(CartItem)
        .filter(
            CartItem.cart_id == cart.id,
            CartItem.product_id == payload.product_id,
            CartItem.variant_id == target_variant_id,
        )
        .order_by(CartItem.id.asc())
        .all()
    )

    if existing_items:
        existing_item = existing_items[0]
        total_quantity = sum(item.quantity for item in existing_items)
        for extra in existing_items[1:]:
            db.delete(extra)
        new_quantity = total_quantity + payload.quantity
        if new_quantity > available_stock:
            existing_item.quantity = available_stock
        else:
            existing_item.quantity = new_quantity
    else:
        new_item = CartItem(
            cart_id=cart.id,
            product_id=prod.id,
            variant_id=target_variant_id,
            quantity=payload.quantity,
        )
        db.add(new_item)

    db.commit()
    db.refresh(cart)
    return build_cart_response(cart, db)


@router.patch("/api/cart/items/{item_id}", response_model=CartResponse)
def update_cart_item_quantity(
    item_id: int,
    payload: CartItemUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update item quantity in cart. Passing quantity=0 removes the item."""
    cart = get_or_create_cart(current_user.id, db)
    db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
    item = db.query(CartItem).filter(CartItem.id == item_id, CartItem.cart_id == cart.id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart item not found")

    if payload.quantity <= 0:
        db.delete(item)
    else:
        prod = _get_sellable_product(db, item.product_id)
        if not prod:
            raise HTTPException(status_code=409, detail="This product is no longer available for purchase")
        var = None
        if item.variant_id:
            var = (
                db.query(ProductVariant)
                .filter(
                    ProductVariant.id == item.variant_id,
                    ProductVariant.product_id == prod.id,
                    ProductVariant.is_active.is_(True),
                )
                .first()
            )
            if not var:
                raise HTTPException(status_code=409, detail="This product variant is no longer available")
        elif _has_product_variants(db, prod.id):
            var = _get_default_variant(db, prod.id)
            if var:
                item.variant_id = var.id
        available_stock = var.stock_quantity if var else (prod.stock_quantity if prod else 0)
        item.quantity = min(payload.quantity, available_stock)

    db.commit()
    db.refresh(cart)
    return build_cart_response(cart, db)


@router.delete("/api/cart/items/{item_id}", response_model=CartResponse)
def remove_cart_item(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a single line item from the shopping cart."""
    cart = get_or_create_cart(current_user.id, db)
    db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
    item = db.query(CartItem).filter(CartItem.id == item_id, CartItem.cart_id == cart.id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart item not found")

    db.delete(item)
    db.commit()
    db.refresh(cart)
    return build_cart_response(cart, db)


@router.delete("/api/cart", response_model=CartResponse)
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Empty the buyer's shopping cart."""
    cart = get_or_create_cart(current_user.id, db)
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    db.commit()
    db.refresh(cart)
    return build_cart_response(cart, db)


@router.post("/api/cart/sync", response_model=CartResponse)
def sync_guest_cart(
    payload: CartSyncRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Merge guest cart items into authenticated user's persistent cart without duplicates."""
    cart = get_or_create_cart(current_user.id, db)
    db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
    for g_item in payload.items:
        prod_id = g_item.productId or g_item.product_id
        if not prod_id:
            continue
        prod = _get_sellable_product(db, prod_id)
        if not prod:
            continue

        var = None
        var_id = g_item.variantId or g_item.variant_id
        if var_id:
            var = db.query(ProductVariant).filter(
                ProductVariant.id == var_id,
                ProductVariant.product_id == prod.id,
                ProductVariant.is_active == True,
            ).first()
            if not var:
                continue
        elif _has_product_variants(db, prod.id):
            var = _get_default_variant(db, prod.id)
            if not var:
                continue

        max_stock = var.stock_quantity if var else prod.stock_quantity
        if max_stock <= 0:
            continue

        target_variant_id = var.id if var else None
        existing_items = (
            db.query(CartItem)
            .filter(
                CartItem.cart_id == cart.id,
                CartItem.product_id == prod.id,
                CartItem.variant_id == target_variant_id,
            )
            .order_by(CartItem.id.asc())
            .all()
        )

        if existing_items:
            existing = existing_items[0]
            for extra in existing_items[1:]:
                db.delete(extra)
            existing.quantity = min(existing.quantity + g_item.quantity, max_stock)
        else:
            db.add(
                CartItem(
                    cart_id=cart.id,
                    product_id=prod.id,
                    variant_id=target_variant_id,
                    quantity=min(g_item.quantity, max_stock),
                )
            )

    db.commit()
    db.refresh(cart)
    return build_cart_response(cart, db)


class CartCrossSellRequest(BaseModel):
    """Request payload for cart cross-sell recommendations."""

    product_ids: List[int] = Field(default_factory=list, max_length=20)
    limit: int = Field(default=4, ge=1, le=8)


_UNIT_TOKENS = {"inch", "inches", "cm", "mm", "gb", "tb", "mb", "oz", "ml", "kg", "g", "w", "v", "pro", "ultra", "max", "elite", "prime", "air", "plus", "mini", "edition"}


def _extract_product_head_nouns(name: str) -> tuple[str, str]:
    """Extract normalized last-1 and last-2 meaningful nouns from a product title for substitute detection."""
    import re
    from app.search.taxonomy import TAXONOMY_REGISTRY

    tokens = [t for t in re.findall(r"[a-z0-9]+", (name or "").lower()) if not t.isdigit()]
    clean = [
        t for t in tokens
        if len(t) >= 2 and not re.match(r"^\d+[a-z]?$", t) and t not in _UNIT_TOKENS
    ]
    if not clean:
        return "", ""
    last1 = clean[-1]
    if last1.endswith("s") and not last1.endswith("ss") and len(last1) > 3:
        last1_sing = last1[:-1]
    else:
        last1_sing = last1

    # Normalize via existing taxonomy canonical terms (e.g. ultrabook/notebook -> laptop)
    for cat in TAXONOMY_REGISTRY.values():
        for pt in cat.product_types:
            canon = pt.canonical_term.lower()
            canon_sing = canon[:-1] if canon.endswith("s") and not canon.endswith("ss") and len(canon) > 3 else canon
            variants = {canon, canon_sing}
            for eq in list(pt.equivalent_terms) + list(pt.related_keywords):
                eq_l = eq.lower()
                if " " not in eq_l:
                    variants.add(eq_l)
                    if eq_l.endswith("s") and len(eq_l) > 3:
                        variants.add(eq_l[:-1])
            if last1_sing in variants or last1 in variants:
                last1_sing = canon_sing
                break

    last2 = f"{clean[-2]} {last1_sing}" if len(clean) >= 2 else last1_sing
    return last1_sing, last2


# Complementary category graph across MarketHub's 8 catalog categories
_COMPLEMENTARY_CATEGORIES: dict[int, set[int]] = {
    1: {1, 52, 4},       # Electronics -> Electronics (other types), High-End Audio, Books & Stationery (desk mats)
    52: {52, 1},         # High-End Audio -> Audio (other types), Electronics
    2: {2, 1},           # Fashion -> Fashion (other types), Electronics (wearables)
    3: {3, 53, 5},       # Home & Living -> Home & Living (other types), Artisan Crafts, Art & Collectibles
    4: {4, 3},           # Books & Stationery -> Books & Stationery (other types), Home & Living (lamps/desks)
    5: {5, 3, 53},       # Art & Collectibles -> Art, Home & Living, Artisan Crafts
    53: {53, 3, 5},      # Artisan Crafts -> Artisan Crafts, Home & Living, Art
    1198: {1198, 53},    # Kitchen & Dining -> Kitchen & Dining (other types), Artisan Crafts
}


@router.post("/api/cart/recommendations")
def get_cart_cross_sell_recommendations(
    payload: CartCrossSellRequest,
    db: Session = Depends(get_db),
):
    """Return complementary in-stock catalog products for items currently in the shopping bag.

    Combines:
    - P0: Product-type substitute penalty (avoids recommending another Laptop for a Laptop).
    - P1: Per-item max embedding similarity + complementary category scoring.
    - P2: Historical OrderItem co-occurrence boost from non-cancelled orders.
    """
    from collections import defaultdict
    import math
    from sqlalchemy import func
    from app.models.order import Order, OrderItem
    from app.search.embeddings import cosine_similarity
    from app.services.homepage_service import serialize_public_product_model
    from app.search.product_visibility import public_product_filters, effective_product_stock

    clean_ids = list(dict.fromkeys(int(pid) for pid in payload.product_ids if isinstance(pid, int) and pid > 0))
    if not clean_ids:
        return {"items": []}

    bag_set = set(clean_ids)

    bag_products = (
        db.query(Product.id, Product.name, Product.category_id)
        .filter(Product.id.in_(clean_ids))
        .all()
    )
    if not bag_products:
        return {"items": []}

    bag_head_1: set[str] = set()
    bag_head_2: set[str] = set()
    compatible_cats: set[int] = set()
    for _pid, pname, cid in bag_products:
        h1, h2 = _extract_product_head_nouns(pname)
        if h1:
            bag_head_1.add(h1)
        if h2:
            bag_head_2.add(h2)
        if cid is not None:
            compatible_cats.update(_COMPLEMENTARY_CATEGORIES.get(int(cid), {int(cid)}))

    bag_embs = (
        db.query(ProductEmbedding.product_id, ProductEmbedding.embedding)
        .filter(ProductEmbedding.product_id.in_(clean_ids))
        .all()
    )
    bag_vecs: list[list[float]] = []
    for _pid, vec in bag_embs:
        if not vec or not isinstance(vec, (list, tuple)):
            continue
        norm = math.sqrt(sum(float(x) * float(x) for x in vec))
        if norm > 1e-9:
            bag_vecs.append([float(x) / norm for x in vec])

    if not bag_vecs:
        return {"items": []}

    # P2: Historical OrderItem co-occurrence counts
    co_counts: dict[int, int] = {}
    matching_order_ids = (
        db.query(OrderItem.order_id)
        .join(Order, Order.id == OrderItem.order_id)
        .filter(OrderItem.product_id.in_(clean_ids), Order.status != "CANCELLED")
        .distinct()
        .subquery()
    )
    co_rows = (
        db.query(OrderItem.product_id, func.count(OrderItem.id))
        .filter(
            OrderItem.order_id.in_(db.query(matching_order_ids.c.order_id)),
            OrderItem.product_id.notin_(list(bag_set)),
        )
        .group_by(OrderItem.product_id)
        .all()
    )
    for pid, cnt in co_rows:
        if pid is not None and cnt:
            co_counts[int(pid)] = int(cnt)
    max_co = max(co_counts.values(), default=0)

    # Deterministic candidate retrieval across active in-stock catalog
    rows = (
        db.query(Product, ProductEmbedding.embedding)
        .join(ProductEmbedding, Product.id == ProductEmbedding.product_id)
        .options(joinedload(Product.category), selectinload(Product.variants))
        .filter(*public_product_filters(), Product.id.notin_(list(bag_set)))
        .order_by(Product.created_at.desc(), Product.id.desc())
        .limit(1200)
        .all()
    )

    scored: list[tuple[float, int, str, Product]] = []
    vec_dim = len(bag_vecs[0])
    for prod, vec in rows:
        if not vec or len(vec) != vec_dim:
            continue
        if effective_product_stock(prod) <= 0:
            continue

        max_sim = max(max(0.0, min(1.0, cosine_similarity(bv, vec))) for bv in bag_vecs)
        co_cnt = co_counts.get(prod.id, 0)
        if max_sim < 0.48 and co_cnt < 2:
            continue

        # P0: Penalize same-product-type substitutes
        cand_h1, cand_h2 = _extract_product_head_nouns(prod.name)
        is_substitute = (cand_h1 in bag_head_1) or (cand_h2 in bag_head_2)
        sub_penalty = -0.55 if is_substitute else 0.0

        # P1: Gentle complementary category nudge (never a substitute for relevance)
        comp_boost = 0.08 if prod.category_id in compatible_cats else 0.0

        # P2: Dampened order co-occurrence boost (requires >= 2 non-cancelled orders)
        co_boost = (
            0.20 * (math.log1p(co_cnt) / math.log1p(max(2, max_co)))
            if (co_cnt >= 2 and max_co >= 2)
            else 0.0
        )

        final_score = round(max_sim + comp_boost + co_boost + sub_penalty, 6)
        scored.append((final_score, prod.id, cand_h1, prod))

    scored.sort(key=lambda r: (-r[0], r[1]))

    # Enforce product-type uniqueness (max 1 per head noun) & category diversity (max 2 per category)
    selected: List[Product] = []
    deferred: List[Product] = []
    cat_counts: dict[int, int] = defaultdict(int)
    seen_heads: set[str] = set()

    for _sc, _pid, cand_h1, prod in scored:
        if cat_counts[prod.category_id] < 2 and (not cand_h1 or cand_h1 not in seen_heads):
            cat_counts[prod.category_id] += 1
            if cand_h1:
                seen_heads.add(cand_h1)
            selected.append(prod)
            if len(selected) >= payload.limit:
                break
        else:
            deferred.append(prod)

    if len(selected) < payload.limit:
        for prod in deferred:
            selected.append(prod)
            if len(selected) >= payload.limit:
                break

    seller_ids = {p.seller_id for p in selected if p.seller_id}
    store_names: dict[int, str] = {}
    if seller_ids:
        for uid, sname in (
            db.query(SellerApplication.user_id, SellerApplication.shop_name)
            .filter(SellerApplication.user_id.in_(seller_ids), SellerApplication.status == "APPROVED")
            .all()
        ):
            if sname:
                store_names[uid] = sname

    return {
        "items": [serialize_public_product_model(p, store_names=store_names) for p in selected]
    }
