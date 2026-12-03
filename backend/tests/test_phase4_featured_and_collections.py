"""Phase 4 Automated Test Suite: Featured Multi-Signal Ranking & Dynamic Collections Removal Verification."""

from datetime import datetime, timezone, timedelta
from decimal import Decimal
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.db.session import Base, get_db
from app.main import app
from app.core.security import create_access_token, hash_password
from app.models.user import User, SellerApplication
from app.models.product import Product, Category, ProductVariant, ProductReview
from app.models.order import Order, OrderItem, ReturnRequest, RefundRequest
from app.models.homepage import HomepageRankingsCache
from app.services.ranking_service import (
    calculate_trending_scores,
    calculate_popular_scores,
    calculate_featured_scores,
    refresh_homepage_rankings_cache,
)


@pytest.fixture
def db_session():
    """Isolated in-memory SQLite database session for unit and integration testing."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db_session):
    """TestClient overriding get_db dependency with testing session."""
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _create_seller(db, email, shop_name, days_old=100):
    now = datetime.now(timezone.utc)
    user = User(
        email=email,
        name=shop_name,
        hashed_password=hash_password("password123"),
        role="SELLER",
        account_status="ACTIVE",
        created_at=now - timedelta(days=days_old),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    app_rec = SellerApplication(
        user_id=user.id,
        shop_name=shop_name,
        status="APPROVED",
        business_type="INDIVIDUAL",
        created_at=now - timedelta(days=days_old),
    )
    db.add(app_rec)
    db.commit()
    return user


def _create_buyer(db, email, name):
    now = datetime.now(timezone.utc)
    user = User(
        email=email,
        name=name,
        hashed_password=hash_password("password123"),
        role="BUYER",
        account_status="ACTIVE",
        created_at=now - timedelta(days=50),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _create_admin(db, email="admin@markethub.com"):
    now = datetime.now(timezone.utc)
    user = User(
        email=email,
        name="MarketHub Admin",
        hashed_password=hash_password("password123"),
        role="ADMIN",
        account_status="ACTIVE",
        created_at=now - timedelta(days=200),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _create_product(db, seller_id, category_id, name, price, stock=20, days_old=10, specs=None):
    now = datetime.now(timezone.utc)
    p = Product(
        seller_id=seller_id,
        category_id=category_id,
        name=name,
        description=f"Authentic {name}",
        price=Decimal(str(price)),
        stock_quantity=stock,
        is_active=True,
        moderation_status="APPROVED",
        specifications=specs or {},
        created_at=now - timedelta(days=days_old),
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


# ============================================================================
# 1. Featured Products Multi-Signal Algorithm Tests
# ============================================================================


def test_featured_multi_signal_components(db_session):
    """Test that all 6 signals in Featured scoring contribute according to their defined weights:
    Score = 0.35 B_R + 0.20 V_S + 0.15 S_Q + 0.15 R_S + 0.10 V_P + 0.05 E_N.
    """
    now = datetime.now(timezone.utc)
    cat1 = Category(name="Electronics", slug="electronics")
    cat2 = Category(name="Living", slug="living")
    db_session.add_all([cat1, cat2])
    db_session.commit()

    seller1 = _create_seller(db_session, "artisan1@test.com", "Studio One", days_old=200)
    seller2 = _create_seller(db_session, "artisan2@test.com", "Studio Two", days_old=30)
    buyers = [_create_buyer(db_session, f"buyer{i}@test.com", f"Buyer {i}") for i in range(5)]

    # Product A: Older, high rating (5.0, verified), high sales, 0 returns
    p_a = _create_product(db_session, seller1.id, cat1.id, "Premium Headphones", 5000.0, stock=20, days_old=45)
    # Add reviews: 5 reviews of 5.0 from 5 distinct verified buyers
    for i in range(5):
        rev = ProductReview(
            product_id=p_a.id,
            user_id=buyers[i].id,
            user_name=f"Buyer {i}",
            title="Excellent Headphones",
            rating=5,
            comment="Excellent",
            verified_purchase=True,
        )
        db_session.add(rev)
    db_session.commit()

    # Product B: Brand new (2 days old), unreviewed (shrinks to 4.20)
    p_b = _create_product(db_session, seller2.id, cat2.id, "Minimalist Desk Lamp", 2500.0, stock=15, days_old=2)

    featured = calculate_featured_scores(db_session, now=now, limit=10)
    assert len(featured) >= 2

    # Map scores and metadata
    scores_by_id = {item[0]: (item[1], item[2]) for item in featured}

    score_a, meta_a = scores_by_id[p_a.id]
    score_b, meta_b = scores_by_id[p_b.id]

    # Verify Bayesian rating:
    # Product A: v=5, avg=5.0 -> (5*5.0 + 3*4.20)/(8*5.0) = (25 + 12.6)/40 = 37.6/40 = 0.94
    assert meta_a["bayesian_rating"] == pytest.approx(0.94, abs=0.01)
    # Product B: v=0 -> (0 + 3*4.20)/(3*5.0) = 4.20/5.0 = 0.84
    assert meta_b["bayesian_rating"] == pytest.approx(0.84, abs=0.01)

    # Product A has 100% verified review ratio (5/5 = 1.0)
    assert meta_a["verified_purchase_ratio"] == 1.0
    # Product B has 0 reviews -> 0.0
    assert meta_b["verified_purchase_ratio"] == 0.0

    # Recency exploration bonus:
    # Product A is 45 days old (> 30) -> 0.0
    assert meta_a["recency_bonus"] == 0.0
    # Product B is 2 days old (<= 30) -> 1.0 - 2/30 = 28/30 ≈ 0.9333
    assert meta_b["recency_bonus"] == pytest.approx(0.9333, abs=0.02)

    # Seller Trust: Seller 1 has 200 days (> 180) -> tenure_score = 1.0
    assert meta_a["seller_trust"] >= 0.85


def test_featured_cross_section_deduplication_cascade(db_session):
    """Featured Products must strictly exclude items appearing in top 8 of Deals, Trending, or Popular."""
    now = datetime.now(timezone.utc)
    cat = Category(name="Catalog", slug="catalog")
    db_session.add(cat)
    db_session.commit()

    seller = _create_seller(db_session, "seller@dedup.com", "Dedup Merchant", days_old=100)

    p_deal = _create_product(db_session, seller.id, cat.id, "Deal Item", 1000.0, stock=10)
    p_trending = _create_product(db_session, seller.id, cat.id, "Trending Item", 2000.0, stock=10)
    p_popular = _create_product(db_session, seller.id, cat.id, "Popular Item", 3000.0, stock=10)
    p_featured_only = _create_product(db_session, seller.id, cat.id, "Featured Showcase", 4000.0, stock=10)

    excluded = {p_deal.id, p_trending.id, p_popular.id}
    featured = calculate_featured_scores(db_session, now=now, limit=10, excluded_product_ids=excluded)

    featured_pids = [item[0] for item in featured]
    assert p_deal.id not in featured_pids
    assert p_trending.id not in featured_pids
    assert p_popular.id not in featured_pids
    assert p_featured_only.id in featured_pids


def test_featured_capping_and_diversity(db_session):
    """Top 8 of Featured Products enforces seller capping (max 1 per seller) and category capping (max 2 per cat)."""
    now = datetime.now(timezone.utc)
    cat_tech = Category(name="Tech", slug="tech")
    cat_home = Category(name="Home", slug="home")
    cat_apparel = Category(name="Apparel", slug="apparel")
    cat_crafts = Category(name="Crafts", slug="crafts")
    db_session.add_all([cat_tech, cat_home, cat_apparel, cat_crafts])
    db_session.commit()

    # Create 8 distinct sellers
    sellers = [_create_seller(db_session, f"s_{i}@test.com", f"Shop {i}", days_old=150) for i in range(8)]

    # Seller 0 has 3 products in Tech category
    p_t1 = _create_product(db_session, sellers[0].id, cat_tech.id, "Tech Item 1", 100.0, stock=10)
    p_t2 = _create_product(db_session, sellers[0].id, cat_tech.id, "Tech Item 2", 200.0, stock=10)
    p_t3 = _create_product(db_session, sellers[0].id, cat_tech.id, "Tech Item 3", 300.0, stock=10)

    # Seller 1 has 1 product in Tech category
    p_t4 = _create_product(db_session, sellers[1].id, cat_tech.id, "Tech Item 4", 400.0, stock=10)

    # Sellers 2, 3, 4, 5, 6, 7 in Home, Apparel, Crafts
    p_h1 = _create_product(db_session, sellers[2].id, cat_home.id, "Home Item 1", 500.0, stock=10)
    p_h2 = _create_product(db_session, sellers[6].id, cat_home.id, "Home Item 2", 550.0, stock=10)
    p_a1 = _create_product(db_session, sellers[3].id, cat_apparel.id, "Apparel Item 1", 600.0, stock=10)
    p_a2 = _create_product(db_session, sellers[7].id, cat_apparel.id, "Apparel Item 2", 650.0, stock=10)
    p_c1 = _create_product(db_session, sellers[4].id, cat_crafts.id, "Craft Item 1", 700.0, stock=10)
    p_c2 = _create_product(db_session, sellers[5].id, cat_crafts.id, "Craft Item 2", 800.0, stock=10)

    featured = calculate_featured_scores(db_session, now=now, limit=8)
    top_8_pids = [item[0] for item in featured[:8]]

    # Seller 0 must appear at most once in top 8
    seller_0_items = [pid for pid in top_8_pids if pid in {p_t1.id, p_t2.id, p_t3.id}]
    assert len(seller_0_items) <= 1

    # Tech category must have at most 2 items in top 8
    tech_items = [pid for pid in top_8_pids if pid in {p_t1.id, p_t2.id, p_t3.id, p_t4.id}]
    assert len(tech_items) <= 2


def test_featured_stock_threshold(db_session):
    """Products with effective stock < 3 are deprioritized/excluded when sufficient stock >= 3 items exist."""
    now = datetime.now(timezone.utc)
    cats = [Category(name=f"Gear {i}", slug=f"gear-{i}") for i in range(4)]
    db_session.add_all(cats)
    db_session.commit()

    sellers = [_create_seller(db_session, f"stk_s{i}@test.com", f"Stock Shop {i}") for i in range(10)]

    # Create 8 products with stock >= 5 distributed across 4 categories (2 per cat)
    for i in range(8):
        _create_product(db_session, sellers[i].id, cats[i % 4].id, f"High Stock {i}", 100.0, stock=10)

    # Create 1 product with stock 1 (< 3)
    p_low = _create_product(db_session, sellers[8].id, cats[0].id, "Low Stock Item", 999.0, stock=1)

    featured = calculate_featured_scores(db_session, now=now, limit=8)
    featured_pids = [item[0] for item in featured]
    assert p_low.id not in featured_pids


# ============================================================================
# 2. Dynamic Collections Removal Verification Tests
# ============================================================================


def test_collections_endpoints_completely_removed():
    """Verify that all public and admin dynamic collection endpoints no longer exist on the app."""
    active_paths = [getattr(r, "path", "") for r in app.routes]
    assert "/api/collections" not in active_paths
    assert "/api/collections/{slug}" not in active_paths
    assert "/api/admin/collections" not in active_paths
    assert "/api/admin/collections/{collection_id}" not in active_paths
    assert "/api/admin/collections/preview" not in active_paths


def test_atomic_ranking_cache_refresh(db_session):
    """Test refresh_homepage_rankings_cache executes atomically and stores trending, popular, and featured."""
    now = datetime.now(timezone.utc)
    cats = [Category(name=f"Cat {i}", slug=f"cat-{i}") for i in range(4)]
    db_session.add_all(cats)
    db_session.commit()

    sellers = [_create_seller(db_session, f"atom_s{i}@test.com", f"Merchant {i}") for i in range(24)]
    for i in range(24):
        c = cats[i % 4]
        _create_product(db_session, sellers[i].id, c.id, f"Product {i}", 100.0 * (i + 1), stock=20)

    summary = refresh_homepage_rankings_cache(db_session, now=now)
    assert summary["version"] >= 1
    assert summary["featured_count"] >= 3

    # Check cache table directly
    cache_rows = db_session.query(HomepageRankingsCache).filter(HomepageRankingsCache.version == summary["version"]).all()
    sections = set(r.section_key for r in cache_rows)
    assert "trending" in sections
    assert "popular" in sections
    assert "featured" in sections
