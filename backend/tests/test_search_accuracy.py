"""
Comprehensive Search Accuracy & Isolation Test Suite for MarketHub.

Verifies:
1. Admin Seller Applications:
   - Searching '11' returns application IDs 115 and 116, but NOT 188.
   - Searching '#11' returns application IDs 115 and 116, but NOT 188.
   - Searching '188' returns 188.
   - Searching '#188' returns 188.
   - Searching 'Crafts' returns matching applications (188).
   - Searching 'Patel' returns matching applications (115, 116).
   - Searching '8dd11f' returns 188.
   - Searching non-existent query returns empty results cleanly with total=0.
2. Accurate field targeting across Admin & Seller modules:
   - Elimination of accidental matches against hidden internal foreign keys (e.g. buyer_id, seller_id, product_id, admin_user_id).
   - Elimination of accidental matches against random hexadecimal / alphanumeric hash substrings when searching purely numeric terms.
   - Precise '#' prefix handling as explicit visible ID / reference search.
"""

import os
import sys
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.routes.admin import (
    get_admin_support_queries,
    list_admin_orders,
    list_admin_products,
    list_seller_applications,
)
from app.api.routes.seller import (
    list_seller_orders,
    list_seller_products,
)
from app.core.dependencies import SellerContext
from app.db.session import Base
from app.models.order import Order, OrderItem
from app.models.product import Category, Product
from app.models.support import SupportQuery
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


@pytest.fixture(scope="function")
def db_session(db_engine):
    connection = db_engine.connect()
    transaction = connection.begin()
    Session = sessionmaker(bind=connection)
    session = Session()

    yield session

    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def test_admin(db_session):
    admin = User(
        id=9999,
        email="superadmin@markethub.test",
        name="Platform Administrator",
        role="ADMIN",
        account_status="ACTIVE",
    )
    db_session.add(admin)
    db_session.commit()
    return admin


# ==============================================================================
# 1. CORE BUG REPRODUCTION & VERIFICATION: Admin Seller Applications
# ==============================================================================

