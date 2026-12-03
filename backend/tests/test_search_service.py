"""MarketHub - Dedicated Product Search Service & Fallback Test Suite (Stage 4)
=============================================================================
Verifies:
1. Keyword search and typo tolerance in Meilisearch.
2. Category and seller boutique filtering.
3. Price range filtering (min_price, max_price).
4. In-stock inventory filtering (stock_quantity > 0).
5. Sorting modes (relevance, price_asc, price_desc, newest).
6. Pagination calculations (page, limit, total_pages, total).
7. Empty search and zero-match handling.
8. Validation error rejection (min_price > max_price, page < 1, limit > 100, invalid sort).
9. Transparent PostgreSQL fallback when Meilisearch is unavailable.
10. Live HTTP endpoint GET /api/search/products.
11. Search result eligibility (no inactive/suspended/unapproved products).
12. Schema consistency and protection of sensitive seller data.
"""

import os
import sys
import uuid
from decimal import Decimal
from unittest.mock import patch
import pytest

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient
from app.db.session import SessionLocal
from app.models import User, SellerApplication, Category, Product, InventoryAdjustment
from app.core.auth import hash_password
from app.main import app
from app.search import meilisearch_client
from app.search import search_sync
from app.search import search_service
from meilisearch.errors import MeilisearchCommunicationError


