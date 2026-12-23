"""MarketHub Product Search Service with Intelligent Query Understanding,
Meilisearch Primary Engine, and PostgreSQL Fallback.
=============================================================================
Provides:
- Intelligent Query Understanding: Linguistic normalization, singular/plural
  inflection handling, broad category intent recognition, and thematic concept expansion.
- Category-Aware Taxonomy: Searches and expansions are bounded by marketplace taxonomy,
  preventing ambiguous cross-category pollution.
- Meilisearch Primary Engine: Ultra-fast typo-tolerant keyword retrieval with
  strict matching precision ("matchingStrategy": "all").
- Transparent PostgreSQL Fallback: 100% feature and intent parity using word-boundary
  regex and taxonomy-aware SQL queries when Meilisearch is offline.
- Future Semantic-Search Readiness: Pluggable retriever architecture allowing dense
  vector embedding models (e.g., text-embedding-004) to hook into a hybrid retrieval
  pipeline without API or frontend changes.
"""

from __future__ import annotations

import logging
import math
import os
import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from fastapi import HTTPException, status
from sqlalchemy import and_, desc, func, or_
from sqlalchemy.orm import Session, selectinload

from app.models import Category, Product, ProductEmbedding, SellerApplication
from app.schemas import PublicProductItem, SearchProductsResponse
from app.search.embeddings import (
    BaseEmbeddingProvider,
    get_embedding_provider,
)
from app.search.meilisearch_client import MEILI_HOST, get_products_search_index
from app.search.product_visibility import effective_product_stock, public_product_filters
from app.search.query_understanding import QueryAnalysis, analyze_query
from app.search.taxonomy import derive_meilisearch_synonyms

_TAXONOMY_SYNONYMS: dict[str, list[str]] = derive_meilisearch_synonyms()

logger = logging.getLogger("markethub.search_service")

ALLOWED_SORT_OPTIONS = {"relevance", "price_asc", "price_desc", "newest"}


def validate_search_parameters(
    min_price: float | None = None,
    max_price: float | None = None,
    sort: str = "relevance",
    page: int = 1,
    limit: int = 20,
) -> None:
    """Validate search query and filter parameters.

    Raises:
        HTTPException(400): If any parameter values are invalid.
    """
    if page < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="page must be greater than or equal to 1",
        )
    if limit < 1 or limit > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="limit must be between 1 and 100",
        )
    if sort not in ALLOWED_SORT_OPTIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid sort option '{sort}'. Allowed values: {', '.join(sorted(ALLOWED_SORT_OPTIONS))}",
        )
    if min_price is not None and min_price < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="min_price cannot be negative",
        )
    if max_price is not None and max_price < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="max_price cannot be negative",
        )
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"min_price ({min_price}) cannot be greater than max_price ({max_price})",
        )


def build_meilisearch_filter(
    category_id: int | None = None,
    category_ids: list[int] | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    in_stock: bool | None = None,
    seller_id: int | None = None,
) -> str | None:
    """Construct sanitized typed filter expression for Meilisearch without raw string interpolation."""
    # All public search modes hide unavailable products, including variant-backed
    # products whose parent stock is stale. Meilisearch documents carry this flag.
    conditions: list[str] = ["is_in_stock = true"]

    if category_id is not None:
        conditions.append(f"category_id = {int(category_id)}")
    elif category_ids:
        clean_ids = [str(int(cid)) for cid in category_ids]
        if len(clean_ids) == 1:
            conditions.append(f"category_id = {clean_ids[0]}")
        else:
            conditions.append(f"category_id IN [{', '.join(clean_ids)}]")

    if seller_id is not None:
        conditions.append(f"seller_id = {int(seller_id)}")

    if min_price is not None:
        conditions.append(f"price >= {float(min_price)}")

    if max_price is not None:
        conditions.append(f"price <= {float(max_price)}")

    # `is_in_stock` reflects parent or active-variant inventory and already
    # covers the explicit in_stock=True request.

    return " AND ".join(conditions) if conditions else None


def _safe_selling_price(item: PublicProductItem, missing_high: bool = True) -> float:
    """Safely extract numeric selling price for sorting (handles None/invalid prices)."""
    raw = item.min_price if item.min_price is not None else item.price
    if raw is None:
        return float("inf") if missing_high else float("-inf")
    try:
        val = float(raw)
        if math.isnan(val):
            return float("inf") if missing_high else float("-inf")
        return val
    except (TypeError, ValueError):
        return float("inf") if missing_high else float("-inf")


def _safe_created_timestamp(item: PublicProductItem) -> float:
    """Safely extract numeric creation timestamp for 'newest' sorting."""
    raw = getattr(item, "created_at", None)
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, datetime):
        return raw.timestamp()
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        except ValueError:
            try:
                return float(raw)
            except ValueError:
                return 0.0
    return 0.0


def build_meilisearch_sort(sort: str) -> list[str]:
    """Translate user-facing sort option into Meilisearch sort rules."""
    sort_mapping = {
        "price_asc": ["price:asc"],
        "price_desc": ["price:desc"],
        "newest": ["created_at:desc"],
        "relevance": [],
    }
    return sort_mapping.get(sort, [])


def normalize_meilisearch_hit(hit: dict[str, Any]) -> PublicProductItem:
    """Convert a raw Meilisearch hit dictionary into a validated PublicProductItem."""
    cat_name = hit.get("category_name")
    store_name = hit.get("seller_name")
    stock = int(hit.get("stock_quantity", 0))

    if stock <= 0:
        default_avail = "OUT_OF_STOCK"
    elif stock <= 5:
        default_avail = "LOW_STOCK"
    else:
        default_avail = "IN_STOCK"

    avail_status = hit.get("availability_status") or default_avail
    is_in_stock = hit.get("is_in_stock")
    if is_in_stock is None:
        is_in_stock = stock > 0

    price_dec = Decimal(str(hit.get("price", "0.00")))
    specs: dict[str, Any] = {}
    if hit.get("has_deal") and hit.get("original_price") is not None:
        orig_p = float(hit["original_price"])
        eff_p = float(price_dec)
        specs["has_deal"] = True
        specs["original_price"] = orig_p
        specs["deal_price"] = eff_p
        if orig_p > 0 and eff_p < orig_p:
            specs["discount_percent"] = round(((orig_p - eff_p) / orig_p) * 100, 2)

    return PublicProductItem(
        id=int(hit["id"]),
        name=str(hit["name"]),
        description=hit.get("description"),
        price=price_dec,
        category_id=int(hit["category_id"]),
        category_name=cat_name,
        category=cat_name,
        image_url=hit.get("image_url"),
        stock_quantity=stock,
        is_in_stock=bool(is_in_stock),
        availability_status=str(avail_status),
        store_name=store_name,
        created_at=hit.get("created_at"),
        specifications=specs,
    )


# ==============================================================================
# SEARCH RETRIEVER ARCHITECTURE (Semantic & Hybrid Search Ready)
# ==============================================================================

class BaseSearchRetriever(Protocol):
    """Protocol defining a search engine retrieval provider."""

    def search(
        self,
        db: Session,
        analysis: QueryAnalysis,
        category_id: int | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        in_stock: bool | None = None,
        seller_id: int | None = None,
        sort: str = "relevance",
        page: int = 1,
        limit: int = 20,
    ) -> SearchProductsResponse:
        ...


