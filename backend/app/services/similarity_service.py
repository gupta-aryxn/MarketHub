"""Semantic Product Similarity Service.
======================================
Provides:
- Vector-based semantic candidate retrieval and ranking using cosine similarity.
- Bounded candidate pre-filtering by category, approved seller, active status, and in-stock inventory.
- Graceful non-semantic fallback to category products when embeddings are unpopulated or unconfigured.
- Excludes source product and strictly avoids fabricated/mock vectors or scores.
"""

from __future__ import annotations

from collections import defaultdict
import logging
import os
import re
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import case, func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.order import OrderItem
from app.models.product import Product, ProductEmbedding
from app.models.user import SellerApplication
from app.schemas.base import PublicProductItem
from app.services.homepage_service import serialize_public_product_model
from app.search.embeddings import cosine_similarity
from app.search.product_visibility import public_product_filters

logger = logging.getLogger("markethub.similarity.service")


def _tokenize_title(title: str) -> set[str]:
    """Tokenize product title into normalized lowercase words for token overlap evaluation."""
    return set(re.findall(r"\b[a-z0-9]{2,}\b", (title or "").lower()))


def _title_token_overlap(tokens_a: set[str], tokens_b: set[str]) -> float:
    """Compute token overlap ratio between two token sets."""
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / max(len(tokens_a), len(tokens_b))


def _get_store_names(db: Session, seller_ids: set[int]) -> dict[int, str]:
    """Efficiently fetch approved merchant shop names in a single batch query."""
    if not seller_ids:
        return {}
    apps = (
        db.query(SellerApplication.user_id, SellerApplication.shop_name)
        .filter(
            SellerApplication.user_id.in_(seller_ids),
            SellerApplication.status == "APPROVED",
        )
        .all()
    )
    return {row[0]: row[1] for row in apps if row[0] and row[1]}


