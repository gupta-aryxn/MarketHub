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



def get_or_create_wishlist(user_id: int, db: Session) -> Wishlist:
    wl = db.query(Wishlist).filter(Wishlist.user_id == user_id).first()
    if not wl:
        wl = Wishlist(user_id=user_id)
        db.add(wl)
        db.commit()
        db.refresh(wl)
    return wl


@router.get("/api/wishlist", response_model=WishlistResponse)
def get_user_wishlist(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve saved wishlist items for the authenticated user."""
    from app.services.offer_service import get_effective_pricing
    try:
        from app.search.product_visibility import effective_product_stock
    except ImportError:
        from app.services.product_service import effective_product_stock

    wl = get_or_create_wishlist(current_user.id, db)
    items: list[WishlistItemDetail] = []
    for wi in wl.items:
        p = wi.product
        if not p:
            continue
        cat_name = p.category.name if p.category else None
        _base_p, eff_p, _off, _disc = get_effective_pricing(db, p)
        eff_stock = effective_product_stock(p)
        items.append(
            WishlistItemDetail(
                id=wi.id,
                product_id=p.id,
                name=p.name,
                price=float(round(eff_p, 2)),
                image_url=p.image_url,
                category_name=cat_name,
                is_in_stock=(
                    eff_stock > 0
                    and bool(p.is_active)
                    and p.moderation_status == "APPROVED"
                ),
                added_at=wi.created_at,
            )
        )
    return WishlistResponse(items=items, total=len(items))


@router.post("/api/wishlist")
def add_to_wishlist(
    payload: WishlistAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save a product to the user's persistent wishlist."""
    prod = _get_sellable_product(db, payload.product_id)
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    wl = get_or_create_wishlist(current_user.id, db)
    existing = db.query(WishlistItem).filter(
        WishlistItem.wishlist_id == wl.id,
        WishlistItem.product_id == prod.id,
    ).first()

    if not existing:
        db.add(WishlistItem(wishlist_id=wl.id, product_id=prod.id))
        db.commit()

    return {"message": f"Saved {prod.name} to wishlist", "in_wishlist": True}


@router.delete("/api/wishlist/items/{product_id}")
def remove_from_wishlist(
    product_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a product from the user's persistent wishlist."""
    wl = get_or_create_wishlist(current_user.id, db)
    item = db.query(WishlistItem).filter(
        WishlistItem.wishlist_id == wl.id,
        WishlistItem.product_id == product_id,
    ).first()

    if item:
        db.delete(item)
        db.commit()

    return {"message": "Product removed from wishlist", "in_wishlist": False}


@router.post("/api/wishlist/move-to-cart", response_model=CartResponse)
def move_wishlist_to_cart(
    payload: WishlistAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Move an item from the wishlist into the shopping cart."""
    prod = _get_sellable_product(db, payload.product_id)
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found or unavailable")
    var = None
    if _has_product_variants(db, prod.id):
        var = _get_default_variant(db, prod.id)
        if not var:
            raise HTTPException(status_code=409, detail="This product has no active variants available for purchase")

    wl = get_or_create_wishlist(current_user.id, db)
    w_item = db.query(WishlistItem).filter(
        WishlistItem.wishlist_id == wl.id,
        WishlistItem.product_id == prod.id,
    ).first()
    if w_item:
        db.delete(w_item)

    cart = get_or_create_cart(current_user.id, db)
    db.query(Cart).filter(Cart.id == cart.id).with_for_update().first()
    target_variant_id = var.id if var else None
    available_stock = var.stock_quantity if var else prod.stock_quantity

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
        c_item = existing_items[0]
        for extra in existing_items[1:]:
            db.delete(extra)
        c_item.quantity = min(c_item.quantity + 1, available_stock)
    else:
        db.add(CartItem(cart_id=cart.id, product_id=prod.id, variant_id=target_variant_id, quantity=1))

    db.commit()
    db.refresh(cart)
    return build_cart_response(cart, db)