class SemanticVectorRetriever:
    """Dense vector semantic search retriever using PostgreSQL JSONB embedding storage
    and pure Python cosine similarity calculation.

    Guarantees:
    - Reuses existing PostgreSQL JSONB embeddings architecture (no pgvector dependency).
    - Generates query embeddings through configured BaseEmbeddingProvider.
    - Filters candidate products strictly by marketplace eligibility rules:
      approved seller, active product, approved moderation, price > 0.
    - Respects category, seller, price, and stock filters.
    - Computes cosine similarity with L2 normalization and zero-division guards.
    - Safely handles missing, empty, malformed, or dimension-mismatched vectors.
    - Configurable minimum similarity threshold (SEMANTIC_MIN_SIMILARITY, default: 0.55).
    - Returns structured (PublicProductItem, score) pairs sorted by similarity descending.
    - Exception-safe: Catches unmigrated table or query errors gracefully without crashing requests.
    """

    def __init__(
        self,
        is_enabled: bool | None = None,
        min_similarity: float = 0.56,
        provider: BaseEmbeddingProvider | None = None,
    ):
        if is_enabled is not None:
            self.is_enabled = is_enabled
        else:
            self.is_enabled = os.getenv("ENABLE_SEMANTIC_SEARCH", "false").lower() in ("true", "1", "yes")

        self.min_similarity = float(os.getenv("SEMANTIC_MIN_SIMILARITY", str(min_similarity)))
        self.provider = provider or get_embedding_provider()

    def is_available(self) -> bool:
        """Return True only if semantic search is explicitly enabled AND the provider is configured."""
        return self.is_enabled and self.provider.is_configured()

    def search(
        self,
        db: Session,
        analysis: QueryAnalysis,
        category_id: int | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        in_stock: bool | None = None,
        seller_id: int | None = None,
        limit: int = 50,
        **kwargs: Any,
    ) -> list[tuple[PublicProductItem, float]]:
        """Retrieve products semantically matching the query vector.

        Returns:
            list[tuple[PublicProductItem, float]]: Matching items with similarity scores.
        """
        if not self.is_available():
            return []

        query_text = (analysis.normalized_query or analysis.raw_query or "").strip()
        if len(query_text) < 2:
            return []

        # 1. Generate query embedding
        try:
            query_vector = self.provider.generate_query_embedding(query_text)
        except Exception as exc:
            logger.warning("Query embedding generation failed: %s", exc)
            return []

        if not query_vector:
            return []

        # 2. Query eligible products with embeddings from PostgreSQL
        try:
            candidate_limit = max(50, min(5000, int(os.getenv("SEMANTIC_CANDIDATE_LIMIT", "2000"))))

            # Effective Category Filter (only hard-filter on broad category/thematic browse so cross-category items aren't missed)
            eff_cat_id = category_id
            eff_cat_ids: list[int] = []
            if eff_cat_id is None:
                if analysis.is_broad_category_intent and analysis.inferred_category_id:
                    eff_cat_id = analysis.inferred_category_id
                elif analysis.thematic_intent and analysis.thematic_intent.target_category_id:
                    eff_cat_id = analysis.thematic_intent.target_category_id
                elif (
                    getattr(analysis, "intent_scope", "") in ("broad_category", "broad_thematic")
                    and getattr(analysis, "ai_category_ids", None)
                    and (getattr(analysis, "ai_confidence", 0.0) or 0.0) >= 0.80
                ):
                    if len(analysis.ai_category_ids) == 1:
                        eff_cat_id = analysis.ai_category_ids[0]
                    else:
                        eff_cat_ids = list(analysis.ai_category_ids)

            query = (
                db.query(
                    Product.id,
                    ProductEmbedding.embedding,
                )
                .join(Category, Product.category_id == Category.id)
                .join(ProductEmbedding, Product.id == ProductEmbedding.product_id)
                .filter(*public_product_filters())
            )

            if eff_cat_id is not None:
                query = query.filter(Product.category_id == eff_cat_id)
            elif eff_cat_ids:
                query = query.filter(Product.category_id.in_(eff_cat_ids))

            if seller_id is not None:
                query = query.filter(Product.seller_id == seller_id)

            if min_price is not None:
                query = query.filter(Product.price >= Decimal(str(min_price)))

            if max_price is not None:
                query = query.filter(Product.price <= Decimal(str(max_price)))

            if eff_cat_id is not None:
                rows = query.order_by(Product.created_at.desc(), Product.id.desc()).limit(candidate_limit).all()
            else:
                # Fair category-stratified candidate ordering prevents newest-seeded categories
                # from starving older categories (e.g. Fashion) when catalog grows past candidate_limit.
                cat_rn = func.row_number().over(
                    partition_by=Product.category_id,
                    order_by=[Product.created_at.desc(), Product.id.desc()],
                )
                rows = query.order_by(cat_rn.asc(), Product.created_at.desc(), Product.id.desc()).limit(candidate_limit).all()

        except Exception as exc:
            logger.warning(
                "Semantic vector retrieval skipped (table uninitialized or query error): %s",
                exc,
            )
            return []

        # 3. Calculate cosine similarity and filter by min_similarity
        q_dim = len(query_vector)
        q_floats = [float(v) for v in query_vector]
        q_norm_sq = sum(v * v for v in q_floats)
        if q_norm_sq <= 1e-9:
            return []
        q_norm = math.sqrt(q_norm_sq)

        scored_ids: list[tuple[int, float]] = []
        for pid, raw_vec in rows:
            if not raw_vec or not isinstance(raw_vec, (list, tuple)) or len(raw_vec) != q_dim:
                continue

            dot_product = 0.0
            norm_sq2 = 0.0
            for u, v in zip(q_floats, raw_vec):
                v_val = float(v)
                dot_product += u * v_val
                norm_sq2 += v_val * v_val

            if norm_sq2 <= 1e-9:
                continue

            sim = max(-1.0, min(1.0, dot_product / (q_norm * math.sqrt(norm_sq2))))
            if sim >= self.min_similarity:
                scored_ids.append((pid, sim))

        if not scored_ids:
            return []

        # Deterministic ranking: highest similarity score first, then product ID
        scored_ids.sort(key=lambda x: (-x[1], x[0]))
        top_scored = scored_ids[:limit]
        sim_by_id = {pid: sim for pid, sim in top_scored}
        top_ids = [pid for pid, _ in top_scored]

        # 4. Hydrate only the top-K matching products
        hydrated_rows = (
            db.query(
                Product,
                Category.name.label("category_name"),
                SellerApplication.shop_name.label("store_name"),
            )
            .join(Category, Product.category_id == Category.id)
            .options(selectinload(Product.variants))
            .outerjoin(
                SellerApplication,
                (SellerApplication.user_id == Product.seller_id) & (SellerApplication.status == "APPROVED"),
            )
            .filter(Product.id.in_(top_ids))
            .all()
        )
        row_by_id = {p.id: (p, cat_name, s_name) for p, cat_name, s_name in hydrated_rows}

        results: list[tuple[PublicProductItem, float]] = []
        for pid in top_ids:
            row = row_by_id.get(pid)
            if row is None:
                continue
            p, cat_name, s_name = row
            stock = effective_product_stock(p)
            is_in_stock = stock > 0
            if stock <= 0:
                avail_status = "OUT_OF_STOCK"
            elif stock <= 5:
                avail_status = "LOW_STOCK"
            else:
                avail_status = "IN_STOCK"

            item = PublicProductItem(
                id=p.id,
                name=p.name,
                description=p.description,
                price=p.price,
                category_id=p.category_id,
                category_name=cat_name,
                category=cat_name,
                image_url=p.image_url,
                stock_quantity=stock,
                is_in_stock=is_in_stock,
                availability_status=avail_status,
                store_name=s_name,
                created_at=getattr(p, "created_at", None),
            )
            results.append((item, sim_by_id[pid]))

        return results


