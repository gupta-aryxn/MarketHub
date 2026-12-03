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



@router.get("/api/categories", response_model=list[CategoryResponse])
@router.get("/api/public/categories", response_model=list[CategoryResponse])
def list_public_categories(db: Session = Depends(get_db)):
    """Public categories catalogue reflecting active merchant products."""
    categories = (
        db.query(Category)
        .filter(
            ~Category.name.ilike("%test%"),
            ~Category.slug.ilike("%test%"),
            ~Category.name.ilike("%audit%"),
            ~Category.slug.ilike("%audit%"),
            ~Category.name.ilike("%meth%"),
            ~Category.slug.ilike("%meth%"),
        )
        .order_by(Category.name.asc())
        .all()
    )
    cat_ids = [c.id for c in categories]
    approved_seller_ids_query = (
        db.query(SellerApplication.user_id)
        .join(User, User.id == SellerApplication.user_id)
        .filter(
            User.role.in_(["SELLER", "ADMIN"]),
            SellerApplication.status == "APPROVED",
        )
        .distinct()
    )
    counts = dict(
        db.query(Product.category_id, func.count(Product.id))
        .filter(
            Product.category_id.in_(cat_ids),
            Product.seller_id.in_(approved_seller_ids_query),
            Product.is_active == True,
            Product.moderation_status == "APPROVED",
            Product.price > 0,
            Product.name.isnot(None),
            func.length(func.trim(Product.name)) > 0,
        )
        .group_by(Product.category_id)
        .all()
    ) if cat_ids else {}

    return [
        CategoryResponse(
            id=cat.id,
            name=cat.name,
            slug=cat.slug,
            description=cat.description,
            image_url=cat.image_url,
            product_count=counts.get(cat.id, 0),
        )
        for cat in categories
    ]
