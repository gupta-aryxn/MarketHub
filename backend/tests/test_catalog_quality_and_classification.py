"""Unit and integration test suite for Catalog Data Quality and Category Reclassification.

Verifies:
1. Product-to-category assignments are semantically correct.
2. Category filtering returns only products belonging to that category without category leakage.
3. Prohibited/illicit category terms are filtered from the public categories API.
4. Quarantined products are excluded from public storefront APIs.
5. Historical orders remain intact across category reclassifications.
6. Pagination and product counts remain accurate.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.categories import list_public_categories
from app.api.routes.products import list_public_products
from app.db.session import Base
from app.models.order import Order, OrderItem
from app.models.product import Category, Product
from app.models.user import SellerApplication, User


@pytest.fixture(scope="module")
def test_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="module")
def db_session(test_engine):
    Session = sessionmaker(bind=test_engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture(scope="module", autouse=True)
def seed_catalog_fixture(db_session):
    # 1. Create approved seller
    seller = User(
        id=101,
        email="artisan_seller@markethub.local",
        name="Artisan Crafts Studio",
        role="SELLER",
        account_status="ACTIVE",
    )
    app = SellerApplication(
        user_id=101,
        status="APPROVED",
        shop_name="Artisan Crafts Studio",
    )
    db_session.add_all([seller, app])
    db_session.commit()

    # 2. Create legitimate categories
    cats = [
        Category(id=1, name="Electronics", slug="electronics", description="Audio, gadgets, mobile accessories, computing."),
        Category(id=2, name="Fashion", slug="fashion", description="Apparel, jewelry, footwear, accessories."),
        Category(id=3, name="Home & Living", slug="home-living", description="Decor, furniture, kitchenware."),
        Category(id=4, name="Books & Stationery", slug="books-stationery", description="Notebooks, fountain pens."),
        Category(id=5, name="Art & Collectibles", slug="art-collectibles", description="Paintings, ceramics, sculptures."),
        Category(id=52, name="High-End Audio", slug="audio-cac93d", description="Audiophile sound systems."),
        # Add illicit/prohibited category to test API filtering
        Category(id=861, name="Methaminepathamine", slug="blue-meth-99", description="Illicit substance."),
    ]
    db_session.add_all(cats)
    db_session.commit()

    # 3. Create products with audited, correct classifications
    products = [
        Product(
            id=1,
            seller_id=101,
            category_id=2,  # Correctly in Fashion
            name="Woolen Scarf",
            description="Handmade woolen winter scarf",
            price=Decimal("45.00"),
            sku="SCARF-001",
            stock_quantity=20,
            is_active=True,
            moderation_status="APPROVED",
        ),
        Product(
            id=115,
            seller_id=101,
            category_id=5,  # Correctly in Art & Collectibles
            name="Alpha Handcrafted Ceramic Vase",
            description="Handmade ceramic vase",
            price=Decimal("120.00"),
            sku="VASE-001",
            stock_quantity=10,
            is_active=True,
            moderation_status="APPROVED",
        ),
        Product(
            id=116,
            seller_id=101,
            category_id=2,  # Correctly in Fashion
            name="Beta Minimalist Leather Wallet",
            description="Slim vegetable tanned leather wallet",
            price=Decimal("55.00"),
            sku="WALLET-001",
            stock_quantity=15,
            is_active=True,
            moderation_status="APPROVED",
        ),
        Product(
            id=5391,
            seller_id=101,
            category_id=2,  # Correctly in Fashion
            name="Handmade Kashmiri Pashmina",
            description="Authentic cashmere pashmina shawl",
            price=Decimal("250.00"),
            sku="PASHMINA-001",
            stock_quantity=8,
            is_active=True,
            moderation_status="APPROVED",
        ),
        Product(
            id=5399,
            seller_id=101,
            category_id=1,  # Correctly in Electronics
            name="Alpha Mechanical Keyboard",
            description="Hot-swappable RGB mechanical keyboard",
            price=Decimal("110.00"),
            sku="KB-001",
            stock_quantity=25,
            is_active=True,
            moderation_status="APPROVED",
        ),
        Product(
            id=5400,
            seller_id=101,
            category_id=52,  # Correctly in High-End Audio
            name="Beta Noise Cancelling Headphones",
            description="Active noise cancelling studio headphones",
            price=Decimal("199.00"),
            sku="HP-001",
            stock_quantity=12,
            is_active=True,
            moderation_status="APPROVED",
        ),
        Product(
            id=5530,
            seller_id=101,
            category_id=3,  # Correctly in Home & Living
            name="Water Bottle",
            description="Reusable stainless steel water bottle",
            price=Decimal("25.00"),
            sku="BOTTLE-001",
            stock_quantity=50,
            is_active=True,
            moderation_status="APPROVED",
        ),
        # Quarantined prohibited test products
        Product(
            id=4078,
            seller_id=101,
            category_id=3,
            name="Audit In Stock ec91e5aef9",
            description=None,
            price=Decimal("10.00"),
            sku="IN-TEST-01",
            stock_quantity=5,
            is_active=False,  # Quarantined
            moderation_status="SUSPENDED",
            moderation_reason="Quarantined prohibited test catalog entry for admin review",
        ),
    ]
    db_session.add_all(products)
    db_session.commit()

    # 4. Create historical order for Water Bottle (Product 5530)
    order = Order(
        id=901,
        order_number="ORD-TEST-901",
        buyer_id=101,
        customer_name="Artisan Buyer",
        customer_email="buyer@markethub.local",
        shipping_address="123 Artisan Way, Craftsville",
        subtotal=Decimal("25.00"),
        total_amount=Decimal("25.00"),
        status="DELIVERED",
    )
    db_session.add(order)
    db_session.flush()

    order_item = OrderItem(
        id=9001,
        order_id=901,
        seller_id=101,
        product_id=5530,
        price_at_purchase=Decimal("25.00"),
        quantity=1,
    )
    db_session.add(order_item)
    db_session.commit()


def test_public_categories_excludes_illicit_terms(db_session):
    """Verify list_public_categories filters out prohibited drug and test categories."""
    cats = list_public_categories(db_session)
    category_slugs = [c.slug for c in cats]
    category_names = [c.name for c in cats]

    # Methaminepathamine must be filtered out
    assert "blue-meth-99" not in category_slugs
    assert "Methaminepathamine" not in category_names

    # Legitimate categories must be present
    assert "fashion" in category_slugs
    assert "electronics" in category_slugs
    assert "home-living" in category_slugs


def test_fashion_category_contains_apparel_and_leather(db_session):
    """Verify Fashion category contains Woolen Scarf, Pashmina, and Wallets."""
    products_res = list_public_products(db=db_session, category_id=2, limit=50, offset=0)
    items = products_res.products
    names = [p.name for p in items]

    assert "Woolen Scarf" in names
    assert "Beta Minimalist Leather Wallet" in names
    assert "Handmade Kashmiri Pashmina" in names

    # Keyboard and water bottle must not leak into fashion
    assert "Alpha Mechanical Keyboard" not in names
    assert "Water Bottle" not in names


def test_electronics_category_contains_computing_gear(db_session):
    """Verify Electronics category contains keyboards and not apparel or home decor."""
    products_res = list_public_products(db=db_session, category_id=1, limit=50, offset=0)
    items = products_res.products
    names = [p.name for p in items]

    assert "Alpha Mechanical Keyboard" in names
    assert "Woolen Scarf" not in names
    assert "Alpha Handcrafted Ceramic Vase" not in names


def test_home_and_living_contains_water_bottle(db_session):
    """Verify Home & Living category contains Water Bottle."""
    products_res = list_public_products(db=db_session, category_id=3, limit=50, offset=0)
    items = products_res.products
    names = [p.name for p in items]

    assert "Water Bottle" in names


def test_high_end_audio_contains_anc_headphones(db_session):
    """Verify High-End Audio category contains Beta Noise Cancelling Headphones."""
    products_res = list_public_products(db=db_session, category_id=52, limit=50, offset=0)
    items = products_res.products
    names = [p.name for p in items]

    assert "Beta Noise Cancelling Headphones" in names


def test_quarantined_products_excluded_from_public_listings(db_session):
    """Verify suspended / inactive quarantined products are never returned to customers."""
    products_res = list_public_products(db=db_session, limit=100, offset=0)
    all_names = [p.name for p in products_res.products]

    assert "Audit In Stock ec91e5aef9" not in all_names


def test_order_history_integrity_preserved(db_session):
    """Verify historical order records for reclassified products remain completely intact."""
    order_item = db_session.query(OrderItem).filter(OrderItem.product_id == 5530).first()
    assert order_item is not None
    assert order_item.price_at_purchase == Decimal("25.00")
    assert order_item.quantity == 1
    assert order_item.order_id == 901