class MeilisearchRetriever:
    """Primary keyword, typo-tolerant, and taxonomy-aware retrieval engine."""

    def search(
        self,
        db: Session,
        analysis: QueryAnalysis,
        category_id: int | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        in_stock: bool | None = None,
        seller_id: int | None = None,
        sort: str = "relevance",
        page: int = 1,
        limit: int = 20,
    ) -> SearchProductsResponse:
        index = get_products_search_index()

        # Effective Category: explicit filter takes precedence, followed by broad category/thematic intent
        eff_cat_id = category_id
        eff_cat_ids: list[int] = []
        if eff_cat_id is None:
            if analysis.is_broad_category_intent and analysis.inferred_category_id:
                eff_cat_id = analysis.inferred_category_id
            elif analysis.thematic_intent and analysis.thematic_intent.target_category_id:
                eff_cat_id = analysis.thematic_intent.target_category_id
            elif (
                getattr(analysis, "intent_scope", "") in ("broad_category", "broad_thematic")
                and getattr(analysis, "ai_category_ids", None)
                and (getattr(analysis, "ai_confidence", 0.0) or 0.0) >= 0.80
            ):
                if len(analysis.ai_category_ids) == 1:
                    eff_cat_id = analysis.ai_category_ids[0]
                else:
                    eff_cat_ids = list(analysis.ai_category_ids)

        filter_str = build_meilisearch_filter(
            category_id=eff_cat_id,
            category_ids=eff_cat_ids if eff_cat_id is None else None,
            min_price=min_price,
            max_price=max_price,
            in_stock=in_stock,
            seller_id=seller_id,
        )
        sort_rules = build_meilisearch_sort(sort)

        search_params: dict[str, Any] = {
            "page": page,
            "hitsPerPage": limit,
            "matchingStrategy": "all",
            "facets": ["category_id"],
        }
        if filter_str:
            search_params["filter"] = filter_str
        if sort_rules:
            search_params["sort"] = sort_rules

        def _extract_category_facets(search_res: dict[str, Any]) -> dict[str, int]:
            raw_facets = search_res.get("facetDistribution", {}).get("category_id", {})
            return {str(k): int(v) for k, v in raw_facets.items()}

        # Strategy 1: Broad Category Browse (e.g. "clothes", "apparel" -> empty query with category filter)
        if analysis.is_broad_category_intent:
            res = index.search("", search_params)
            hits = res.get("hits", [])
            total = res.get("totalHits", len(hits))
            total_pages = res.get("totalPages", math.ceil(total / limit) if total > 0 else 0)
            products = [normalize_meilisearch_hit(h) for h in hits]
            return SearchProductsResponse(
                total=total,
                page=page,
                limit=limit,
                total_pages=total_pages,
                products=products,
                original_query=analysis.raw_query,
                normalized_query=analysis.normalized_query,
                category_facets=_extract_category_facets(res),
            )

        # Strategy 2: Thematic Intent (e.g. "winter wear" or AI-understood broad thematic query)
        if (analysis.thematic_intent or getattr(analysis, "intent_scope", "") == "broad_thematic") and analysis.expanded_search_terms:
            seen_ids: set[int] = set()
            all_hits: list[dict[str, Any]] = []
            thematic_facets: dict[str, int] = {}
            for term in analysis.expanded_search_terms[:10]:
                sub_params = dict(search_params)
                sub_params["hitsPerPage"] = limit * 2
                sub_res = index.search(term, sub_params)
                for h in sub_res.get("hits", []):
                    hid = int(h["id"])
                    if hid not in seen_ids:
                        seen_ids.add(hid)
                        all_hits.append(h)
                        cid_str = str(h.get("category_id"))
                        thematic_facets[cid_str] = thematic_facets.get(cid_str, 0) + 1

            if sort == "price_asc":
                all_hits.sort(key=lambda h: (float(h.get("price") or 0.0), int(h.get("id") or 0)))
            elif sort == "price_desc":
                all_hits.sort(key=lambda h: (-float(h.get("price") or 0.0), int(h.get("id") or 0)))
            elif sort == "newest":
                all_hits.sort(key=lambda h: (-float(h.get("created_at") or 0.0), -int(h.get("id") or 0)))

            total = len(all_hits)
            total_pages = math.ceil(total / limit) if total > 0 else 0
            offset = (page - 1) * limit
            paginated_hits = all_hits[offset : offset + limit]
            products = [normalize_meilisearch_hit(h) for h in paginated_hits]
            return SearchProductsResponse(
                total=total,
                page=page,
                limit=limit,
                total_pages=total_pages,
                products=products,
                original_query=analysis.raw_query,
                normalized_query=analysis.normalized_query,
                category_facets=thematic_facets,
            )

        # Strategy 3: Standard / Direct Keyword Search (with Meilisearch taxonomy synonyms & typos)
        res = index.search(analysis.normalized_query, search_params)
        hits = res.get("hits", [])
        total = res.get("totalHits", len(hits))
        total_pages = res.get("totalPages", math.ceil(total / limit) if total > 0 else 0)
        facets = _extract_category_facets(res)

        # Controlled multi-word fallback: strip harmless filler stop-words before retrying
        if total == 0 and len(analysis.tokens) > 1:
            _STOP_WORDS = {"for", "the", "a", "an", "in", "on", "of", "with", "to", "and", "or"}
            stripped_tokens = [t for t in analysis.tokens if t not in _STOP_WORDS]
            stripped_query = " ".join(stripped_tokens).strip()
            if stripped_query and stripped_query != analysis.normalized_query:
                logger.debug("Meilisearch stop-word fallback: %r -> %r", analysis.normalized_query, stripped_query)
                sw_res = index.search(stripped_query, search_params)
                sw_hits = sw_res.get("hits", [])
                if sw_hits:
                    hits = sw_hits
                    total = sw_res.get("totalHits", len(hits))
                    total_pages = sw_res.get("totalPages", math.ceil(total / limit) if total > 0 else 0)
                    facets = _extract_category_facets(sw_res)

        # Hyphenated SKU / Model Code Fallback: wrap in phrase quotes to prevent Meilisearch minus negation
        if total == 0 and "-" in analysis.normalized_query:
            quoted_q = f'"{analysis.normalized_query}"'
            q_res = index.search(quoted_q, search_params)
            q_hits = q_res.get("hits", [])
            if q_hits:
                hits = q_hits
                total = q_res.get("totalHits", len(hits))
                total_pages = q_res.get("totalPages", math.ceil(total / limit) if total > 0 else 0)
                facets = _extract_category_facets(q_res)
                if sw_hits:
                    hits = sw_hits
                    total = sw_res.get("totalHits", len(sw_hits))
                    total_pages = sw_res.get("totalPages", math.ceil(total / limit) if total > 0 else 0)
                    facets = _extract_category_facets(sw_res)

        # If zero matches and AI extracted a canonical search term / clean query, try it
        ai_intent = getattr(analysis, "ai_intent", None)
        if total == 0 and ai_intent is not None:
            clean_candidates = []
            if getattr(ai_intent, "canonical_english_query", None):
                clean_candidates.append(ai_intent.canonical_english_query)
            for st in (getattr(ai_intent, "search_terms", None) or []):
                if st and st not in clean_candidates:
                    clean_candidates.append(st)
            if getattr(ai_intent, "brand_or_model", None):
                bm = ai_intent.brand_or_model.strip()
                if bm and bm not in clean_candidates:
                    clean_candidates.append(bm)

            for clean_q in clean_candidates:
                if clean_q and clean_q.lower() != analysis.normalized_query.lower():
                    clean_res = index.search(clean_q, search_params)
                    clean_hits = clean_res.get("hits", [])
                    if clean_hits:
                        hits = clean_hits
                        total = clean_res.get("totalHits", len(clean_hits))
                        total_pages = clean_res.get("totalPages", math.ceil(total / limit) if total > 0 else 0)
                        facets = _extract_category_facets(clean_res)
                        break

        # Fallback to Meilisearch "last" matching strategy if strict "all" yielded 0 hits
        if total == 0:
            relaxed_params = dict(search_params)
            relaxed_params["matchingStrategy"] = "last"
            relaxed_res = index.search(analysis.normalized_query, relaxed_params)
            relaxed_hits = relaxed_res.get("hits", [])
            if relaxed_hits:
                hits = relaxed_hits
                total = relaxed_res.get("totalHits", len(relaxed_hits))
                total_pages = relaxed_res.get("totalPages", math.ceil(total / limit) if total > 0 else 0)
                facets = _extract_category_facets(relaxed_res)

        # If zero matches and taxonomy provided equivalent terms, try canonical term
        if total == 0 and len(analysis.expanded_search_terms) > 1:
            for alt_term in analysis.expanded_search_terms[1:]:
                alt_res = index.search(alt_term, search_params)
                alt_hits = alt_res.get("hits", [])
                if alt_hits:
                    hits = alt_hits
                    total = alt_res.get("totalHits", len(alt_hits))
                    total_pages = alt_res.get("totalPages", math.ceil(total / limit) if total > 0 else 0)
                    facets = _extract_category_facets(alt_res)
                    break

        products = [normalize_meilisearch_hit(h) for h in hits]
        return SearchProductsResponse(
            total=total,
            page=page,
            limit=limit,
            total_pages=total_pages,
            products=products,
            original_query=analysis.raw_query,
            normalized_query=analysis.normalized_query,
            category_facets=facets,
        )


