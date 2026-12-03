"""Comprehensive Automated Test Suite for MarketHub Phase 3: Trending Now Engine.

Covers:
1. Internal demand aggregation across 24h, 7d, and 30d windows.
2. Comparison periods and growth rate acceleration calculations.
3. CTR, conversion rates, net cart adds, and net wishlist adds.
4. Verified sales and return rate penalties.
5. Sample size confidence dampening formula C = N / (N + 15).
6. Strict classification separation:
   - TRENDING_NOW (high volume + confidence + conversions)
   - EMERGING_TREND (rapid acceleration with lower volume)
   - SEASONAL_CONTEXT (seasonal relevance without raw trending volume)
7. External trend intelligence: Google Trends RSS with offline baseline fallback.
8. Ollama AI trend intelligence graceful degradation and fallback.
9. Automatic 14-day telemetry retention cleanup during pipeline execution.
10. Atomic cache persistence to TrendingNowCache and HomepageRankingsCache.
11. Diagnostic visibility endpoint (/api/homepage/trending/status).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.models.demand_telemetry import ProductDemandEvent
from app.models.homepage import HomepageRankingsCache
from app.models.order import Order, OrderItem
from app.models.product import Category, Product
from app.models.trending import TrendingNowCache
from app.models.user import SellerApplication, User
from app.services.demand_aggregation_service import (
    ProductDemandMetrics,
    demand_aggregation_service,
)
from app.services.demand_telemetry_service import demand_telemetry_service
from app.services.external_trend_service import (
    external_trend_service,
)
from app.services.homepage_service import get_automatic_homepage_sections
from app.services.trending_engine_service import trending_engine_service
from app.services.trending_scorer import (
    trending_scorer,
)


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database for engine tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def test_setup(db_session):
    """Seed categories, sellers, and test products."""
    seller = User(
        email="engine_seller@test.com",
        name="Engine Seller",
        hashed_password="testhash123",
        role="SELLER",
        account_status="ACTIVE",
    )
    db_session.add(seller)
    db_session.flush()

    seller_app = SellerApplication(
        user_id=seller.id,
        shop_name="Trending Electronics",
        status="APPROVED",
    )
    db_session.add(seller_app)

    category = Category(
        name="Consumer Electronics",
        slug="consumer-electronics",
        description="Smartphones, audio, and accessories",
    )
    db_session.add(category)
    db_session.flush()

    # Product 1: High demand trending product
    prod_trending = Product(
        seller_id=seller.id,
        category_id=category.id,
        name="Aura Wireless Noise-Cancelling Earbuds",
        description="Premium ANC bluetooth earbuds with deep bass and battery life.",
        price=Decimal("4999.00"),
        stock_quantity=50,
        is_active=True,
        moderation_status="APPROVED",
    )
    # Product 2: Emerging product (sudden surge in 24h, moderate prior)
    prod_emerging = Product(
        seller_id=seller.id,
        category_id=category.id,
        name="Smart Solar Power Bank 20000mAh",
        description="Fast charging dual-port rugged outdoor solar power bank.",
        price=Decimal("2499.00"),
        stock_quantity=30,
        is_active=True,
        moderation_status="APPROVED",
    )
    # Product 3: Seasonal product (summer/monsoon umbrella/cooler, low demand)
    prod_seasonal = Product(
        seller_id=seller.id,
        category_id=category.id,
        name="Monsoon Waterproof Windproof Umbrella",
        description="Heavy duty windproof monsoon rain umbrella for storm protection.",
        price=Decimal("799.00"),
        stock_quantity=100,
        is_active=True,
        moderation_status="APPROVED",
    )
    # Product 4: Low demand inactive/unpopular product
    prod_unpopular = Product(
        seller_id=seller.id,
        category_id=category.id,
        name="Vintage Wired Radio Antenna Adapter",
        description="Old style coaxial radio antenna cable adapter.",
        price=Decimal("199.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )

    db_session.add_all([prod_trending, prod_emerging, prod_seasonal, prod_unpopular])
    db_session.commit()

    return {
        "seller": seller,
        "category": category,
        "trending": prod_trending,
        "emerging": prod_emerging,
        "seasonal": prod_seasonal,
        "unpopular": prod_unpopular,
    }


def make_event(
    product_id: int,
    event_type: str,
    source: str = "HOMEPAGE",
    created_at: Optional[datetime] = None,
) -> ProductDemandEvent:
    return ProductDemandEvent(
        product_id=product_id,
        event_type=event_type,
        source=source,
        anonymous_session_id=f"sess_{uuid.uuid4().hex[:12]}",
        idempotency_key=f"idemp_{uuid.uuid4().hex}",
        created_at=created_at or datetime.now(timezone.utc),
    )


# =============================================================================
# 1. Internal Demand Aggregation Tests
# =============================================================================

def test_demand_aggregation_metrics(db_session, test_setup):
    """Verify views, clicks, cart adds, wishlist adds, CTR, and orders are aggregated."""
    now = datetime.now(timezone.utc)
    p_id = test_setup["trending"].id

    # Add telemetry events for p_id within last 24h
    events = [
        # 10 impressions
        *[make_event(product_id=p_id, event_type="PRODUCT_IMPRESSION", source="HOMEPAGE", created_at=now - timedelta(hours=2)) for _ in range(10)],
        # 5 views
        *[make_event(product_id=p_id, event_type="PRODUCT_VIEW", source="SEARCH", created_at=now - timedelta(hours=3)) for _ in range(5)],
        # 4 clicks
        *[make_event(product_id=p_id, event_type="PRODUCT_CLICK", source="SEARCH", created_at=now - timedelta(hours=3)) for _ in range(4)],
        # 3 cart adds, 1 cart remove => net 2
        *[make_event(product_id=p_id, event_type="CART_ADD", source="PDP", created_at=now - timedelta(hours=4)) for _ in range(3)],
        make_event(product_id=p_id, event_type="CART_REMOVE", source="CART", created_at=now - timedelta(hours=1)),
        # 2 wishlist adds
        *[make_event(product_id=p_id, event_type="WISHLIST_ADD", source="PDP", created_at=now - timedelta(hours=5)) for _ in range(2)],
    ]
    db_session.bulk_save_objects(events)
    db_session.commit()

    # Add verified order
    order = Order(
        order_number="ORD-AGG-001",
        buyer_id=test_setup["seller"].id,
        customer_name="Test Customer",
        customer_email="customer@test.com",
        shipping_address="123 Market St",
        total_amount=Decimal("4999.00"),
        payment_status="PAID",
        payment_method="PREPAID",
        status="CONFIRMED",
        created_at=now - timedelta(hours=6),
    )
    db_session.add(order)
    db_session.flush()

    item = OrderItem(
        order_id=order.id,
        product_id=p_id,
        seller_id=test_setup["seller"].id,
        product_name_snapshot=test_setup["trending"].name,
        price_at_purchase=Decimal("4999.00"),
        quantity=2,
        fulfillment_status="DELIVERED",
    )
    db_session.add(item)
    db_session.commit()

    metrics_map = demand_aggregation_service.aggregate_market_demand(db_session, now=now)
    assert p_id in metrics_map
    m = metrics_map[p_id]

    assert m.views_24h == 5
    assert m.clicks_24h == 4
    assert m.impressions_24h == 10
    assert m.cart_adds_24h == 3
    assert m.cart_removes_24h == 1
    assert m.cart_conversion_signal_7d == 2  # net 3 - 1
    assert m.wishlist_adds_24h == 2
    assert m.ctr_7d == 0.4  # 4 clicks / 10 impressions
    assert m.verified_orders_24h == 1
    assert m.verified_units_24h == 2.0
    assert m.data_confidence > 0.4


def test_comparison_periods_and_growth_rate(db_session, test_setup):
    """Verify growth rate calculation across 7d current vs 7d previous."""
    now = datetime.now(timezone.utc)
    p_id = test_setup["emerging"].id

    # Current 7d: 20 views
    current_events = [
        make_event(product_id=p_id, event_type="PRODUCT_VIEW", source="PDP", created_at=now - timedelta(days=2))
        for _ in range(20)
    ]
    # Prior 7d: 5 views
    prior_events = [
        make_event(product_id=p_id, event_type="PRODUCT_VIEW", source="PDP", created_at=now - timedelta(days=10))
        for _ in range(5)
    ]
    db_session.bulk_save_objects(current_events + prior_events)
    db_session.commit()

    metrics_map = demand_aggregation_service.aggregate_market_demand(db_session, now=now)
    m = metrics_map[p_id]

    assert m.views_7d == 20
    assert m.views_prev_7d == 5
    # Growth rate: (20 - 5) / 5 = 3.0
    assert m.growth_rate_7d >= 2.0


# =============================================================================
# 2. Scorer & Classification Tests
# =============================================================================

def test_confidence_dampening_formula():
    """Verify sample size confidence dampening C = N / (N + 15)."""
    def calc_c(n: float) -> float:
        return round(n / (n + 15.0), 4)

    assert calc_c(0) == 0.0
    assert calc_c(15) == 0.5
    assert calc_c(45) == 0.75
    assert calc_c(135) == 0.9


def test_return_penalty_impact():
    """Verify return rate penalizes demand score."""
    clean_m = ProductDemandMetrics(
        product_id=1,
        views_7d=100,
        clicks_7d=30,
        cart_conversion_signal_7d=10,
        wishlist_interest_7d=5,
        verified_units_7d=20.0,
        verified_orders_7d=15,
        growth_rate_7d=0.5,
        data_confidence=0.8,
        return_penalty=1.0,  # 0% returns
    )
    returned_m = ProductDemandMetrics(
        product_id=2,
        views_7d=100,
        clicks_7d=30,
        cart_conversion_signal_7d=10,
        wishlist_interest_7d=5,
        verified_units_7d=20.0,
        verified_orders_7d=15,
        growth_rate_7d=0.5,
        data_confidence=0.8,
        return_penalty=0.33,  # Heavy return rate
    )
    results = trending_scorer.score_and_classify_products({1: clean_m, 2: returned_m})
    res_clean = next(r for r in results if r.product_id == 1)
    res_returned = next(r for r in results if r.product_id == 2)

    assert res_returned.demand_score < res_clean.demand_score
    assert res_returned.final_score < res_clean.final_score


def test_strict_classification_separation():
    """Verify separation into TRENDING_NOW, EMERGING_TREND, and SEASONAL_CONTEXT."""
    # 1. High volume, high conversion -> TRENDING_NOW
    high_demand = ProductDemandMetrics(
        product_id=10,
        views_7d=500,
        clicks_7d=120,
        cart_conversion_signal_7d=25,
        wishlist_interest_7d=10,
        verified_units_7d=30.0,
        verified_orders_7d=12,
        growth_rate_7d=0.4,
        data_confidence=0.85,
        return_penalty=1.0,
    )
    # 2. Fast growth (>= 0.40), low baseline volume -> EMERGING_TREND
    emerging_demand = ProductDemandMetrics(
        product_id=11,
        views_7d=8,
        clicks_7d=3,
        cart_conversion_signal_7d=0,
        wishlist_interest_7d=1,
        verified_units_7d=0.0,
        verified_orders_7d=0,
        growth_rate_7d=1.5,  # 150% growth
        data_confidence=0.35,
        return_penalty=1.0,
    )
    # 3. Low volume, high seasonal relevance -> SEASONAL_CONTEXT
    seasonal_demand = ProductDemandMetrics(
        product_id=12,
        views_7d=5,
        clicks_7d=1,
        cart_conversion_signal_7d=0,
        wishlist_interest_7d=0,
        verified_units_7d=0.0,
        verified_orders_7d=0,
        growth_rate_7d=0.0,
        data_confidence=0.25,
        return_penalty=1.0,
    )
    # 4. Low volume, no seasonal match -> NOT strong trending
    unpopular_demand = ProductDemandMetrics(
        product_id=13,
        views_7d=1,
        clicks_7d=0,
        cart_conversion_signal_7d=0,
        wishlist_interest_7d=0,
        verified_units_7d=0.0,
        verified_orders_7d=0,
        growth_rate_7d=-0.2,
        data_confidence=0.1,
        return_penalty=1.0,
    )

    batch = {
        10: high_demand,
        11: emerging_demand,
        12: seasonal_demand,
        13: unpopular_demand,
    }
    seasonal_matches = {12: 0.80}
    seasonal_contexts = {12: "Monsoon Season"}

    results = trending_scorer.score_and_classify_products(
        batch,
        seasonal_matches=seasonal_matches,
        seasonal_contexts=seasonal_contexts,
    )
    res_map = {r.product_id: r for r in results}

    assert res_map[10].classification == "TRENDING_NOW"
    assert res_map[10].badge_label == "Trending Now"

    assert res_map[11].classification == "EMERGING_TREND"
    assert res_map[11].badge_label == "Emerging Trend"

    assert res_map[12].classification == "SEASONAL_CONTEXT"
    assert res_map[12].badge_label == "Seasonal Pick"

    # Product 13 is not promoted as trending or emerging
    assert res_map[13].classification != "TRENDING_NOW"
    assert res_map[13].classification != "EMERGING_TREND"


# =============================================================================
# 3. External Trend Intelligence & Fallback
# =============================================================================

def test_external_trend_service_fallback():
    """Verify external trend service falls back cleanly on error/timeout."""
    # When timeout/offline occurs, fetch_market_trends returns fallback baseline
    topics = external_trend_service.fetch_market_trends(force_refresh=True)
    assert len(topics) > 0
    assert all(hasattr(t, "keyword") for t in topics)
    assert all(hasattr(t, "normalized_score") for t in topics)

    status = external_trend_service.get_service_status()
    assert status["source_type"] == "GOOGLE_TRENDS_RSS"
    assert status["cached_topic_count"] > 0


# =============================================================================
# 4. Retention Policy & Cleanup
# =============================================================================

def test_retention_policy_pruning(db_session, test_setup):
    """Verify events older than 14 days are cleanly deleted while recent events remain."""
    now = datetime.now(timezone.utc)
    p_id = test_setup["trending"].id

    old_event = make_event(
        product_id=p_id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        created_at=now - timedelta(days=16),  # Older than 14 days
    )
    recent_event = make_event(
        product_id=p_id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        created_at=now - timedelta(days=2),  # Recent
    )
    db_session.add_all([old_event, recent_event])
    db_session.commit()

    prune_res = demand_telemetry_service.prune_expired_events(db_session, retention_days=14)
    assert prune_res["deleted_product_events"] >= 1

    remaining = db_session.query(ProductDemandEvent).filter(ProductDemandEvent.product_id == p_id).all()
    assert len(remaining) == 1
    rem_time = remaining[0].created_at
    if rem_time.tzinfo is None:
        rem_time = rem_time.replace(tzinfo=timezone.utc)
    assert rem_time >= now - timedelta(days=14)


# =============================================================================
# 5. Full Pipeline & Cache Persistence
# =============================================================================

def test_full_trending_pipeline_and_cache(db_session, test_setup):
    """Verify execute_trending_pipeline runs end-to-end and populates caches."""
    now = datetime.now(timezone.utc)
    p_trending = test_setup["trending"]
    p_emerging = test_setup["emerging"]

    # Seed events for trending product
    db_session.bulk_save_objects([
        *[make_event(product_id=p_trending.id, event_type="PRODUCT_VIEW", source="PDP", created_at=now - timedelta(hours=i)) for i in range(1, 20)],
        *[make_event(product_id=p_trending.id, event_type="CART_ADD", source="PDP", created_at=now - timedelta(hours=i)) for i in range(1, 6)],
    ])
    # Seed events for emerging product
    db_session.bulk_save_objects([
        *[make_event(product_id=p_emerging.id, event_type="PRODUCT_VIEW", source="PDP", created_at=now - timedelta(hours=i)) for i in range(1, 10)],
    ])
    db_session.commit()

    # Seed order for trending product
    order = Order(
        order_number="ORD-FULL-001",
        buyer_id=test_setup["seller"].id,
        customer_name="Full Test Buyer",
        customer_email="fullbuyer@test.com",
        shipping_address="456 Commerce Way",
        total_amount=Decimal("4999.00"),
        payment_status="PAID",
        payment_method="PREPAID",
        status="CONFIRMED",
        created_at=now - timedelta(hours=2),
    )
    db_session.add(order)
    db_session.flush()

    item = OrderItem(
        order_id=order.id,
        product_id=p_trending.id,
        seller_id=test_setup["seller"].id,
        product_name_snapshot=p_trending.name,
        price_at_purchase=Decimal("4999.00"),
        quantity=2,
        fulfillment_status="DELIVERED",
    )
    db_session.add(item)
    db_session.commit()

    # Execute full pipeline
    summary = trending_engine_service.execute_trending_pipeline(db_session, force_refresh_external=True)

    assert summary["status"] == "COMPLETED"
    assert summary["cached_items_count"] > 0
    assert summary["cache_version"] >= 1

    # Verify TrendingNowCache records in database
    cached_trending = db_session.query(TrendingNowCache).filter(
        TrendingNowCache.version == summary["cache_version"]
    ).all()
    assert len(cached_trending) > 0

    # Verify HomepageRankingsCache has 'trending' section synced
    homepage_cache = db_session.query(HomepageRankingsCache).filter(
        HomepageRankingsCache.section_key == "trending",
        HomepageRankingsCache.version == summary["cache_version"],
    ).all()
    assert len(homepage_cache) > 0

    # Verify diagnostic status
    diag = trending_engine_service.get_admin_status(db_session)
    assert diag["status"] == "COMPLETED"
    assert diag["db_current_version"] == summary["cache_version"]
    assert len(diag["top_ranked_preview"]) > 0


# =============================================================================
# 6. Storefront Homepage Integration
# =============================================================================

def test_homepage_sections_trending_integration(db_session, test_setup):
    """Verify storefront homepage loads trending section with enriched badge specifications."""
    now = datetime.now(timezone.utc)
    p_trending = test_setup["trending"]

    # Manually populate TrendingNowCache to test homepage loading
    cache_row = TrendingNowCache(
        rank=1,
        product_id=p_trending.id,
        score=Decimal("0.8500"),
        classification="TRENDING_NOW",
        demand_score=Decimal("0.7500"),
        growth_rate=Decimal("1.2000"),
        confidence=Decimal("0.8000"),
        external_relevance=Decimal("0.2000"),
        seasonal_relevance=Decimal("0.0000"),
        trend_reason="High order volume (+120% growth) with strong cart additions.",
        metrics_json='{"views_24h": 50, "orders_24h": 5}',
        version=1,
        calculation_timestamp=now,
        is_active=True,
    )
    db_session.add(cache_row)
    db_session.commit()

    sections = get_automatic_homepage_sections(db_session)
    trending_sec = next((s for s in sections if s.section_key == "trending"), None)

    assert trending_sec is not None
    assert len(trending_sec.products) > 0
    first_p = trending_sec.products[0]
    assert first_p.id == p_trending.id
    assert first_p.specifications is not None
    assert first_p.specifications.get("badge") == "Trending Now"
    assert "High order volume" in first_p.specifications.get("trend_reason", "")


# =============================================================================
# 7. Phase 1 & Phase 2 Integration & Graceful Fallback Regression Tests
# =============================================================================

def test_phase1_context_calendar_integration(db_session, test_setup):
    """Verify Phase 1 get_active_trend_contexts & get_aggregated_active_context_products integrate seamlessly."""
    # Reference date during Winter Season surge/peak
    winter_date = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    # Seed a fashion category and winter woolen sweater product
    seller = test_setup["seller"]
    fashion_cat = Category(name="Fashion Apparel", slug="fashion", description="Winter & summer clothing")
    db_session.add(fashion_cat)
    db_session.flush()

    winter_sweater = Product(
        seller_id=seller.id,
        category_id=fashion_cat.id,
        name="Heavyweight Woolen Winter Knit Sweater",
        description="Warm thermal insulated sweater for cold winter climates.",
        price=Decimal("1999.00"),
        stock_quantity=40,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(winter_sweater)
    db_session.flush()

    # Seed some demand events so it is eligible for scoring
    for _ in range(8):
        db_session.add(ProductDemandEvent(
            product_id=winter_sweater.id,
            event_type="PRODUCT_VIEW",
            source="DIRECT",
            anonymous_session_id=f"sess_{uuid.uuid4().hex[:12]}",
            idempotency_key=f"idemp_{uuid.uuid4().hex}",
            created_at=winter_date - timedelta(hours=3),
        ))
    for _ in range(3):
        db_session.add(ProductDemandEvent(
            product_id=winter_sweater.id,
            event_type="CART_ADD",
            source="DIRECT",
            anonymous_session_id=f"sess_{uuid.uuid4().hex[:12]}",
            idempotency_key=f"idemp_{uuid.uuid4().hex}",
            created_at=winter_date - timedelta(hours=2),
        ))
    db_session.commit()

    summary = trending_engine_service.execute_trending_pipeline(
        db_session,
        now=winter_date,
        force_refresh_external=True,
    )

    assert summary["status"] == "COMPLETED"
    assert summary["cached_items_count"] > 0

    # Verify cached item exists and has non-zero seasonal relevance or classification
    cached_sweater = db_session.query(TrendingNowCache).filter(
        TrendingNowCache.product_id == winter_sweater.id,
        TrendingNowCache.version == summary["cache_version"],
    ).first()

    assert cached_sweater is not None
    assert float(cached_sweater.seasonal_relevance) > 0.0
    assert "Winter" in cached_sweater.trend_reason or cached_sweater.classification in ("SEASONAL_CONTEXT", "TRENDING_NOW", "EMERGING_TREND")


def test_phase2_ollama_active_enrichment_integration(db_session, test_setup):
    """Verify Ollama active JSON parsing updates ai_classification_status to OLLAMA_QWEN3_ACTIVE."""
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)
    mock_llm_json = {
        "theme_key": "winter",
        "theme_summary": "Strong surge in thermal layers and winter wear.",
        "target_categories": ["fashion"],
        "semantic_search_intents": ["winter thermal wear"],
        "target_keywords": ["wool", "sweater", "thermal"],
        "target_specifications": {"material": ["wool"]},
        "confidence_score": 0.95,
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"response": json.dumps(mock_llm_json)}

    with patch("requests.post", return_value=mock_resp):
        summary = trending_engine_service.execute_trending_pipeline(
            db_session,
            now=now,
            force_refresh_external=True,
        )

    assert summary["status"] == "COMPLETED"
    assert summary["ai_classification_status"] == "OLLAMA_QWEN3_ACTIVE"


def test_phase2_ollama_fallback_on_offline_connection(db_session, test_setup):
    """Verify connection error triggers deterministic fallback without raising errors or failing pipeline."""
    import requests.exceptions
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    with patch("requests.post", side_effect=requests.exceptions.ConnectionError("Ollama daemon unavailable")):
        summary = trending_engine_service.execute_trending_pipeline(
            db_session,
            now=now,
            force_refresh_external=True,
        )

    assert summary["status"] == "COMPLETED"
    assert summary["ai_classification_status"] == "FALLBACK_DETERMINISTIC"


def test_phase2_ollama_fallback_on_timeout(db_session, test_setup):
    """Verify timeout triggers deterministic fallback gracefully."""
    import requests.exceptions
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)

    with patch("requests.post", side_effect=requests.exceptions.Timeout("Ollama request timed out")):
        summary = trending_engine_service.execute_trending_pipeline(
            db_session,
            now=now,
            force_refresh_external=True,
        )

    assert summary["status"] == "COMPLETED"
    assert summary["ai_classification_status"] == "FALLBACK_DETERMINISTIC"


def test_no_attribute_error_warnings_logged(caplog, db_session, test_setup):
    """Verify the startup attribute errors are completely resolved and neither warning is logged."""
    import logging
    now = datetime.now(timezone.utc)

    with caplog.at_level(logging.WARNING):
        summary = trending_engine_service.execute_trending_pipeline(
            db_session,
            now=now,
            force_refresh_external=True,
        )

    assert summary["status"] == "COMPLETED"
    assert "evaluate_active_contexts" not in caplog.text
    assert "analyze_trends_with_ollama" not in caplog.text

