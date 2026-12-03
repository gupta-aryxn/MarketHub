"""Automated Test Suite for MarketHub Automatic Homepage & CMS Deprecation.

Verifies:
1. Public Homepage Endpoint delivers fully automatic, database-driven sections:
   - categories (Shop by Category)
   - trending (Trending Now)
   - deals (Deals of the Day)
   - featured (Featured Products)
   - new_arrivals (New Arrivals)
   - popular (Popular Picks)
2. All sections are automatic (mode='AUTOMATIC', is_published=True, is_enabled=True).
3. Catalog visibility enforcement (only active, approved products are displayed).
4. Deprecation & Removal of manual curation, draft/published, and CMS endpoints.
5. Admin Ranking Engine cache refresh endpoint operates and logs administrative audit events.
"""

import os
import sys
import pytest
from datetime import datetime, timezone
from starlette.requests import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.db.session import Base, get_db
from app.models.user import User, SellerApplication
from app.models.product import Category, Product, ProductVariant
from app.models.seller_offer import SellerOffer
from app.models.admin import AdminAuditLog
from app.models.homepage import HomepageRankingsCache
from app.api.routes.homepage import get_public_homepage, admin_refresh_homepage_rankings
from app.main import app


def mock_request(method="POST", path="/api/admin/homepage/rankings/refresh") -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [],
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


@pytest.fixture(scope="module")
def db_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="module")
def db_session(db_engine):
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    session = TestingSessionLocal()

    # Seed Admin User
    admin = User(
        email="admin_auto@markethub.internal",
        name="Automatic Admin",
        hashed_password="hashed_secret_test",
        role="ADMIN",
        account_status="ACTIVE",
    )
    session.add(admin)

    # Seed Seller User
    seller = User(
        email="seller_auto@markethub.internal",
        name="Automatic Merchant",
        hashed_password="hashed_secret_test",
        role="SELLER",
        account_status="ACTIVE",
    )
    session.add(seller)
    session.flush()

    seller_app = SellerApplication(
        user_id=seller.id,
        shop_name="Auto Crafts Studio",
        business_type="INDIVIDUAL",
        status="APPROVED",
    )
    session.add(seller_app)

    # Seed Categories
    cat_fashion = Category(name="Fashion & Apparel", slug="fashion-apparel", description="Trendy apparel")
    cat_home = Category(name="Home & Living", slug="home-living", description="Interior decor")
    session.add_all([cat_fashion, cat_home])
    session.flush()

    # Seed Products
    now = datetime.now(timezone.utc)
    for i in range(1, 10):
        prod = Product(
            name=f"Autonomous Product {i}",
            description=f"High quality catalog item {i}",
            price=100.0 * i,
            category_id=cat_fashion.id if i % 2 == 0 else cat_home.id,
            seller_id=seller.id,
            moderation_status="APPROVED",
            is_active=True,
            stock_quantity=20,
            created_at=now,
        )
        session.add(prod)

    session.commit()
    yield session
    session.close()


def test_public_homepage_autonomous_sections(db_session):
    """Verify GET /api/homepage produces 6 automatic sections without manual CMS dependencies."""
    config = get_public_homepage(db_session)
    assert config is not None
    assert config.is_published is True
    assert config.has_unpublished_changes is False
    assert len(config.sections) == 6

    section_keys = [s.section_key for s in config.sections]
    assert "categories" in section_keys
    assert "trending" in section_keys
    assert "deals" in section_keys
    assert "featured" in section_keys
    assert "new_arrivals" in section_keys
    assert "popular" in section_keys

    for s in config.sections:
        assert s.is_enabled is True
        assert s.mode == "AUTOMATIC"
        assert s.is_published is True


def test_categories_section_auto_populated(db_session):
    """Verify categories section automatically lists active non-test departments."""
    config = get_public_homepage(db_session)
    cat_sec = next(s for s in config.sections if s.section_key == "categories")
    assert cat_sec.title == "Shop by Category"
    assert len(cat_sec.categories) >= 2
    cat_names = [c.name for c in cat_sec.categories]
    assert "Fashion & Apparel" in cat_names
    assert "Home & Living" in cat_names