class PostgresqlRetriever:
    """Relational SQL fallback retrieval engine guaranteeing 100% feature parity."""

    def search(
        self,
        db: Session,
        analysis: QueryAnalysis,
        category_id: int | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        in_stock: bool | None = None,
        seller_id: int | None = None,
        sort: str = "relevance",
        page: int = 1,
        limit: int = 20,
    ) -> SearchProductsResponse:
        query = (
            db.query(
                Product,
                Category.name.label("category_name"),
                SellerApplication.shop_name.label("store_name"),
            )
            .join(Category, Product.category_id == Category.id)
            .outerjoin(
                SellerApplication,
                (SellerApplication.user_id == Product.seller_id) & (SellerApplication.status == "APPROVED"),
            )
            .options(selectinload(Product.variants))
            .filter(*public_product_filters())
        )

        # Effective Category Filter
        eff_cat_id = category_id
        if eff_cat_id is None:
            if analysis.is_broad_category_intent and analysis.inferred_category_id:
                eff_cat_id = analysis.inferred_category_id
            elif analysis.thematic_intent and analysis.thematic_intent.target_category_id:
                eff_cat_id = analysis.thematic_intent.target_category_id

        if eff_cat_id is not None:
            query = query.filter(Product.category_id == eff_cat_id)

        # Thematic Intent Search (e.g. "winter wear" -> match warm clothing keywords)
        if analysis.thematic_intent and analysis.expanded_search_terms:
            thematic_conditions = []
            for term in analysis.expanded_search_terms:
                pat = rf"\y{re.escape(term)}\y"
                thematic_conditions.append(
                    or_(
                        Product.name.op("~*")(pat),
                        Product.description.op("~*")(pat),
                        Product.sku.op("~*")(pat),
                    )
                )
            if thematic_conditions:
                query = query.filter(or_(*thematic_conditions))

        # Keyword / Synonym Matching (Skip if pure broad category browse)
        elif not analysis.is_broad_category_intent and analysis.expanded_search_terms:
            search_variants = list(analysis.expanded_search_terms)
            seen_variants = {v.lower() for v in search_variants}
            norm_q = (analysis.normalized_query or "").strip().lower()
            for syn in _TAXONOMY_SYNONYMS.get(norm_q, ()):
                if syn not in seen_variants:
                    seen_variants.add(syn)
                    search_variants.append(syn)
            if len(analysis.tokens) == 1:
                for syn in _TAXONOMY_SYNONYMS.get(analysis.tokens[0], ()):
                    if syn not in seen_variants:
                        seen_variants.add(syn)
                        search_variants.append(syn)

            variant_conditions = []
            for variant in search_variants:
                tokens = variant.split()
                if not tokens:
                    continue
                token_conditions = []
                for token in tokens:
                    pat = rf"\y{re.escape(token)}\y"
                    token_conditions.append(
                        or_(
                            Product.name.op("~*")(pat),
                            Product.description.op("~*")(pat),
                            Product.sku.op("~*")(pat),
                            Category.name.op("~*")(pat),
                            SellerApplication.shop_name.op("~*")(pat),
                        )
                    )
                variant_conditions.append(and_(*token_conditions))

            if variant_conditions:
                query = query.filter(or_(*variant_conditions))

        # Facet Filters
        if seller_id is not None:
            query = query.filter(Product.seller_id == seller_id)

        if min_price is not None:
            query = query.filter(Product.price >= Decimal(str(min_price)))

        if max_price is not None:
            query = query.filter(Product.price <= Decimal(str(max_price)))

        if in_stock is True:
            # Shared availability predicate includes active, stocked variants.
            pass

        # Sorting
        if sort == "price_asc":
            query = query.order_by(Product.price.asc(), Product.id.asc())
        elif sort == "price_desc":
            query = query.order_by(Product.price.desc(), Product.id.desc())
        elif sort == "newest":
            query = query.order_by(Product.created_at.desc(), Product.id.desc())
        else:  # relevance / default
            norm_q = (analysis.normalized_query or "").strip()
            if norm_q:
                title_pat = rf"\y{re.escape(norm_q)}\y"
                query = query.order_by(
                    desc(Product.name.op("~*")(title_pat)),
                    func.length(Product.name).asc(),
                    Product.id.asc(),
                )
            else:
                query = query.order_by(Product.id.desc())

        # Pagination
        total = query.count()
        total_pages = math.ceil(total / limit) if total > 0 else 0
        offset = (page - 1) * limit
        rows = query.offset(offset).limit(limit).all()

        # Dynamic category facet distribution matching Meilisearch native facets
        facet_rows = (
            query.order_by(None)
            .with_entities(Product.category_id, func.count(Product.id))
            .group_by(Product.category_id)
            .all()
        )
        category_facets = {str(cat_id): int(cnt) for cat_id, cnt in facet_rows if cat_id is not None}

        items: list[PublicProductItem] = []
        for p, cat_name, s_name in rows:
            stock = effective_product_stock(p)
            is_in_stock = stock > 0
            if stock <= 0:
                avail_status = "OUT_OF_STOCK"
            elif stock <= 5:
                avail_status = "LOW_STOCK"
            else:
                avail_status = "IN_STOCK"

            items.append(
                PublicProductItem(
                    id=p.id,
                    name=p.name,
                    description=p.description,
                    price=p.price,
                    category_id=p.category_id,
                    category_name=cat_name,
                    category=cat_name,
                    image_url=p.image_url,
                    stock_quantity=stock,
                    is_in_stock=is_in_stock,
                    availability_status=avail_status,
                    store_name=s_name,
                    created_at=getattr(p, "created_at", None),
                )
            )

        from app.core.observability import record_search_fallback

        record_search_fallback()
        return SearchProductsResponse(
            total=total,
            page=page,
            limit=limit,
            total_pages=total_pages,
            products=items,
            original_query=analysis.raw_query,
            normalized_query=analysis.normalized_query,
            category_facets=category_facets,
            search_mode="postgresql_fallback",
        )


