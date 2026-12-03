"""Unit and integration tests for Seller Dashboard Bulk Price Update feature."""


import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.seller import (
    BulkPriceUpdatePayload,
    SellerContext,
    bulk_price_update_preview,
    bulk_update_product_prices,
)
from app.db.session import Base
from app.models.product import Category, Product, ProductVariant
from app.models.user import SellerApplication, User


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
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="module")
def db(db_session):
    return db_session


@pytest.fixture(scope="module")
def seed_data(db):
    # Sellers
    seller_user_1 = User(
        id=701,
        email="bulk_seller1@test.com",
        name="Bulk Seller One",
        hashed_password="test_hash",
        role="SELLER",
        account_status="ACTIVE",
    )
    seller_user_2 = User(
        id=702,
        email="bulk_seller2@test.com",
        name="Bulk Seller Two",
        hashed_password="test_hash",
        role="SELLER",
        account_status="ACTIVE",
    )
    app1 = SellerApplication(
        id=701,
        user_id=701,
        shop_name="Seller One Store",
        status="APPROVED",
        business_type="INDIVIDUAL",
    )
    app2 = SellerApplication(
        id=702,
        user_id=702,
        shop_name="Seller Two Store",
        status="APPROVED",
        business_type="INDIVIDUAL",
    )
    db.add_all([seller_user_1, seller_user_2, app1, app2])
    db.flush()

    # Categories
    cat_apparel = Category(id=301, name="Apparel", slug="apparel-bulk")
    cat_electronics = Category(id=302, name="Electronics", slug="electronics-bulk")
    db.add_all([cat_apparel, cat_electronics])
    db.flush()

    # Products for Seller 1
    p1 = Product(
        id=501,
        seller_id=701,
        category_id=301,
        name="Seller 1 T-Shirt",
        price=100.0,
        stock_quantity=10,
        sku="TSHIRT-01",
        is_active=True,
    )
    p2 = Product(
        id=502,
        seller_id=701,
        category_id=301,
        name="Seller 1 Jeans",
        price=200.0,
        stock_quantity=5,
        sku="JEANS-01",
        is_active=True,
    )
    p3 = Product(
        id=503,
        seller_id=701,
        category_id=302,
        name="Seller 1 Headphones",
        price=500.0,
        stock_quantity=20,
        sku="HP-01",
        is_active=True,
    )

    # Product for Seller 2
    p_other = Product(
        id=504,
        seller_id=702,
        category_id=301,
        name="Seller 2 Dress",
        price=300.0,
        stock_quantity=15,
        sku="DRESS-02",
        is_active=True,
    )
    db.add_all([p1, p2, p3, p_other])
    db.flush()

    # Variant for p1
    v1 = ProductVariant(
        id=601,
        product_id=501,
        sku="TSHIRT-01-RED",
        title="Red M",
        price=100.0,
        stock_quantity=5,
        is_active=True,
    )
    db.add(v1)
    db.commit()

    return {
        "seller1": SellerContext(user=seller_user_1, application=app1),
        "seller2": SellerContext(user=seller_user_2, application=app2),
        "p1_id": p1.id,
        "p2_id": p2.id,
        "p3_id": p3.id,
        "p_other_id": p_other.id,
        "v1_id": v1.id,
    }


def test_bulk_price_percentage_increase_category(db, seed_data):
    """Test percentage price increase targeted to a single category."""
    seller1 = seed_data["seller1"]
    payload = BulkPriceUpdatePayload(
        category_id=301,
        percentage_change=10.0,  # +10%
    )
    res = bulk_update_product_prices(payload, seller=seller1, db=db)
    assert res["updated_count"] == 2  # Only p1 and p2 in category 301

    p1 = db.query(Product).filter(Product.id == seed_data["p1_id"]).first()
    p2 = db.query(Product).filter(Product.id == seed_data["p2_id"]).first()
    p3 = db.query(Product).filter(Product.id == seed_data["p3_id"]).first()
    v1 = db.query(ProductVariant).filter(ProductVariant.id == seed_data["v1_id"]).first()

    assert p1.price == 110.0  # 100 + 10%
    assert p2.price == 220.0  # 200 + 10%
    assert v1.price == 110.0  # Variant price updated
    assert p3.price == 500.0  # Electronics category unchanged


