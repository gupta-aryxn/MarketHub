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



@router.get("/api/stores/{seller_id_or_slug}", response_model=PublicStoreProfileResponse)
def get_public_store_profile(
    seller_id_or_slug: str,
    db: Session = Depends(get_db),
):
    """Retrieve public boutique store profile, statistics, and product catalog by seller ID or shop slug."""
    seller_user = None
    app_rec = None

    if seller_id_or_slug.isdigit():
        s_id = int(seller_id_or_slug)
        seller_user = (
            db.query(User)
            .filter(
                User.id == s_id,
                User.role.in_(("SELLER", "ADMIN")),
                User.account_status == "ACTIVE",
                User.deleted_at.is_(None),
            )
            .first()
        )
        if seller_user:
            app_rec = (
                db.query(SellerApplication)
                .filter(
                    SellerApplication.user_id == s_id,
                    SellerApplication.status == "APPROVED",
                )
                .order_by(SellerApplication.id.desc())
                .first()
            )
    else:
        # Match by slug or shop name
        raw_slug = seller_id_or_slug.strip().lower()
        clean_name = raw_slug.replace("-", " ")
        app_rec = (
            db.query(SellerApplication)
            .filter(
                func.lower(SellerApplication.shop_name) == clean_name,
                SellerApplication.status == "APPROVED",
            )
            .order_by(SellerApplication.id.desc())
            .first()
        )
        if not app_rec:
            # Check all approved applications for slugified match
            all_apps = db.query(SellerApplication).filter(SellerApplication.status == "APPROVED").all()
            for a in all_apps:
                if a.shop_name:
                    slug_candidate = re.sub(r'[^a-zA-Z0-9]+', '-', a.shop_name.lower()).strip('-')
                    if slug_candidate == raw_slug:
                        app_rec = a
                        break
        if app_rec:
            seller_user = (
                db.query(User)
                .filter(
                    User.id == app_rec.user_id,
                    User.role.in_(("SELLER", "ADMIN")),
                    User.account_status == "ACTIVE",
                    User.deleted_at.is_(None),
                )
                .first()
            )

    if not seller_user or not app_rec:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Store not found or is currently not an approved merchant",
        )

    seller_id = seller_user.id
    shop_name = app_rec.shop_name if app_rec.shop_name else seller_user.name
    store_slug = re.sub(r'[^a-zA-Z0-9]+', '-', shop_name.lower()).strip('-') if shop_name else str(seller_id)

    # Public products strictly scoped to this seller
    prods = (
        db.query(Product)
        .filter(
            Product.seller_id == seller_id,
            Product.is_active.is_(True),
            Product.moderation_status == "APPROVED",
            Product.price > 0,
            Product.name.isnot(None),
            func.length(func.trim(Product.name)) > 0,
        )
        .order_by(Product.created_at.desc())
        .all()
    )

    # Categories list
    cats_set = {p.category.name for p in prods if p.category}

    from app.services.offer_service import apply_active_offers_to_public_items
    try:
        from app.search.product_visibility import effective_product_stock
    except ImportError:
        from app.services.product_service import effective_product_stock

    # Genuine seller rating calculation (excluding moderated/hidden reviews)
    reviews = (
        db.query(ProductReview)
        .join(Product, ProductReview.product_id == Product.id)
        .filter(
            Product.seller_id == seller_id,
            or_(
                ProductReview.comment.is_(None),
                ~ProductReview.comment.startswith("[This review has been removed"),
            ),
        )
        .all()
    )
    total_revs = len(reviews)
    avg_rating = round(sum(r.rating for r in reviews) / total_revs, 1) if total_revs > 0 else None
    has_sufficient = total_revs >= 3

    product_items = []
    for p in prods:
        eff_stock = effective_product_stock(p)
        active_vars = [v for v in (p.variants or []) if v.is_active]
        base_price = min((float(v.price) for v in active_vars), default=float(p.price))
        product_items.append(
            PublicProductItem(
                id=p.id,
                name=p.name,
                description=p.description,
                price=round(base_price, 2),
                stock_quantity=eff_stock,
                sku=p.sku,
                image_url=p.image_url,
                category_id=p.category_id,
                category_name=p.category.name if p.category else None,
                category=p.category.name if p.category else None,
                seller_id=p.seller_id,
                store_name=shop_name,
                store_slug=store_slug,
                is_active=p.is_active,
                is_in_stock=eff_stock > 0,
                availability_status="OUT_OF_STOCK" if eff_stock <= 0 else ("LOW_STOCK" if eff_stock <= 5 else "IN_STOCK"),
                created_at=p.created_at.isoformat() if p.created_at else None,
                specifications=p.specifications or {},
                is_cod_eligible=p.is_cod_eligible,
                is_returnable=p.is_returnable,
                return_window_days=p.return_window_days,
                warranty_duration=p.warranty_duration,
                warranty_details=p.warranty_details,
            )
        )
    apply_active_offers_to_public_items(db, product_items)

    return PublicStoreProfileResponse(
        seller_id=seller_id,
        shop_name=shop_name,
        slug=store_slug,
        business_type=app_rec.business_type if app_rec else None,
        business_description=app_rec.business_description if app_rec else None,
        city=app_rec.city if app_rec else None,
        state=app_rec.state if app_rec else None,
        logo_url=app_rec.logo_url if app_rec else None,
        banner_url=app_rec.banner_url if app_rec else None,
        is_verified=(app_rec is not None and app_rec.status == "APPROVED"),
        member_since=seller_user.created_at.strftime("%B %Y") if seller_user.created_at else "2026",
        product_count=len(product_items),
        rating=avg_rating,
        average_rating=avg_rating,
        total_reviews=total_revs,
        has_sufficient_ratings=has_sufficient,
        categories=sorted(list(cats_set)),
        products=product_items,
    )