_WINTER_RELEVANCE_TERMS = {
    "jacket", "coat", "overcoat", "trench", "hoodie", "sweater", "cardigan",
    "pullover", "scarf", "muffler", "shawl", "blazer", "wool", "cashmere",
    "fleece", "thermal", "winter", "warm", "waxed", "hooded",
}


def _is_edit_distance_within_one(a: str, b: str) -> bool:
    """Return True if two words (len >= 5) differ by at most 1 edit (insert/delete/substitute)."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if min(la, lb) < 5 or abs(la - lb) > 1:
        return False
    if la == lb:
        return sum(1 for ca, cb in zip(a, b) if ca != cb) <= 1
    shorter, longer = (a, b) if la < lb else (b, a)
    i = j = diffs = 0
    while i < len(shorter) and j < len(longer):
        if shorter[i] != longer[j]:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
        else:
            i += 1
            j += 1
    return True


def _contains_whole_word(text: str, term: str) -> bool:
    """Return True if term (or all words of multi-word term) appears as whole word(s) in text."""
    if not text or not term:
        return False
    parts = term.strip().lower().split()
    if len(parts) > 1:
        return all(bool(re.search(rf"\b{re.escape(p)}\b", text)) for p in parts)
    return bool(re.search(rf"\b{re.escape(parts[0])}\b", text))


def validate_and_rank_search_items(
    items: list[PublicProductItem],
    analysis: QueryAnalysis,
    scores: dict[int, float] | None = None,
    semantic_sims: dict[int, float] | None = None,
    sort: str = "relevance",
    has_keyword: bool = True,
    allow_llm: bool = False,
    judge_meta: dict[str, Any] | None = None,
) -> list[PublicProductItem]:
    """Hybrid deterministic + AI-assisted product-intent validation and relevance ranking.

    Ensures:
    - Specific product & brand/model queries only return products matching the requested product type
      in title, compatible category (when AI confidence >= 0.85), and requested attributes.
    - Broad thematic winter queries only return winter-relevant apparel in Fashion.
    - Uncertain / direct / ambiguous / semantic-only candidates are evaluated in ONE batch AI call
      when allow_llm=True (Groq primary, Ollama fallback), never relaxing constraints to pad results.
    """
    if not items or analysis.is_empty or analysis.intent_scope in ("empty", "broad_category"):
        return items

    scope = getattr(analysis, "intent_scope", "direct")
    req_terms: list[str] = getattr(analysis, "required_product_terms", []) or []
    req_attrs: dict[str, list[str]] = getattr(analysis, "requested_attributes", {}) or {}
    ai_cat_ids: list[int] = getattr(analysis, "ai_category_ids", []) or []
    ai_conf: float = float(getattr(analysis, "ai_confidence", 0.0) or 0.0)
    scores = scores or {}
    semantic_sims = semantic_sims or {}

    validated: list[tuple[tuple[int, int, int, float, int], PublicProductItem]] = []
    needs_ai_judge: list[tuple[tuple[int, int, int, float, int], PublicProductItem]] = []

    for item in items:
        title_l = (item.name or "").lower()
        desc_l = (item.description or "").lower()
        cat_l = (item.category_name or item.category or "").lower()
        full_blob = f"{title_l} {desc_l} {cat_l}"

        # 1. Specific Product / Brand-Model Intent validation
        if scope in ("specific_product", "brand_model") and (req_terms or (getattr(analysis, "ai_intent", None) and analysis.ai_intent.brand_or_model)):
            ai_intent_obj = getattr(analysis, "ai_intent", None)
            brand_model = (ai_intent_obj.brand_or_model or "").strip().lower() if ai_intent_obj else ""

            if req_terms:
                title_matched = any(_contains_whole_word(title_l, t) for t in req_terms)
                if not title_matched:
                    req_syns = {
                        syn
                        for t in req_terms
                        for syn in _TAXONOMY_SYNONYMS.get(t.lower(), ())
                    }
                    if req_syns:
                        title_matched = any(_contains_whole_word(title_l, s) for s in req_syns)
                # If product type (e.g. "phone") wasn't a separate whole word in title (e.g. "iphone 15 pro"),
                # allow match if brand/model (e.g. "iphone") matches or title contains the brand/model
                if not title_matched and brand_model:
                    title_matched = _contains_whole_word(title_l, brand_model) or any(
                        _contains_whole_word(title_l, bt) for bt in brand_model.split() if len(bt) >= 2
                    )
                if not title_matched:
                    continue

            if brand_model:
                bm_tokens = [t for t in brand_model.split() if len(t) >= 2 or t.isdigit()]
                if bm_tokens and not all(_contains_whole_word(full_blob, bt) for bt in bm_tokens):
                    continue

            # Validate explicit non-seasonal attributes
            attrs_ok = True
            attr_title_hits = 0
            for attr_key, attr_vals in req_attrs.items():
                if attr_key == "season":
                    continue
                for val in attr_vals:
                    if not _contains_whole_word(full_blob, val):
                        attrs_ok = False
                        break
                    if _contains_whole_word(title_l, val):
                        attr_title_hits += 1
                if not attrs_ok:
                    break
            if not attrs_ok:
                continue

            # Seasonal attribute scoring (exclude explicitly summer-only items)
            season_hits = 0
            if "season" in req_attrs:
                if _contains_whole_word(title_l, "summer") and not _contains_whole_word(title_l, "winter"):
                    continue
                season_hits = sum(1 for wt in _WINTER_RELEVANCE_TERMS if _contains_whole_word(full_blob, wt))

            exact_title_hits = sum(1 for t in req_terms if _contains_whole_word(title_l, t))
            rank_key = (
                1 if exact_title_hits > 0 else 0,
                attr_title_hits,
                season_hits,
                scores.get(item.id, 0.0),
                -item.id,
            )
            validated.append((rank_key, item))
            continue

        # 2. Broad Thematic Intent validation (e.g. "winter clothes", "thand k liye kapde")
        if scope == "broad_thematic" and analysis.inferred_category_id == 2:
            if item.category_id != 2:
                continue
            winter_blob = f"{title_l} {desc_l}"
            winter_hits = sum(1 for wt in _WINTER_RELEVANCE_TERMS if _contains_whole_word(winter_blob, wt))
            if winter_hits == 0:
                continue
            rank_key = (1, 0, winter_hits, scores.get(item.id, 0.0), -item.id)
            validated.append((rank_key, item))
            continue

        if scope == "broad_thematic":
            if ai_cat_ids and ai_conf >= 0.80 and item.category_id not in ai_cat_ids:
                continue
            rank_key = (0, 0, 0, scores.get(item.id, 0.0), -item.id)
            needs_ai_judge.append((rank_key, item))
            continue

        # 3. Direct / Ambiguous / Semantic-only guard
        meaningful_tokens = [t for t in analysis.tokens if len(t) >= 3]
        token_hit = any(_contains_whole_word(full_blob, t) for t in meaningful_tokens)
        typo_hit = False
        if not token_hit and has_keyword and meaningful_tokens:
            title_words = re.findall(r"[a-z0-9]+", title_l)
            typo_hit = any(
                len(t) >= 5 and any(_is_edit_distance_within_one(t, w) for w in title_words)
                for t in meaningful_tokens
            )
        synonym_hit = False
        if not token_hit and not typo_hit and has_keyword and meaningful_tokens:
            syn_terms: set[str] = set()
            raw_norm = (analysis.normalized_query or "").strip().lower()
            syn_terms.update(_TAXONOMY_SYNONYMS.get(raw_norm, ()))
            for t in meaningful_tokens:
                syn_terms.update(_TAXONOMY_SYNONYMS.get(t, ()))
            if syn_terms:
                synonym_hit = any(_contains_whole_word(full_blob, s) for s in syn_terms)

        sim = semantic_sims.get(item.id, 0.0)
        if not token_hit and not typo_hit and not synonym_hit and sim < (0.72 if has_keyword else 0.65):
            continue

        rank_key = (1 if (token_hit or typo_hit or synonym_hit) else 0, 0, 0, scores.get(item.id, 0.0), -item.id)
        all_tokens_in_title = bool(meaningful_tokens) and all(
            _contains_whole_word(title_l, t) for t in meaningful_tokens
        )
        if allow_llm and not (has_keyword and all_tokens_in_title) and (scope in ("ambiguous", "direct") or not has_keyword or not (token_hit or typo_hit or synonym_hit)):
            needs_ai_judge.append((rank_key, item))
        else:
            validated.append((rank_key, item))

    # Batch AI relevance evaluation for uncertain / thematic / ambiguous candidates
    if needs_ai_judge:
        if allow_llm:
            from app.search.ai_search_service import evaluate_candidates_with_ai

            cand_items = [pair[1] for pair in needs_ai_judge[:20]]
            batch_res = evaluate_candidates_with_ai(
                raw_query=analysis.raw_query,
                intent=getattr(analysis, "ai_intent", None),
                candidates=cand_items,
                allow_llm=True,
                max_candidates=20,
            )
            if batch_res is not None:
                if judge_meta is not None:
                    judge_meta["relevance_judge_provider"] = batch_res.provider
                    judge_meta["relevance_judge_fallback"] = batch_res.is_fallback
                    judge_meta["relevance_judge_latency_ms"] = batch_res.latency_ms
                    judge_meta["relevance_judge_cache_hit"] = batch_res.cache_hit
                verdict_map = {v.id: v for v in batch_res.verdicts}
                for rk, item in needs_ai_judge[:20]:
                    v = verdict_map.get(item.id)
                    if v is not None and v.relevant and v.confidence >= 0.60:
                        validated.append((rk, item))
            else:
                # Conservative fallback when both Groq & Ollama fail
                raw_norm = (analysis.normalized_query or "").strip().lower()
                for rk, item in needs_ai_judge:
                    title_l = (item.name or "").lower()
                    desc_l = (item.description or "").lower()
                    blob_l = f"{title_l} {desc_l}"
                    meaningful_tokens = [t for t in analysis.tokens if len(t) >= 3]
                    title_words = re.findall(r"[a-z0-9]+", title_l)
                    typo_match = bool(meaningful_tokens) and any(
                        len(t) >= 5 and any(_is_edit_distance_within_one(t, w) for w in title_words)
                        for t in meaningful_tokens
                    )
                    syn_terms: set[str] = set(_TAXONOMY_SYNONYMS.get(raw_norm, ()))
                    for t in meaningful_tokens:
                        syn_terms.update(_TAXONOMY_SYNONYMS.get(t, ()))
                    syn_match = bool(syn_terms) and any(_contains_whole_word(blob_l, s) for s in syn_terms)
                    if has_keyword and meaningful_tokens and (
                        all(_contains_whole_word(blob_l, t) for t in meaningful_tokens)
                        or typo_match
                        or syn_match
                    ):
                        validated.append((rk, item))
                    elif not has_keyword and semantic_sims.get(item.id, 0.0) >= 0.68:
                        if not ai_cat_ids or item.category_id in ai_cat_ids:
                            validated.append((rk, item))
        else:
            validated.extend(needs_ai_judge)

    # 4. Semantic + Batch AI Judge Rescue Path:
    # When strict title/attribute matching yields 0 results for specific/descriptive queries,
    # evaluate top semantic/keyword candidates in ONE batch AI call (never relaxing blindly).
    if not validated and not needs_ai_judge and allow_llm and scope in ("specific_product", "brand_model") and items:
        from app.search.ai_search_service import evaluate_candidates_with_ai

        rescue_candidates = [
            it for it in items
            if has_keyword or semantic_sims.get(it.id, 0.0) >= 0.56
        ][:15]
        if rescue_candidates:
            batch_res = evaluate_candidates_with_ai(
                raw_query=analysis.raw_query,
                intent=getattr(analysis, "ai_intent", None),
                candidates=rescue_candidates,
                allow_llm=True,
                max_candidates=15,
            )
            if batch_res is not None:
                if judge_meta is not None:
                    judge_meta["relevance_judge_provider"] = batch_res.provider
                    judge_meta["relevance_judge_fallback"] = batch_res.is_fallback
                    judge_meta["relevance_judge_latency_ms"] = batch_res.latency_ms
                    judge_meta["relevance_judge_cache_hit"] = batch_res.cache_hit
                    judge_meta["relevance_rescue_used"] = True
                verdict_map = {v.id: v for v in batch_res.verdicts}
                for it in rescue_candidates:
                    v = verdict_map.get(it.id)
                    if v is not None and v.relevant and v.confidence >= 0.70:
                        cat_boost = 1 if (ai_cat_ids and it.category_id in ai_cat_ids) else 0
                        rk = (cat_boost, 0, 0, scores.get(it.id, 0.0), -it.id)
                        validated.append((rk, it))

    if sort == "relevance":
        validated.sort(key=lambda pair: pair[0], reverse=True)
    elif sort == "price_asc":
        validated.sort(key=lambda pair: (_safe_selling_price(pair[1], missing_high=True), pair[1].id))
    elif sort == "price_desc":
        validated.sort(key=lambda pair: (-_safe_selling_price(pair[1], missing_high=False), pair[1].id))
    elif sort == "newest":
        validated.sort(key=lambda pair: (-_safe_created_timestamp(pair[1]), -pair[1].id))
    else:
        validated.sort(key=lambda pair: pair[0], reverse=True)

    return [item for _rk, item in validated]


class HybridSearchCoordinator:
    """Orchestrates hybrid multi-stage retrieval combining Meilisearch keyword matching
    and PostgreSQL semantic vector retrieval with Reciprocal Rank Fusion (RRF).

    Guarantees:
    - Reciprocal Rank Fusion (RRF):
        RRF(d) = sum_{m in {keyword, semantic}} ( weight_m / (k + rank_m(d)) )
      Configurable via HYBRID_RRF_K (default: 60), HYBRID_WEIGHT_KEYWORD (1.0), HYBRID_WEIGHT_SEMANTIC (0.8).
    - Preserves deterministic pagination, category facets, and deduplication.
    - Deterministic tie-breaking on RRF score and product ID.
    - Transparent fallback modes: 'hybrid', 'keyword', 'semantic_fallback', 'postgresql_fallback'.
    """

    def __init__(
        self,
        keyword_retriever: MeilisearchRetriever,
        semantic_retriever: SemanticVectorRetriever,
        postgres_retriever: PostgresqlRetriever,
        rrf_k: int = 60,
        weight_keyword: float = 1.0,
        weight_semantic: float = 0.8,
    ):
        self.keyword_retriever = keyword_retriever
        self.semantic_retriever = semantic_retriever
        self.postgres_retriever = postgres_retriever
        self.rrf_k = int(os.getenv("HYBRID_RRF_K", str(rrf_k)))
        self.weight_keyword = float(os.getenv("HYBRID_WEIGHT_KEYWORD", str(weight_keyword)))
        self.weight_semantic = float(os.getenv("HYBRID_WEIGHT_SEMANTIC", str(weight_semantic)))

    def search(
        self,
        db: Session,
        analysis: QueryAnalysis,
        category_id: int | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        in_stock: bool | None = None,
        seller_id: int | None = None,
        sort: str = "relevance",
        page: int = 1,
        limit: int = 20,
        allow_llm: bool = True,
    ) -> SearchProductsResponse:
        # 1. Attempt keyword search via Meilisearch
        # For non-empty / non-broad-category queries, fetch a wider candidate pool so
        # relevance validation & sorting still produce accurate pagination.
        scope = getattr(analysis, "intent_scope", "direct")
        needs_pool = not analysis.is_empty and scope not in ("empty", "broad_category")
        kw_page = 1 if needs_pool else page
        kw_limit = max(limit * 10, 200) if needs_pool else limit

        meili_response: SearchProductsResponse | None = None
        try:
            meili_response = self.keyword_retriever.search(
                db=db,
                analysis=analysis,
                category_id=category_id,
                min_price=min_price,
                max_price=max_price,
                in_stock=in_stock,
                seller_id=seller_id,
                sort=sort,
                page=kw_page,
                limit=kw_limit,
            )
        except Exception as exc:
            logger.warning(
                "Meilisearch keyword search unavailable at %s (%s): %s",
                MEILI_HOST,
                type(exc).__name__,
                exc,
            )

        # 2. Check semantic vector search
        semantic_hits: list[tuple[PublicProductItem, float]] = []
        if (
            self.semantic_retriever.is_available()
            and (analysis.raw_query or analysis.normalized_query)
        ):
            try:
                semantic_hits = self.semantic_retriever.search(
                    db=db,
                    analysis=analysis,
                    category_id=category_id,
                    min_price=min_price,
                    max_price=max_price,
                    in_stock=in_stock,
                    seller_id=seller_id,
                    limit=max(limit * 3, 60),
                )
            except Exception as exc:
                logger.warning("Semantic vector search execution failed: %s", exc)

        # 3. Decision Matrix & Fusion:
        # If Meilisearch is offline (meili_response is None), run PostgreSQL keyword fallback
        # so exact/synonym keyword matches are preserved alongside semantic retrieval.
        keyword_resp = meili_response
        used_pg_fallback = False
        if keyword_resp is None:
            used_pg_fallback = True
            try:
                keyword_resp = self.postgres_retriever.search(
                    db=db,
                    analysis=analysis,
                    category_id=category_id,
                    min_price=min_price,
                    max_price=max_price,
                    in_stock=in_stock,
                    seller_id=seller_id,
                    sort=sort,
                    page=kw_page,
                    limit=kw_limit,
                )
            except Exception as exc:
                logger.warning("PostgreSQL fallback retrieval failed: %s", exc)

        has_keyword = keyword_resp is not None and keyword_resp.total > 0
        has_semantic = len(semantic_hits) > 0

        judge_meta: dict[str, Any] = {}

        # Case A: Both Keyword (Meilisearch or PG fallback) and Semantic produced results -> Reciprocal Rank Fusion
        if has_keyword and has_semantic:
            resp = self._fuse_rrf(
                meili_response=keyword_resp,
                semantic_hits=semantic_hits,
                analysis=analysis,
                page=page,
                limit=limit,
                sort=sort,
                allow_llm=allow_llm,
                judge_meta=judge_meta,
            )
            if used_pg_fallback and resp.total > 0:
                resp.search_mode = "postgresql_fallback"
            return self._with_diagnostics(resp, analysis, judge_meta)

        # Case B: Keyword succeeded with hits and semantic produced no results (or disabled) -> keyword / pg_fallback mode
        if has_keyword:
            kw_mode = "postgresql_fallback" if used_pg_fallback else "keyword"
            if needs_pool:
                validated = validate_and_rank_search_items(
                    keyword_resp.products,
                    analysis,
                    sort=sort,
                    has_keyword=True,
                    allow_llm=allow_llm,
                    judge_meta=judge_meta,
                )
                resp = self._paginate_validated_response(
                    validated, analysis, page, limit, search_mode="empty" if not validated else kw_mode
                )
                return self._with_diagnostics(resp, analysis, judge_meta)
            keyword_resp.search_mode = kw_mode
            return self._with_diagnostics(keyword_resp, analysis, judge_meta)

        # Case C: Keyword returned 0 (or Meilisearch offline), but Semantic produced calibrated hits -> semantic mode
        if has_semantic:
            logger.info("Keyword search yielded 0 hits; serving calibrated semantic retrieval for '%s'.", analysis.raw_query)
            resp = self._build_semantic_response(
                semantic_hits=semantic_hits,
                analysis=analysis,
                page=page,
                limit=limit,
                sort=sort,
                allow_llm=allow_llm,
                judge_meta=judge_meta,
            )
            if resp.total > 0 or meili_response is not None:
                return self._with_diagnostics(resp, analysis, judge_meta)

        # Case D: Both Meilisearch (0 hits or offline) and Semantic yielded 0 hits -> check PostgreSQL fallback
        pg_resp = self.postgres_retriever.search(
            db=db,
            analysis=analysis,
            category_id=category_id,
            min_price=min_price,
            max_price=max_price,
            in_stock=in_stock,
            seller_id=seller_id,
            sort=sort,
            page=1 if needs_pool else page,
            limit=max(limit * 10, 200) if needs_pool else limit,
        )
        if pg_resp.total > 0:
            if needs_pool:
                validated = validate_and_rank_search_items(
                    pg_resp.products,
                    analysis,
                    sort=sort,
                    has_keyword=True,
                    allow_llm=allow_llm,
                    judge_meta=judge_meta,
                )
                resp = self._paginate_validated_response(
                    validated,
                    analysis,
                    page,
                    limit,
                    search_mode="empty" if not validated else "postgresql_fallback",
                )
                return self._with_diagnostics(resp, analysis, judge_meta)
            pg_resp.search_mode = "postgresql_fallback"
            return self._with_diagnostics(pg_resp, analysis, judge_meta)

        if meili_response is not None:
            meili_response.search_mode = "empty"
            return self._with_diagnostics(meili_response, analysis, judge_meta)

        pg_resp.search_mode = "empty"
        return self._with_diagnostics(pg_resp, analysis, judge_meta)

    def _with_diagnostics(
        self,
        resp: SearchProductsResponse,
        analysis: QueryAnalysis,
        judge_meta: dict[str, Any],
    ) -> SearchProductsResponse:
        """Attach safe, secret-free AI diagnostics to SearchProductsResponse."""
        resp.search_diagnostics = {
            "provider": getattr(analysis, "ai_provider", None) or "deterministic",
            "model": getattr(analysis, "ai_model", None),
            "latency_ms": getattr(analysis, "ai_latency_ms", 0.0),
            "confidence": getattr(analysis, "ai_confidence", None),
            "fallback_used": bool(getattr(analysis, "ai_fallback_used", False)),
            "cache_hit": bool(getattr(analysis, "ai_cache_hit", False)),
            "intent_scope": getattr(analysis, "intent_scope", "direct"),
            "canonical_query": analysis.normalized_query,
            **judge_meta,
        }
        return resp

    def _fuse_rrf(
        self,
        meili_response: SearchProductsResponse,
        semantic_hits: list[tuple[PublicProductItem, float]],
        analysis: QueryAnalysis,
        page: int,
        limit: int,
        sort: str,
        allow_llm: bool = True,
        judge_meta: dict[str, Any] | None = None,
    ) -> SearchProductsResponse:
        """Fuse keyword and semantic results using Reciprocal Rank Fusion."""
        scores: dict[int, float] = {}
        items_by_id: dict[int, PublicProductItem] = {}

        # 1. Score keyword results
        for rank_idx, item in enumerate(meili_response.products, start=1):
            scores[item.id] = scores.get(item.id, 0.0) + (self.weight_keyword / (self.rrf_k + rank_idx))
            items_by_id[item.id] = item

        # 2. Score semantic results
        semantic_sims: dict[int, float] = {}
        for rank_idx, (item, sim) in enumerate(semantic_hits, start=1):
            scores[item.id] = scores.get(item.id, 0.0) + (self.weight_semantic / (self.rrf_k + rank_idx))
            semantic_sims[item.id] = sim
            if item.id not in items_by_id:
                items_by_id[item.id] = item

        # 3. Strict product-intent validation & ranking
        raw_items = [items_by_id[pid] for pid in sorted(scores.keys(), key=lambda pid: (-scores[pid], pid))]
        ranked_items = validate_and_rank_search_items(
            raw_items,
            analysis=analysis,
            scores=scores,
            semantic_sims=semantic_sims,
            sort=sort,
            has_keyword=True,
            allow_llm=allow_llm,
            judge_meta=judge_meta,
        )
        if not ranked_items:
            return self._paginate_validated_response([], analysis, page, limit, search_mode="empty")

        # Dynamic facet calculation across all fused & validated matches
        category_facets: dict[str, int] = {}
        for item in ranked_items:
            cid_str = str(item.category_id)
            category_facets[cid_str] = category_facets.get(cid_str, 0) + 1

        total = len(ranked_items)
        total_pages = math.ceil(total / limit) if total > 0 else 0
        offset = (page - 1) * limit
        paginated_products = ranked_items[offset : offset + limit]

        return SearchProductsResponse(
            total=total,
            page=page,
            limit=limit,
            total_pages=total_pages,
            products=paginated_products,
            original_query=analysis.raw_query,
            normalized_query=analysis.normalized_query,
            category_facets=category_facets,
            search_mode="hybrid",
        )

    def _paginate_validated_response(
        self,
        items: list[PublicProductItem],
        analysis: QueryAnalysis,
        page: int,
        limit: int,
        search_mode: str,
    ) -> SearchProductsResponse:
        """Paginate validated items and compute accurate category facets."""
        total = len(items)
        total_pages = math.ceil(total / limit) if total > 0 else 0
        offset = (page - 1) * limit
        paginated = items[offset : offset + limit]
        category_facets: dict[str, int] = {}
        for item in items:
            cid_str = str(item.category_id)
            category_facets[cid_str] = category_facets.get(cid_str, 0) + 1
        return SearchProductsResponse(
            total=total,
            page=page,
            limit=limit,
            total_pages=total_pages,
            products=paginated,
            original_query=analysis.raw_query,
            normalized_query=analysis.normalized_query,
            category_facets=category_facets,
            search_mode=search_mode,
        )

    def _build_semantic_response(
        self,
        semantic_hits: list[tuple[PublicProductItem, float]],
        analysis: QueryAnalysis,
        page: int,
        limit: int,
        sort: str = "relevance",
        allow_llm: bool = True,
        judge_meta: dict[str, Any] | None = None,
    ) -> SearchProductsResponse:
        """Construct SearchProductsResponse from semantic hits alone after strict validation."""
        raw_items = [item for item, _score in semantic_hits]
        scores = {item.id: score for item, score in semantic_hits}
        sims = {item.id: score for item, score in semantic_hits}
        items = validate_and_rank_search_items(
            raw_items,
            analysis=analysis,
            scores=scores,
            semantic_sims=sims,
            sort=sort,
            has_keyword=False,
            allow_llm=allow_llm,
            judge_meta=judge_meta,
        )
        return self._paginate_validated_response(
            items, analysis, page, limit, search_mode="empty" if not items else "semantic"
        )


# Global Singleton Instances
_meili_retriever = MeilisearchRetriever()
_postgres_retriever = PostgresqlRetriever()
_semantic_retriever = SemanticVectorRetriever()
_hybrid_coordinator = HybridSearchCoordinator(
    keyword_retriever=_meili_retriever,
    semantic_retriever=_semantic_retriever,
    postgres_retriever=_postgres_retriever,
)


def execute_postgresql_fallback_search(
    db: Session,
    q: str | None = None,
    category_id: int | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    in_stock: bool | None = None,
    seller_id: int | None = None,
    sort: str = "relevance",
    page: int = 1,
    limit: int = 20,
) -> SearchProductsResponse:
    """Execute search query strictly against PostgreSQL source of truth with query understanding."""
    analysis = analyze_query(q, category_id=category_id)
    resp = _postgres_retriever.search(
        db=db,
        analysis=analysis,
        category_id=category_id,
        min_price=min_price,
        max_price=max_price,
        in_stock=in_stock,
        seller_id=seller_id,
        sort=sort,
        page=page,
        limit=limit,
    )
    resp.search_mode = "postgresql_fallback"
    return resp


def search_products(
    db: Session,
    q: str | None = None,
    category_id: int | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    in_stock: bool | None = None,
    seller_id: int | None = None,
    sort: str = "relevance",
    page: int = 1,
    limit: int = 20,
    suggest: bool = False,
) -> SearchProductsResponse:
    """Primary search entrypoint: executes AI-powered query understanding (Groq primary + Ollama fallback),
    hybrid retrieval (Meilisearch keyword + dense semantic vector search via RRF), and AI-assisted validation."""
    validate_search_parameters(
        min_price=min_price,
        max_price=max_price,
        sort=sort,
        page=page,
        limit=limit,
    )

    allow_llm = (not suggest) and (
        os.getenv("ENABLE_LIVE_SEARCH_LLM", "false").strip().lower() in ("true", "1", "yes")
    )
    analysis = analyze_query(q, category_id=category_id, use_ai=True, allow_llm=allow_llm)

    ai_intent = getattr(analysis, "ai_intent", None)
    eff_min_price = min_price
    eff_max_price = max_price
    ai_applied_min: float | None = None
    ai_applied_max: float | None = None
    if ai_intent is not None:
        if eff_min_price is None and getattr(ai_intent, "extracted_min_price", None) is not None:
            eff_min_price = ai_intent.extracted_min_price
            ai_applied_min = eff_min_price
        if eff_max_price is None and getattr(ai_intent, "extracted_max_price", None) is not None:
            eff_max_price = ai_intent.extracted_max_price
            ai_applied_max = eff_max_price
        if eff_min_price is not None and eff_max_price is not None and eff_min_price > eff_max_price:
            eff_min_price = min_price
            eff_max_price = max_price
            ai_applied_min = None
            ai_applied_max = None

    resp = _hybrid_coordinator.search(
        db=db,
        analysis=analysis,
        category_id=category_id,
        min_price=eff_min_price,
        max_price=eff_max_price,
        in_stock=in_stock,
        seller_id=seller_id,
        sort=sort,
        page=page,
        limit=limit,
        allow_llm=allow_llm,
    )
    if resp.products:
        try:
            from app.services.offer_service import apply_active_offers_to_public_items
            apply_active_offers_to_public_items(db, resp.products)
        except Exception:
            pass
    if resp.search_diagnostics is not None:
        if ai_applied_min is not None:
            resp.search_diagnostics["applied_min_price"] = ai_applied_min
        if ai_applied_max is not None:
            resp.search_diagnostics["applied_max_price"] = ai_applied_max
    return resp