def get_similar_products(
    db: Session,
    product_id: int,
    limit: int = 8,
    min_similarity: float | None = None,
) -> dict[str, Any]:
    """Retrieve semantically similar products for a given source product.

    Guarantees:
    - Bounded candidate pool: Pre-filters active, approved, in-stock products with embeddings.
    - Excludes self: The source product is strictly omitted.
    - Pure semantic scoring: Calculates cosine similarity in [-1, 1], filtering by threshold.
    - Honest fallback: If embeddings are missing or no candidates meet threshold, falls back to
      category products and explicitly sets is_semantic=False and similarity_score=None.
    """
    limit = min(max(int(limit), 1), 30)

    # 1. Verify source product exists and meets public visibility criteria
    source_product = (
        db.query(Product)
        .options(
            joinedload(Product.category),
            selectinload(Product.variants),
        )
        .filter(
            Product.id == product_id,
            *public_product_filters(require_available_stock=False),
        )
        .first()
    )

    if not source_product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product #{product_id} not found or is currently unavailable",
        )

    # 2. Determine similarity threshold
    if min_similarity is None:
        try:
            min_similarity = float(os.getenv("SEMANTIC_MIN_SIMILARITY", "0.20"))
        except (ValueError, TypeError):
            min_similarity = 0.20

    # 3. Retrieve source embedding (strictly read-only from database; no synchronous inference)
    source_emb = (
        db.query(ProductEmbedding)
        .filter(ProductEmbedding.product_id == product_id)
        .first()
    )

    # 4. Semantic similarity candidate search with stratified candidate pools
    top_candidates: list[tuple[Product, float]] = []

    if source_emb and source_emb.embedding:
        pub_filters = public_product_filters(require_available_stock=True)

        # Pre-compute demand subquery for hybrid candidate selection (orders-based demand)
        demand_sq = (
            db.query(
                OrderItem.product_id.label("pid"),
                func.count(OrderItem.id).label("demand_score"),
            )
            .group_by(OrderItem.product_id)
            .subquery()
        )

        # Pool A: Same-category candidates (25 recent + 25 highest-demand, up to 50 deduplicated)
        recent_same_cat = (
            db.query(Product, ProductEmbedding.embedding)
            .join(ProductEmbedding, Product.id == ProductEmbedding.product_id)
            .options(
                joinedload(Product.category),
                selectinload(Product.variants),
            )
            .filter(
                Product.id != product_id,
                Product.category_id == source_product.category_id,
                *pub_filters,
            )
            .order_by(Product.created_at.desc())
            .limit(25)
            .all()
        )
        recent_same_ids = {prod.id for prod, _ in recent_same_cat}

        demand_same_cat = (
            db.query(Product, ProductEmbedding.embedding)
            .join(ProductEmbedding, Product.id == ProductEmbedding.product_id)
            .outerjoin(demand_sq, Product.id == demand_sq.c.pid)
            .options(
                joinedload(Product.category),
                selectinload(Product.variants),
            )
            .filter(
                Product.id != product_id,
                Product.id.notin_(recent_same_ids),
                Product.category_id == source_product.category_id,
                *pub_filters,
            )
            .order_by(func.coalesce(demand_sq.c.demand_score, 0).desc(), Product.created_at.desc())
            .limit(25)
            .all()
        )
        same_cat_rows = recent_same_cat + demand_same_cat
        same_cat_ids = {prod.id for prod, _ in same_cat_rows}
        excluded_ids = same_cat_ids | {product_id}

        # Pool B: Cross-category candidates (25 recent + 25 highest-demand + deficit from Pool A)
        cross_cat_limit = 50 + max(0, 50 - len(same_cat_rows))
        half_cross = cross_cat_limit // 2

        recent_cross = (
            db.query(Product, ProductEmbedding.embedding)
            .join(ProductEmbedding, Product.id == ProductEmbedding.product_id)
            .options(
                joinedload(Product.category),
                selectinload(Product.variants),
            )
            .filter(
                Product.id.notin_(excluded_ids),
                Product.category_id != source_product.category_id,
                *pub_filters,
            )
            .order_by(Product.created_at.desc())
            .limit(half_cross)
            .all()
        )
        recent_cross_ids = {prod.id for prod, _ in recent_cross}

        demand_cross = (
            db.query(Product, ProductEmbedding.embedding)
            .join(ProductEmbedding, Product.id == ProductEmbedding.product_id)
            .outerjoin(demand_sq, Product.id == demand_sq.c.pid)
            .options(
                joinedload(Product.category),
                selectinload(Product.variants),
            )
            .filter(
                Product.id.notin_(excluded_ids | recent_cross_ids),
                Product.category_id != source_product.category_id,
                *pub_filters,
            )
            .order_by(func.coalesce(demand_sq.c.demand_score, 0).desc(), Product.created_at.desc())
            .limit(cross_cat_limit - len(recent_cross))
            .all()
        )
        cross_cat_rows = recent_cross + demand_cross

        # Combined stratified candidate pool (max 100 total candidates, 0 duplicates)
        candidate_rows = same_cat_rows + cross_cat_rows

        scored: list[tuple[Product, float]] = []
        for prod, emb_vec in candidate_rows:
            sim = cosine_similarity(source_emb.embedding, emb_vec)
            if sim >= min_similarity:
                scored.append((prod, sim))

        # Sort descending by similarity score
        scored.sort(key=lambda x: x[1], reverse=True)

        # Phase 4 P1: Near-duplicate title suppression & seller diversity cap (max 2 per seller)
        selected_candidates: list[tuple[Product, float]] = []
        seller_counts: dict[int, int] = defaultdict(int)

        for prod, sim in scored:
            sid = prod.seller_id
            # Enforce seller diversity cap: max 2 products per seller in similar products
            if sid is not None and seller_counts[sid] >= 2:
                continue

            # Enforce near-duplicate title suppression (same seller with >= 0.80 token overlap)
            prod_tokens = _tokenize_title(prod.name)
            is_near_duplicate = False
            for existing_prod, _ in selected_candidates:
                if existing_prod.seller_id == sid:
                    existing_tokens = _tokenize_title(existing_prod.name)
                    overlap = _title_token_overlap(prod_tokens, existing_tokens)
                    if overlap >= 0.80:
                        is_near_duplicate = True
                        break

            if is_near_duplicate:
                continue

            selected_candidates.append((prod, sim))
            if sid is not None:
                seller_counts[sid] += 1

            if len(selected_candidates) >= limit:
                break

        top_candidates = selected_candidates

    # 5. Build response: Semantic or Fallback
    if top_candidates:
        seller_ids = {p.seller_id for p, _ in top_candidates if p.seller_id}
        store_names = _get_store_names(db, seller_ids)

        items: list[PublicProductItem] = []
        for p, score in top_candidates:
            item = serialize_public_product_model(p, store_names=store_names)
            item.similarity_score = round(float(score), 4)
            items.append(item)

        from app.services.offer_service import apply_active_offers_to_public_items
        apply_active_offers_to_public_items(db, items)

        return {
            "items": items,
            "total": len(items),
            "is_semantic": True,
        }

    # 6. Fallback: Category-based recommendation with explicit is_semantic=False
    logger.info(
        "Semantic similarity returned 0 items for product #%d. Falling back to category products.",
        product_id,
    )
    fallback_query = (
        db.query(Product)
        .options(
            joinedload(Product.category),
            selectinload(Product.variants),
        )
        .filter(
            Product.id != product_id,
            Product.category_id == source_product.category_id,
            *public_product_filters(require_available_stock=True),
        )
        .order_by(Product.created_at.desc())
        .limit(limit)
        .all()
    )

    fallback_products = list(fallback_query)

    if len(fallback_products) < limit:
        excluded = {p.id for p in fallback_products} | {product_id}
        extra_products = (
            db.query(Product)
            .options(
                joinedload(Product.category),
                selectinload(Product.variants),
            )
            .filter(
                Product.id.notin_(excluded),
                *public_product_filters(require_available_stock=True),
            )
            .order_by(Product.created_at.desc())
            .limit(limit - len(fallback_products))
            .all()
        )
        fallback_products.extend(extra_products)

    seller_ids = {p.seller_id for p in fallback_products if p.seller_id}
    store_names = _get_store_names(db, seller_ids)

    items = []
    for p in fallback_products:
        item = serialize_public_product_model(p, store_names=store_names)
        item.similarity_score = None  # Transparent: not a semantic score
        items.append(item)

    from app.services.offer_service import apply_active_offers_to_public_items
    apply_active_offers_to_public_items(db, items)

    return {
        "items": items,
        "total": len(items),
        "is_semantic": False,
    }
