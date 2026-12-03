"""MarketHub Trending Scoring & Classification Engine (Phase 3).

Transparent, explainable multi-signal scoring system that evaluates genuine
market demand, growth acceleration, engagement rate, purchase intent,
return safety, and sample confidence thresholds.

Classifications:
- TRENDING_NOW: Strong verified demand, intent, and sufficient sample confidence.
- EMERGING_TREND: High growth acceleration or external interest with developing volume.
- SEASONAL_CONTEXT: Seasonal / festival relevance with baseline demand evidence.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.services.demand_aggregation_service import ProductDemandMetrics

logger = logging.getLogger(__name__)

# Minimum sample size constant for Wilson/Laplace dampening
MIN_SAMPLE_CONFIDENCE_K = 15.0

# Minimum thresholds for genuine Trending Now promotion
MIN_TRENDING_CONFIDENCE_THRESHOLD = 0.30
MIN_TRENDING_DEMAND_SCORE_THRESHOLD = 0.25


@dataclass
class ScoredTrendingProduct:
    """Detailed scoring output with transparent signal breakdown and explanation."""
    product_id: int
    final_score: float
    classification: str  # "TRENDING_NOW" | "EMERGING_TREND" | "SEASONAL_CONTEXT"
    demand_score: float
    growth_rate: float
    confidence: float
    external_relevance: float
    seasonal_relevance: float
    trend_reason: str
    badge_label: str
    metrics_snapshot: Dict[str, Any]


class TrendingScorer:
    """Calculates normalized, explainable trending scores and enforces data confidence guards."""

    def score_and_classify_products(
        self,
        demand_metrics: Dict[int, ProductDemandMetrics],
        external_matches: Optional[Dict[int, float]] = None,
        seasonal_matches: Optional[Dict[int, float]] = None,
        seasonal_contexts: Optional[Dict[int, str]] = None,
    ) -> List[ScoredTrendingProduct]:
        """Compute transparent scores and classifications for all evaluated products."""
        if not demand_metrics:
            return []

        if external_matches is None:
            external_matches = {}
        if seasonal_matches is None:
            seasonal_matches = {}
        if seasonal_contexts is None:
            seasonal_contexts = {}

        # 1. Compute normalization ceilings across active candidate cohort
        max_views = max((m.views_7d for m in demand_metrics.values()), default=1)
        max_clicks = max((m.clicks_7d for m in demand_metrics.values()), default=1)
        max_cart_net = max((m.cart_conversion_signal_7d for m in demand_metrics.values()), default=1)
        max_wish_net = max((m.wishlist_interest_7d for m in demand_metrics.values()), default=1)
        max_units = max((m.verified_units_7d for m in demand_metrics.values()), default=1.0)

        scored_products: List[ScoredTrendingProduct] = []

        for pid, m in demand_metrics.items():
            # Signal 1: Demand Volume (Log-scaled)
            v_norm = math.log(1.0 + m.views_7d) / math.log(1.0 + max(1, max_views))
            c_norm = math.log(1.0 + m.clicks_7d) / math.log(1.0 + max(1, max_clicks))
            s_vol = 0.60 * v_norm + 0.40 * c_norm

            # Signal 2: Purchase & Intent Signals
            cart_norm = math.log(1.0 + m.cart_conversion_signal_7d) / math.log(1.0 + max(1, max_cart_net))
            wish_norm = math.log(1.0 + m.wishlist_interest_7d) / math.log(1.0 + max(1, max_wish_net))
            sales_norm = math.log(1.0 + m.verified_units_7d) / math.log(1.0 + max(1.0, max_units))
            s_intent = 0.40 * cart_norm + 0.20 * wish_norm + 0.40 * sales_norm

            # Signal 3: Growth & Acceleration
            g_7d = m.growth_rate_7d
            s_growth = min(1.0, max(0.0, g_7d / 1.5)) if g_7d > 0 else 0.0

            # Signal 4: Engagement Rate
            # CTR dampened by data confidence
            ctr_dampened = m.ctr_7d * m.data_confidence
            s_eng = min(1.0, ctr_dampened * 5.0)

            # Raw internal demand score
            internal_demand_raw = (
                0.30 * s_vol
                + 0.30 * s_intent
                + 0.20 * s_eng
                + 0.20 * s_growth
            )

            # Apply Data Confidence & Return Safety Penalties
            confidence = m.data_confidence
            return_penalty = m.return_penalty
            effective_demand_score = round(internal_demand_raw * confidence * return_penalty, 4)

            # External and Seasonal context signals
            ext_rel = round(float(external_matches.get(pid, 0.0)), 4)
            seas_rel = round(float(seasonal_matches.get(pid, 0.0)), 4)
            seas_ctx_name = seasonal_contexts.get(pid, "Seasonal Trend")

            # Classification Logic
            has_strong_demand = (
                effective_demand_score >= MIN_TRENDING_DEMAND_SCORE_THRESHOLD
                and confidence >= MIN_TRENDING_CONFIDENCE_THRESHOLD
                and (m.verified_orders_7d >= 1 or m.cart_conversion_signal_7d >= 2)
                and (m.views_7d >= 3 or m.clicks_7d >= 2)
            )

            is_emerging = (
                (m.growth_rate_7d >= 0.40 or m.growth_rate_24h >= 0.50 or ext_rel >= 0.50)
                and not has_strong_demand
                and (m.views_7d >= 1 or m.clicks_7d >= 1 or ext_rel > 0)
            )

            has_seasonal_context = seas_rel >= 0.35 and not has_strong_demand

            # Deterministic Classification Assignment
            if has_strong_demand:
                classification = "TRENDING_NOW"
                badge_label = "Trending Now"
                # Composite score prioritizing verified internal demand
                final_score = round(
                    0.65 * effective_demand_score + 0.20 * ext_rel + 0.15 * seas_rel,
                    4,
                )
                reasons = []
                if m.growth_rate_7d > 0.1:
                    reasons.append(f"+{int(m.growth_rate_7d * 100)}% weekly interest")
                if m.cart_conversion_signal_7d > 0:
                    reasons.append(f"{m.cart_conversion_signal_7d} bag adds")
                if m.verified_orders_7d > 0:
                    reasons.append(f"{m.verified_orders_7d} verified orders")
                reason_str = f"Trending Now: {', '.join(reasons) if reasons else 'High customer demand'}"

            elif is_emerging:
                classification = "EMERGING_TREND"
                badge_label = "Emerging Trend"
                final_score = round(
                    0.40 * s_growth + 0.40 * ext_rel + 0.20 * effective_demand_score,
                    4,
                )
                if ext_rel > 0.4:
                    reason_str = "Emerging Trend: Surging external market interest"
                elif m.growth_rate_24h > 0.4:
                    reason_str = f"Emerging Trend: +{int(m.growth_rate_24h * 100)}% surge in 24h activity"
                else:
                    reason_str = f"Emerging Trend: +{int(m.growth_rate_7d * 100)}% growth this week"

            elif has_seasonal_context:
                classification = "SEASONAL_CONTEXT"
                badge_label = "Seasonal Pick"
                final_score = round(
                    0.60 * seas_rel + 0.30 * effective_demand_score + 0.10 * ext_rel,
                    4,
                )
                reason_str = f"Seasonal Pick: Relevant for {seas_ctx_name}"

            else:
                # Baseline demand candidate below active promotion thresholds
                classification = "SEASONAL_CONTEXT"
                badge_label = "Curated Trend"
                final_score = round(effective_demand_score, 4)
                reason_str = "Curated Trend: Verified catalog piece"

            metrics_snapshot = {
                "views_24h": m.views_24h,
                "views_7d": m.views_7d,
                "clicks_7d": m.clicks_7d,
                "cart_conversion_signal_7d": m.cart_conversion_signal_7d,
                "verified_orders_7d": m.verified_orders_7d,
                "growth_rate_7d": m.growth_rate_7d,
                "growth_rate_24h": m.growth_rate_24h,
                "data_confidence": m.data_confidence,
                "return_penalty": m.return_penalty,
                "ctr_7d": m.ctr_7d,
            }

            scored_products.append(
                ScoredTrendingProduct(
                    product_id=pid,
                    final_score=final_score,
                    classification=classification,
                    demand_score=effective_demand_score,
                    growth_rate=round(m.growth_rate_7d, 4),
                    confidence=confidence,
                    external_relevance=ext_rel,
                    seasonal_relevance=seas_rel,
                    trend_reason=reason_str,
                    badge_label=badge_label,
                    metrics_snapshot=metrics_snapshot,
                )
            )

        # Sort:
        # 1. TRENDING_NOW > EMERGING_TREND > SEASONAL_CONTEXT
        # 2. Final Score DESC
        # 3. Product ID DESC (deterministic tie-breaker)
        class_rank_order = {"TRENDING_NOW": 3, "EMERGING_TREND": 2, "SEASONAL_CONTEXT": 1}
        scored_products.sort(
            key=lambda p: (class_rank_order.get(p.classification, 0), p.final_score, p.product_id),
            reverse=True,
        )

        return scored_products


trending_scorer = TrendingScorer()
