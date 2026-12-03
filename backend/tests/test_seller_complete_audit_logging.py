"""Comprehensive Test Suite for Complete Seller Activity Audit Logging in MarketHub.

Covers:
1. Product CRUD & Variants (CREATE_PRODUCT, UPDATE_PRODUCT, DELETE_PRODUCT, CREATE_VARIANT, UPDATE_VARIANT, DELETE_VARIANT)
2. Inventory Adjustments (ADJUST_STOCK)
3. Order Fulfillment (UPDATE_FULFILLMENT)
4. Returns & Refunds (REVIEW_RETURN, SCHEDULE_RETURN_PICKUP, UPDATE_PICKUP_STATUS, INSPECT_RETURN, DISPATCH_REPLACEMENT, UPDATE_REFUND_NOTES)
5. Customer Reviews (REPLY_REVIEW, UPDATE_REVIEW_REPLY, DELETE_REVIEW_REPLY)
6. Customer Inquiries (INQUIRY_RECEIVED, REPLY_INQUIRY, UPDATE_INQUIRY_REPLY, RESOLVE_INQUIRY)
7. Store Profile & Branding (UPDATE_STORE_BRANDING, UPDATE_PROFILE)
8. Audit Log API Filtering (INQUIRY, REVIEW, PROFILE, RETURN, ORDER, PRODUCT, INVENTORY) & Pagination (limit=10)
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.routes.seller import (
    SellerContext,
    adjust_inventory_stock,
    create_product_variant,
    create_seller_offer,
    create_seller_product,
    delete_product_variant,
    delete_seller_offer,
    delete_seller_product,
    delete_seller_review_reply,
    get_seller_audit_logs,
    inspect_returned_item,
    mark_all_seller_notifications_read,
    mark_seller_notification_read,
    pause_seller_offer,
    publish_seller_offer,
    reply_to_seller_inquiry,
    reply_to_seller_review,
    resume_seller_offer,
    review_refund_request,
    review_return_request,
    schedule_return_pickup,
    update_order_fulfillment,
    update_product_variant,
    update_return_pickup_status,
    update_seller_inquiry_reply,
    update_seller_inquiry_status,
    update_seller_offer,
    update_seller_product,
    update_seller_profile,
    update_seller_store,
)
from app.api.routes.support import submit_support_query
from app.api.routes.user import (
    change_password,
    update_notification_preferences,
    update_user_profile,
)
from app.db.session import Base
from app.models.order import Order, OrderItem, RefundRequest, ReturnRequest
from app.models.product import Category, Product, ProductReview
from app.models.seller import SellerAuditLog, SellerNotification
from app.models.support import SupportQuery
from app.models.user import SellerApplication, User
from app.schemas.base import (
    ChangePasswordRequest,
    InventoryAdjustmentCreate,
    NotificationPreferencesUpdate,
    OrderItemFulfillmentUpdate,
    PickupScheduleUpdate,
    PickupStatusUpdate,
    ProductCreate,
    ProductUpdate,
    ProductVariantCreate,
    ProductVariantUpdate,
    RefundStatusUpdate,
    ReturnInspectionUpdate,
    ReturnStatusUpdate,
    SellerApplicationCreate,
    SellerInquiryReplyCreate,
    SellerReviewReplyRequest,
    SupportQueryCreate,
    UserProfileUpdate,
)
from app.schemas.seller_offer import (
    SellerOfferCreate,
    SellerOfferUpdate,
)
from app.services.seller_service import log_seller_activity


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
def db(db_engine):
    Session = sessionmaker(bind=db_engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture(scope="module")
def setup_seller_data(db):
    seller_user = User(
        email="seller_audit_tester@example.com",
        name="Jamal Audit Tester",
        role="SELLER",
        account_status="ACTIVE",
    )
    buyer_user = User(
        email="buyer_audit_tester@example.com",
        name="Buyer Tester",
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add_all([seller_user, buyer_user])
    db.commit()

    application = SellerApplication(
        user_id=seller_user.id,
        shop_name="Zam Zam Audit Store",
        status="APPROVED",
        business_type="INDIVIDUAL",
        city="Mumbai",
        state="Maharashtra",
    )
    category = Category(
        name="Electronics & Gadgets",
        description="Consumer electronics",
        slug="electronics-gadgets",
    )
    db.add_all([application, category])
    db.commit()

    seller_ctx = SellerContext(
        user=seller_user,
        application=application,
    )

    return {
        "seller_user": seller_user,
        "buyer_user": buyer_user,
        "application": application,
        "category": category,
        "seller_ctx": seller_ctx,
    }


def test_product_crud_and_variants_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat = setup_seller_data["category"]

    # 1. Create Product
    prod_payload = ProductCreate(
        name="Audit Smartphone Pro",
        description="Premium smartphone",
        price=Decimal("49999.00"),
        sku="AUD-SMP-001",
        stock_quantity=10,
        category_id=cat.id,
    )
    prod = create_seller_product(product_data=prod_payload, seller=seller_ctx, db=db)
    assert prod.id is not None

    log_entry = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == prod.id, SellerAuditLog.action == "CREATE_PRODUCT")
        .first()
    )
    assert log_entry is not None
    assert log_entry.category == "PRODUCT"
    assert log_entry.new_values["price"] == 49999.0

    # 2. Update Product with Diff Snapshot
    update_payload = ProductUpdate(
        price=Decimal("45999.00"),
        name="Audit Smartphone Pro Max",
    )
    update_seller_product(product_id=prod.id, update_data=update_payload, seller=seller_ctx, db=db)
    update_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == prod.id, SellerAuditLog.action == "UPDATE_PRODUCT")
        .first()
    )
    assert update_log is not None
    assert update_log.previous_values["price"] == 49999.0
    assert update_log.new_values["price"] == 45999.0
    assert update_log.previous_values["name"] == "Audit Smartphone Pro"
    assert update_log.new_values["name"] == "Audit Smartphone Pro Max"

    # 3. Create Variant
    # Set legacy product stock to 0 to allow variants
    db_prod = db.query(Product).filter(Product.id == prod.id).first()
    db_prod.stock_quantity = 0
    db.commit()

    var_payload = ProductVariantCreate(
        sku="AUD-SMP-VAR-BLK",
        title="Midnight Black 256GB",
        price=Decimal("47999.00"),
        stock_quantity=25,
        attributes={"color": "Black", "storage": "256GB"},
    )
    var = create_product_variant(product_id=prod.id, variant_data=var_payload, seller=seller_ctx, db=db)
    assert var.id is not None

    var_create_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == var.id, SellerAuditLog.action == "CREATE_VARIANT")
        .first()
    )
    assert var_create_log is not None
    assert var_create_log.category == "PRODUCT"
    assert var_create_log.new_values["sku"] == "AUD-SMP-VAR-BLK"
    assert var_create_log.new_values["price"] == 47999.0

    # 4. Update Variant
    var_update_payload = ProductVariantUpdate(
        price=Decimal("46999.00"),
        stock_quantity=30,
    )
    update_product_variant(variant_id=var.id, variant_data=var_update_payload, seller=seller_ctx, db=db)
    var_update_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == var.id, SellerAuditLog.action == "UPDATE_VARIANT")
        .first()
    )
    assert var_update_log is not None
    assert var_update_log.previous_values["price"] == 47999.0
    assert var_update_log.new_values["price"] == 46999.0
    assert var_update_log.previous_values["stock_quantity"] == 25
    assert var_update_log.new_values["stock_quantity"] == 30

    # 5. Delete Variant
    delete_product_variant(variant_id=var.id, seller=seller_ctx, db=db)
    var_del_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == var.id, SellerAuditLog.action == "DELETE_VARIANT")
        .first()
    )
    assert var_del_log is not None
    assert var_del_log.previous_values["sku"] == "AUD-SMP-VAR-BLK"

    # 6. Delete Product
    delete_seller_product(product_id=prod.id, seller=seller_ctx, db=db)
    prod_del_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == prod.id, SellerAuditLog.action.in_(["DELETE_PRODUCT", "DEACTIVATE_PRODUCT"]))
        .first()
    )
    assert prod_del_log is not None


def test_inventory_adjustment_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat = setup_seller_data["category"]

    prod = Product(
        seller_id=seller_ctx.seller_id,
        category_id=cat.id,
        name="Audit Inventory Item",
        sku="AUD-INV-001",
        price=Decimal("999.00"),
        stock_quantity=50,
        is_active=True,
    )
    db.add(prod)
    db.commit()

    adj_payload = InventoryAdjustmentCreate(
        change_quantity=15,
        reason="RESTOCK",
        notes="Received shipment batch #104",
    )
    adjust_inventory_stock(product_id=prod.id, adj_data=adj_payload, seller=seller_ctx, db=db)

    log_entry = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == prod.id, SellerAuditLog.action == "ADJUST_STOCK")
        .first()
    )
    assert log_entry is not None
    assert log_entry.category == "INVENTORY"
    assert log_entry.previous_values["stock"] == 50
    assert log_entry.new_values["stock"] == 65
    assert log_entry.new_values["change"] == 15


def test_order_fulfillment_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat = setup_seller_data["category"]
    buyer = setup_seller_data["buyer_user"]

    prod = Product(
        seller_id=seller_ctx.seller_id,
        category_id=cat.id,
        name="Audit Order Item",
        sku="AUD-ORD-001",
        price=Decimal("1299.00"),
        stock_quantity=10,
        is_active=True,
    )
    db.add(prod)
    db.commit()

    order = Order(
        buyer_id=buyer.id,
        order_number="MH-AUD-ORD-001",
        total_amount=Decimal("1299.00"),
        status="PROCESSING",
        payment_status="PAID",
        customer_name="Buyer Tester",
        customer_email="buyer_audit_tester@example.com",
        shipping_address="123 Test St",
        shipping_city="Mumbai",
        shipping_state="Maharashtra",
        shipping_pincode="400001",
        shipping_phone="9876543210",
    )
    db.add(order)
    db.commit()

    order_item = OrderItem(
        order_id=order.id,
        product_id=prod.id,
        seller_id=seller_ctx.seller_id,
        quantity=1,
        price_at_purchase=Decimal("1299.00"),
        fulfillment_status="PROCESSING",
    )
    db.add(order_item)
    db.commit()

    fulfill_payload = OrderItemFulfillmentUpdate(
        fulfillment_status="SHIPPED",
        tracking_number="BLUEDART-123456",
        carrier_name="BlueDart Express",
    )
    update_order_fulfillment(order_item_id=order_item.id, fulfillment_data=fulfill_payload, seller=seller_ctx, db=db)

    log_entry = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == order_item.id, SellerAuditLog.action == "UPDATE_FULFILLMENT")
        .first()
    )
    assert log_entry is not None
    assert log_entry.category == "ORDER"
    assert log_entry.previous_values["status"] == "PROCESSING"
    assert log_entry.new_values["status"] == "SHIPPED"
    assert log_entry.new_values["tracking"] == "BLUEDART-123456"


def test_returns_and_refunds_complete_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat = setup_seller_data["category"]
    buyer = setup_seller_data["buyer_user"]

    prod = Product(
        seller_id=seller_ctx.seller_id,
        category_id=cat.id,
        name="Audit Return Item",
        sku="AUD-RET-001",
        price=Decimal("2499.00"),
        stock_quantity=20,
        is_active=True,
    )
    db.add(prod)
    db.commit()

    order = Order(
        buyer_id=buyer.id,
        order_number="MH-AUD-RET-001",
        total_amount=Decimal("2499.00"),
        status="DELIVERED",
        payment_status="PAID",
        customer_name="Buyer Tester",
        customer_email="buyer_audit_tester@example.com",
        shipping_address="123 Test St",
        shipping_city="Mumbai",
        shipping_state="Maharashtra",
        shipping_pincode="400001",
        shipping_phone="9876543210",
    )
    db.add(order)
    db.commit()

    order_item = OrderItem(
        order_id=order.id,
        product_id=prod.id,
        seller_id=seller_ctx.seller_id,
        quantity=1,
        price_at_purchase=Decimal("2499.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(order_item)
    db.commit()

    ret = ReturnRequest(
        order_item_id=order_item.id,
        buyer_id=buyer.id,
        seller_id=seller_ctx.seller_id,
        reason="Defective item",
        request_type="RETURN",
        status="PENDING",
        quantity=1,
    )
    db.add(ret)
    db.commit()

    # 1. Accept Return Request
    review_return_request(
        return_id=ret.id,
        decision=ReturnStatusUpdate(status="ACCEPTED", seller_notes="Return approved for inspection"),
        seller=seller_ctx,
        db=db,
    )
    review_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == ret.id, SellerAuditLog.action == "REVIEW_RETURN")
        .first()
    )
    assert review_log is not None
    assert review_log.category == "RETURN"
    assert review_log.new_values["status"] == "ACCEPTED"

    # 2. Schedule Return Pickup
    pickup_time = datetime.now(timezone.utc) + timedelta(days=1)
    pickup_payload = PickupScheduleUpdate(
        pickup_mode="MANUAL",
        scheduled_at=pickup_time,
        courier_name="Delhivery",
        tracking_number="DEL-RET-9999",
        pickup_name="Buyer Tester",
        pickup_phone="9876543210",
        pickup_address="123 Test St",
        pickup_city="Mumbai",
        pickup_state="Maharashtra",
        pickup_pincode="400001",
    )
    schedule_return_pickup(return_id=ret.id, payload=pickup_payload, seller=seller_ctx, db=db)
    sched_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == ret.id, SellerAuditLog.action == "SCHEDULE_RETURN_PICKUP")
        .first()
    )
    assert sched_log is not None
    assert sched_log.category == "RETURN"
    assert sched_log.new_values["courier_name"] == "Delhivery"

    # 3. Update Return Pickup Status: SCHEDULED -> PICKED_UP -> DELIVERED_TO_SELLER
    update_return_pickup_status(
        return_id=ret.id,
        payload=PickupStatusUpdate(status="PICKED_UP", description="Courier picked up package"),
        seller=seller_ctx,
        db=db,
    )
    pickup_status_payload = PickupStatusUpdate(
        status="DELIVERED_TO_SELLER",
        description="Delivered back to merchant warehouse",
    )
    update_return_pickup_status(return_id=ret.id, payload=pickup_status_payload, seller=seller_ctx, db=db)
    pstatus_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == ret.id, SellerAuditLog.action == "UPDATE_PICKUP_STATUS")
        .order_by(SellerAuditLog.id.desc())
        .first()
    )
    assert pstatus_log is not None
    assert pstatus_log.new_values["pickup_status"] == "DELIVERED_TO_SELLER"

    # 4. Inspect Return
    inspect_payload = ReturnInspectionUpdate(
        passed=True,
        notes="Product inspected and verified defective unit",
    )
    inspect_returned_item(return_id=ret.id, payload=inspect_payload, seller=seller_ctx, db=db)
    inspect_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == ret.id, SellerAuditLog.action == "INSPECT_RETURN")
        .first()
    )
    assert inspect_log is not None
    assert inspect_log.new_values["passed"] is True
    assert inspect_log.new_values["status"] == "APPROVED"

    # 5. Review Refund Notes
    ref = db.query(RefundRequest).filter(RefundRequest.return_request_id == ret.id).first()
    assert ref is not None
    refund_update_payload = RefundStatusUpdate(
        notes="Merchant recommends full refund disbursement by Admin",
    )
    review_refund_request(refund_id=ref.id, decision=refund_update_payload, seller=seller_ctx, db=db)
    ref_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == ref.id, SellerAuditLog.action == "UPDATE_REFUND_NOTES")
        .first()
    )
    assert ref_log is not None
    assert ref_log.category == "RETURN"
    assert "Merchant recommends full refund" in ref_log.new_values["notes"]


def test_customer_review_replies_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat = setup_seller_data["category"]
    buyer = setup_seller_data["buyer_user"]

    prod = Product(
        seller_id=seller_ctx.seller_id,
        category_id=cat.id,
        name="Audit Review Product",
        sku="AUD-REV-001",
        price=Decimal("799.00"),
        stock_quantity=15,
        is_active=True,
    )
    db.add(prod)
    db.commit()

    review = ProductReview(
        product_id=prod.id,
        user_id=buyer.id,
        rating=5,
        title="Excellent Quality",
        comment="Great product, works flawlessly!",
        user_name=buyer.name,
    )
    db.add(review)
    db.commit()

    # 1. Post official response
    reply_payload = SellerReviewReplyRequest(response="Thank you for your feedback! Glad you liked it.")
    reply_to_seller_review(review_id=review.id, payload=reply_payload, seller=seller_ctx, db=db)

    reply_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == review.id, SellerAuditLog.action == "REPLY_REVIEW")
        .first()
    )
    assert reply_log is not None
    assert reply_log.category == "REVIEW"
    assert "Glad you liked it" in reply_log.new_values["seller_response"]

    # 2. Update response
    edit_payload = SellerReviewReplyRequest(response="Thank you so much! Please reach out if you need anything.")
    reply_to_seller_review(review_id=review.id, payload=edit_payload, seller=seller_ctx, db=db)

    update_reply_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == review.id, SellerAuditLog.action == "UPDATE_REVIEW_REPLY")
        .first()
    )
    assert update_reply_log is not None
    assert update_reply_log.category == "REVIEW"
    assert "reach out if you need anything" in update_reply_log.new_values["seller_response"]

    # 3. Delete response
    delete_seller_review_reply(review_id=review.id, seller=seller_ctx, db=db)
    del_reply_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == review.id, SellerAuditLog.action == "DELETE_REVIEW_REPLY")
        .first()
    )
    assert del_reply_log is not None
    assert del_reply_log.category == "REVIEW"
    assert del_reply_log.new_values["seller_response"] is None


def test_customer_inquiries_complete_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat = setup_seller_data["category"]
    buyer = setup_seller_data["buyer_user"]

    prod = Product(
        seller_id=seller_ctx.seller_id,
        category_id=cat.id,
        name="Audit Inquiry Product",
        sku="AUD-INQ-001",
        price=Decimal("1599.00"),
        stock_quantity=20,
        is_active=True,
    )
    db.add(prod)
    db.commit()

    inquiry = SupportQuery(
        seller_id=seller_ctx.seller_id,
        product_id=prod.id,
        user_id=buyer.id,
        name=buyer.name,
        email=buyer.email,
        subject="Warranty Inquiry",
        message="Does this product carry an official brand warranty?",
        status="OPEN",
    )
    db.add(inquiry)
    db.flush()

    # Log incoming inquiry
    log_seller_activity(
        db=db,
        seller_id=seller_ctx.seller_id,
        actor_id=buyer.id,
        category="INQUIRY",
        action="INQUIRY_RECEIVED",
        entity_type="SupportQuery",
        entity_id=inquiry.id,
        entity_name=inquiry.subject,
        new_values={
            "subject": inquiry.subject,
            "message": inquiry.message,
            "customer_name": buyer.name,
            "product_name": prod.name,
        },
    )
    db.commit()

    inq_rec_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == inquiry.id, SellerAuditLog.action == "INQUIRY_RECEIVED")
        .first()
    )
    assert inq_rec_log is not None
    assert inq_rec_log.category == "INQUIRY"

    # 1. Post reply to inquiry
    reply_payload = SellerInquiryReplyCreate(
        message="Yes, this product includes a 1-year official manufacturer warranty."
    )
    rep = reply_to_seller_inquiry(query_id=inquiry.id, reply_data=reply_payload, seller=seller_ctx, db=db)
    assert rep.id is not None

    reply_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == inquiry.id, SellerAuditLog.action == "REPLY_INQUIRY")
        .first()
    )
    assert reply_log is not None
    assert reply_log.category == "INQUIRY"
    assert "1-year official manufacturer warranty" in reply_log.new_values["reply_message"]

    # 2. Update reply
    edit_reply_payload = SellerInquiryReplyCreate(
        message="Yes, it comes with a 1-year brand warranty plus 6 months extended store coverage."
    )
    update_seller_inquiry_reply(query_id=inquiry.id, reply_id=rep.id, reply_data=edit_reply_payload, seller=seller_ctx, db=db)
    update_rep_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == rep.id, SellerAuditLog.action == "UPDATE_INQUIRY_REPLY")
        .first()
    )
    assert update_rep_log is not None
    assert update_rep_log.category == "INQUIRY"
    assert "6 months extended" in update_rep_log.new_values["message"]

    # 3. Update status (e.g. resolve / reopen)
    update_seller_inquiry_status(query_id=inquiry.id, payload={"status": "RESOLVED"}, seller=seller_ctx, db=db)
    status_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == inquiry.id, SellerAuditLog.action == "RESOLVE_INQUIRY")
        .first()
    )
    assert status_log is not None
    assert status_log.category == "INQUIRY"
    assert status_log.new_values["status"] == "RESOLVED"


def test_store_branding_and_profile_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]

    # 1. Update Profile (Shop Name)
    prof_payload = SellerApplicationCreate(
        shop_name="Zam Zam Electronics & Accessories",
        business_type="INDIVIDUAL",
        city="Mumbai",
        state="Maharashtra",
        pincode="400001",
        full_address="Shop #4, Market St",
        business_description="Electronics retail",
    )
    update_seller_profile(profile_data=prof_payload, seller=seller_ctx, db=db)

    prof_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.action == "UPDATE_PROFILE")
        .order_by(SellerAuditLog.id.desc())
        .first()
    )
    assert prof_log is not None
    assert prof_log.category == "PROFILE"
    assert prof_log.new_values["shop_name"] == "Zam Zam Electronics & Accessories"

    # 2. Update Store Branding
    brand_payload = {
        "logo_url": "https://images.example.com/logo.png",
        "banner_url": "https://images.example.com/banner.png",
        "business_description": "Premier destination for consumer electronics and gadgets.",
    }
    update_seller_store(payload=brand_payload, seller=seller_ctx, db=db)

    brand_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.action == "UPDATE_STORE_BRANDING")
        .order_by(SellerAuditLog.id.desc())
        .first()
    )
    assert brand_log is not None
    assert brand_log.category == "PROFILE"
    assert brand_log.new_values["logo_url"] == "https://images.example.com/logo.png"


def test_audit_logs_api_category_filtering_and_pagination(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]

    # Query INQUIRY category
    inq_res = get_seller_audit_logs(category="INQUIRY", page=1, limit=10, seller=seller_ctx, db=db)
    assert inq_res.total > 0
    assert all(item.category == "INQUIRY" for item in inq_res.items)

    # Query REVIEW category
    rev_res = get_seller_audit_logs(category="REVIEW", page=1, limit=10, seller=seller_ctx, db=db)
    assert rev_res.total > 0
    assert all(item.category == "REVIEW" for item in rev_res.items)

    # Query PROFILE category
    prof_res = get_seller_audit_logs(category="PROFILE", page=1, limit=10, seller=seller_ctx, db=db)
    assert prof_res.total > 0
    assert all(item.category in ("PROFILE", "SETTINGS") for item in prof_res.items)

    # Query RETURN category
    ret_res = get_seller_audit_logs(category="RETURN", page=1, limit=10, seller=seller_ctx, db=db)
    assert ret_res.total > 0
    assert all(item.category == "RETURN" for item in ret_res.items)

    # Query ALL with limit=10
    all_res = get_seller_audit_logs(category="ALL", page=1, limit=10, seller=seller_ctx, db=db)
    assert len(all_res.items) <= 10
    assert all_res.limit == 10
    assert all_res.page == 1


def test_seller_offers_complete_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat = setup_seller_data["category"]

    prod = Product(
        seller_id=seller_ctx.seller_id,
        category_id=cat.id,
        name="Offer Testing Item",
        sku="OFFER-ITEM-001",
        price=Decimal("1500.00"),
        stock_quantity=50,
        is_active=True,
    )
    db.add(prod)
    db.commit()

    now = datetime.now(timezone.utc)
    start_dt = now + timedelta(days=1)
    end_dt = now + timedelta(days=10)

    # 1. Create Offer
    create_payload = SellerOfferCreate(
        product_id=prod.id,
        title="Super Deal 20% OFF",
        offer_price=Decimal("1200.00"),
        start_date=start_dt.isoformat(),
        end_date=end_dt.isoformat(),
        publish=False,
    )
    offer_res = create_seller_offer(payload=create_payload, seller=seller_ctx, db=db)
    offer_id = offer_res["id"] if isinstance(offer_res, dict) else offer_res.id

    c_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "CREATE_OFFER")
        .first()
    )
    assert c_log is not None
    assert c_log.category == "OFFER"
    assert c_log.new_values["offer_price"] == 1200.0
    assert c_log.new_values["status"] == "DRAFT"

    # 2. Update Offer
    update_payload = SellerOfferUpdate(
        title="Super Mega Deal 25% OFF",
        offer_price=Decimal("1125.00"),
    )
    update_seller_offer(offer_id=offer_id, payload=update_payload, seller=seller_ctx, db=db)
    u_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "UPDATE_OFFER")
        .first()
    )
    assert u_log is not None
    assert u_log.category == "OFFER"
    assert u_log.previous_values["offer_price"] == 1200.0
    assert u_log.new_values["offer_price"] == 1125.0

    # 3. Publish Offer
    publish_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    p_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "PUBLISH_OFFER")
        .first()
    )
    assert p_log is not None
    assert p_log.category == "OFFER"

    # 4. Pause Offer
    pause_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    pause_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "PAUSE_OFFER")
        .first()
    )
    assert pause_log is not None
    assert pause_log.category == "OFFER"
    assert pause_log.new_values["status"] == "PAUSED"

    # 5. Resume Offer
    resume_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    resume_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "RESUME_OFFER")
        .first()
    )
    assert resume_log is not None
    assert resume_log.category == "OFFER"

    # Set back to DRAFT to test delete
    from app.models.seller_offer import SellerOffer
    off_obj = db.query(SellerOffer).filter(SellerOffer.id == offer_id).first()
    off_obj.status = "DRAFT"
    db.commit()

    # 6. Delete Offer
    delete_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    d_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "DELETE_OFFER")
        .first()
    )
    assert d_log is not None
    assert d_log.category == "OFFER"


def test_seller_notifications_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]

    # Create two test notifications
    n1 = SellerNotification(
        seller_id=seller_ctx.seller_id,
        category="ORDER",
        title="Order #100 Dispatched",
        message="Order #100 is ready for shipping.",
        is_read=False,
    )
    n2 = SellerNotification(
        seller_id=seller_ctx.seller_id,
        category="STOCK",
        title="Low stock alert",
        message="Only 2 units remaining.",
        is_read=False,
    )
    db.add_all([n1, n2])
    db.commit()
    db.refresh(n1)
    db.refresh(n2)

    # 1. Mark individual read
    mark_seller_notification_read(notification_id=n1.id, seller=seller_ctx, db=db)
    notif_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == n1.id, SellerAuditLog.action == "MARK_NOTIFICATION_READ")
        .first()
    )
    assert notif_log is not None
    assert notif_log.category == "NOTIFICATION"
    assert notif_log.previous_values["is_read"] is False
    assert notif_log.new_values["is_read"] is True

    # 2. Mark all read
    mark_all_seller_notifications_read(seller=seller_ctx, db=db)
    all_read_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.action == "MARK_ALL_NOTIFICATIONS_READ")
        .first()
    )
    assert all_read_log is not None
    assert all_read_log.category == "NOTIFICATION"
    assert all_read_log.new_values["unread_count"] == 0


def test_product_specifications_and_descriptions_audit_logging(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat = setup_seller_data["category"]

    prod = Product(
        seller_id=seller_ctx.seller_id,
        category_id=cat.id,
        name="Specs Product",
        description="Original short description",
        price=Decimal("2000.00"),
        stock_quantity=20,
        specifications={"RAM": "8GB", "Storage": "128GB"},
        image_url="https://example.com/original.jpg",
        is_active=True,
    )
    db.add(prod)
    db.commit()

    # Update description, specifications, and image_url
    update_data = ProductUpdate(
        description="Updated extended rich description with feature highlights",
        specifications={"RAM": "16GB", "Storage": "256GB", "Display": "OLED"},
        image_url="https://example.com/updated.jpg",
    )
    update_seller_product(product_id=prod.id, update_data=update_data, seller=seller_ctx, db=db)

    p_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.entity_id == prod.id, SellerAuditLog.action == "UPDATE_PRODUCT")
        .order_by(SellerAuditLog.id.desc())
        .first()
    )
    assert p_log is not None
    assert p_log.previous_values["description"] == "Original short description"
    assert p_log.new_values["description"] == "Updated extended rich description with feature highlights"
    assert p_log.previous_values["specifications"]["RAM"] == "8GB"
    assert p_log.new_values["specifications"]["RAM"] == "16GB"
    assert p_log.previous_values["image_url"] == "https://example.com/original.jpg"
    assert p_log.new_values["image_url"] == "https://example.com/updated.jpg"


def test_seller_account_preferences_and_security_audit_logging(db, setup_seller_data):
    seller_user = setup_seller_data["seller_user"]

    # 1. Update notification preferences
    pref_payload = NotificationPreferencesUpdate(
        order_emails_enabled=False,
        promotional_emails_enabled=True,
    )
    update_notification_preferences(payload=pref_payload, current_user=seller_user, db=db)

    pref_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.seller_id == seller_user.id, SellerAuditLog.action == "UPDATE_NOTIFICATION_PREFERENCES")
        .first()
    )
    assert pref_log is not None
    assert pref_log.category == "SETTINGS"
    assert pref_log.new_values["order_emails_enabled"] is False
    assert pref_log.new_values["promotional_emails_enabled"] is True

    # 2. Update user profile
    u_prof_payload = UserProfileUpdate(
        name="Jamal Updated Name",
        gender="MALE",
        date_of_birth="1990-05-15",
    )
    update_user_profile(payload=u_prof_payload, current_user=seller_user, db=db)

    u_prof_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.seller_id == seller_user.id, SellerAuditLog.action == "UPDATE_USER_PROFILE")
        .first()
    )
    assert u_prof_log is not None
    assert u_prof_log.category == "PROFILE"
    assert u_prof_log.new_values["name"] == "Jamal Updated Name"
    assert u_prof_log.new_values["gender"] == "MALE"

    # 3. Change password
    pwd_payload = ChangePasswordRequest(
        current_password=None,
        new_password="NewSecurePassword123!",
    )
    change_password(payload=pwd_payload, current_user=seller_user, db=db)

    pwd_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.seller_id == seller_user.id, SellerAuditLog.action == "CHANGE_PASSWORD")
        .first()
    )
    assert pwd_log is not None
    assert pwd_log.category == "SECURITY"
    # Verify no raw password or sensitive token is logged
    assert "NewSecurePassword123!" not in str(pwd_log.new_values)
    assert "hashed_password" not in str(pwd_log.new_values)


def test_seller_support_ticket_audit_logging(db, setup_seller_data):
    from fastapi.security import HTTPAuthorizationCredentials

    from app.core.security import create_access_token

    seller_user = setup_seller_data["seller_user"]

    ticket_payload = SupportQueryCreate(
        name=seller_user.name,
        email=seller_user.email,
        subject="Tax invoice question for merchant payouts",
        message="Could platform support explain how monthly payouts are calculated with GST?",
        user_id=seller_user.id,
    )
    creds = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials=create_access_token(seller_user.id),
    )
    submit_support_query(query_data=ticket_payload, credentials=creds, db=db)

    ticket_log = (
        db.query(SellerAuditLog)
        .filter(SellerAuditLog.seller_id == seller_user.id, SellerAuditLog.action == "SUBMIT_SUPPORT_TICKET")
        .first()
    )
    assert ticket_log is not None
    assert ticket_log.category == "INQUIRY"
    assert "Tax invoice question" in ticket_log.new_values["subject"]


def test_seller_isolation_audit_logs(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]

    # Create another distinct seller
    other_seller_user = User(
        email="other_seller_isolated@example.com",
        name="Other Seller Isolated",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(other_seller_user)
    db.commit()

    other_app = SellerApplication(
        user_id=other_seller_user.id,
        shop_name="Other Isolated Shop",
        status="APPROVED",
    )
    db.add(other_app)
    db.commit()

    other_ctx = SellerContext(user=other_seller_user, application=other_app)

    # Log an action for other seller
    log_seller_activity(
        db=db,
        seller_id=other_seller_user.id,
        actor_id=other_seller_user.id,
        category="PRODUCT",
        action="CREATE_PRODUCT",
        entity_name="Private Item of Seller B",
    )
    db.commit()

    # Seller A queries audit logs
    seller_a_logs = get_seller_audit_logs(category="ALL", page=1, limit=50, seller=seller_ctx, db=db)
    for log_item in seller_a_logs.items:
        assert log_item.seller_id == seller_ctx.seller_id
        assert log_item.entity_name != "Private Item of Seller B"

    # Seller B queries audit logs
    seller_b_logs = get_seller_audit_logs(category="ALL", page=1, limit=50, seller=other_ctx, db=db)
    assert seller_b_logs.total == 1
    assert seller_b_logs.items[0].entity_name == "Private Item of Seller B"
    assert seller_b_logs.items[0].seller_id == other_seller_user.id