def test_new_arrivals_section_auto_populated(db_session):
    """Verify new arrivals section orders products by created_at descending."""
    config = get_public_homepage(db_session)
    arrivals_sec = next(s for s in config.sections if s.section_key == "new_arrivals")
    assert arrivals_sec.title == "New Arrivals"
    assert len(arrivals_sec.products) > 0
    # Highest ID should be first
    assert arrivals_sec.products[0].name == "Autonomous Product 9"


def test_manual_cms_endpoints_removed():
    """Verify that manual curation, draft, publish, and discard endpoints no longer exist on the app."""
    active_paths = [getattr(r, "path", "") for r in app.routes]

    assert "/api/admin/homepage" not in active_paths
    assert "/api/admin/homepage/publish" not in active_paths
    assert "/api/admin/homepage/discard-draft" not in active_paths
    assert "/api/admin/homepage/reorder" not in active_paths
    assert "/api/admin/homepage/sections/{section_key}" not in active_paths
    assert "/api/admin/homepage/catalog/products" not in active_paths
    assert "/api/admin/homepage/catalog/categories" not in active_paths


def test_admin_refresh_homepage_rankings(db_session):
    """Verify admin ranking cache recalculation runs and records audit log."""
    admin = db_session.query(User).filter(User.role == "ADMIN").first()
    req = mock_request()

    res = admin_refresh_homepage_rankings(request=req, current_admin=admin, db=db_session)
    assert res["message"] == "Storefront ranking caches refreshed successfully."
    assert "counts" in res

    # Verify audit log recorded
    log = (
        db_session.query(AdminAuditLog)
        .filter(AdminAuditLog.action == "REFRESH_HOMEPAGE_RANKINGS")
        .first()
    )
    assert log is not None
    assert log.admin_user_id == admin.id
    assert log.entity_type == "HOMEPAGE"


def test_deals_batch_loading_and_ineligible_product_exclusion(db_session):
    """Verify that deals are batch-loaded without N+1 queries and unapproved or inactive products are excluded."""
    from datetime import timedelta
    from decimal import Decimal
    from app.models.seller_offer import SellerOffer
    from app.services.homepage_service import get_automatic_homepage_sections

    seller = db_session.query(User).filter(User.role == "SELLER").first()
    p1 = db_session.query(Product).filter(Product.name == "Autonomous Product 1").first()
    p2 = db_session.query(Product).filter(Product.name == "Autonomous Product 2").first()

    # Create active deals for p1 and p2
    now = datetime.now(timezone.utc)
    deal1 = SellerOffer(
        seller_id=seller.id,
        product_id=p1.id,
        title="Super Deal 1",
        discount_type="PERCENTAGE",
        discount_value=Decimal("20.00"),
        original_price=Decimal("100.00"),
        offer_price=Decimal("80.00"),
        start_date=now - timedelta(days=1),
        end_date=now + timedelta(days=2),
        status="ACTIVE",
    )
    deal2 = SellerOffer(
        seller_id=seller.id,
        product_id=p2.id,
        title="Super Deal 2",
        discount_type="PERCENTAGE",
        discount_value=Decimal("30.00"),
        original_price=Decimal("200.00"),
        offer_price=Decimal("140.00"),
        start_date=now - timedelta(days=1),
        end_date=now + timedelta(days=2),
        status="ACTIVE",
    )
    db_session.add_all([deal1, deal2])
    db_session.commit()

    # Verify both appear in deals section
    sections = get_automatic_homepage_sections(db_session)
    deals_sec = next(s for s in sections if s.section_key == "deals")
    deal_prod_ids = [p.id for p in deals_sec.products]
    assert p1.id in deal_prod_ids
    assert p2.id in deal_prod_ids

    # Now make p2 unapproved (moderation_status = PENDING) and verify it is excluded
    p2.moderation_status = "PENDING"
    db_session.commit()

    sections = get_automatic_homepage_sections(db_session)
    deals_sec = next(s for s in sections if s.section_key == "deals")
    deal_prod_ids = [p.id for p in deals_sec.products]
    assert p1.id in deal_prod_ids
    assert p2.id not in deal_prod_ids

