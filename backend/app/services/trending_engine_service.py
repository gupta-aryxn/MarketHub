"""MarketHub Phase 3 Trending Now Engine Orchestrator.

Orchestrates the entire Phase 3 pipeline:
1. Automatic 14-day telemetry retention cleanup.
2. Internal demand signal aggregation across 24h, 7d, 30d windows.
3. Free external market trend retrieval (Google Trends RSS with offline fallback).
4. Phase 1 Context Calendar & Season/Festival evaluation.
5. Ollama AI trend interpretation (with deterministic fallback).
6. Multi-signal scoring, confidence thresholds, and classifications:
   - TRENDING_NOW
   - EMERGING_TREND
   - SEASONAL_CONTEXT
7. Atomic cache persistence to trending_now_cache and HomepageRankingsCache.
8. Diagnostic telemetry status for Admin / Debug visibility.
"""

from __future__ import annotations

from collections import defaultdict
import json
import logging
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.admin import PlatformSetting
from app.models.homepage import HomepageRankingsCache
from app.models.product import Category, Product
from app.models.trending import TrendingNowCache
from app.services.demand_aggregation_service import demand_aggregation_service
from app.services.demand_telemetry_service import demand_telemetry_service
from app.services.external_trend_service import external_trend_service
from app.services.trend_ai_service import trend_ai_service
from app.services.trend_intelligence_service import trend_intelligence_service
from app.services.trending_scorer import ScoredTrendingProduct, trending_scorer
from app.search.product_visibility import public_product_filters

logger = logging.getLogger(__name__)


