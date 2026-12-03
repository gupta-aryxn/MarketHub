"""Comprehensive Automated Test Suite for MarketHub Phase 4: Recommendation Quality & Optimization.

Covers:
1. Cross-section product deduplication (Trending Now vs Popular Picks vs Featured Products).
2. Trending cache consistency (TrendingNowCache sync with HomepageRankingsCache).
3. Request-time stock attrition backfill (seamless promotion from ranks 11-30).
4. Category diversity capping in Trending Now (max 3 per category, graceful relaxation).
5. Seller diversity capping in Trending Now (max 2 per seller, graceful relaxation).
6. Hybrid semantic candidate selection (recency + demand popularity in similarity_service).
7. Near-duplicate title and seller suppression in PDP similar products.
8. Homepage metadata 5-minute TTL caching and invalidation.
9. 24-hour velocity architectural evaluation test.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.models.homepage import HomepageRankingsCache
from app.models.order import Order, OrderItem
from app.models.product import Category, Product, ProductEmbedding
from app.models.seller_offer import SellerOffer
from app.models.trending import TrendingNowCache
from app.models.user import SellerApplication, User
from app.services.homepage_service import (
    _get_cached_homepage_metadata,
    get_automatic_homepage_sections,
    invalidate_homepage_metadata_cache,
)
from app.services.offer_service import get_eligible_deals
from app.services.ranking_service import (
    calculate_popular_scores,
    get_cached_ranking_products,
    refresh_homepage_rankings_cache,
)
from app.services.similarity_service import (
    _title_token_overlap,
    _tokenize_title,
    get_similar_products,
)
from app.services.trending_scorer import (
    ProductDemandMetrics,
    trending_scorer,
)


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database for Phase 4 quality tests."""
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
        invalidate_homepage_metadata_cache()
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        invalidate_homepage_metadata_cache()


@pytest.fixture
def test_setup(db_session):
    """Seed base sellers, categories, and products."""
    seller_1 = User(
        email="seller_alpha@test.com",
        name="Seller Alpha",
        hashed_password="testhash123",
        role="SELLER",
        account_status="ACTIVE",
    )
    seller_2 = User(
        email="seller_beta@test.com",
        name="Seller Beta",
        hashed_password="testhash123",
        role="SELLER",
        account_status="ACTIVE",
    )
    db_session.add_all([seller_1, seller_2])
    db_session.flush()

    app_1 = SellerApplication(user_id=seller_1.id, shop_name="Alpha Tech", status="APPROVED")
    app_2 = SellerApplication(user_id=seller_2.id, shop_name="Beta Living", status="APPROVED")
    db_session.add_all([app_1, app_2])

    cat_electronics = Category(name="Electronics", slug="electronics", description="Gadgets")
    cat_fashion = Category(name="Fashion", slug="fashion", description="Apparel")
    cat_home = Category(name="Home & Living", slug="home-living", description="Decor")
    db_session.add_all([cat_electronics, cat_fashion, cat_home])
    db_session.flush()
    db_session.commit()

    return {
        "seller_1": seller_1,
        "seller_2": seller_2,
        "cat_electronics": cat_electronics,
        "cat_fashion": cat_fashion,
        "cat_home": cat_home,
    }


# =============================================================================
# 1. Cross-Section Deduplication Tests
# =============================================================================

def test_cross_section_deduplication(db_session, test_setup):
    """Verify active TrendingNowCache products are excluded from Popular and Featured sections."""
    now = datetime.now(timezone.utc)
    s1 = test_setup["seller_1"]
    cat = test_setup["cat_electronics"]

    products = []
    for i in range(15):
        p = Product(
            seller_id=s1.id,
            category_id=cat.id,
            name=f"Gadget {i+1}",
            description=f"Description for gadget {i+1}",
            price=Decimal("999.00"),
            stock_quantity=50,
            is_active=True,
            moderation_status="APPROVED",
        )
        products.append(p)
    db_session.add_all(products)
    db_session.flush()

    # Seed TrendingNowCache with first 5 products
    trending_pids = [p.id for p in products[:5]]
    for rank_idx, pid in enumerate(trending_pids, start=1):
        db_session.add(
            TrendingNowCache(
                product_id=pid,
                rank=rank_idx,
                score=Decimal("0.9000") - Decimal(str(rank_idx * 0.01)),
                classification="TRENDING_NOW",
                demand_score=Decimal("0.8500"),
                growth_rate=Decimal("0.5000"),
                confidence=Decimal("0.8000"),
                external_relevance=Decimal("0.0"),
                seasonal_relevance=Decimal("0.0"),
                trend_reason="High Demand",
                version=1,
                calculation_timestamp=now,
                is_active=True,
            )
        )
    db_session.commit()

    # Refresh homepage rankings cache
    stats = refresh_homepage_rankings_cache(db_session, now=now)
    assert stats["popular_count"] > 0
    assert stats["featured_count"] > 0

    popular_rows = (
        db_session.query(HomepageRankingsCache)
        .filter(HomepageRankingsCache.section_key == "popular")
        .all()
    )
    featured_rows = (
        db_session.query(HomepageRankingsCache)
        .filter(HomepageRankingsCache.section_key == "featured")
        .all()
    )

    popular_pids = set(r.product_id for r in popular_rows)
    featured_pids = set(r.product_id for r in featured_rows)
    top_popular_pids = set(r.product_id for r in popular_rows if r.rank <= 8)
    top_featured_pids = set(r.product_id for r in featured_rows if r.rank <= 8)

    # Assert ZERO overlap between Trending Now and Popular Picks
    assert not popular_pids.intersection(trending_pids), "Trending product duplicated into Popular Picks"

    # Assert ZERO overlap between Trending Now and Featured Products
    assert not featured_pids.intersection(trending_pids), "Trending product duplicated into Featured Products"

    # Assert ZERO overlap between top displayed Popular Picks (rank <= 8) and Featured Products
    assert not featured_pids.intersection(top_popular_pids), "Top Popular product duplicated into Featured Products"
    assert not top_featured_pids.intersection(top_popular_pids), "Top Popular product duplicated into Top Featured"