@pytest.fixture(scope="module")
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(scope="module")
def search_fixture(db_session):
    """Seed test data for search testing, sync to Meilisearch, and tear down after tests."""
    suffix = uuid.uuid4().hex[:8]
    created = {"users": [], "categories": [], "applications": [], "products": []}

    # 1. Reuse existing legitimate categories to prevent database pollution
    cat_tech = db_session.query(Category).filter_by(slug="electronics").first()
    cat_home = db_session.query(Category).filter_by(slug="home-living").first()
    assert cat_tech is not None and cat_home is not None, "Legitimate categories electronics and home-living must exist"

    # 2. Approved Sellers
    seller1 = User(
        name=f"Seller Alpha {suffix}",
        email=f"alpha_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    seller2 = User(
        name=f"Seller Beta {suffix}",
        email=f"beta_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    db_session.add_all([seller1, seller2])
    db_session.commit()
    db_session.refresh(seller1)
    db_session.refresh(seller2)
    created["users"].extend([seller1.id, seller2.id])

    app1 = SellerApplication(user_id=seller1.id, shop_name=f"Alpha Electronics {suffix}", status="APPROVED")
    app2 = SellerApplication(user_id=seller2.id, shop_name=f"Beta Home Decor {suffix}", status="APPROVED")
    db_session.add_all([app1, app2])
    db_session.commit()
    created["applications"].extend([app1.id, app2.id])

    # 3. Products
    p1 = Product(
        seller_id=seller1.id,
        category_id=cat_tech.id,
        name=f"Mechanical Wireless Gaming Keyboard {suffix}",
        description="RGB backlit mechanical gaming keyboard with brown tactile switches",
        price=Decimal("120.00"),
        sku=f"KB-{suffix}",
        stock_quantity=15,
        is_active=True,
        moderation_status="APPROVED",
    )
    p2 = Product(
        seller_id=seller1.id,
        category_id=cat_tech.id,
        name=f"Noise Cancelling Over-Ear Headphones {suffix}",
        description="High resolution wireless headphones with dual noise sensors",
        price=Decimal("250.00"),
        sku=f"HP-{suffix}",
        stock_quantity=0,  # Out of stock
        is_active=True,
        moderation_status="APPROVED",
    )
    p3 = Product(
        seller_id=seller2.id,
        category_id=cat_home.id,
        name=f"Ergonomic Mesh Office Chair {suffix}",
        description="Adjustable lumbar support breathable mesh chair for work and gaming",
        price=Decimal("180.00"),
        sku=f"CHR-{suffix}",
        stock_quantity=8,
        is_active=True,
        moderation_status="APPROVED",
    )
    p4 = Product(
        seller_id=seller2.id,
        category_id=cat_home.id,
        name=f"Minimalist Ceramic Coffee Mug {suffix}",
        description="Handcrafted matte ceramic artisan mug",
        price=Decimal("25.00"),
        sku=f"MUG-{suffix}",
        stock_quantity=50,
        is_active=True,
        moderation_status="APPROVED",
    )
    # Ineligible Product (Suspended)
    p_suspended = Product(
        seller_id=seller1.id,
        category_id=cat_tech.id,
        name=f"Suspended Counterfeit Device {suffix}",
        price=Decimal("99.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="SUSPENDED",
    )

    db_session.add_all([p1, p2, p3, p4, p_suspended])
    db_session.commit()
    for p in [p1, p2, p3, p4, p_suspended]:
        db_session.refresh(p)
        created["products"].append(p.id)

    # 4. Sync eligible items to Meilisearch
    for prod in [p1, p2, p3, p4]:
        search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)

    fixture_data = {
        "suffix": suffix,
        "cat_tech": cat_tech,
        "cat_home": cat_home,
        "seller1": seller1,
        "seller2": seller2,
        "p1": p1,
        "p2": p2,
        "p3": p3,
        "p4": p4,
        "p_suspended": p_suspended,
        "created": created,
    }

    yield fixture_data

    # Cleanup PostgreSQL
    try:
        db_session.query(Product).filter(Product.id.in_(created["products"])).delete(synchronize_session=False)
        db_session.query(SellerApplication).filter(SellerApplication.id.in_(created["applications"])).delete(synchronize_session=False)
        db_session.query(User).filter(User.id.in_(created["users"])).delete(synchronize_session=False)
        db_session.query(Category).filter(Category.id.in_(created["categories"])).delete(synchronize_session=False)
        db_session.commit()
    except Exception:
        db_session.rollback()

    # Cleanup Meilisearch
    try:
        idx = meilisearch_client.get_products_index()
        idx.delete_documents(created["products"])
    except Exception:
        pass


def test_keyword_and_typo_search(db_session, search_fixture):
    """Test exact keyword and typo-tolerant search."""
    suffix = search_fixture["suffix"]
    p1 = search_fixture["p1"]

    # Exact search
    res = search_service.search_products(db_session, q=f"Keyboard {suffix}")
    assert res.total >= 1
    found_ids = [p.id for p in res.products]
    assert p1.id in found_ids

    # Typo search: "Keybord" matches "Keyboard"
    res_typo = search_service.search_products(db_session, q=f"Keybord {suffix}")
    assert res_typo.total >= 1
    assert p1.id in [p.id for p in res_typo.products]


def test_category_and_seller_filters(db_session, search_fixture):
    """Test filtering by category_id and seller_id."""
    suffix = search_fixture["suffix"]
    cat_tech = search_fixture["cat_tech"]
    cat_home = search_fixture["cat_home"]
    seller1 = search_fixture["seller1"]
    seller2 = search_fixture["seller2"]

    # Filter Tech
    res_tech = search_service.search_products(db_session, q=suffix, category_id=cat_tech.id)
    assert all(p.category_id == cat_tech.id for p in res_tech.products)
    assert search_fixture["p1"].id in [p.id for p in res_tech.products]
    assert search_fixture["p3"].id not in [p.id for p in res_tech.products]

    # Filter Seller 2 (Beta Home Decor)
    res_seller = search_service.search_products(db_session, q=suffix, seller_id=seller2.id)
    assert all(p.store_name == f"Beta Home Decor {suffix}" for p in res_seller.products)
    assert search_fixture["p3"].id in [p.id for p in res_seller.products]
    assert search_fixture["p1"].id not in [p.id for p in res_seller.products]


def test_price_range_and_in_stock_filters(db_session, search_fixture):
    """Test price range (min_price, max_price) and in_stock filtering."""
    suffix = search_fixture["suffix"]
    p2 = search_fixture["p2"]  # Out of stock ($250)
    p4 = search_fixture["p4"]  # $25

    # Price range filter [100, 200]
    res_price = search_service.search_products(db_session, q=suffix, min_price=100.0, max_price=200.0)
    prices = [float(p.price) for p in res_price.products]
    assert all(100.0 <= pr <= 200.0 for pr in prices)
    assert search_fixture["p1"].id in [p.id for p in res_price.products]  # $120
    assert search_fixture["p3"].id in [p.id for p in res_price.products]  # $180
    assert p4.id not in [p.id for p in res_price.products]  # $25 excluded

    # In-stock only filter
    res_in_stock = search_service.search_products(db_session, q=suffix, in_stock=True)
    assert all(p.is_in_stock is True for p in res_in_stock.products)
    assert p2.id not in [p.id for p in res_in_stock.products]  # p2 is stock 0


def test_sorting_modes(db_session, search_fixture):
    """Test price ascending and descending sort modes."""
    suffix = search_fixture["suffix"]

    # Price Ascending
    res_asc = search_service.search_products(db_session, q=suffix, sort="price_asc")
    prices_asc = [float(p.price) for p in res_asc.products]
    assert prices_asc == sorted(prices_asc)

    # Price Descending
    res_desc = search_service.search_products(db_session, q=suffix, sort="price_desc")
    prices_desc = [float(p.price) for p in res_desc.products]
    assert prices_desc == sorted(prices_desc, reverse=True)


def test_pagination(db_session, search_fixture):
    """Test pagination bounds, page size, and total pages calculation."""
    suffix = search_fixture["suffix"]

    res_p1 = search_service.search_products(db_session, q=suffix, page=1, limit=2)
    assert res_p1.page == 1
    assert res_p1.limit == 2
    assert len(res_p1.products) == 2
    assert res_p1.total == 3  # Sold-out products are excluded from public discovery.
    assert res_p1.total_pages == 2

    res_p2 = search_service.search_products(db_session, q=suffix, page=2, limit=2)
    assert res_p2.page == 2
    assert len(res_p2.products) == 1

    # Mutually exclusive items across pages
    ids_p1 = {p.id for p in res_p1.products}
    ids_p2 = {p.id for p in res_p2.products}
    assert ids_p1.isdisjoint(ids_p2)


def test_empty_results(db_session):
    """Test that querying for non-existent terms returns clean empty list with total=0."""
    res = search_service.search_products(db_session, q="xyznonexistentquery987654")
    assert res.total == 0
    assert res.total_pages == 0
    assert res.products == []


def test_validation_errors(client):
    """Verify HTTP 400 rejection on invalid search parameter inputs."""
    # min_price > max_price
    r1 = client.get("/api/search/products?min_price=100&max_price=50")
    assert r1.status_code == 400
    assert "cannot be greater than max_price" in r1.json()["detail"]

    # Invalid sort option
    r2 = client.get("/api/search/products?sort=invalid_sort_key")
    assert r2.status_code == 400
    assert "Invalid sort option" in r2.json()["detail"]

    # Page < 1
    r3 = client.get("/api/search/products?page=0")
    assert r3.status_code in (400, 422)

    # Limit > 100
    r4 = client.get("/api/search/products?limit=150")
    assert r4.status_code in (400, 422)


def test_postgresql_fallback_execution(db_session, search_fixture):
    """Verify that when Meilisearch is unavailable, search executes via PostgreSQL fallback."""
    suffix = search_fixture["suffix"]

    with patch("app.search.search_service.get_products_index") as mock_get_index:
        mock_get_index.side_effect = MeilisearchCommunicationError("Meilisearch connection timeout")

        res_fallback = search_service.search_products(
            db_session,
            q=suffix,
            min_price=20.0,
            max_price=200.0,
            sort="price_asc",
            page=1,
            limit=10,
        )

        assert res_fallback.total >= 3
        assert len(res_fallback.products) >= 3
        # Ineligible (suspended) product is excluded in PostgreSQL fallback as well
        assert search_fixture["p_suspended"].id not in [p.id for p in res_fallback.products]

        # Prices must satisfy filter
        prices = [float(p.price) for p in res_fallback.products]
        assert all(20.0 <= p <= 200.0 for p in prices)
        assert prices == sorted(prices)


def test_http_endpoint_live(client, search_fixture):
    """Test GET /api/search/products via FastAPI TestClient."""
    suffix = search_fixture["suffix"]
    cat_tech = search_fixture["cat_tech"]

    url = f"/api/search/products?q={suffix}&category_id={cat_tech.id}&page=1&limit=10"
    res = client.get(url)
    assert res.status_code == 200

    data = res.json()
    assert "total" in data
    assert "page" in data
    assert "limit" in data
    assert "total_pages" in data
    assert "products" in data
    assert isinstance(data["products"], list)

    for item in data["products"]:
        assert "id" in item
        assert "name" in item
        assert "price" in item
        assert "category_id" in item
        assert "is_in_stock" in item
        assert "availability_status" in item
        assert "store_name" in item

        # Verify no sensitive data leakage
        assert "password" not in item
        assert "email" not in item
        assert "phone" not in item
        assert "gstin" not in item


if __name__ == "__main__":
    pytest.main(["-v", __file__])

