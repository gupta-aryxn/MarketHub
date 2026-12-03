"""Dedicated Deals API endpoint for public storefront."""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.offer_service import get_eligible_deals

router = APIRouter(tags=["Deals"])


@router.get("/api/deals")
def get_public_deals(
    category_id: Optional[int] = Query(None, description="Filter by product category ID"),
    min_discount: Optional[float] = Query(None, ge=0, le=100, description="Filter by minimum discount percentage"),
    min_price: Optional[float] = Query(None, ge=0, description="Minimum offer price"),
    max_price: Optional[float] = Query(None, ge=0, description="Maximum offer price"),
    search: Optional[str] = Query(None, description="Search term for product name, deal title, or seller"),
    sort_by: Optional[str] = Query("discount_desc", description="Sort order: discount_desc, price_asc, newest"),
    limit: int = Query(12, ge=1, le=50, description="Page size limit"),
    offset: int = Query(0, ge=0, description="Page offset"),
    db: Session = Depends(get_db),
):
    """Retrieve all currently active, valid seller deals for the public /deals storefront catalog."""
    return get_eligible_deals(
        db=db,
        limit=limit,
        offset=offset,
        category_id=category_id,
        min_discount=min_discount,
        min_price=min_price,
        max_price=max_price,
        search=search,
        sort_by=sort_by,
        enforce_diversity=False,
    )