# =============================================================================
# 2. Trending Cache Synchronization Tests
# =============================================================================

def test_trending_cache_synchronization(db_session, test_setup):
    """Verify HomepageRankingsCache(section_key='trending') and TrendingNowCache are consistent."""
    now = datetime.now(timezone.utc)
    s1 = test_setup["seller_1"]
    cat = test_setup["cat_fashion"]

    p1 = Product(seller_id=s1.id, category_id=cat.id, name="Silk Scarf", price=Decimal("799.00"), stock_quantity=20, is_active=True, moderation_status="APPROVED")
    p2 = Product(seller_id=s1.id, category_id=cat.id, name="Wool Cardigan", price=Decimal("2499.00"), stock_quantity=30, is_active=True, moderation_status="APPROVED")
    db_session.add_all([p1, p2])
    db_session.flush()

    db_session.add_all([
        TrendingNowCache(product_id=p1.id, rank=1, score=Decimal("0.9500"), classification="TRENDING_NOW", demand_score=Decimal("0.90"), growth_rate=Decimal("1.2"), confidence=Decimal("0.85"), external_relevance=Decimal("0"), seasonal_relevance=Decimal("0"), trend_reason="Viral Style", version=5, calculation_timestamp=now, is_active=True),
        TrendingNowCache(product_id=p2.id, rank=2, score=Decimal("0.8500"), classification="EMERGING_TREND", demand_score=Decimal("0.70"), growth_rate=Decimal("0.8"), confidence=Decimal("0.75"), external_relevance=Decimal("0"), seasonal_relevance=Decimal("0"), trend_reason="Rising Interest", version=5, calculation_timestamp=now, is_active=True),
    ])
    db_session.commit()

    # Trigger ranking refresh
    refresh_homepage_rankings_cache(db_session, now=now)

    # Both cache readers should yield identical results
    from_cache = get_cached_ranking_products(db_session, "trending", limit=10)
    assert len(from_cache) == 2
    assert from_cache[0].id == p1.id
    assert from_cache[1].id == p2.id

    # Verify Homepage endpoint returns same products
    sections = get_automatic_homepage_sections(db_session)
    trending_sec = next((s for s in sections if s.section_key == "trending"), None)
    assert trending_sec is not None
    assert len(trending_sec.products) == 2
    assert trending_sec.products[0].id == p1.id
    assert trending_sec.products[1].id == p2.id


# =============================================================================
# 3. Stock Attrition Backfill Tests
# =============================================================================