def test_bulk_price_fixed_decrease_all(db, seed_data):
    """Test fixed amount decrease across all categories."""
    seller1 = seed_data["seller1"]
    payload = BulkPriceUpdatePayload(
        category_id=None,
        fixed_change=-10.0,  # -₹10
    )
    res = bulk_update_product_prices(payload, seller=seller1, db=db)
    assert res["updated_count"] == 3  # All 3 products of seller 1

    p1 = db.query(Product).filter(Product.id == seed_data["p1_id"]).first()
    p2 = db.query(Product).filter(Product.id == seed_data["p2_id"]).first()
    p3 = db.query(Product).filter(Product.id == seed_data["p3_id"]).first()

    assert p1.price == 100.0  # 110 - 10
    assert p2.price == 210.0  # 220 - 10
    assert p3.price == 490.0  # 500 - 10


def test_seller_ownership_isolation(db, seed_data):
    """Verify seller cannot update products owned by another seller."""
    seller1 = seed_data["seller1"]
    p_other = db.query(Product).filter(Product.id == seed_data["p_other_id"]).first()
    original_price = p_other.price

    # Seller 1 updates all products by +50%
    payload = BulkPriceUpdatePayload(
        category_id=None,
        percentage_change=50.0,
    )
    bulk_update_product_prices(payload, seller=seller1, db=db)

    # Reload seller 2's product
    db.refresh(p_other)
    assert p_other.price == original_price, "Seller 2's product price must remain unchanged"


def test_prevent_negative_or_zero_price_rollback(db, seed_data):
    """Test that price reductions resulting in <= 0 abort the transaction and roll back."""
    seller1 = seed_data["seller1"]
    p1 = db.query(Product).filter(Product.id == seed_data["p1_id"]).first()
    p2 = db.query(Product).filter(Product.id == seed_data["p2_id"]).first()
    p1_before = p1.price
    p2_before = p2.price

    # Excessive reduction of -₹200 (p1 is ₹150 or so)
    payload = BulkPriceUpdatePayload(
        category_id=None,
        fixed_change=-300.0,
    )

    with pytest.raises(HTTPException) as excinfo:
        bulk_update_product_prices(payload, seller=seller1, db=db)

    assert excinfo.value.status_code == 400
    assert "zero or negative price" in excinfo.value.detail

    # Verify no prices changed (atomic rollback)
    db.refresh(p1)
    db.refresh(p2)
    assert p1.price == p1_before
    assert p2.price == p2_before


def test_bulk_price_preview_full_catalog(db, seed_data):
    """Verify that bulk_price_update_preview returns the entire catalog scope without mutation."""
    seller1 = seed_data["seller1"]
    p1 = db.query(Product).filter(Product.id == seed_data["p1_id"]).first()
    p2 = db.query(Product).filter(Product.id == seed_data["p2_id"]).first()
    p1_orig = float(p1.price)
    p2_orig = float(p2.price)

    # 1. Preview all products for Seller 1
    res_all = bulk_price_update_preview(
        BulkPriceUpdatePayload(category_id=None, percentage_change=10.0),
        seller=seller1,
        db=db,
    )
    assert res_all["total_affected"] == 3
    assert len(res_all["items"]) == 3
    assert res_all["has_invalid_price"] is False

    # 2. Preview category filter (Category 301 has 2 products for Seller 1)
    res_cat = bulk_price_update_preview(
        BulkPriceUpdatePayload(category_id=301, percentage_change=10.0),
        seller=seller1,
        db=db,
    )
    assert res_cat["total_affected"] == 2
    assert {it["id"] for it in res_cat["items"]} == {seed_data["p1_id"], seed_data["p2_id"]}

    # 3. Preview invalid price detection without mutating
    res_invalid = bulk_price_update_preview(
        BulkPriceUpdatePayload(category_id=None, fixed_change=-1000.0),
        seller=seller1,
        db=db,
    )
    assert res_invalid["has_invalid_price"] is True
    assert res_invalid["invalid_count"] == 3
    assert res_invalid["items"][0]["is_invalid"] is True

    # 4. Confirm NO prices changed in database
    db.refresh(p1)
    db.refresh(p2)
    assert float(p1.price) == p1_orig
    assert float(p2.price) == p2_orig

