"""MarketHub API Route Handler."""

import logging

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.cache import cache_get_json, cache_set_json
from app.db.session import get_db
from app.models import (
    Category,
    Product,
    SellerApplication,
    User,
)
from app.schemas import CategoryResponse

logger = logging.getLogger(__name__)

router = APIRouter()



@router.get("/api/categories", response_model=list[CategoryResponse])
@router.get("/api/public/categories", response_model=list[CategoryResponse])
def list_public_categories(db: Session = Depends(get_db)):
    """Public categories catalogue reflecting active merchant products."""
    cache_key = "mh:categories:public:v1"
    cached = cache_get_json(cache_key)
    if isinstance(cached, list):
        return [CategoryResponse(**item) for item in cached]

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
            Product.is_active.is_(True),
            Product.moderation_status == "APPROVED",
            Product.price > 0,
            Product.name.isnot(None),
            func.length(func.trim(Product.name)) > 0,
        )
        .group_by(Product.category_id)
        .all()
    ) if cat_ids else {}

    result = [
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
    cache_set_json(cache_key, [item.model_dump(mode="json") for item in result])
    return result