class TrendingEngineService:
    """Full-lifecycle orchestrator for Phase 3 Trending Now."""

    def __init__(self):
        self._last_run_status: Dict[str, Any] = {
            "status": "INITIALIZED",
            "last_run_at": None,
            "eligible_products_count": 0,
            "trending_now_count": 0,
            "emerging_trend_count": 0,
            "seasonal_context_count": 0,
            "external_source": "GOOGLE_TRENDS_RSS",
            "external_freshness": "PENDING",
            "ai_classification_status": "PENDING",
            "cache_version": 0,
            "duration_seconds": 0.0,
            "error": None,
        }

    def execute_trending_pipeline(
        self,
        db: Session,
        now: Optional[datetime] = None,
        force_refresh_external: bool = False,
        limit: int = 30,
    ) -> Dict[str, Any]:
        """Execute the complete Phase 3 Trending Now recalculation pipeline.
        
        Designed to run safely inside the background ranking worker under advisory lock.
        """
        start_time = time.time()
        if now is None:
            now = datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        logger.info("Starting Phase 3 Trending Now Engine execution at %s...", now.isoformat())

        try:
            # -----------------------------------------------------------------
            # Step 1: Automatic 14-Day Retention Execution
            # -----------------------------------------------------------------
            prune_summary = demand_telemetry_service.prune_expired_events(db, retention_days=14)
            logger.info("Automatic retention pruned: %s", prune_summary)

            # -----------------------------------------------------------------
            # Step 2: Internal Demand Aggregation
            # -----------------------------------------------------------------
            demand_metrics = demand_aggregation_service.aggregate_market_demand(db, now=now)
            eligible_count = len(demand_metrics)
            logger.info("Aggregated internal demand signals for %d eligible products.", eligible_count)

            # -----------------------------------------------------------------
            # Step 3: External Market Trend Intelligence
            # -----------------------------------------------------------------
            external_topics = external_trend_service.fetch_market_trends(force_refresh=force_refresh_external)
            ext_status = external_trend_service.get_service_status()

            # Map external topics to catalog products by keywords/category
            external_matches: Dict[int, float] = {}
            if external_topics and eligible_count > 0:
                eligible_prods = (
                    db.query(Product.id, Product.name, Product.category_id, Category.name)
                    .outerjoin(Category, Category.id == Product.category_id)
                    .filter(Product.id.in_(list(demand_metrics.keys())))
                    .all()
                )
                for pid, pname, cid, cname in eligible_prods:
                    p_text = f"{(pname or '').lower()} {(cname or '').lower()}"
                    best_match = 0.0
                    for t in external_topics:
                        k = t.keyword.lower()
                        # Exact or word boundary match
                        if k in p_text or any(word in p_text for word in k.split() if len(word) > 3):
                            best_match = max(best_match, t.normalized_score)
                    if best_match > 0:
                        external_matches[pid] = best_match

            # -----------------------------------------------------------------
            # Step 4: Phase 1 Context Calendar & Seasonal Relevance
            # -----------------------------------------------------------------
            seasonal_matches: Dict[int, float] = {}
            seasonal_contexts: Dict[int, str] = {}
            active_evals = []
            try:
                active_evals = trend_intelligence_service.get_active_trend_contexts(reference_date=now)
                if active_evals:
                    ctx_name_map = {ev.context.context_id: ev.context.name for ev in active_evals}
                    matched_items = trend_intelligence_service.get_aggregated_active_context_products(
                        db=db,
                        reference_date=now,
                        limit_per_context=50,
                        overall_limit=max(100, len(demand_metrics) * 2),
                        min_relevance=0.20,
                    )
                    for item in matched_items:
                        pid = item.product_id
                        if pid in demand_metrics:
                            current_score = seasonal_matches.get(pid, 0.0)
                            if item.primary_relevance_score > current_score:
                                seasonal_matches[pid] = item.primary_relevance_score
                                primary_ctx_id = item.matched_contexts[0] if item.matched_contexts else None
                                seasonal_contexts[pid] = ctx_name_map.get(
                                    primary_ctx_id,
                                    item.primary_badge or "Seasonal Trend",
                                )
            except Exception as ctx_err:
                logger.warning("Error evaluating Phase 1 active contexts: %s", ctx_err)

            # -----------------------------------------------------------------
            # Step 5: Ollama AI Interpretation & Enrichment
            # -----------------------------------------------------------------
            ai_status = "FALLBACK_DETERMINISTIC"
            ai_analysis = None
            try:
                # Run AI trend classifier using existing OllamaTrendClassifier architecture
                if active_evals:
                    primary_ctx = active_evals[0].context
                    ai_analysis = trend_ai_service.classifier.generate_trend_understanding(
                        context_name=primary_ctx.name,
                        context_description=primary_ctx.description,
                        theme_key=primary_ctx.theme_key,
                    )
                else:
                    ai_analysis = trend_ai_service.classifier.generate_trend_understanding(
                        context_name="General Market Trends",
                        context_description="Current consumer interest and seasonal shopping trends",
                        theme_key="general",
                    )

                if ai_analysis and getattr(ai_analysis, "provider", "").lower() != "deterministic":
                    prov = (getattr(ai_analysis, "provider", None) or "ollama").lower()
                    if prov == "groq":
                        ai_status = "GROQ_ACTIVE"
                    else:
                        ai_status = "OLLAMA_QWEN3_ACTIVE"
                else:
                    ai_status = "FALLBACK_DETERMINISTIC"
            except Exception as ai_err:
                logger.warning("AI enrichment deferred to deterministic fallback: %s", ai_err)
                ai_status = "AI_OFFLINE_FALLBACK"

            # -----------------------------------------------------------------
            # Step 6: Multi-Signal Scoring and Transparent Classification
            # -----------------------------------------------------------------
            scored_items = trending_scorer.score_and_classify_products(
                demand_metrics=demand_metrics,
                external_matches=external_matches,
                seasonal_matches=seasonal_matches,
                seasonal_contexts=seasonal_contexts,
            )

            # Categorize counts
            trending_now_count = sum(1 for p in scored_items if p.classification == "TRENDING_NOW")
            emerging_count = sum(1 for p in scored_items if p.classification == "EMERGING_TREND")
            seasonal_count = sum(1 for p in scored_items if p.classification == "SEASONAL_CONTEXT")

            logger.info(
                "Phase 3 Trending scored %d items: %d TRENDING_NOW, %d EMERGING_TREND, %d SEASONAL_CONTEXT.",
                len(scored_items),
                trending_now_count,
                emerging_count,
                seasonal_count,
            )

            # -----------------------------------------------------------------
            # Step 7: Atomic Cache Persistence (trending_now_cache & HomepageRankingsCache)
            # -----------------------------------------------------------------
            max_ver = db.query(func.coalesce(func.max(TrendingNowCache.version), 0)).scalar()
            new_version = int(max_ver or 0) + 1

            # Phase 4 P1: Apply Category (max 3) & Seller (max 2) Diversity Capping to top 10
            ranked_items = list(scored_items)
            if scored_items:
                candidate_pids = [it.product_id for it in scored_items]
                prod_meta = (
                    db.query(Product.id, Product.category_id, Product.seller_id)
                    .filter(Product.id.in_(candidate_pids))
                    .all()
                )
                cat_map = {p[0]: p[1] for p in prod_meta}
                seller_map = {p[0]: p[2] for p in prod_meta}

                diverse_top: List[ScoredTrendingProduct] = []
                deferred_items: List[ScoredTrendingProduct] = []
                cat_counts: Dict[int, int] = defaultdict(int)
                seller_counts: Dict[int, int] = defaultdict(int)

                for item in scored_items:
                    cid = cat_map.get(item.product_id)
                    sid = seller_map.get(item.product_id)
                    if (cid is None or cat_counts[cid] < 3) and (sid is None or seller_counts[sid] < 2):
                        if cid is not None:
                            cat_counts[cid] += 1
                        if sid is not None:
                            seller_counts[sid] += 1
                        diverse_top.append(item)
                        if len(diverse_top) >= 10:
                            break
                    else:
                        deferred_items.append(item)

                # Relax caps if needed to fill top 10 slots
                if len(diverse_top) < 10:
                    for item in deferred_items:
                        diverse_top.append(item)
                        if len(diverse_top) >= 10:
                            break

                seen_ids = set(it.product_id for it in diverse_top)
                remaining = [it for it in scored_items if it.product_id not in seen_ids]
                ranked_items = diverse_top + remaining

            cache_rows: List[TrendingNowCache] = []
            homepage_cache_rows: List[HomepageRankingsCache] = []

            for rank_idx, item in enumerate(ranked_items[:limit], start=1):
                cache_rows.append(
                    TrendingNowCache(
                        product_id=item.product_id,
                        rank=rank_idx,
                        score=Decimal(str(item.final_score)),
                        classification=item.classification,
                        demand_score=Decimal(str(item.demand_score)),
                        growth_rate=Decimal(str(item.growth_rate)),
                        confidence=Decimal(str(item.confidence)),
                        external_relevance=Decimal(str(item.external_relevance)),
                        seasonal_relevance=Decimal(str(item.seasonal_relevance)),
                        trend_reason=item.trend_reason,
                        metrics_json=json.dumps(item.metrics_snapshot),
                        version=new_version,
                        calculation_timestamp=now,
                        is_active=True,
                    )
                )

                # Sync into HomepageRankingsCache for instant storefront delivery
                meta = {
                    "classification": item.classification,
                    "badge": item.badge_label,
                    "trend_reason": item.trend_reason,
                    "confidence": item.confidence,
                    "growth_rate": item.growth_rate,
                    "demand_score": item.demand_score,
                }
                homepage_cache_rows.append(
                    HomepageRankingsCache(
                        section_key="trending",
                        product_id=item.product_id,
                        rank=rank_idx,
                        score=Decimal(str(item.final_score)),
                        version=new_version,
                        calculation_timestamp=now,
                        metadata_json=json.dumps(meta),
                    )
                )

            # Atomic bulk save
            db.bulk_save_objects(cache_rows)
            db.bulk_save_objects(homepage_cache_rows)

            # Purge older versions
            db.query(TrendingNowCache).filter(TrendingNowCache.version < new_version).delete(synchronize_session=False)
            db.query(HomepageRankingsCache).filter(
                HomepageRankingsCache.section_key == "trending",
                HomepageRankingsCache.version < new_version,
            ).delete(synchronize_session=False)

            db.commit()

            duration = round(time.time() - start_time, 3)

            # -----------------------------------------------------------------
            # Step 8: Diagnostic Status Recording for Admin Visibility
            # -----------------------------------------------------------------
            summary = {
                "status": "COMPLETED",
                "last_run_at": now.isoformat(),
                "eligible_products_count": eligible_count,
                "trending_now_count": trending_now_count,
                "emerging_trend_count": emerging_count,
                "seasonal_context_count": seasonal_count,
                "external_source": ext_status.get("last_status", "GOOGLE_TRENDS_RSS"),
                "external_freshness": ext_status.get("last_retrieval_time", now.isoformat()),
                "ai_classification_status": ai_status,
                "ai_provider": getattr(ai_analysis, "provider", "none") if ai_analysis else "none",
                "cache_version": new_version,
                "cached_items_count": len(cache_rows),
                "duration_seconds": duration,
                "prune_summary": prune_summary,
                "error": None,
            }
            self._last_run_status = summary
            logger.info("Phase 3 Trending Now Engine completed successfully in %.3fs.", duration)
            return summary

        except Exception as exc:
            db.rollback()
            duration = round(time.time() - start_time, 3)
            error_msg = f"{type(exc).__name__}: {str(exc)}"
            logger.error("Phase 3 Trending Now Pipeline failed: %s", exc, exc_info=True)
            self._last_run_status = {
                "status": "FAILED",
                "last_run_at": now.isoformat() if now else None,
                "error": error_msg,
                "duration_seconds": duration,
            }
            return self._last_run_status

    def get_admin_status(self, db: Session) -> Dict[str, Any]:
        """Return comprehensive diagnostics for admin and developer visibility."""
        status_copy = dict(self._last_run_status)

        # Inspect current database cache stats
        latest_version = db.query(func.max(TrendingNowCache.version)).scalar() or 0
        current_rows = (
            db.query(TrendingNowCache)
            .filter(TrendingNowCache.version == latest_version)
            .order_by(TrendingNowCache.rank.asc())
            .limit(10)
            .all()
        )

        top_items = []
        for r in current_rows:
            meta = {}
            if r.metrics_json:
                try:
                    meta = json.loads(r.metrics_json)
                except Exception:
                    pass
            top_items.append({
                "rank": r.rank,
                "product_id": r.product_id,
                "score": float(r.score),
                "classification": r.classification,
                "trend_reason": r.trend_reason,
                "confidence": float(r.confidence),
                "growth_rate": float(r.growth_rate),
                "metrics": meta,
            })

        status_copy["db_current_version"] = latest_version
        status_copy["db_cached_count"] = len(current_rows)
        status_copy["top_ranked_preview"] = top_items
        return status_copy


trending_engine_service = TrendingEngineService()
