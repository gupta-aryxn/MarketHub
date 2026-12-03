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



@router.get("/api/search/products", response_model=SearchProductsResponse)
def search_marketplace_products(
    q: str | None = Query(None, description="Search query string"),
    category_id: int | None = Query(None, description="Filter by category ID"),
    min_price: float | None = Query(None, ge=0, description="Minimum price filter"),
    max_price: float | None = Query(None, ge=0, description="Maximum price filter"),
    in_stock: bool | None = Query(None, description="Filter only in-stock products"),
    seller_id: int | None = Query(None, description="Filter by seller ID"),
    sort: str = Query("relevance", description="Sort option: relevance, price_asc, price_desc, newest"),
    page: int = Query(1, ge=1, description="Page number (1-based)"),
    limit: int = Query(12, ge=1, le=50, description="Results per page (default 12)"),
    suggest: bool = Query(False, description="Lightweight typeahead mode (avoids LLM calls per keystroke)"),
    db: Session = Depends(get_db),
):
    """Dedicated marketplace product search endpoint with Meilisearch and PostgreSQL fallback.

    Supports:
    - Fast typo-tolerant keyword search across title, description, category, merchant, and SKU.
    - Category, price range, stock availability, and merchant filtering.
    - Sorting by relevance, price (asc/desc), and newest arrivals.
    - Automatic, seamless fallback to PostgreSQL if Meilisearch is unavailable.
    """
    limit = min(max(limit, 1), 50) if isinstance(limit, int) else 12
    return search_service.search_products(
        db=db,
        q=q,
        category_id=category_id,
        min_price=min_price,
        max_price=max_price,
        in_stock=in_stock,
        seller_id=seller_id,
        sort=sort,
        page=page,
        limit=limit,
        suggest=suggest,
    )