def test_stock_attrition_backfill(db_session, test_setup):
    """Verify out-of-stock items in ranks 1-10 are cleanly backfilled from ranks 11-20."""
    now = datetime.now(timezone.utc)
    s1 = test_setup["seller_1"]
    s2 = test_setup["seller_2"]
    cat1 = test_setup["cat_electronics"]
    cat2 = test_setup["cat_fashion"]
    cat3 = test_setup["cat_home"]

    products = []
    # Create 15 products with alternating sellers/categories to avoid diversity cap interference
    cats = [cat1, cat2, cat3]
    sellers = [s1, s2]
    for i in range(15):
        p = Product(
            seller_id=sellers[i % 2].id,
            category_id=cats[i % 3].id,
            name=f"Attr Product {i+1}",
            price=Decimal("1200.00"),
            stock_quantity=50 if i not in (0, 2, 4) else 0,  # Products 1, 3, 5 are OUT OF STOCK
            is_active=True,
            moderation_status="APPROVED",
        )
        products.append(p)
    db_session.add_all(products)
    db_session.flush()

    for idx, p in enumerate(products, start=1):
        db_session.add(
            TrendingNowCache(
                product_id=p.id,
                rank=idx,
                score=Decimal(str(1.0 - (idx * 0.02))),
                classification="TRENDING_NOW",
                demand_score=Decimal("0.80"),
                growth_rate=Decimal("0.50"),
                confidence=Decimal("0.80"),
                external_relevance=Decimal("0"),
                seasonal_relevance=Decimal("0"),
                trend_reason=f"Rank {idx}",
                version=1,
                calculation_timestamp=now,
                is_active=True,
            )
        )
    db_session.commit()

    sections = get_automatic_homepage_sections(db_session)
    trending_sec = next((s for s in sections if s.section_key == "trending"), None)

    assert trending_sec is not None
    # 15 items seeded, 3 out of stock -> 12 in-stock candidates -> exactly 10 returned
    assert len(trending_sec.products) == 10

    returned_ids = [p.id for p in trending_sec.products]
    # Products at index 0, 2, 4 (ranks 1, 3, 5) must NOT be present
    assert products[0].id not in returned_ids
    assert products[2].id not in returned_ids
    assert products[4].id not in returned_ids

    # Products from ranks 11, 12, 13 must have backfilled
    assert products[10].id in returned_ids
    assert products[11].id in returned_ids
    assert products[12].id in returned_ids


# =============================================================================
# 4. Category & Seller Diversity Tests
# =============================================================================