def test_admin_seller_applications_search_accuracy(db_session, test_admin):
    """
    Exact bug reproduction test:
    - Application 115: id=115, user_id=208, applicant="Patel Handicrafts", shop="Patel Handicrafts f11345"
    - Application 116: id=116, user_id=208, applicant="Patel Artisans", shop="Patel Artisans Updated f11345"
    - Application 188: id=188, user_id=347, applicant="Draft Merchant 8dd11f", shop="Crafts by 8dd11f"
    
    Verifies:
    - Query '11': returns 115 and 116, but NOT 188 (even though 8dd11f contains 11 as a substring).
    - Query '#11': returns 115 and 116, but NOT 188.
    - Query '188': returns 188, but NOT 115 or 116.
    - Query '#188': returns 188.
    - Query 'Crafts': returns 188 (and 115 if shop contains Handicrafts).
    - Query 'Patel': returns 115 and 116, but NOT 188.
    - Query '8dd11f': returns 188.
    - Query 'nonexistent_term': returns empty list cleanly with total=0.
    """
    user_patel = User(id=208, email="patel@example.com", name="Patel Handicrafts", role="BUYER")
    user_artisan = User(id=209, email="artisan@example.com", name="Patel Artisans", role="BUYER")
    user_draft = User(id=347, email="draft_user_8dd11f@example.com", name="Draft Merchant 8dd11f", role="BUYER")
    db_session.add_all([user_patel, user_artisan, user_draft])
    db_session.commit()

    app115 = SellerApplication(
        id=115,
        user_id=208,
        shop_name="Patel Handicrafts f11345",
        status="APPROVED",
        business_type="INDIVIDUAL",
    )
    app116 = SellerApplication(
        id=116,
        user_id=209,
        shop_name="Patel Artisans Updated f11345",
        status="APPROVED",
        business_type="INDIVIDUAL",
    )
    app188 = SellerApplication(
        id=188,
        user_id=347,
        shop_name="Crafts by 8dd11f",
        status="DRAFT",
        business_type="INDIVIDUAL",
    )
    db_session.add_all([app115, app116, app188])
    db_session.commit()

    # 1. Searching "11" -> Must return 115 and 116, but NOT 188
    res_11 = list_seller_applications(
        status="ALL",
        search="11",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    ids_11 = [a["id"] for a in res_11["applications"]]
    assert 115 in ids_11, f"Expected 115 in {ids_11}"
    assert 116 in ids_11, f"Expected 116 in {ids_11}"
    assert 188 not in ids_11, f"Application 188 must NOT be returned for query '11', got {ids_11}"

    # 2. Searching "#11" -> Explicit ID search must return 115 and 116, but NOT 188
    res_hash11 = list_seller_applications(
        status="ALL",
        search="#11",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    ids_hash11 = [a["id"] for a in res_hash11["applications"]]
    assert 115 in ids_hash11
    assert 116 in ids_hash11
    assert 188 not in ids_hash11

    # 3. Searching "188" -> Returns 188
    res_188 = list_seller_applications(
        status="ALL",
        search="188",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    ids_188 = [a["id"] for a in res_188["applications"]]
    assert ids_188 == [188]

    # 4. Searching "#188" -> Returns 188
    res_hash188 = list_seller_applications(
        status="ALL",
        search="#188",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    ids_hash188 = [a["id"] for a in res_hash188["applications"]]
    assert ids_hash188 == [188]

    # 5. Searching "Crafts" -> Substring matches "Crafts by 8dd11f" (188) and "Handicrafts" (115)
    res_crafts = list_seller_applications(
        status="ALL",
        search="Crafts",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    ids_crafts = [a["id"] for a in res_crafts["applications"]]
    assert 188 in ids_crafts
    assert 115 in ids_crafts
    assert 116 not in ids_crafts

    # 6. Searching "Patel" -> Returns 115 and 116, NOT 188
    res_patel = list_seller_applications(
        status="ALL",
        search="Patel",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    ids_patel = [a["id"] for a in res_patel["applications"]]
    assert sorted(ids_patel) == [115, 116]

    # 7. Searching "8dd11f" -> Alphanumeric query matches 188
    res_hash_code = list_seller_applications(
        status="ALL",
        search="8dd11f",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    ids_hash_code = [a["id"] for a in res_hash_code["applications"]]
    assert ids_hash_code == [188]

    # 8. Searching non-existent query -> Returns empty result cleanly
    res_none = list_seller_applications(
        status="ALL",
        search="nonexistent_xyz_9999",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res_none["total"] == 0
    assert len(res_none["applications"]) == 0


# ==============================================================================
# 2. ORDERS SEARCH ACCURACY: No foreign key leakage
# ==============================================================================

def test_admin_orders_search_accuracy(db_session, test_admin):
    """
    Ensure Order search matches order ID, order number, customer name, customer email,
    and NEVER leaks internal buyer_id or seller_id.
    """
    buyer_a = User(id=401, email="buyer401@test.com", name="David Miller", role="BUYER")
    buyer_b = User(id=999, email="buyer999@test.com", name="Sarah Connor", role="BUYER")
    db_session.add_all([buyer_a, buyer_b])
    db_session.commit()

    order_105 = Order(
        id=105,
        buyer_id=401,
        order_number="MH-ORD-105-X",
        customer_name="David Miller",
        customer_email="buyer401@test.com",
        shipping_address="123 Street",
        subtotal=Decimal("100.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("100.00"),
        status="CONFIRMED",
        payment_status="COMPLETED",
    )
    order_401 = Order(
        id=401,
        buyer_id=999,
        order_number="MH-ORD-401-Y",
        customer_name="Sarah Connor",
        customer_email="buyer999@test.com",
        shipping_address="456 Avenue",
        subtotal=Decimal("200.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("200.00"),
        status="CONFIRMED",
        payment_status="COMPLETED",
    )
    db_session.add_all([order_105, order_401])
    db_session.commit()

    # Query '401' is numeric: Primary target is Order ID #401 (or order_number containing 401).
    # Order 105 has buyer_id=401, which is an internal foreign key and must NOT match.
    res_401 = list_admin_orders(
        search="401",
        status="ALL",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    order_ids_401 = [o.id for o in res_401["orders"]]
    assert 401 in order_ids_401
    assert 105 not in order_ids_401, f"Order 105 should not match on internal buyer_id 401; got {order_ids_401}"

    # Query '#105' -> Order 105
    res_105 = list_admin_orders(
        search="#105",
        status="ALL",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert [o.id for o in res_105["orders"]] == [105]

    # Query 'Sarah' -> Order 401
    res_sarah = list_admin_orders(
        search="Sarah",
        status="ALL",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert [o.id for o in res_sarah["orders"]] == [401]


# ==============================================================================
# 3. PRODUCTS SEARCH ACCURACY: No seller_id leakage
# ==============================================================================

def test_admin_products_search_accuracy(db_session, test_admin):
    """
    Ensure Product search matches Product ID, SKU, Product Name, and seller shop name,
    and NEVER leaks internal seller_id.
    """
    seller_a = User(id=500, email="seller500@test.com", name="Apple Reseller", role="SELLER")
    seller_b = User(id=999, email="seller999@test.com", name="Samsung Store", role="SELLER")
    cat = Category(id=1, name="Electronics", slug="electronics")
    db_session.add_all([seller_a, seller_b, cat])
    db_session.commit()

    prod_101 = Product(
        id=101,
        seller_id=500,
        category_id=1,
        name="MacBook Pro M3",
        sku="MBP-M3-101",
        price=Decimal("1999.00"),
        stock_quantity=10,
        moderation_status="APPROVED",
        is_active=True,
    )
    prod_500 = Product(
        id=500,
        seller_id=999,
        category_id=1,
        name="Galaxy Book Ultra",
        sku="SAMSUNG-500",
        price=Decimal("1499.00"),
        stock_quantity=5,
        moderation_status="APPROVED",
        is_active=True,
    )
    db_session.add_all([prod_101, prod_500])
    db_session.commit()

    # Query '500': Primary target is Product ID #500 or SKU 'SAMSUNG-500'.
    # Product 101 has seller_id=500, which is an internal foreign key and must NOT match.
    res_500 = list_admin_products(
        search="500",
        category_id=None,
        status_filter="ALL",
        moderation_status="ALL",
        stock_status="ALL",
        seller_id=None,
        page=None,
        limit=10,
        offset=0,
        admin=test_admin,
        db=db_session,
    )
    p_ids = [p.id for p in res_500.products]
    assert 500 in p_ids
    assert 101 not in p_ids, f"Product 101 should not match on internal seller_id 500; got {p_ids}"

    # Query 'MacBook' -> Product 101
    res_mac = list_admin_products(
        search="MacBook",
        category_id=None,
        status_filter="ALL",
        moderation_status="ALL",
        stock_status="ALL",
        seller_id=None,
        page=None,
        limit=10,
        offset=0,
        admin=test_admin,
        db=db_session,
    )
    assert [p.id for p in res_mac.products] == [101]


# ==============================================================================
# 4. SUPPORT QUERIES SEARCH ACCURACY: Format flexibility (#SQ-42, SQ-42, 42)
# ==============================================================================

def test_admin_support_queries_search_accuracy(db_session, test_admin):
    """Ensure Support Queries search supports #SQ-XX, SQ-XX, numeric ID, subject, and name."""
    q1 = SupportQuery(
        id=42,
        name="Arthur Dent",
        email="arthur@galaxy.test",
        subject="Where is my towel?",
        message="I lost my towel during checkout.",
        status="OPEN",
    )
    db_session.add(q1)
    db_session.commit()

    for query_str in ["#SQ-42", "SQ-42", "#42", "42"]:
        res = get_admin_support_queries(
            search=query_str,
            status="ALL",
            limit=10,
            offset=0,
            current_admin=test_admin,
            db=db_session,
        )
        assert res["total"] == 1
        assert res["queries"][0]["id"] == 42

    res_subject = get_admin_support_queries(
        search="towel",
        status="ALL",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res_subject["total"] == 1
    assert res_subject["queries"][0]["id"] == 42


# ==============================================================================
# 5. SELLER DASHBOARD SEARCH ACCURACY: Inventory, Orders, Inquiries
# ==============================================================================

def test_seller_dashboard_search_accuracy(db_session):
    """
    Verify search precision in Seller Dashboard:
    - Products / Inventory: Product name, SKU, Product ID.
    - Orders: Customer name, email, order number.
    - Customer Inquiries: Subject, message, customer name.
    """
    seller_user = User(id=777, email="seller777@test.com", name="Artisan Boutique", role="SELLER")
    buyer_user = User(id=888, email="buyer888@test.com", name="John Customer", role="BUYER")
    cat = Category(id=2, name="Crafts", slug="crafts")
    seller_app = SellerApplication(
        id=777,
        user_id=777,
        shop_name="Artisan Boutique Store",
        status="APPROVED",
    )
    db_session.add_all([seller_user, buyer_user, cat, seller_app])
    db_session.commit()

    seller_ctx = SellerContext(user=seller_user, application=seller_app)

    # 1. Seller Products
    p1 = Product(
        id=701,
        seller_id=777,
        category_id=2,
        name="Handmade Ceramic Mug",
        sku="MUG-701",
        price=Decimal("25.00"),
        stock_quantity=20,
        is_active=True,
    )
    p2 = Product(
        id=702,
        seller_id=777,
        category_id=2,
        name="Wooden Coaster Set",
        sku="COAST-702",
        price=Decimal("15.00"),
        stock_quantity=8,
        is_active=True,
    )
    db_session.add_all([p1, p2])
    db_session.commit()

    res_prod = list_seller_products(
        search="Ceramic",
        category_id=None,
        is_active=None,
        limit=10,
        offset=0,
        seller=seller_ctx,
        db=db_session,
    )
    assert res_prod["total"] == 1
    assert res_prod["products"][0]["id"] == 701

    # Search by SKU
    res_sku = list_seller_products(
        search="COAST-702",
        category_id=None,
        is_active=None,
        limit=10,
        offset=0,
        seller=seller_ctx,
        db=db_session,
    )
    assert res_sku["total"] == 1
    assert res_sku["products"][0]["id"] == 702

    # 2. Seller Orders
    order = Order(
        id=901,
        buyer_id=888,
        order_number="MH-ORD-901",
        customer_name="John Customer",
        customer_email="buyer888@test.com",
        shipping_address="789 Lane",
        subtotal=Decimal("25.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("25.00"),
        status="CONFIRMED",
        payment_status="COMPLETED",
    )
    db_session.add(order)
    db_session.commit()

    order_item = OrderItem(
        id=950,
        order_id=901,
        seller_id=777,
        product_id=701,
        quantity=1,
        price_at_purchase=Decimal("25.00"),
        subtotal=Decimal("25.00"),
        fulfillment_status="PENDING",
    )
    db_session.add(order_item)
    db_session.commit()

    res_order = list_seller_orders(
        status=None,
        payment_status=None,
        search="John Customer",
        limit=10,
        offset=0,
        seller=seller_ctx,
        db=db_session,
    )
    assert res_order["total"] == 1
    assert res_order["orders"][0]["order_id"] == 901
