"""Storefront homepage router.

The storefront homepage is fully autonomous and database-driven:
- Trending Now, Popular Picks, Featured Products: Precomputed algorithm ranking engine.
- Deals of the Day: Published seller offers with diversity rules.
- New Arrivals: Latest approved catalog arrivals.
- Shop by Category: Active catalog departments.

Manual curation and CMS controls have been completely removed.
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.core.cache import cache_get_json, cache_set_json, invalidate_public_catalog_caches
from app.core.dependencies import get_current_admin, get_optional_current_user, record_admin_audit
from app.db.session import get_db
from app.models.user import User
from app.schemas.homepage import HomepageConfigResponse
from app.services.homepage_service import get_automatic_homepage_sections

router = APIRouter(tags=["Homepage"])


@router.get("/api/homepage", response_model=HomepageConfigResponse)
def get_public_homepage(
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    """Public endpoint returning automatic homepage sections (personalized Featured for authenticated buyers)."""
    if isinstance(current_user, Session):
        db = current_user
        current_user = None
    now = datetime.now(timezone.utc)
    if current_user is None:
        cached = cache_get_json("mh:homepage:public:v1")
        if isinstance(cached, dict) and "sections" in cached:
            return HomepageConfigResponse(
                sections=cached["sections"],
                is_published=True,
                has_unpublished_changes=False,
                published_at=now,
            )

    sections = get_automatic_homepage_sections(db, current_user_id=current_user.id if current_user else None)
    resp = HomepageConfigResponse(
        sections=sections,
        is_published=True,
        has_unpublished_changes=False,
        published_at=now,
    )
    if current_user is None:
        cache_set_json("mh:homepage:public:v1", resp.model_dump(mode="json"))
    return resp


@router.get("/api/homepage/rankings/{section_key}")
def get_homepage_ranking_cache(
    section_key: str,
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Inspect precomputed ranking cache for algorithm-driven sections."""
    from app.services.offer_service import get_effective_pricing
    from app.services.ranking_service import get_cached_ranking_products
    try:
        from app.search.product_visibility import effective_product_stock
    except ImportError:
        from app.services.product_service import effective_product_stock
    sec = section_key.lower().strip()
    if sec not in ("trending", "popular", "featured"):
        raise HTTPException(status_code=400, detail=f"Invalid ranking section key: {section_key}")

    cache_key = f"mh:homepage:rankings:{sec}:{limit}"
    cached = cache_get_json(cache_key)
    if isinstance(cached, dict) and "items" in cached:
        return cached

    products = get_cached_ranking_products(db, sec, limit=limit)
    result = {
        "section_key": sec,
        "total": len(products),
        "items": [
            {
                "id": p.id,
                "name": p.name,
                "price": float(round(get_effective_pricing(db, p)[1], 2)),
                "category_id": p.category_id,
                "category_name": p.category.name if p.category else None,
                "image_url": p.image_url,
                "stock_quantity": effective_product_stock(p),
            }
            for p in products
        ],
    }
    cache_set_json(cache_key, result)
    return result


@router.post("/api/admin/homepage/rankings/refresh")
def admin_refresh_homepage_rankings(
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Administrator manually triggers ranking engine cache recalculation."""
    from app.services.ranking_service import refresh_homepage_rankings_cache
    counts = refresh_homepage_rankings_cache(db)
    record_admin_audit(
        db=db,
        admin_user=current_admin,
        action="REFRESH_HOMEPAGE_RANKINGS",
        entity_type="HOMEPAGE",
        entity_id=None,
        previous_value=None,
        new_value=counts,
        reason="Manual trigger of storefront ranking cache refresh",
        request=request,
    )
    db.commit()
    invalidate_public_catalog_caches()
    return {
        "message": "Storefront ranking caches refreshed successfully.",
        "counts": counts,
    }


@router.get("/api/homepage/trending/status")
def get_trending_status(db: Session = Depends(get_db)):
    """Diagnostic status for Phase 3 Trending Now Engine."""
    from app.services.trending_engine_service import trending_engine_service
    return trending_engine_service.get_admin_status(db)


@router.get("/api/admin/homepage/trending/status")
def admin_get_trending_status(
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Administrator inspects Phase 3 Trending Now Engine diagnostics."""
    from app.services.trending_engine_service import trending_engine_service
    return trending_engine_service.get_admin_status(db)


@router.post("/api/admin/homepage/trending/refresh")
def admin_refresh_trending_now_cache(
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Administrator manually triggers Phase 3 Trending Now Engine pipeline."""
    from app.services.trending_engine_service import trending_engine_service
    summary = trending_engine_service.execute_trending_pipeline(db, force_refresh_external=True)
    record_admin_audit(
        db=db,
        admin_user=current_admin,
        action="REFRESH_TRENDING_ENGINE",
        entity_type="HOMEPAGE",
        entity_id=None,
        previous_value=None,
        new_value=summary,
        reason="Manual trigger of Phase 3 Trending Now Engine pipeline",
        request=request,
    )
    db.commit()
    return {
        "message": "Phase 3 Trending Now Engine pipeline executed successfully.",
        "summary": summary,
    }