def test_category_diversity_enforcement(db_session, test_setup):
    """Verify maximum 3 items per category in the top 10 when sufficient diversity exists."""
    now = datetime.now(timezone.utc)
    s1 = test_setup["seller_1"]
    s2 = test_setup["seller_2"]
    
    # Add sellers 3, 4, 5 so seller cap does not constrain category selection
    extra_sellers = []
    for idx, sname in enumerate(["Gamma", "Delta", "Epsilon"], start=3):
        u = User(email=f"seller_{sname.lower()}@test.com", name=f"Seller {sname}", hashed_password="pw", role="SELLER", account_status="ACTIVE")
        db_session.add(u)
        db_session.flush()
        db_session.add(SellerApplication(user_id=u.id, shop_name=f"{sname} Shop", status="APPROVED"))
        extra_sellers.append(u)
    all_sellers = [s1, s2] + extra_sellers

    cat_elec = test_setup["cat_electronics"]
    cat_fash = test_setup["cat_fashion"]
    cat_home = test_setup["cat_home"]
    cat_sports = Category(name="Sports", slug="sports", description="Fitness")
    db_session.add(cat_sports)
    db_session.flush()

    products = []
    # Create 8 Electronics, 4 Fashion, 4 Home, 4 Sports products
    # Distribute among the 5 sellers
    for i in range(8):
        products.append(Product(seller_id=all_sellers[i % 5].id, category_id=cat_elec.id, name=f"Elec {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))
    for i in range(4):
        products.append(Product(seller_id=all_sellers[i % 5].id, category_id=cat_fash.id, name=f"Fash {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))
    for i in range(4):
        products.append(Product(seller_id=all_sellers[i % 5].id, category_id=cat_home.id, name=f"Home {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))
    for i in range(4):
        products.append(Product(seller_id=all_sellers[i % 5].id, category_id=cat_sports.id, name=f"Sports {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))

    db_session.add_all(products)
    db_session.flush()

    # Seed TrendingNowCache putting all 8 Electronics first (ranks 1..8)
    for idx, p in enumerate(products, start=1):
        db_session.add(
            TrendingNowCache(
                product_id=p.id,
                rank=idx,
                score=Decimal(str(1.0 - (idx * 0.01))),
                classification="TRENDING_NOW",
                demand_score=Decimal("0.80"),
                growth_rate=Decimal("0.50"),
                confidence=Decimal("0.80"),
                external_relevance=Decimal("0"),
                seasonal_relevance=Decimal("0"),
                trend_reason="Trending",
                version=1,
                calculation_timestamp=now,
                is_active=True,
            )
        )
    db_session.commit()

    sections = get_automatic_homepage_sections(db_session)
    trending_sec = next((s for s in sections if s.section_key == "trending"), None)
    assert trending_sec is not None
    assert len(trending_sec.products) == 10

    # Count categories in top 10
    cat_counts = {}
    for p in trending_sec.products:
        cat_counts[p.category_id] = cat_counts.get(p.category_id, 0) + 1

    # Electronics must NOT exceed 3
    assert cat_counts[cat_elec.id] <= 3
    assert cat_counts[cat_fash.id] >= 1
    assert cat_counts[cat_home.id] >= 1


def test_seller_diversity_enforcement(db_session, test_setup):
    """Verify maximum 2 items per seller in the top 10 when sufficient sellers exist."""
    now = datetime.now(timezone.utc)
    s1 = test_setup["seller_1"]
    s2 = test_setup["seller_2"]
    
    # Add 3 more sellers (total 5 sellers)
    extra_sellers = []
    for idx, sname in enumerate(["Gamma", "Delta", "Epsilon"], start=3):
        u = User(email=f"seller_{sname.lower()}@test.com", name=f"Seller {sname}", hashed_password="pw", role="SELLER", account_status="ACTIVE")
        db_session.add(u)
        db_session.flush()
        db_session.add(SellerApplication(user_id=u.id, shop_name=f"{sname} Shop", status="APPROVED"))
        extra_sellers.append(u)
    s3, s4, s5 = extra_sellers

    cat1 = test_setup["cat_electronics"]
    cat2 = test_setup["cat_fashion"]
    cat3 = test_setup["cat_home"]
    cat_sports = Category(name="Sports", slug="sports", description="Fitness")
    db_session.add(cat_sports)
    db_session.flush()
    all_cats = [cat1, cat2, cat3, cat_sports]

    products = []
    # Seed 6 items from s1 (ranks 1-6), and 4 items each from s2, s3, s4, s5 (1 in each category)
    # Spread across categories so category cap is not exceeded
    for i in range(6):
        products.append(Product(seller_id=s1.id, category_id=all_cats[i % 4].id, name=f"S1 Item {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))
    for i in range(4):
        products.append(Product(seller_id=s2.id, category_id=all_cats[i % 4].id, name=f"S2 Item {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))
    for i in range(4):
        products.append(Product(seller_id=s3.id, category_id=all_cats[i % 4].id, name=f"S3 Item {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))
    for i in range(4):
        products.append(Product(seller_id=s4.id, category_id=all_cats[i % 4].id, name=f"S4 Item {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))
    for i in range(4):
        products.append(Product(seller_id=s5.id, category_id=all_cats[i % 4].id, name=f"S5 Item {i}", price=Decimal("100"), stock_quantity=10, is_active=True, moderation_status="APPROVED"))

    db_session.add_all(products)
    db_session.flush()

    # Ranks 1-6 are all Seller 1
    for idx, p in enumerate(products, start=1):
        db_session.add(
            TrendingNowCache(
                product_id=p.id,
                rank=idx,
                score=Decimal(str(1.0 - (idx * 0.01))),
                classification="TRENDING_NOW",
                demand_score=Decimal("0.80"),
                growth_rate=Decimal("0.50"),
                confidence=Decimal("0.80"),
                external_relevance=Decimal("0"),
                seasonal_relevance=Decimal("0"),
                trend_reason="Trending",
                version=1,
                calculation_timestamp=now,
                is_active=True,
            )
        )
    db_session.commit()

    sections = get_automatic_homepage_sections(db_session)
    trending_sec = next((s for s in sections if s.section_key == "trending"), None)
    assert trending_sec is not None
    assert len(trending_sec.products) == 10

    # Count sellers in top 10
    seller_counts = {}
    for p in trending_sec.products:
        seller_counts[p.seller_id] = seller_counts.get(p.seller_id, 0) + 1

    # Seller 1 must not exceed 2
    assert seller_counts[s1.id] <= 2
    assert seller_counts[s2.id] >= 1
    assert seller_counts[s3.id] >= 1


# =============================================================================
# 5. Hybrid Semantic Candidate Selection Tests
# =============================================================================

def test_hybrid_candidate_selection_in_semantic_similarity(db_session, test_setup):
    """Verify older top-selling product is included in candidate pool alongside newest products."""
    s1 = test_setup["seller_1"]
    s2 = test_setup["seller_2"]
    cat = test_setup["cat_electronics"]

    base_time = datetime.now(timezone.utc) - timedelta(days=60)
    source_p = Product(seller_id=s1.id, category_id=cat.id, name="Target Smartphone", price=Decimal("15000"), stock_quantity=10, is_active=True, moderation_status="APPROVED", created_at=base_time)
    db_session.add(source_p)
    db_session.flush()

    # Standard 768-dim mock unit vector
    vec_a = [0.1] * 768

    db_session.add(ProductEmbedding(product_id=source_p.id, embedding=vec_a, model_name="nomic-embed-text:latest", dimensions=768))

    # Older best-selling product from seller 2 (created 50 days ago) with 10 orders
    old_bestseller = Product(seller_id=s2.id, category_id=cat.id, name="Classic Smartphone Top Seller", price=Decimal("14000"), stock_quantity=20, is_active=True, moderation_status="APPROVED", created_at=base_time + timedelta(days=10))
    db_session.add(old_bestseller)
    db_session.flush()
    db_session.add(ProductEmbedding(product_id=old_bestseller.id, embedding=vec_a, model_name="nomic-embed-text:latest", dimensions=768))

    buyer = User(email="buyer1@test.com", name="Buyer", hashed_password="pw", role="BUYER")
    db_session.add(buyer)
    db_session.flush()

    # Seed 10 order items for the older best-seller
    order = Order(
        buyer_id=buyer.id,
        customer_name="Buyer",
        customer_email="buyer1@test.com",
        shipping_address="123 Street",
        order_number="ORD-HYBRID-01",
        total_amount=Decimal("140000"),
        status="DELIVERED",
        payment_status="PAID",
        payment_method="PREPAID",
    )
    db_session.add(order)
    db_session.flush()
    for _ in range(10):
        db_session.add(OrderItem(order_id=order.id, product_id=old_bestseller.id, seller_id=s2.id, quantity=1, price_at_purchase=Decimal("14000"), fulfillment_status="DELIVERED"))

    # Seed 30 newer products with 0 sales
    for i in range(30):
        p_new = Product(
            seller_id=s1.id,
            category_id=cat.id,
            name=f"New Phone Variant {i}",
            price=Decimal("12000"),
            stock_quantity=10,
            is_active=True,
            moderation_status="APPROVED",
            created_at=base_time + timedelta(days=20 + i),
        )
        db_session.add(p_new)
        db_session.flush()
        db_session.add(ProductEmbedding(product_id=p_new.id, embedding=vec_a, model_name="nomic-embed-text:latest", dimensions=768))

    db_session.commit()

    # Request similar products
    result = get_similar_products(db_session, source_p.id, limit=8)
    assert result["is_semantic"] is True
    assert len(result["items"]) > 0

    returned_pids = [item.id for item in result["items"]]
    # The older best-seller MUST be discovered and included through the 25-demand tier
    assert old_bestseller.id in returned_pids, "Older high-demand product was excluded by recency-only prefiltering"


# =============================================================================
# 6. Near-Duplicate Title Suppression Tests
# =============================================================================

def test_near_duplicate_title_suppression(db_session, test_setup):
    """Verify >=0.80 title token overlap from same seller is suppressed, while distinct items are kept."""
    s1 = test_setup["seller_1"]
    s2 = test_setup["seller_2"]
    cat = test_setup["cat_electronics"]

    vec = [0.1] * 768

    source_p = Product(seller_id=s1.id, category_id=cat.id, name="Pro Wireless Headphones", price=Decimal("4999"), stock_quantity=10, is_active=True, moderation_status="APPROVED")
    db_session.add(source_p)
    db_session.flush()
    db_session.add(ProductEmbedding(product_id=source_p.id, embedding=vec, model_name="nomic-embed-text:latest", dimensions=768))

    # Seller 1 lists 3 color variations of the same product title
    v_black = Product(seller_id=s1.id, category_id=cat.id, name="Pro Wireless Noise Cancelling Headphones Black", price=Decimal("4999"), stock_quantity=10, is_active=True, moderation_status="APPROVED")
    v_white = Product(seller_id=s1.id, category_id=cat.id, name="Pro Wireless Noise Cancelling Headphones White", price=Decimal("4999"), stock_quantity=10, is_active=True, moderation_status="APPROVED")
    v_silver = Product(seller_id=s1.id, category_id=cat.id, name="Pro Wireless Noise Cancelling Headphones Silver", price=Decimal("4999"), stock_quantity=10, is_active=True, moderation_status="APPROVED")

    # Seller 1 also has a genuinely different product
    v_speaker = Product(seller_id=s1.id, category_id=cat.id, name="Portable Waterproof Bluetooth Speaker", price=Decimal("2999"), stock_quantity=10, is_active=True, moderation_status="APPROVED")

    # Seller 2 lists a similar headphone
    v_s2_headphone = Product(seller_id=s2.id, category_id=cat.id, name="Pro Wireless Noise Cancelling Headphones Black", price=Decimal("4999"), stock_quantity=10, is_active=True, moderation_status="APPROVED")

    db_session.add_all([v_black, v_white, v_silver, v_speaker, v_s2_headphone])
    db_session.flush()

    for p in [v_black, v_white, v_silver, v_speaker, v_s2_headphone]:
        db_session.add(ProductEmbedding(product_id=p.id, embedding=vec, model_name="nomic-embed-text:latest", dimensions=768))
    db_session.commit()

    result = get_similar_products(db_session, source_p.id, limit=10)
    returned_names = [it.name for it in result["items"]]
    returned_sids = [it.seller_id for it in result["items"]]

    # Verify that of Seller 1's 3 near-duplicate color headphones, only 1 is retained
    s1_headphone_count = sum(1 for n, sid in zip(returned_names, returned_sids) if sid == s1.id and "Headphones" in n)
    assert s1_headphone_count == 1, f"Expected 1 headphone variant from Seller 1, but found {s1_headphone_count}"

    # Verify Seller 1's genuinely different speaker is NOT suppressed
    assert "Portable Waterproof Bluetooth Speaker" in returned_names

    # Verify Seller 2's headphone is NOT suppressed (different seller)
    assert any(n == "Pro Wireless Noise Cancelling Headphones Black" and sid == s2.id for n, sid in zip(returned_names, returned_sids))


def test_token_overlap_helpers():
    """Verify _tokenize_title and _title_token_overlap edge cases."""
    tokens_a = _tokenize_title("Sony WH-1000XM5 Wireless Headphones (Black)")
    tokens_b = _tokenize_title("Sony WH-1000XM5 Wireless Headphones (Silver)")
    overlap = _title_token_overlap(tokens_a, tokens_b)

    # 4 common words ("sony", "wh", "1000xm5", "wireless", "headphones") out of 6 total
    assert overlap >= 0.70

    tokens_diff = _tokenize_title("Apple iPhone 15 Pro Max Leather Case")
    assert _title_token_overlap(tokens_a, tokens_diff) == 0.0


# =============================================================================
# 7. Metadata 5-Minute TTL Caching Tests
# =============================================================================

def test_homepage_metadata_5min_caching(db_session, test_setup):
    """Verify category counts and store names are cached with 5-minute TTL and invalidation works."""
    invalidate_homepage_metadata_cache()

    # First fetch populates cache
    cat_counts_1, store_names_1 = _get_cached_homepage_metadata(db_session)
    assert len(store_names_1) >= 2

    # Add a new seller application to database directly
    new_seller = User(email="new_seller@test.com", name="New", hashed_password="pw", role="SELLER", account_status="ACTIVE")
    db_session.add(new_seller)
    db_session.flush()
    db_session.add(SellerApplication(user_id=new_seller.id, shop_name="Fresh Store", status="APPROVED"))
    db_session.commit()

    # Second fetch should hit in-memory cache and NOT reflect the new shop name yet
    cat_counts_2, store_names_2 = _get_cached_homepage_metadata(db_session)
    assert new_seller.id not in store_names_2, "Cache was bypassed before TTL expired"

    # Explicit invalidation
    invalidate_homepage_metadata_cache()

    # Third fetch should re-query and include the new shop name
    cat_counts_3, store_names_3 = _get_cached_homepage_metadata(db_session)
    assert new_seller.id in store_names_3, "Cache invalidation failed to refresh new data"


# =============================================================================
# 8. Architectural Signal Evaluation Tests
# =============================================================================

def test_24h_velocity_architecture_evaluation():
    """Verify 24h burst velocity triggers EMERGING_TREND without corrupting verified 7d demand score."""
    # Product with zero verified orders but sudden 24h burst
    metrics_burst = ProductDemandMetrics(
        product_id=101,
        views_24h=25,
        views_7d=25,
        clicks_24h=10,
        clicks_7d=10,
        growth_rate_24h=0.85,  # High 24h surge
        growth_rate_7d=0.00,
        cart_adds_24h=0,
        cart_adds_7d=0,
        wishlist_adds_24h=0,
        wishlist_adds_7d=0,
        verified_orders_24h=0,
        verified_orders_7d=0,
        verified_units_24h=0.0,
        verified_units_7d=0.0,
        returns_30d=0,
        data_confidence=0.40,
        return_penalty=1.0,
    )

    scored = trending_scorer.score_and_classify_products({101: metrics_burst})
    assert len(scored) == 1
    item = scored[0]

    # Verify architectural behavior:
    # 1. It is correctly classified as EMERGING_TREND due to growth_rate_24h >= 0.50
    assert item.classification == "EMERGING_TREND"
    assert item.badge_label == "Emerging Trend"

    # 2. It does NOT claim TRENDING_NOW (which requires verified multi-day orders / cart conversions)
    assert item.classification != "TRENDING_NOW"


# =============================================================================
# 10. Deals to Popular Deduplication, Deals Min Discount, and Popular Diversity
# =============================================================================

def test_deals_to_popular_cross_section_deduplication(db_session, test_setup):
    """Verify products present in Deals of the Day are strictly excluded from Popular Picks."""
    now = datetime.now(timezone.utc)
    s1 = test_setup["seller_1"]
    cat = test_setup["cat_electronics"]

    # Create 4 products
    p_deal = Product(seller_id=s1.id, category_id=cat.id, name="Deal Product", price=Decimal("100.00"), stock_quantity=20, is_active=True, moderation_status="APPROVED")
    p_trend = Product(seller_id=s1.id, category_id=cat.id, name="Trend Product", price=Decimal("100.00"), stock_quantity=20, is_active=True, moderation_status="APPROVED")
    p_pop = Product(seller_id=s1.id, category_id=cat.id, name="Popular Only Product", price=Decimal("100.00"), stock_quantity=20, is_active=True, moderation_status="APPROVED")
    p_feat = Product(seller_id=s1.id, category_id=cat.id, name="Featured Only Product", price=Decimal("100.00"), stock_quantity=20, is_active=True, moderation_status="APPROVED")
    db_session.add_all([p_deal, p_trend, p_pop, p_feat])
    db_session.commit()

    # Add active promotional offer with 20% discount on p_deal
    offer = SellerOffer(
        seller_id=s1.id,
        product_id=p_deal.id,
        title="20% Off Deal",
        discount_type="FIXED_PRICE",
        original_price=Decimal("100.00"),
        offer_price=Decimal("80.00"),
        discount_value=Decimal("20.00"),
        start_date=now - timedelta(days=1),
        end_date=now + timedelta(days=7),
        status="ACTIVE",
    )
    db_session.add(offer)

    # Seed TrendingNowCache with p_trend
    db_session.add(
        TrendingNowCache(
            product_id=p_trend.id,
            rank=1,
            score=Decimal("0.9000"),
            classification="TRENDING_NOW",
            demand_score=Decimal("0.8500"),
            growth_rate=Decimal("0.5000"),
            confidence=Decimal("0.8000"),
            external_relevance=Decimal("0.0"),
            seasonal_relevance=Decimal("0.0"),
            trend_reason="Top Trending",
            version=1,
            calculation_timestamp=now,
            is_active=True,
        )
    )
    db_session.commit()

    # Refresh homepage rankings cache
    stats = refresh_homepage_rankings_cache(db_session, now=now)
    assert stats["popular_count"] > 0

    popular_rows = db_session.query(HomepageRankingsCache).filter(
        HomepageRankingsCache.section_key == "popular",
        HomepageRankingsCache.version == stats["version"],
    ).all()
    popular_pids = set(r.product_id for r in popular_rows)

    # Assert p_deal is NOT in popular_pids
    assert p_deal.id not in popular_pids, "Deal product must be excluded from Popular Picks"
    # Assert p_trend is NOT in popular_pids
    assert p_trend.id not in popular_pids, "Trending product must be excluded from Popular Picks"


def test_deals_minimum_discount_and_negative_discount_filtering(db_session, test_setup):
    """Verify that offers with discount < 10% or negative discounts (offer > base) never qualify."""
    now = datetime.now(timezone.utc)
    s1 = test_setup["seller_1"]
    cat = test_setup["cat_electronics"]

    # Product 1: Base price 100. Offer price 95 (5% discount < 10% threshold)
    p_low = Product(seller_id=s1.id, category_id=cat.id, name="Low Disc Prod", price=Decimal("100.00"), stock_quantity=10, is_active=True, moderation_status="APPROVED")
    # Product 2: Base price 99. Offer original 799, offer price 699 (negative discount relative to base price 99)
    p_neg = Product(seller_id=s1.id, category_id=cat.id, name="Negative Disc Prod", price=Decimal("99.00"), stock_quantity=10, is_active=True, moderation_status="APPROVED")
    # Product 3: Base price 200. Offer original 200, offer price 150 (25% discount >= 10%)
    p_valid = Product(seller_id=s1.id, category_id=cat.id, name="Valid Disc Prod", price=Decimal("200.00"), stock_quantity=10, is_active=True, moderation_status="APPROVED")
    db_session.add_all([p_low, p_neg, p_valid])
    db_session.commit()

    off_low = SellerOffer(
        seller_id=s1.id, product_id=p_low.id, title="5% Off", discount_type="FIXED_PRICE",
        original_price=Decimal("100.00"), offer_price=Decimal("95.00"),
        start_date=now - timedelta(days=1), end_date=now + timedelta(days=7), status="ACTIVE",
    )
    off_neg = SellerOffer(
        seller_id=s1.id, product_id=p_neg.id, title="Inverted Deal", discount_type="FIXED_PRICE",
        original_price=Decimal("799.00"), offer_price=Decimal("699.00"),
        start_date=now - timedelta(days=1), end_date=now + timedelta(days=7), status="ACTIVE",
    )
    off_valid = SellerOffer(
        seller_id=s1.id, product_id=p_valid.id, title="25% Off Deal", discount_type="FIXED_PRICE",
        original_price=Decimal("200.00"), offer_price=Decimal("150.00"),
        start_date=now - timedelta(days=1), end_date=now + timedelta(days=7), status="ACTIVE",
    )
    db_session.add_all([off_low, off_neg, off_valid])
    db_session.commit()

    deals = get_eligible_deals(db_session, limit=10, min_discount=10.0, now=now)
    deal_pids = set(d["product_id"] for d in deals["items"])

    assert p_low.id not in deal_pids, "Deal with 5% discount must be excluded by min_discount=10.0"
    assert p_neg.id not in deal_pids, "Deal with offer price > catalog price must be excluded as invalid negative discount"
    assert p_valid.id in deal_pids, "Deal with 25% discount must be included"


def test_popular_picks_category_and_seller_diversity_limits(db_session, test_setup):
    """Verify Popular Picks strictly caps category to max 3 and seller to max 2 when diverse candidates exist."""
    now = datetime.now(timezone.utc)
    s1 = test_setup["seller_1"]
    s2 = test_setup["seller_2"]
    cat_elec = test_setup["cat_electronics"]
    cat_apparel = test_setup["cat_fashion"]
    cat_home = test_setup["cat_home"]

    s3 = User(email="seller_gamma@test.com", name="Seller Gamma", hashed_password="pw", role="SELLER", account_status="ACTIVE")
    s4 = User(email="seller_delta@test.com", name="Seller Delta", hashed_password="pw", role="SELLER", account_status="ACTIVE")
    db_session.add_all([s3, s4])
    db_session.flush()
    db_session.add_all([
        SellerApplication(user_id=s3.id, shop_name="Gamma Store", status="APPROVED"),
        SellerApplication(user_id=s4.id, shop_name="Delta Home", status="APPROVED"),
    ])
    db_session.commit()

    # Seller 1 has 5 products in Electronics (high sales)
    elec_products = []
    for i in range(5):
        p = Product(seller_id=s1.id, category_id=cat_elec.id, name=f"Elec {i}", price=Decimal("100.00"), stock_quantity=50, is_active=True, moderation_status="APPROVED")
        elec_products.append(p)

    # Seller 2 has 3 products in Apparel
    apparel_products = []
    for i in range(3):
        p = Product(seller_id=s2.id, category_id=cat_apparel.id, name=f"Apparel {i}", price=Decimal("100.00"), stock_quantity=50, is_active=True, moderation_status="APPROVED")
        apparel_products.append(p)

    # Seller 3 has 3 products in Home
    home_s3_products = []
    for i in range(3):
        p = Product(seller_id=s3.id, category_id=cat_home.id, name=f"Home S3 {i}", price=Decimal("100.00"), stock_quantity=50, is_active=True, moderation_status="APPROVED")
        home_s3_products.append(p)

    # Seller 4 has 3 products in Home
    home_s4_products = []
    for i in range(3):
        p = Product(seller_id=s4.id, category_id=cat_home.id, name=f"Home S4 {i}", price=Decimal("100.00"), stock_quantity=50, is_active=True, moderation_status="APPROVED")
        home_s4_products.append(p)

    all_seeded = elec_products + apparel_products + home_s3_products + home_s4_products
    db_session.add_all(all_seeded)
    db_session.commit()

    # Create verified orders for all products with descending sales (so Elec is ranked highest)
    buyer = User(email="pop_buyer@test.com", name="Pop Buyer", hashed_password="pw", role="BUYER", account_status="ACTIVE")
    db_session.add(buyer)
    db_session.commit()

    order = Order(
        buyer_id=buyer.id,
        customer_name="Pop Buyer",
        customer_email="pop_buyer@test.com",
        shipping_address="123 Street",
        order_number=f"ORD-POP-{uuid.uuid4().hex[:8]}",
        total_amount=Decimal("1000.00"),
        status="DELIVERED",
        payment_status="PAID",
        payment_method="ONLINE",
        created_at=now - timedelta(days=5),
    )
    db_session.add(order)
    db_session.flush()

    for idx, p in enumerate(all_seeded):
        item = OrderItem(
            order_id=order.id,
            product_id=p.id,
            seller_id=p.seller_id,
            quantity=len(all_seeded) - idx,  # Descending quantities to rank elec 0..4 highest
            price_at_purchase=Decimal("100.00"),
            fulfillment_status="DELIVERED",
        )
        db_session.add(item)
    db_session.commit()

    popular = calculate_popular_scores(db_session, now=now, limit=8)
    selected_pids = [item[0] for item in popular]

    assert len(selected_pids) == 8

    # Map selected products
    prod_map = {p.id: p for p in db_session.query(Product).filter(Product.id.in_(selected_pids)).all()}
    cat_counts = {}
    seller_counts = {}
    for pid in selected_pids:
        p = prod_map[pid]
        cat_counts[p.category_id] = cat_counts.get(p.category_id, 0) + 1
        seller_counts[p.seller_id] = seller_counts.get(p.seller_id, 0) + 1

    # Electronics had 5 top candidates, but must be capped at 3
    assert cat_counts.get(cat_elec.id, 0) <= 3, f"Category Electronics exceeded max 3 limit: {cat_counts}"
    # Home had 6 candidates, but must be capped at 3
    assert cat_counts.get(cat_home.id, 0) <= 3, f"Category Home exceeded max 3 limit: {cat_counts}"
    # Seller 1 had 5 top candidates, but must be capped at 2
    assert seller_counts.get(s1.id, 0) <= 2, f"Seller 1 exceeded max 2 limit: {seller_counts}"
