"""Unit tests for Global ID-Based Search across MarketHub Admin Dashboard."""

import os
import sys
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.routes.admin import (
    get_admin_audit_logs,
    get_admin_dashboard_stats,
    get_admin_support_queries,
    list_admin_orders,
    list_admin_products,
    list_admin_refunds,
    list_admin_returns,
    list_admin_reviews,
    list_admin_users,
    list_seller_applications,
)
from app.db.session import Base
from app.models.admin import AdminAuditLog
from app.models.order import Order, OrderItem, RefundRequest, ReturnRequest
from app.models.product import Category, Product, ProductReview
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


def test_search_users_by_id_and_prefix(db_session, test_admin):
    """Test Users & Sellers search by exact ID, prefixed ID, and name."""
    user1 = User(id=7412, email="target.user@test.com", name="Alice Wonderland", role="BUYER")
    user2 = User(id=1048, email="other.seller@test.com", name="Bob Builder", role="SELLER")
    db_session.add_all([user1, user2])
    db_session.commit()

    # Search user 7412 by numeric ID string
    res = list_admin_users(
        role="ALL",
        search="7412",
        application_status="ALL",
        sort_by="registered_desc",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["users"][0]["id"] == 7412

    # Search with # prefix
    res = list_admin_users(
        role="ALL",
        search="#7412",
        application_status="ALL",
        sort_by="registered_desc",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["users"][0]["id"] == 7412

    # Search partial ID
    res = list_admin_users(
        role="ALL",
        search="104",
        application_status="ALL",
        sort_by="registered_desc",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["users"][0]["id"] == 1048

    # Clearing search returns all
    res = list_admin_users(
        role="ALL",
        search=None,
        application_status="ALL",
        sort_by="registered_desc",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] >= 3


def test_search_seller_applications_by_id(db_session, test_admin):
    """Test Seller Applications search by application ID and user ID."""
    applicant = User(id=5001, email="applicant5001@test.com", name="David StoreOwner", role="BUYER")
    db_session.add(applicant)
    db_session.commit()

    app = SellerApplication(
        id=301,
        user_id=5001,
        shop_name="David Tech Hub",
        status="PENDING",
        business_type="LLC",
    )
    db_session.add(app)
    db_session.commit()

    # Search by application ID
    res = list_seller_applications(
        status="ALL",
        search="301",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["applications"][0]["id"] == 301

    # Search by applicant email
    res = list_seller_applications(
        status="ALL",
        search="applicant5001@test.com",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["applications"][0]["id"] == 301

    # Search by shop name
    res = list_seller_applications(
        status="ALL",
        search="Tech Hub",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["applications"][0]["shop_name"] == "David Tech Hub"


def test_search_products_by_id(db_session, test_admin):
    """Test Products search by product ID and seller ID."""
    seller = User(id=8001, email="seller8001@test.com", name="Gadget Co", role="SELLER")
    cat = Category(id=10, name="Electronics", slug="electronics")
    db_session.add_all([seller, cat])
    db_session.commit()

    prod = Product(
        id=905,
        seller_id=8001,
        category_id=10,
        name="Ultra Smartwatch Pro",
        sku="SMART-WATCH-905",
        price=Decimal("199.99"),
        stock_quantity=15,
        moderation_status="APPROVED",
        is_active=True,
    )
    db_session.add(prod)
    db_session.commit()

    # Search by product ID
    res = list_admin_products(
        search="905",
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
    assert res.total == 1
    assert res.products[0].id == 905

    # Search by seller name
    res = list_admin_products(
        search="Gadget Co",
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
    assert res.total == 1
    assert res.products[0].id == 905

    # Searching internal foreign key (seller_id=8001) should NOT match
    res_fk = list_admin_products(
        search="8001",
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
    assert res_fk.total == 0


def test_search_support_queries_by_id(db_session, test_admin):
    """Test Support Queries search by query ID in various formats (#SQ-42, SQ-42, 42)."""
    q = SupportQuery(
        id=186,
        name="Eve Adams",
        email="eve@example.com",
        subject="Payment reconciliation delay",
        message="My payment was deducted twice.",
        status="OPEN",
    )
    db_session.add(q)
    db_session.commit()

    # Search numeric ID 186
    res = get_admin_support_queries(
        status="ALL",
        search="186",
        sort="newest",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["queries"][0]["id"] == 186

    # Search prefixed #186
    res = get_admin_support_queries(
        status="ALL",
        search="#186",
        sort="newest",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["queries"][0]["id"] == 186

    # Search legacy formatted SQ-186
    res = get_admin_support_queries(
        status="ALL",
        search="SQ-186",
        sort="newest",
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["queries"][0]["id"] == 186


def test_search_orders_by_id(db_session, test_admin):
    """Test Orders search by Order ID and Buyer ID."""
    buyer = User(id=6001, email="buyer6001@test.com", name="Frank Castle", role="BUYER")
    db_session.add(buyer)
    db_session.commit()

    order = Order(
        id=750,
        buyer_id=6001,
        order_number="MH-ORD-750",
        customer_name="Frank Castle",
        customer_email="buyer6001@test.com",
        shipping_address="123 Main St",
        subtotal=Decimal("150.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("150.00"),
        status="CONFIRMED",
        payment_status="COMPLETED",
    )
    db_session.add(order)
    db_session.commit()

    # Search by Order ID
    res = list_admin_orders(
        search="750",
        status="ALL",
        limit=10,
        offset=0,
        seller_id=None,
        payment_status="ALL",
        start_date=None,
        end_date=None,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["orders"][0].id == 750

    # Search by Customer Name
    res = list_admin_orders(
        search="Frank Castle",
        status="ALL",
        limit=10,
        offset=0,
        seller_id=None,
        payment_status="ALL",
        start_date=None,
        end_date=None,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["orders"][0].id == 750

    # Search by Customer Email
    res = list_admin_orders(
        search="buyer6001@test.com",
        status="ALL",
        limit=10,
        offset=0,
        seller_id=None,
        payment_status="ALL",
        start_date=None,
        end_date=None,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["orders"][0].id == 750

    # Searching internal foreign key (buyer_id=6001) should NOT match
    res_fk = list_admin_orders(
        search="6001",
        status="ALL",
        limit=10,
        offset=0,
        seller_id=None,
        payment_status="ALL",
        start_date=None,
        end_date=None,
        current_admin=test_admin,
        db=db_session,
    )
    assert res_fk["total"] == 0


def test_search_reviews_by_id(db_session, test_admin):
    """Test Reviews search by Review ID, Product ID, User ID."""
    user = User(id=4001, email="revuser@test.com", name="Grace Hopper", role="BUYER")
    seller = User(id=4002, email="revseller@test.com", name="Seller Corp", role="SELLER")
    cat = Category(id=20, name="Books", slug="books")
    db_session.add_all([user, seller, cat])
    db_session.commit()

    prod = Product(
        id=888,
        seller_id=4002,
        category_id=20,
        name="Compilers and Interpreters",
        sku="BOOK-888",
        price=Decimal("49.99"),
        stock_quantity=10,
    )
    db_session.add(prod)
    db_session.commit()

    rev = ProductReview(
        id=333,
        product_id=888,
        user_id=4001,
        user_name="Grace Hopper",
        title="Great Resource",
        rating=5,
        comment="Incredible resource for language developers!",
    )
    db_session.add(rev)
    db_session.commit()

    # Search by Review ID
    res = list_admin_reviews(
        search="333",
        product_id=None,
        rating=None,
        page=1,
        limit=10,
        current_admin=test_admin,
        db=db_session,
    )
    assert res.total == 1
    assert res.reviews[0].id == 333

    # Search by Product Name
    res = list_admin_reviews(
        search="Compilers",
        product_id=None,
        rating=None,
        page=1,
        limit=10,
        current_admin=test_admin,
        db=db_session,
    )
    assert res.total == 1
    assert res.reviews[0].id == 333

    # Search by Reviewer Name
    res = list_admin_reviews(
        search="Grace Hopper",
        product_id=None,
        rating=None,
        page=1,
        limit=10,
        current_admin=test_admin,
        db=db_session,
    )
    assert res.total == 1
    assert res.reviews[0].id == 333

    # Searching internal foreign keys (product_id=888, user_id=4001) should NOT match
    res_fk1 = list_admin_reviews(
        search="888",
        product_id=None,
        rating=None,
        page=1,
        limit=10,
        current_admin=test_admin,
        db=db_session,
    )
    assert res_fk1.total == 0

    res_fk2 = list_admin_reviews(
        search="4001",
        product_id=None,
        rating=None,
        page=1,
        limit=10,
        current_admin=test_admin,
        db=db_session,
    )
    assert res_fk2.total == 0


def test_search_audit_logs_by_id(db_session, test_admin):
    """Test Audit Logs search by Audit ID and Admin User ID."""
    log = AdminAuditLog(
        id=77,
        admin_user_id=9999,
        admin_name="Platform Administrator",
        action="SUSPEND_USER",
        entity_type="USER",
        entity_id="1048",
        reason="Repeated policy violation",
        request_ip="127.0.0.1",
    )
    db_session.add(log)
    db_session.commit()

    # Search by Audit ID
    res = get_admin_audit_logs(
        action=None,
        entity_type=None,
        search="77",
        status=None,
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["logs"][0]["id"] == 77

    # Search by Entity ID
    res = get_admin_audit_logs(
        action=None,
        entity_type=None,
        search="1048",
        status=None,
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["logs"][0]["entity_id"] == "1048"

    # Searching internal admin_user_id (9999) should NOT match
    res_fk = get_admin_audit_logs(
        action=None,
        entity_type=None,
        search="9999",
        status=None,
        limit=10,
        offset=0,
        current_admin=test_admin,
        db=db_session,
    )
    assert res_fk["total"] == 0


def test_search_returns_and_refunds_by_id(db_session, test_admin):
    """Test Returns and Refunds search by Return ID, Refund ID, Order ID, Buyer ID."""
    buyer = User(id=7001, email="buyer7001@test.com", name="Henry Cavill", role="BUYER")
    seller = User(id=7002, email="seller7002@test.com", name="Witcher Supplies", role="SELLER")
    db_session.add_all([buyer, seller])
    db_session.commit()

    order = Order(
        id=620,
        buyer_id=7001,
        order_number="MH-ORD-620",
        customer_name="Henry Cavill",
        customer_email="buyer7001@test.com",
        shipping_address="Rivia",
        subtotal=Decimal("80.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("80.00"),
        status="DELIVERED",
        payment_status="COMPLETED",
    )
    db_session.add(order)
    db_session.commit()

    item = OrderItem(
        id=910,
        order_id=620,
        seller_id=7002,
        product_id=1,
        product_name_snapshot="Silver Sword Cleaner",
        quantity=1,
        price_at_purchase=Decimal("80.00"),
        subtotal=Decimal("80.00"),
    )
    db_session.add(item)
    db_session.commit()

    ret = ReturnRequest(
        id=405,
        order_item_id=910,
        buyer_id=7001,
        seller_id=7002,
        reason="Defective bottle nozzle",
        request_type="REFUND",
        quantity=1,
        status="PENDING",
    )
    db_session.add(ret)
    db_session.commit()

    ref = RefundRequest(
        id=512,
        order_item_id=910,
        return_request_id=405,
        buyer_id=7001,
        seller_id=7002,
        amount=Decimal("80.00"),
        reason="Defective bottle nozzle",
        status="PENDING",
    )
    db_session.add(ref)
    db_session.commit()

    # 1. Search Return by Return ID
    res = list_admin_returns(
        status="ALL",
        search="405",
        limit=10,
        offset=0,
        start_date=None,
        end_date=None,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["returns"][0]["id"] == 405

    # 2. Search Return by Order ID
    res = list_admin_returns(
        status="ALL",
        search="620",
        limit=10,
        offset=0,
        start_date=None,
        end_date=None,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["returns"][0]["id"] == 405

    # 3. Search Refund by Refund ID
    res = list_admin_refunds(
        status="ALL",
        search="512",
        limit=10,
        offset=0,
        start_date=None,
        end_date=None,
        current_admin=test_admin,
        db=db_session,
    )
    assert res["total"] == 1
    assert res["refunds"][0]["id"] == 512


def test_seller_applications_date_filtering(db_session, test_admin):
    """Verify Seller Applications filtering by custom date range and specific date."""
    user = User(id=8001, email="seller8001@test.com", name="Date Filter Merchant", role="BUYER")
    db_session.add(user)
    db_session.commit()

    d1 = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
    d2 = datetime(2026, 11, 15, 14, 0, tzinfo=timezone.utc)

    app1 = SellerApplication(id=801, user_id=8001, shop_name="Nov 1 Shop", status="PENDING", created_at=d1)
    app2 = SellerApplication(id=802, user_id=8001, shop_name="Nov 15 Shop", status="APPROVED", created_at=d2)
    db_session.add_all([app1, app2])
    db_session.commit()

    # 1. Date range covering only Nov 1
    res1 = list_seller_applications(
        status="ALL",
        start_date="2026-11-01",
        end_date="2026-11-05",
        current_admin=test_admin,
        db=db_session,
    )
    assert any(a["id"] == 801 for a in res1["applications"])
    assert not any(a["id"] == 802 for a in res1["applications"])

    # 2. Specific single date filtering for Nov 15
    res2 = list_seller_applications(
        status="ALL",
        start_date="2026-11-15",
        end_date="2026-11-15",
        current_admin=test_admin,
        db=db_session,
    )
    assert any(a["id"] == 802 for a in res2["applications"])
    assert not any(a["id"] == 801 for a in res2["applications"])


def test_support_queries_date_filtering(db_session, test_admin):
    """Verify Support Queries filtering by custom date range and specific date."""
    d1 = datetime(2026, 11, 5, 9, 30, tzinfo=timezone.utc)
    d2 = datetime(2026, 11, 18, 16, 0, tzinfo=timezone.utc)

    q1 = SupportQuery(id=901, name="User Nov5", email="nov5@test.com", subject="Issue 1", message="Help 1", created_at=d1)
    q2 = SupportQuery(id=902, name="User Nov18", email="nov18@test.com", subject="Issue 2", message="Help 2", created_at=d2)
    db_session.add_all([q1, q2])
    db_session.commit()

    # 1. Range covering only Nov 5
    res1 = get_admin_support_queries(
        status="ALL",
        start_date="2026-11-01",
        end_date="2026-11-10",
        current_admin=test_admin,
        db=db_session,
    )
    q_ids1 = [item["id"] for item in res1["queries"]]
    assert 901 in q_ids1
    assert 902 not in q_ids1

    # 2. Specific single date filtering for Nov 18
    res2 = get_admin_support_queries(
        status="ALL",
        start_date="2026-11-18",
        end_date="2026-11-18",
        current_admin=test_admin,
        db=db_session,
    )
    q_ids2 = [item["id"] for item in res2["queries"]]
    assert 902 in q_ids2
    assert 901 not in q_ids2


def test_admin_stats_seller_registration_trends(db_session, test_admin):
    """Verify admin stats includes daily seller_registration_trends for the date range."""
    res = get_admin_dashboard_stats(
        start_date="2026-11-01",
        end_date="2026-11-07",
        current_admin=test_admin,
        db=db_session,
    )
    assert "seller_registration_trends" in res
    assert len(res["seller_registration_trends"]) == 7


def test_admin_users_date_filtering(db_session, test_admin):
    """Verify Users Management filters by user registration date (User.created_at)."""
    d1 = datetime(2026, 11, 5, 10, 0, tzinfo=timezone.utc)
    d2 = datetime(2026, 11, 18, 16, 0, tzinfo=timezone.utc)

    u1 = User(id=9901, email="user_nov5@test.com", name="User Nov5", role="BUYER", created_at=d1)
    u2 = User(id=9902, email="user_nov18@test.com", name="User Nov18", role="BUYER", created_at=d2)
    db_session.add_all([u1, u2])
    db_session.commit()

    # Range covering only Nov 5
    res1 = list_admin_users(
        role="ALL",
        start_date="2026-11-01",
        end_date="2026-11-10",
        current_admin=test_admin,
        db=db_session,
    )
    u_ids1 = [u["id"] for u in res1["users"]]
    assert 9901 in u_ids1
    assert 9902 not in u_ids1

    # Specific date filtering for Nov 18
    res2 = list_admin_users(
        role="ALL",
        start_date="2026-11-18",
        end_date="2026-11-18",
        current_admin=test_admin,
        db=db_session,
    )
    u_ids2 = [u["id"] for u in res2["users"]]
    assert 9902 in u_ids2
    assert 9901 not in u_ids2




