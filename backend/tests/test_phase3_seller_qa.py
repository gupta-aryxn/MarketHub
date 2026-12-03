"""
Phase 3 Seller Dashboard Optimization - Functional QA Test Suite
Tests:
1. Bulk Price Update: Percentage adjustment (category-specific and store-wide)
2. Bulk Price Update: Fixed amount adjustment
3. Search Outbox Synchronization (transactional event emission for search engine sync)
4. Awaiting Fulfillment Filter: Query mapping for PENDING, PROCESSING, READY_TO_SHIP
5. Inventory Adjustments & Audit Trail creation
"""

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.api.routes.seller import (  # noqa: E402
    BulkPriceUpdatePayload,
    InventoryAdjustmentCreate,
    SellerContext,
    adjust_inventory_stock,
    bulk_update_product_prices,
    list_seller_orders,
)
from app.core.auth import hash_password  # noqa: E402
from app.db.session import Base  # noqa: E402
from app.models import (  # noqa: E402
    Category,
    InventoryAdjustment,
    Order,
    OrderItem,
    Product,
    ProductVariant,
    SearchSyncOutbox,
    SellerApplication,
    SellerAuditLog,
    User,
)


@pytest.fixture
def qa_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Create all required tables
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            SellerApplication.__table__,
            Category.__table__,
            Product.__table__,
            ProductVariant.__table__,
            Order.__table__,
            OrderItem.__table__,
            InventoryAdjustment.__table__,
            SearchSyncOutbox.__table__,
            SellerAuditLog.__table__,
        ],
    )
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()

    # Seed Seller
    seller = User(
        id=101,
        email="test_seller@markethub.com",
        name="Artisan Boutique",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    session.add(seller)
    session.flush()

    app = SellerApplication(
        id=1,
        user_id=101,
        shop_name="Artisan Boutique",
        status="APPROVED",
    )
    session.add(app)
    session.flush()

    # Seed Categories
    cat1 = Category(id=1, name="Artisan Ceramics", slug="artisan-ceramics")
    cat2 = Category(id=2, name="Handmade Textiles", slug="handmade-textiles")
    session.add_all([cat1, cat2])
    session.flush()

    # Seed Products for Seller 101
    p1 = Product(
        id=1001,
        name="Handmade Terracotta Cup",
        seller_id=101,
        category_id=1,
        price=100.0,
        stock_quantity=20,
        is_active=True,
    )
    p2 = Product(
        id=1002,
        name="Glazed Ceramic Plate",
        seller_id=101,
        category_id=1,
        price=200.0,
        stock_quantity=15,
        is_active=True,
    )
    p3 = Product(
        id=1003,
        name="Linen Table Runner",
        seller_id=101,
        category_id=2,
        price=500.0,
        stock_quantity=10,
        is_active=True,
    )
    session.add_all([p1, p2, p3])

    # Seed Orders and OrderItems
    order1 = Order(
        id=501,
        buyer_id=201,
        customer_name="Jane Buyer",
        customer_email="jane@example.com",
        shipping_address="123 Boutique St",
        total_amount=500.0,
        status="CONFIRMED",
    )
    order2 = Order(
        id=502,
        buyer_id=202,
        customer_name="Bob Customer",
        customer_email="bob@example.com",
        shipping_address="456 Artisan Rd",
        total_amount=300.0,
        status="CONFIRMED",
    )
    session.add_all([order1, order2])
    session.flush()

    item_pending = OrderItem(
        id=601,
        order_id=501,
        product_id=1001,
        seller_id=101,
        quantity=2,
        price_at_purchase=100.0,
        fulfillment_status="PENDING",
    )
    item_processing = OrderItem(
        id=602,
        order_id=501,
        product_id=1002,
        seller_id=101,
        quantity=1,
        price_at_purchase=200.0,
        fulfillment_status="PROCESSING",
    )
    item_ready = OrderItem(
        id=603,
        order_id=501,
        product_id=1003,
        seller_id=101,
        quantity=1,
        price_at_purchase=500.0,
        fulfillment_status="READY_TO_SHIP",
    )
    item_shipped = OrderItem(
        id=604,
        order_id=502,
        product_id=1001,
        seller_id=101,
        quantity=1,
        price_at_purchase=100.0,
        fulfillment_status="SHIPPED",
    )
    item_delivered = OrderItem(
        id=605,
        order_id=502,
        product_id=1002,
        seller_id=101,
        quantity=1,
        price_at_purchase=200.0,
        fulfillment_status="DELIVERED",
    )
    session.add_all([item_pending, item_processing, item_ready, item_shipped, item_delivered])

    session.commit()
    yield session
    session.close()


def get_test_seller_context(db):
    user = db.query(User).filter_by(id=101).first()
    app = db.query(SellerApplication).filter_by(user_id=101).first()
    return SellerContext(user=user, application=app)


def test_bulk_price_percentage_update_category(qa_db):
    """Test category-specific percentage price increase (+10% on Category 1)."""
    seller = get_test_seller_context(qa_db)
    payload = BulkPriceUpdatePayload(
        category_id=1,
        percentage_change=10.0,
    )
    res = bulk_update_product_prices(payload=payload, seller=seller, db=qa_db)
    assert res["updated_count"] == 2

    # Check that category 1 products increased by 10%
    p1 = qa_db.query(Product).filter_by(id=1001).first()
    p2 = qa_db.query(Product).filter_by(id=1002).first()
    p3 = qa_db.query(Product).filter_by(id=1003).first()

    assert p1.price == 110.0  # 100 + 10%
    assert p2.price == 220.0  # 200 + 10%
    assert p3.price == 500.0  # Unchanged in Category 2


def test_bulk_price_fixed_update_storewide(qa_db):
    """Test store-wide fixed amount discount (-₹25 on all products)."""
    seller = get_test_seller_context(qa_db)
    payload = BulkPriceUpdatePayload(
        category_id=None,  # Store-wide
        fixed_change=-25.0,
    )
    res = bulk_update_product_prices(payload=payload, seller=seller, db=qa_db)
    assert res["updated_count"] == 3

    p1 = qa_db.query(Product).filter_by(id=1001).first()
    p2 = qa_db.query(Product).filter_by(id=1002).first()
    p3 = qa_db.query(Product).filter_by(id=1003).first()

    assert p1.price == 75.0   # 100 - 25
    assert p2.price == 175.0  # 200 - 25
    assert p3.price == 475.0  # 500 - 25


def test_search_outbox_event_generation(qa_db):
    """Verify SearchSyncOutbox records are created when bulk price update runs."""
    seller = get_test_seller_context(qa_db)
    # Clear any preexisting outbox events
    qa_db.query(SearchSyncOutbox).delete()
    qa_db.commit()

    payload = BulkPriceUpdatePayload(
        category_id=2,
        percentage_change=5.0,
    )
    res = bulk_update_product_prices(payload=payload, seller=seller, db=qa_db)
    assert res["updated_count"] == 1

    events = qa_db.query(SearchSyncOutbox).all()
    assert len(events) == 1
    assert events[0].entity_id == 1003
    assert events[0].action == "SYNC_PRODUCT"
    assert events[0].status == "PENDING"


def test_awaiting_fulfillment_filter(qa_db):
    """Verify list_seller_orders with status='AWAITING_FULFILLMENT' returns PENDING, PROCESSING, READY_TO_SHIP."""
    seller = get_test_seller_context(qa_db)

    res = list_seller_orders(
        status="AWAITING_FULFILLMENT",
        search=None,
        limit=10,
        offset=0,
        seller=seller,
        db=qa_db,
    )

    order_items = res["orders"]
    assert res["total"] == 3
    assert len(order_items) == 3

    statuses = {item["fulfillment_status"] for item in order_items}
    assert statuses == {"PENDING", "PROCESSING", "READY_TO_SHIP"}
    assert "SHIPPED" not in statuses
    assert "DELIVERED" not in statuses


def test_inventory_adjustment_and_audit_history(qa_db):
    """Test stock adjustment creation and audit trail logging in InventoryAdjustment."""
    seller = get_test_seller_context(qa_db)
    p1 = qa_db.query(Product).filter_by(id=1001).first()
    initial_stock = p1.stock_quantity  # 20

    # Adjust stock +15
    adj_payload = InventoryAdjustmentCreate(
        change_quantity=15,
        reason="RESTOCK",
        notes="Shipment arrival batch #44",
    )
    res = adjust_inventory_stock(
        product_id=1001,
        adj_data=adj_payload,
        seller=seller,
        db=qa_db,
    )

    assert res.new_stock == 35

    # Verify audit log entry
    log = qa_db.query(InventoryAdjustment).filter_by(product_id=1001).order_by(InventoryAdjustment.id.desc()).first()
    assert log is not None
    assert log.change_quantity == 15
    assert log.previous_stock == initial_stock
    assert log.new_stock == 35
    assert log.reason == "RESTOCK"
    assert log.notes == "Shipment arrival batch #44"
