"""MarketHub API Route Handler."""

import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas import SearchProductsResponse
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
