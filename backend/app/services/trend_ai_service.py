"""MarketHub Phase 2: Ollama AI Trend Intelligence Service.
======================================================
Provides:
1. Generative AI trend topic understanding, market intent reasoning, and category mapping via local Ollama qwen3:4b.
2. Structured JSON generation validated against strict Pydantic schemas.
3. Dense vector query embedding using local nomic-embed-text:latest (768 dimensions).
4. Pure Python cosine similarity calculation normalized to [0.0, 1.0] and combined with category and keyword signals.
5. Strict read-only reuse of existing 1,050 precomputed product embeddings in PostgreSQL (zero regeneration/overwrites).
6. Strict enforcement of public product visibility, seller approval, moderation, and variant/parent stock availability.
7. Reusable cross-context aggregation and deduplication preserving multi-context associations, badges, and reasons.
8. Robust fault-tolerance: configurable timeouts, connection-error guards, malformed JSON recovery, and deterministic Phase 1 fallbacks.
9. Guaranteed background execution; zero synchronous Ollama calls in public storefront or homepage request paths.
10. Strict market-level context intelligence with zero buyer tracking, profiling, or personalization.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

import requests
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.product import Category, Product, ProductEmbedding, ProductVariant
from app.services.trend_intelligence_service import (
    DEFAULT_TREND_THEMES,
    AggregatedMatchedProduct,
    MatchedProduct,
    TrendContext,
    TrendTheme,
    trend_intelligence_service,
)
from app.search.embeddings import (
    BaseEmbeddingProvider,
    EmbeddingProviderError,
    OllamaEmbeddingProvider,
    cosine_similarity,
    get_embedding_provider,
)
try:
    from app.search.product_visibility import effective_product_stock, public_product_filters
except ImportError:
    from app.search.product_visibility import effective_product_stock, public_product_filters

logger = logging.getLogger("markethub.trend_ai")


# ============================================================================
# Pydantic Schemas for AI Trend Understanding
# ============================================================================

class AITrendAnalysis(BaseModel):
    """Structured generative AI trend analysis result validated with Pydantic.

    Represents potential or contextual market interest; never claims verified
    sales or historical demand without supporting sales aggregation data.
    """
    theme_key: str = Field(..., min_length=1, description="Unique identifier for the trend theme")
    theme_summary: str = Field(..., min_length=5, description="Contextual market interest summary (claims potential, not verified sales)")
    target_categories: List[str] = Field(default_factory=list, description="Target MarketHub category slugs or names")
    semantic_search_intents: List[str] = Field(default_factory=list, description="Search intent phrases capturing potential consumer interest")
    target_keywords: List[str] = Field(default_factory=list, description="Target product and attribute keywords")
    target_specifications: Dict[str, List[str]] = Field(default_factory=dict, description="Expected specification attributes")
    confidence_score: float = Field(default=0.85, ge=0.0, le=1.0, description="Model confidence in thematic classification")
    is_fallback: bool = Field(default=False, description="Whether this analysis was produced by deterministic fallback")
    provider: Optional[str] = Field(default=None, description="LLM provider that produced this analysis ('groq', 'ollama', 'deterministic')")


# ============================================================================
# Dataclasses
# ============================================================================

@dataclass
class AITrendMatchedProduct:
    """Product matched using Ollama semantic vector embeddings + AI trend attributes."""
    product_id: int
    product_name: str
    category_id: int
    category_name: str
    price: float
    relevance_score: float         # Validated [0.0, 1.0] composite score
    semantic_similarity: float     # Validated [0.0, 1.0] normalized vector cosine similarity
    category_score: float          # Validated [0.0, 1.0]
    keyword_score: float           # Validated [0.0, 1.0]
    spec_score: float              # Validated [0.0, 1.0]
    matched_keywords: List[str]
    matched_specs: Dict[str, str]
    badge_text: str
    context_id: Optional[str] = None
    theme_key: Optional[str] = None
    ai_reasoning: Optional[str] = None


# ============================================================================
# Math Helpers
# ============================================================================

def normalize_cosine_similarity(
    raw_score: Optional[float],
    method: str = "positive_clamp",
) -> float:
    """Normalize raw vector cosine similarity (-1.0 to 1.0) into a validated 0.0 to 1.0 score.

    Methods:
    - 'positive_clamp' (default): Clamps negative similarities to 0.0, keeping positive
      similarities in [0.0, 1.0]. Standard for dense semantic query retrieval.
    - 'min_max': Linearly rescales [-1.0, 1.0] to [0.0, 1.0] via (val + 1.0) / 2.0.
    """
    if raw_score is None:
        return 0.0
    try:
        val = float(raw_score)
    except (ValueError, TypeError):
        return 0.0

    if math.isnan(val) or math.isinf(val):
        return 0.0

    if method == "min_max":
        return max(0.0, min(1.0, (val + 1.0) / 2.0))

    # Default: positive clamp
    return max(0.0, min(1.0, val))


# ============================================================================
# Centralized LLM Trend Classifier (Groq Primary + Ollama Fallback)
# ============================================================================

class OllamaTrendClassifier:
    """Generative trend classifier utilizing LLMProviderManager (Groq primary + Ollama fallback).

    Retains class name, interface, and prompt construction for full backward compatibility
    across the codebase and existing test suites.
    """

    DEFAULT_BASE_URL = "http://localhost:11434"
    DEFAULT_MODEL = "qwen3:4b"
    DEFAULT_TIMEOUT_SECONDS = 30.0

    def __init__(
        self,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        llm_manager: Optional[Any] = None,
    ):
        from app.services.llm_provider import (
            LLMProviderManager,
            OllamaLLMProvider,
            get_llm_manager,
        )

        self.base_url = (
            base_url
            or os.getenv("OLLAMA_BASE_URL", self.DEFAULT_BASE_URL)
        ).strip().rstrip("/")
        self.model_name = (
            model_name
            or os.getenv("OLLAMA_GEN_MODEL", self.DEFAULT_MODEL)
        ).strip()
        self.timeout_seconds = timeout_seconds or float(
            os.getenv("OLLAMA_GEN_TIMEOUT_SECONDS", str(self.DEFAULT_TIMEOUT_SECONDS))
        )

        if llm_manager is not None:
            self.manager = llm_manager
        elif base_url is not None or model_name is not None:
            # Explicit parameters provided (e.g., test targeting Ollama directly)
            ollama_prov = OllamaLLMProvider(
                base_url=self.base_url,
                model_name=self.model_name,
                timeout_seconds=self.timeout_seconds,
            )
            self.manager = LLMProviderManager(main_provider=ollama_prov, fallback_provider=None)
        else:
            # Default centralized manager (Groq primary + Ollama fallback)
            self.manager = get_llm_manager()

    def _build_classification_prompt(
        self,
        context_name: str,
        context_description: str,
        theme_key: str,
    ) -> str:
        """Construct the prompt demanding structured JSON topic understanding without internal reasoning."""
        from app.services.llm_provider import build_trend_classification_prompt
        return build_trend_classification_prompt(context_name, context_description, theme_key)

    def generate_trend_understanding(
        self,
        context_name: str,
        context_description: str,
        theme_key: str,
    ) -> AITrendAnalysis:
        """Call LLM provider manager with Groq primary and Ollama fallback."""
        return self.manager.generate_trend_understanding(
            context_name=context_name,
            context_description=context_description,
            theme_key=theme_key,
        )

    def _fallback_trend_understanding(
        self,
        theme_key: str,
        context_name: str,
        context_description: str,
    ) -> AITrendAnalysis:
        """Produce a deterministic, high-quality fallback using Phase 1 theme catalog."""
        return self.manager._deterministic_fallback(theme_key, context_name, context_description)


# Modern architectural alias
AITrendClassifier = OllamaTrendClassifier


# ============================================================================
# Core Phase 2 AI Trend Intelligence Service
# ============================================================================

class TrendAIService:
    """Service combining Generative AI trend reasoning with Vector Semantic Similarity."""

    def __init__(
        self,
        classifier: Optional[OllamaTrendClassifier] = None,
        embedding_provider: Optional[BaseEmbeddingProvider] = None,
    ):
        self.classifier = classifier or OllamaTrendClassifier()
        self.embedding_provider = embedding_provider or OllamaEmbeddingProvider()

    # ------------------------------------------------------------------------
    # Vector Query Generation
    # ------------------------------------------------------------------------

    def generate_trend_query_vector(
        self,
        analysis: AITrendAnalysis,
    ) -> Optional[List[float]]:
        """Generate a 768-dimensional query vector for the trend intent using nomic-embed-text:latest.

        Guarantees:
        - Pure local inference through OllamaEmbeddingProvider.
        - Returns None gracefully on provider failure without raising exceptions.
        - Validates vector dimensions against expected dimensionality (768).
        """
        # Formulate a rich semantic query string combining intents, summary, and keywords
        intent_str = " ".join(analysis.semantic_search_intents[:4])
        kw_str = " ".join(analysis.target_keywords[:8])
        query_text = f"search_query: {analysis.theme_summary}. {intent_str}. {kw_str}".strip()

        try:
            if hasattr(self.embedding_provider, "generate_query_embedding"):
                vector = self.embedding_provider.generate_query_embedding(query_text)
            elif hasattr(self.embedding_provider, "get_query_embedding"):
                vector = self.embedding_provider.get_query_embedding(query_text)
            else:
                vector = None

            if not vector or len(vector) != self.embedding_provider.dimensions:
                logger.warning(
                    "Invalid embedding vector returned (dim %s vs expected %s).",
                    len(vector) if vector else 0,
                    self.embedding_provider.dimensions,
                )
                return None
            return [float(x) for x in vector]
        except (EmbeddingProviderError, Exception) as exc:
            logger.warning("Failed to generate trend query embedding via Ollama: %s", exc)
            return None

    # ------------------------------------------------------------------------
    # Product Matching with Normalized Cosine Similarity
    # ------------------------------------------------------------------------

    def match_products_with_ai(
        self,
        db: Session,
        context_or_analysis: Union[TrendContext, AITrendAnalysis, str],
        limit: int = 20,
        min_relevance: float = 0.20,
        cosine_norm_method: str = "positive_clamp",
    ) -> List[AITrendMatchedProduct]:
        """Perform semantic vector matching against precomputed product embeddings.

        Guarantees:
        - Strictly read-only access to existing 1,050 product_embeddings (no regeneration/overwrites).
        - Enforces public_product_filters(require_available_stock=True):
          approved active seller, approved active product, positive stock (variant or parent).
        - Normalizes cosine similarity to a validated 0.0 - 1.0 score before blending.
        - Blended relevance formula:
            Relevance = 0.50 * SemanticSim + 0.30 * CategoryScore + 0.15 * KeywordScore + 0.05 * SpecScore
        - Never introduces buyer-level personalization.
        """
        # 1. Resolve Trend Analysis & Context ID
        if isinstance(context_or_analysis, AITrendAnalysis):
            analysis = context_or_analysis
            context_id = analysis.theme_key
            badge_text = analysis.theme_key.replace("_", " ").title()
        elif isinstance(context_or_analysis, TrendContext):
            ctx = context_or_analysis
            context_id = ctx.context_id
            badge_text = ctx.badge_text
            analysis = self.classifier.generate_trend_understanding(
                context_name=ctx.name,
                context_description=ctx.description,
                theme_key=ctx.theme_key,
            )
        else:
            ctx = trend_intelligence_service.get_context(str(context_or_analysis))
            if ctx:
                context_id = ctx.context_id
                badge_text = ctx.badge_text
                analysis = self.classifier.generate_trend_understanding(
                    context_name=ctx.name,
                    context_description=ctx.description,
                    theme_key=ctx.theme_key,
                )
            else:
                context_id = str(context_or_analysis)
                badge_text = str(context_or_analysis).replace("_", " ").title()
                analysis = self.classifier.generate_trend_understanding(
                    context_name=badge_text,
                    context_description=f"Market interest for {badge_text}",
                    theme_key=context_id,
                )

        # 2. Generate 768-dim query vector for trend intent
        query_vector = self.generate_trend_query_vector(analysis)

        # 3. Query candidate products joining read-only precomputed product_embeddings
        visibility_filters = public_product_filters(require_available_stock=True)

        query = (
            db.query(Product, ProductEmbedding)
            .join(ProductEmbedding, ProductEmbedding.product_id == Product.id)
            .options(
                joinedload(Product.category),
                joinedload(Product.variants),
            )
            .filter(
                *visibility_filters,
                ProductEmbedding.embedding.isnot(None),
            )
        )

        # Pre-filter candidate categories if available
        target_cats = analysis.target_categories
        if target_cats:
            cat_filters = []
            for tc in target_cats:
                cat_filters.append(func.lower(Category.name).contains(tc.lower()))
                cat_filters.append(func.lower(Category.slug).contains(tc.lower()))

            name_filters = [
                func.lower(Product.name).contains(kw.lower())
                for kw in analysis.target_keywords[:6]
            ]

            query = query.join(Product.category).filter(
                or_(*cat_filters, *name_filters)
            )

        candidates = query.limit(300).all()

        # 4. Score candidates
        matched_results: List[AITrendMatchedProduct] = []

        target_cats_lower = [c.lower() for c in analysis.target_categories]
        target_kws = analysis.target_keywords
        spec_affinities = analysis.target_specifications

        for product, embedding_record in candidates:
            # A. Normalized Semantic Vector Similarity (0.0 to 1.0)
            if query_vector and embedding_record.embedding:
                raw_sim = cosine_similarity(query_vector, embedding_record.embedding)
                semantic_sim = normalize_cosine_similarity(raw_sim, method=cosine_norm_method)
            else:
                semantic_sim = 0.0

            # B. Category Affinity Score (0.0 to 1.0)
            cat_name = (product.category.name if product.category else "").strip().lower()
            cat_slug = (product.category.slug if product.category else "").strip().lower()
            category_score = 0.0
            for t_cat in target_cats_lower:
                if t_cat in cat_name or t_cat in cat_slug:
                    category_score = 1.0
                    break
                if any(part in cat_name for part in t_cat.split("-")):
                    category_score = max(category_score, 0.5)

            # C. Keyword Matching across Name, Description, and Specs
            name_lower = (product.name or "").lower()
            desc_lower = (product.description or "").lower()
            specs = product.specifications if isinstance(product.specifications, dict) else {}

            spec_parts = [f"{str(k).lower()}: {str(v).lower()}" for k, v in specs.items()]
            specs_lower = " | ".join(spec_parts)

            matched_keywords: List[str] = []
            name_hits = 0
            desc_hits = 0
            spec_hits = 0

            for kw in target_kws:
                pattern = r"\b" + re.escape(kw.lower()) + r"\b"
                in_name = bool(re.search(pattern, name_lower))
                in_desc = bool(re.search(pattern, desc_lower))
                in_specs = bool(re.search(pattern, specs_lower))

                if in_name or in_desc or in_specs:
                    matched_keywords.append(kw)
                    if in_name:
                        name_hits += 1
                    if in_desc:
                        desc_hits += 1
                    if in_specs:
                        spec_hits += 1

            raw_kw = (name_hits * 0.40) + (desc_hits * 0.15) + (spec_hits * 0.20)
            keyword_score = round(min(1.0, raw_kw), 4)

            # D. Specification Attribute Matching
            matched_specs: Dict[str, str] = {}
            spec_hits_count = 0
            total_spec_keys = len(spec_affinities)

            if total_spec_keys > 0 and specs:
                for spec_key, target_vals in spec_affinities.items():
                    for actual_k, actual_v in specs.items():
                        if spec_key.lower() in str(actual_k).lower():
                            actual_val_str = str(actual_v).lower()
                            for target_val in target_vals:
                                if target_val.lower() in actual_val_str:
                                    matched_specs[str(actual_k)] = str(actual_v)
                                    spec_hits_count += 1
                                    break
                spec_score = round(min(1.0, spec_hits_count / max(1, total_spec_keys)), 4)
            else:
                spec_score = 0.0

            # E. Composite Relevance Calculation
            if query_vector:
                # Semantic vector embedding is primary driver (50%)
                composite_relevance = (
                    (0.50 * semantic_sim)
                    + (0.30 * category_score)
                    + (0.15 * keyword_score)
                    + (0.05 * spec_score)
                )
            else:
                # Fallback formula when vector embedding unavailable
                composite_relevance = (
                    (0.40 * category_score)
                    + (0.45 * keyword_score)
                    + (0.15 * spec_score)
                )

            composite_relevance = round(max(0.0, min(1.0, composite_relevance)), 4)

            if composite_relevance < min_relevance:
                continue

            try:
                price_val = float(product.price)
            except (TypeError, ValueError):
                price_val = 0.0

            matched_results.append(
                AITrendMatchedProduct(
                    product_id=product.id,
                    product_name=product.name,
                    category_id=product.category_id,
                    category_name=product.category.name if product.category else "",
                    price=price_val,
                    relevance_score=composite_relevance,
                    semantic_similarity=semantic_sim,
                    category_score=category_score,
                    keyword_score=keyword_score,
                    spec_score=spec_score,
                    matched_keywords=matched_keywords,
                    matched_specs=matched_specs,
                    badge_text=badge_text,
                    context_id=context_id,
                    theme_key=analysis.theme_key,
                    ai_reasoning=analysis.theme_summary,
                )
            )

        # Sort by relevance score descending
        matched_results.sort(key=lambda m: m.relevance_score, reverse=True)
        return matched_results[:limit]

    # ------------------------------------------------------------------------
    # Cross-Context Aggregation (Phase 1 Reusable Deduplication)
    # ------------------------------------------------------------------------

    def aggregate_ai_matched_products(
        self,
        context_matches: Dict[str, List[AITrendMatchedProduct]],
        context_weights: Optional[Dict[str, float]] = None,
        limit: Optional[int] = None,
    ) -> List[AggregatedMatchedProduct]:
        """Aggregate AI-matched products across multiple contexts with deduplication.

        Reuses Phase 1 cross-context deduplication pattern:
        - Exactly one entry per product_id in output.
        - Preserves all matched contexts, themes, badges, specs, and keywords.
        - Boosts products that show cross-context contextual demand.
        """
        # Convert AITrendMatchedProduct to standard MatchedProduct for Phase 1 aggregator
        p1_matches: Dict[str, List[MatchedProduct]] = {}
        for ctx_id, items in context_matches.items():
            p1_matches[ctx_id] = [
                MatchedProduct(
                    product_id=item.product_id,
                    product_name=item.product_name,
                    category_id=item.category_id,
                    category_name=item.category_name,
                    price=item.price,
                    relevance_score=item.relevance_score,
                    category_score=item.category_score,
                    keyword_score=item.keyword_score,
                    spec_score=item.spec_score,
                    matched_keywords=item.matched_keywords,
                    matched_specs=item.matched_specs,
                    badge_text=item.badge_text,
                    context_id=item.context_id,
                    theme_key=item.theme_key,
                )
                for item in items
            ]

        return trend_intelligence_service.aggregate_matched_products(
            context_matches=p1_matches,
            context_weights=context_weights,
            limit=limit,
        )

    def get_aggregated_ai_trend_products(
        self,
        db: Session,
        reference_date: Optional[Union[date, datetime]] = None,
        limit_per_context: int = 20,
        overall_limit: int = 30,
        min_relevance: float = 0.20,
    ) -> List[AggregatedMatchedProduct]:
        """Full pipeline: evaluates active contexts, runs AI matching, and aggregates."""
        active_evals = trend_intelligence_service.get_active_trend_contexts(reference_date=reference_date)
        if not active_evals:
            return []

        context_matches: Dict[str, List[AITrendMatchedProduct]] = {}
        context_weights: Dict[str, float] = {}

        for ev in active_evals:
            ctx_id = ev.context.context_id
            context_weights[ctx_id] = ev.weight * ev.context.priority_weight

            matches = self.match_products_with_ai(
                db=db,
                context_or_analysis=ev.context,
                limit=limit_per_context,
                min_relevance=min_relevance,
            )
            if matches:
                context_matches[ctx_id] = matches

        return self.aggregate_ai_matched_products(
            context_matches=context_matches,
            context_weights=context_weights,
            limit=overall_limit,
        )


# Global singleton service instance
trend_ai_service = TrendAIService()

__all__ = [
    "AITrendAnalysis",
    "AITrendMatchedProduct",
    "normalize_cosine_similarity",
    "OllamaTrendClassifier",
    "TrendAIService",
    "trend_ai_service",
]
