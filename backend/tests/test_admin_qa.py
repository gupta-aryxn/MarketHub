"""Automated QA Test Suite for MarketHub Admin Dashboard:
1. Admin RBAC & Access Control (get_current_admin strictly requires role == 'ADMIN')
2. Category Management CRUD & Deletion with Audit Logging
3. Review Moderation (Hide & Delete) with Audit Logging
4. User Account Suspension & Reactivation with Audit Logging
5. Inventory Stock Adjustment (ADJUST & SET) with Audit Logging
6. Platform Settings Persistence & Audit Logging
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.routes.admin import (
    adjust_admin_product_inventory,
    create_admin_category,
    delete_admin_category,
    get_admin_dashboard_stats,
    list_admin_orders,
    list_seller_applications,
    moderate_admin_review,
    review_seller_application,
    update_admin_category,
    update_admin_platform_setting,
    update_admin_user_account_status,
)
from app.api.routes.seller import (
    apply_as_seller,
    get_seller_application_status,
)
from app.core.dependencies import get_current_admin, get_seller_reapplication_cooldown_days
from app.db.session import Base
from app.models.admin import AdminAuditLog, PlatformSetting
from app.models.order import Order, OrderItem, RefundRequest
from app.models.product import Category, InventoryAdjustment, Product, ProductReview
from app.models.user import SellerApplication, User
from app.schemas.base import (
    AdminAccountStatusUpdate,
    AdminCategoryCreate,
    AdminCategoryUpdate,
    AdminInventoryAdjustRequest,
    AdminReviewModerationPayload,
    PlatformSettingUpdate,
    SellerApplicationCreate,
    SellerApplicationReview,
)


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
def test_users(db_session):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    admin = User(
        id=1,
        email="admin@markethub.com",
        name="MarketHub Administrator",
        role="ADMIN",
        account_status="ACTIVE",
        created_at=now,
    )
    seller = User(
        id=2,
        email="seller@example.com",
        name="Test Seller",
        role="SELLER",
        account_status="ACTIVE",
        created_at=now,
    )
    buyer = User(
        id=3,
        email="buyer@example.com",
        name="Test Buyer",
        role="BUYER",
        account_status="ACTIVE",
        created_at=now,
    )
    db_session.add_all([admin, seller, buyer])
    db_session.flush()

    return {"admin": admin, "seller": seller, "buyer": buyer}


class DummyRequest:
    headers = {"user-agent": "pytest-qa-suite"}
    client = type("Client", (), {"host": "127.0.0.1"})()


def test_admin_rbac_isolation(test_users):
    """Verify non-admin users cannot access admin endpoints."""
    buyer = test_users["buyer"]
    seller = test_users["seller"]
    admin = test_users["admin"]

    # BUYER should be rejected with 403
    with pytest.raises(HTTPException) as exc_buyer:
        get_current_admin(buyer)
    assert exc_buyer.value.status_code == 403

    # SELLER should be rejected with 403
    with pytest.raises(HTTPException) as exc_seller:
        get_current_admin(seller)
    assert exc_seller.value.status_code == 403

    # ADMIN should pass
    admin_user = get_current_admin(admin)
    assert admin_user.id == admin.id
    assert admin_user.role == "ADMIN"


def test_category_management_crud_and_audit(db_session, test_users):
    """Verify category creation, update, deletion and audit log generation."""
    admin = test_users["admin"]
    req = DummyRequest()

    # 1. Create category
    create_payload = AdminCategoryCreate(
        name="Laptops & Computers",
        slug="laptops-computers",
        description="Laptops and high performance PCs",
    )
    cat_res = create_admin_category(payload=create_payload, request=req, current_admin=admin, db=db_session)
    assert cat_res["name"] == "Laptops & Computers"
    cat_id = cat_res["id"]

    # Verify audit log for creation
    audit_create = (
        db_session.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "CATEGORY",
            AdminAuditLog.entity_id == str(cat_id),
            AdminAuditLog.action == "CREATE_CATEGORY",
        )
        .first()
    )
    assert audit_create is not None
    assert audit_create.admin_user_id == admin.id

    # 2. Update category
    update_payload = AdminCategoryUpdate(
        name="Laptops & Workstations",
        description="Premium laptops and enterprise workstations",
    )
    updated_cat = update_admin_category(
        category_id=cat_id,
        payload=update_payload,
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert updated_cat["name"] == "Laptops & Workstations"

    # 3. Delete category
    del_res = delete_admin_category(
        category_id=cat_id,
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert "deleted successfully" in del_res["message"]

    # Verify category is deleted
    assert db_session.query(Category).filter(Category.id == cat_id).first() is None

    # Verify audit log for deletion
    audit_del = (
        db_session.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "category",
            AdminAuditLog.entity_id == str(cat_id),
            AdminAuditLog.action == "category.deleted",
        )
        .first()
    )
    assert audit_del is not None


def test_review_moderation_and_audit(db_session, test_users):
    """Verify review moderation (hide/approve/delete) and audit logging."""
    admin = test_users["admin"]
    seller = test_users["seller"]
    buyer = test_users["buyer"]
    req = DummyRequest()

    cat = Category(name="Electronics", slug="electronics")
    db_session.add(cat)
    db_session.flush()

    prod = Product(
        name="Gaming Laptop",
        seller_id=seller.id,
        category_id=cat.id,
        price=99999,
        stock_quantity=10,
    )
    db_session.add(prod)
    db_session.flush()

    review = ProductReview(
        product_id=prod.id,
        user_id=buyer.id,
        user_name=buyer.name,
        title="Spam Review Title",
        rating=1,
        comment="Inappropriate spam review",
    )
    db_session.add(review)
    db_session.flush()

    # 1. Hide review
    res_hide = moderate_admin_review(
        review_id=review.id,
        payload=AdminReviewModerationPayload(
            action="HIDE",
            reason="Content violated marketplace review policies",
        ),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_hide["action"] == "HIDE"
    db_session.refresh(review)
    assert "[This review has been removed" in review.comment

    # Duplicate hide should return idempotent response without creating duplicate audit log
    audit_count_before = (
        db_session.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "PRODUCT_REVIEW",
            AdminAuditLog.entity_id == str(review.id),
            AdminAuditLog.action == "HIDE_REVIEW",
        )
        .count()
    )
    res_dup_hide = moderate_admin_review(
        review_id=review.id,
        payload=AdminReviewModerationPayload(action="HIDE", reason="Duplicate hide"),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_dup_hide["action"] == "HIDE"
    assert "already hidden" in res_dup_hide["message"]
    audit_count_after = (
        db_session.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "PRODUCT_REVIEW",
            AdminAuditLog.entity_id == str(review.id),
            AdminAuditLog.action == "HIDE_REVIEW",
        )
        .count()
    )
    assert audit_count_after == audit_count_before

    # 2. Approve review (should restore original comment)
    res_approve = moderate_admin_review(
        review_id=review.id,
        payload=AdminReviewModerationPayload(
            action="APPROVE",
            reason="Review verified and restored",
        ),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_approve["action"] == "APPROVE"
    db_session.refresh(review)
    assert review.comment == "Inappropriate spam review"

    # Duplicate approve should return idempotent response without error
    res_dup_approve = moderate_admin_review(
        review_id=review.id,
        payload=AdminReviewModerationPayload(action="APPROVE"),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_dup_approve["action"] == "APPROVE"
    assert "already approved" in res_dup_approve["message"]

    # 3. Delete review
    res_del = moderate_admin_review(
        review_id=review.id,
        payload=AdminReviewModerationPayload(action="DELETE"),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_del["action"] == "DELETE"
    assert db_session.query(ProductReview).filter(ProductReview.id == review.id).first() is None

    # Audit log check
    audit_approve = (
        db_session.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "PRODUCT_REVIEW",
            AdminAuditLog.entity_id == str(review.id),
            AdminAuditLog.action == "APPROVE_REVIEW",
        )
        .first()
    )
    assert audit_approve is not None

    audit = (
        db_session.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "PRODUCT_REVIEW",
            AdminAuditLog.entity_id == str(review.id),
            AdminAuditLog.action == "DELETE_REVIEW",
        )
        .first()
    )
    assert audit is not None


def test_user_suspension_reactivation_and_audit(db_session, test_users):
    """Verify user account suspension and reactivation with audit logging."""
    admin = test_users["admin"]
    seller = test_users["seller"]
    req = DummyRequest()

    # Suspend user
    res_suspend = update_admin_user_account_status(
        user_id=seller.id,
        payload=AdminAccountStatusUpdate(
            account_status="SUSPENDED",
            reason="Violation of marketplace policies: repeated counterfeit claims",
        ),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_suspend["account_status"] == "SUSPENDED"

    db_session.refresh(seller)
    assert seller.account_status == "SUSPENDED"

    # Reactivate user
    res_reactivate = update_admin_user_account_status(
        user_id=seller.id,
        payload=AdminAccountStatusUpdate(
            account_status="ACTIVE",
            reason="Merchant verified and dispute resolved successfully",
        ),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_reactivate["account_status"] == "ACTIVE"

    db_session.refresh(seller)
    assert seller.account_status == "ACTIVE"

    # Audit log check
    audit = (
        db_session.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "USER",
            AdminAuditLog.entity_id == str(seller.id),
        )
        .all()
    )
    assert len(audit) >= 2


def test_admin_inventory_adjustment_and_audit(db_session, test_users):
    """Verify admin relative/absolute inventory adjustments and audit logging."""
    admin = test_users["admin"]
    seller = test_users["seller"]
    req = DummyRequest()

    cat = Category(name="Hardware", slug="hardware")
    db_session.add(cat)
    db_session.flush()

    prod = Product(
        name="Wireless Router",
        seller_id=seller.id,
        category_id=cat.id,
        price=3499,
        stock_quantity=15,
        is_active=True,
    )
    db_session.add(prod)
    db_session.flush()

    # Relative adjustment: +5 units
    res_adj = adjust_admin_product_inventory(
        product_id=prod.id,
        payload=AdminInventoryAdjustRequest(
            mode="ADJUST",
            quantity=5,
            reason="RESTOCK",
            notes="Restock shipment arriving at main warehouse",
        ),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_adj["previous_stock"] == 15
    assert res_adj["new_stock"] == 20

    # Absolute adjustment: SET to 50
    res_set = adjust_admin_product_inventory(
        product_id=prod.id,
        payload=AdminInventoryAdjustRequest(
            mode="SET",
            quantity=50,
            reason="AUDIT_DISCREPANCY",
            notes="Quarterly inventory count verification",
        ),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_set["previous_stock"] == 20
    assert res_set["new_stock"] == 50

    # Verify inventory adjustment records in database
    records = db_session.query(InventoryAdjustment).filter(InventoryAdjustment.product_id == prod.id).all()
    assert len(records) == 2


def test_platform_settings_and_audit(db_session, test_users):
    """Verify platform settings updates and audit logging."""
    admin = test_users["admin"]
    req = DummyRequest()

    # Seed platform setting
    setting = PlatformSetting(
        key="seller_reapplication_cooldown_days",
        value="30",
        description="Cooldown period in days before a rejected seller may reapply",
    )
    db_session.add(setting)
    db_session.flush()

    # Update setting to 45 days
    res_update = update_admin_platform_setting(
        key="seller_reapplication_cooldown_days",
        payload=PlatformSettingUpdate(value="45"),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    assert res_update.value == "45"

    # Verify database persistence
    db_session.refresh(setting)
    assert setting.value == "45"

    # Verify audit log
    audit = (
        db_session.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "PLATFORM_SETTING",
            AdminAuditLog.action == "UPDATE_SETTING",
        )
        .first()
    )
    assert audit is not None


def test_gross_sales_multivendor_calculation(db_session, test_users):
    """Verify Gross Sales accurately handles multi-vendor orders with cancelled items and partial refunds."""
    from decimal import Decimal
    admin = test_users["admin"]
    seller = test_users["seller"]
    buyer = test_users["buyer"]

    cat = Category(name="Books", slug="books")
    db_session.add(cat)
    db_session.flush()

    p1 = Product(name="Book A", seller_id=seller.id, category_id=cat.id, price=100, stock_quantity=10)
    p2 = Product(name="Book B", seller_id=seller.id, category_id=cat.id, price=100, stock_quantity=10)
    p3 = Product(name="Book C", seller_id=seller.id, category_id=cat.id, price=100, stock_quantity=10)
    db_session.add_all([p1, p2, p3])
    db_session.flush()

    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)

    # Multi-vendor paid order with parent total of 300
    order = Order(
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="123 Market St",
        total_amount=Decimal("300.00"),
        status="CONFIRMED",
        payment_status="PAID",
        created_at=now,
    )
    db_session.add(order)
    db_session.flush()

    # Line Item 1: Active (100)
    item1 = OrderItem(
        order_id=order.id,
        product_id=p1.id,
        seller_id=seller.id,
        quantity=1,
        price_at_purchase=Decimal("100.00"),
        subtotal=Decimal("100.00"),
        fulfillment_status="PROCESSING",
    )
    # Line Item 2: Cancelled item in multi-vendor order (100) -> Should be excluded from Gross Sales
    item2 = OrderItem(
        order_id=order.id,
        product_id=p2.id,
        seller_id=seller.id,
        quantity=1,
        price_at_purchase=Decimal("100.00"),
        subtotal=Decimal("100.00"),
        fulfillment_status="CANCELLED",
    )
    # Line Item 3: Active (100) with partial refund (30) -> Net sales should be 70
    item3 = OrderItem(
        order_id=order.id,
        product_id=p3.id,
        seller_id=seller.id,
        quantity=1,
        price_at_purchase=Decimal("100.00"),
        subtotal=Decimal("100.00"),
        fulfillment_status="DELIVERED",
    )
    db_session.add_all([item1, item2, item3])
    db_session.flush()

    # Processed partial refund of 30.00 on item3
    refund = RefundRequest(
        order_item_id=item3.id,
        seller_id=seller.id,
        buyer_id=buyer.id,
        amount=Decimal("30.00"),
        reason="Partial damage in transit",
        status="PROCESSED",
    )
    db_session.add(refund)
    db_session.flush()

    # Query admin dashboard stats
    stats = get_admin_dashboard_stats(
        start_date=None,
        end_date=None,
        current_admin=admin,
        db=db_session,
    )

    # Expected: 100 (item1) + 0 (item2 cancelled) + 100 (item3) - 30 (refund) = 170.00
    expected_sales = Decimal("170.00")
    assert stats["overview"]["gross_sales"] == expected_sales

    # Activity trends total should match gross_sales
    total_trend_sales = sum(t["gross_sales"] for t in stats["activity_trends"])
    assert total_trend_sales == expected_sales

    # Top products should only contain item1 and item3, excluding cancelled item2
    top_prod_ids = [p["product_id"] for p in stats["top_products"]]
    assert p1.id in top_prod_ids
    assert p3.id in top_prod_ids
    assert p2.id not in top_prod_ids


def test_admin_seller_applications_includes_drafts_in_all(db_session, test_users):
    """Verify Admin Seller Applications includes DRAFT in ALL, preserves separate DRAFT tab, and searches/filters correctly."""
    from datetime import datetime, timedelta, timezone
    admin = test_users["admin"]

    # Create users with various application statuses
    user_draft = User(name="Draft Applicant", email="draft_user@example.com", role="BUYER")
    user_pending = User(name="Pending Applicant", email="pending_user@example.com", role="BUYER")
    user_approved = User(name="Approved Applicant", email="approved_user@example.com", role="SELLER")
    user_rejected = User(name="Rejected Applicant", email="rejected_user@example.com", role="BUYER")
    db_session.add_all([user_draft, user_pending, user_approved, user_rejected])
    db_session.flush()

    now = datetime.now(timezone.utc)
    app_draft = SellerApplication(
        user_id=user_draft.id,
        shop_name="Draft Boutique",
        status="DRAFT",
        business_email="draft_boutique@example.com",
        created_at=now - timedelta(days=2),
    )
    app_pending = SellerApplication(
        user_id=user_pending.id,
        shop_name="Pending Boutique",
        status="PENDING",
        created_at=now - timedelta(days=1),
    )
    app_approved = SellerApplication(
        user_id=user_approved.id,
        shop_name="Approved Boutique",
        status="APPROVED",
        created_at=now - timedelta(hours=12),
    )
    app_rejected = SellerApplication(
        user_id=user_rejected.id,
        shop_name="Rejected Boutique",
        status="REJECTED",
        rejection_reason="Incomplete paperwork",
        created_at=now - timedelta(hours=6),
    )
    db_session.add_all([app_draft, app_pending, app_approved, app_rejected])
    db_session.flush()

    # 1. Query with status="ALL": MUST include all 4 statuses (DRAFT, PENDING, APPROVED, REJECTED)
    res_all = list_seller_applications(
        status="ALL",
        limit=10,
        offset=0,
        current_admin=admin,
        db=db_session,
    )
    all_app_ids = {a["id"] for a in res_all["applications"]}
    all_statuses = {a["status"] for a in res_all["applications"]}

    assert app_draft.id in all_app_ids, "DRAFT application must be included in ALL applications!"
    assert app_pending.id in all_app_ids
    assert app_approved.id in all_app_ids
    assert app_rejected.id in all_app_ids
    assert "DRAFT" in all_statuses

    # Ensure no duplicates
    app_id_list = [a["id"] for a in res_all["applications"]]
    assert len(app_id_list) == len(set(app_id_list)), "No duplicate applications within a page!"

    # 2. Query with status="DRAFT": MUST only include DRAFT applications
    res_draft = list_seller_applications(
        status="DRAFT",
        limit=10,
        offset=0,
        current_admin=admin,
        db=db_session,
    )
    for a in res_draft["applications"]:
        assert a["status"] == "DRAFT", f"Drafts tab must only contain DRAFT, got: {a['status']}"
    assert app_draft.id in {a["id"] for a in res_draft["applications"]}
    assert app_pending.id not in {a["id"] for a in res_draft["applications"]}

    # 3. Search for draft by applicant name
    res_search_name = list_seller_applications(
        status="ALL",
        search="Draft Applicant",
        current_admin=admin,
        db=db_session,
    )
    assert any(a["id"] == app_draft.id for a in res_search_name["applications"])

    # 4. Search for draft by shop name
    res_search_shop = list_seller_applications(
        status="ALL",
        search="Draft Boutique",
        current_admin=admin,
        db=db_session,
    )
    assert any(a["id"] == app_draft.id for a in res_search_shop["applications"])

    # 5. Search for draft by ID
    res_search_id = list_seller_applications(
        status="ALL",
        search=str(app_draft.id),
        current_admin=admin,
        db=db_session,
    )
    assert any(a["id"] == app_draft.id for a in res_search_id["applications"])

    # 6. Pagination check
    page1 = list_seller_applications(
        status="ALL",
        limit=2,
        offset=0,
        current_admin=admin,
        db=db_session,
    )
    page2 = list_seller_applications(
        status="ALL",
        limit=2,
        offset=2,
        current_admin=admin,
        db=db_session,
    )
    p1_ids = {a["id"] for a in page1["applications"]}
    p2_ids = {a["id"] for a in page2["applications"]}
    assert not (p1_ids & p2_ids), "Pagination must not produce overlapping records across pages!"


def test_seller_reapplication_cooldown_controls(db_session, test_users):
    """Verify:
    1. Default 30-day cooldown when no custom PlatformSetting exists.
    2. Dynamic custom cooldown when PlatformSetting is configured (e.g., 14 days).
    3. Reapplication blocked before cooldown expires (HTTP 403).
    4. Reapplication allowed after cooldown period expires.
    5. Admin rejection calculation and Seller-side status evaluation are strictly consistent.
    """
    admin = test_users["admin"]
    req = DummyRequest()

    # Create applicant user for reapplication testing
    applicant = User(
        email="applicant_cooldown@markethub.com",
        name="Cooldown Applicant",
        role="BUYER",
        account_status="ACTIVE",
    )
    db_session.add(applicant)
    db_session.flush()

    # 1. Verify default cooldown is 30 days when no setting exists in DB
    existing_setting = (
        db_session.query(PlatformSetting)
        .filter(PlatformSetting.key == "seller_reapplication_cooldown_days")
        .first()
    )
    if existing_setting:
        db_session.delete(existing_setting)
        db_session.flush()

    assert get_seller_reapplication_cooldown_days(db_session) == 30

    # Create a pending application for applicant
    app_default = SellerApplication(
        user_id=applicant.id,
        shop_name="Default Cooldown Boutique",
        status="PENDING",
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(app_default)
    db_session.flush()

    # Reject application under default setting
    review_seller_application(
        application_id=app_default.id,
        review_data=SellerApplicationReview(
            status="REJECTED",
            rejection_reason="Insufficient documents provided for review.",
        ),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    db_session.refresh(app_default)
    assert app_default.status == "REJECTED"
    assert app_default.reapplication_eligible_at is not None
    # Verify eligible_at is reviewed_at + 30 days
    delta_days = (app_default.reapplication_eligible_at - app_default.reviewed_at).days
    assert delta_days == 30

    # Verify seller-side application status reflects default cooldown
    status_resp = get_seller_application_status(current_user=applicant, db=db_session)
    assert status_resp["status"] == "REJECTED"
    assert status_resp["cooldown_days"] == 30
    assert status_resp["can_reapply"] is False
    assert status_resp["days_remaining"] > 0

    # Verify applying before period expires is blocked (HTTP 403)
    with pytest.raises(HTTPException) as exc_blocked:
        apply_as_seller(
            application_data=SellerApplicationCreate(
                shop_name="Premature Reapplication",
            ),
            current_user=applicant,
            db=db_session,
        )
    assert exc_blocked.value.status_code == 403
    assert "You cannot reapply yet" in exc_blocked.value.detail

    # 2. Configure custom cooldown: 14 days in PlatformSetting
    custom_setting = PlatformSetting(
        key="seller_reapplication_cooldown_days",
        value="14",
        description="Custom cooldown period in days",
    )
    db_session.add(custom_setting)
    db_session.flush()

    # Verify helper dynamically returns custom setting
    assert get_seller_reapplication_cooldown_days(db_session) == 14

    # Create another application to test rejection with custom setting
    applicant_custom = User(
        email="applicant_custom_cooldown@markethub.com",
        name="Custom Cooldown Applicant",
        role="BUYER",
        account_status="ACTIVE",
    )
    db_session.add(applicant_custom)
    db_session.flush()

    app_custom = SellerApplication(
        user_id=applicant_custom.id,
        shop_name="Custom 14 Day Boutique",
        status="PENDING",
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(app_custom)
    db_session.flush()

    # Admin rejects application under custom 14-day setting
    review_seller_application(
        application_id=app_custom.id,
        review_data=SellerApplicationReview(
            status="REJECTED",
            rejection_reason="Custom policy rejection for 14-day test.",
        ),
        request=req,
        current_admin=admin,
        db=db_session,
    )
    db_session.refresh(app_custom)
    assert app_custom.status == "REJECTED"
    custom_delta = (app_custom.reapplication_eligible_at - app_custom.reviewed_at).days
    assert custom_delta == 14

    # Seller-side status reflects custom setting
    custom_status_resp = get_seller_application_status(current_user=applicant_custom, db=db_session)
    assert custom_status_resp["cooldown_days"] == 14
    assert custom_status_resp["can_reapply"] is False

    # 3. Verify reapplication allowed after cooldown period expires
    # Simulate passage of time past eligible_at
    past_eligible = datetime.now(timezone.utc) - timedelta(days=1)
    app_custom.reapplication_eligible_at = past_eligible
    db_session.flush()

    expired_status_resp = get_seller_application_status(current_user=applicant_custom, db=db_session)
    assert expired_status_resp["can_reapply"] is True
    assert expired_status_resp["days_remaining"] == 0

    # Reapplication succeeds now that cooldown has passed
    reapply_res = apply_as_seller(
        application_data=SellerApplicationCreate(
            shop_name="Allowed After Cooldown Boutique",
        ),
        current_user=applicant_custom,
        db=db_session,
    )
    assert reapply_res["application"]["status"] == "PENDING"
    assert reapply_res["application"]["shop_name"] == "Allowed After Cooldown Boutique"


def test_admin_orders_n_plus_one_optimization(db_session, db_engine, test_users):
    """Verify ISS-04: list_admin_orders executes bounded batched queries (O(1)) instead of N+1 per order."""
    admin = test_users["admin"]
    buyer = test_users["buyer"]

    # Create 2 sellers with distinct shops
    seller_a = User(email="seller_a_opt@test.com", name="Seller Alpha", role="SELLER")
    seller_b = User(email="seller_b_opt@test.com", name="Seller Beta", role="SELLER")
    db_session.add_all([seller_a, seller_b])
    db_session.flush()

    app_a = SellerApplication(user_id=seller_a.id, shop_name="Alpha Boutique", status="APPROVED")
    app_b = SellerApplication(user_id=seller_b.id, shop_name="Beta Store", status="APPROVED")
    db_session.add_all([app_a, app_b])
    db_session.flush()

    cat = Category(name="Opt Category", slug="opt-category")
    db_session.add(cat)
    db_session.flush()

    prod_a = Product(
        name="Product Alpha",
        category_id=cat.id,
        price=Decimal("15.00"),
        stock_quantity=50,
        seller_id=seller_a.id,
        is_active=True,
        moderation_status="APPROVED",
    )
    prod_b = Product(
        name="Product Beta",
        category_id=cat.id,
        price=Decimal("25.00"),
        stock_quantity=50,
        seller_id=seller_b.id,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add_all([prod_a, prod_b])
    db_session.flush()

    # Create 5 orders with multi-vendor items
    for i in range(1, 6):
        order = Order(
            order_number=f"MH-OPT-{i}",
            buyer_id=buyer.id,
            customer_name="Opt Customer",
            customer_email="opt@customer.com",
            shipping_address="123 Test St",
            total_amount=Decimal("65.00"),
            subtotal=Decimal("65.00"),
            payment_status="PAID",
            status="PROCESSING",
        )
        db_session.add(order)
        db_session.flush()

        item_a = OrderItem(
            order_id=order.id,
            product_id=prod_a.id,
            seller_id=seller_a.id,
            quantity=1,
            price_at_purchase=Decimal("15.00"),
            subtotal=Decimal("15.00"),
            fulfillment_status="PROCESSING",
        )
        item_b = OrderItem(
            order_id=order.id,
            product_id=prod_b.id,
            seller_id=seller_b.id,
            quantity=2,
            price_at_purchase=Decimal("25.00"),
            subtotal=Decimal("50.00"),
            fulfillment_status="PROCESSING",
        )
        db_session.add_all([item_a, item_b])
    db_session.commit()

    # Expire all cached objects to force SQL execution
    db_session.expire_all()

    query_count = 0
    def count_queries(conn, cursor, statement, parameters, context, executemany):
        nonlocal query_count
        query_count += 1

    event.listen(db_engine, "before_cursor_execute", count_queries)
    try:
        query_count = 0
        res = list_admin_orders(limit=10, offset=0, current_admin=admin, db=db_session)
        assert res["total"] >= 5
        assert len(res["orders"]) >= 5
        # Pre-optimization executed 16+ queries for 3 orders (25+ for 5 orders).
        # Post-optimization must strictly execute <= 5 queries total!
        assert query_count <= 5, f"Expected <= 5 queries, got {query_count}"

        # Verify response integrity
        for o in res["orders"][:5]:
            assert len(o.items) == 2
            store_names = {item.store_name for item in o.items}
            assert "Alpha Boutique" in store_names
            assert "Beta Store" in store_names
            assert len(o.seller_groups) == 2
    finally:
        event.remove(db_engine, "before_cursor_execute", count_queries)


def test_admin_dashboard_stats_n_plus_one_optimization(db_session, db_engine, test_users):
    """Verify ISS-05: get_admin_dashboard_stats executes batched queries without loops (50% reduction)."""
    admin = test_users["admin"]
    buyer = test_users["buyer"]

    cat = Category(name="Stats Cat", slug="stats-cat")
    db_session.add(cat)
    db_session.flush()

    for idx in range(1, 6):
        seller = User(email=f"stats_seller_{idx}@test.com", name=f"Stats Seller {idx}", role="SELLER")
        db_session.add(seller)
        db_session.flush()

        app = SellerApplication(user_id=seller.id, shop_name=f"Stats Shop {idx}", status="APPROVED")
        db_session.add(app)
        db_session.flush()

        prod = Product(
            name=f"Stats Product {idx}",
            category_id=cat.id,
            price=Decimal("20.00"),
            stock_quantity=100,
            seller_id=seller.id,
            is_active=True,
            moderation_status="APPROVED",
        )
        db_session.add(prod)
        db_session.flush()

        order = Order(
            order_number=f"MH-STAT-{idx}",
            buyer_id=buyer.id,
            customer_name="Stats Customer",
            customer_email="stats@customer.com",
            shipping_address="456 Analytics Blvd",
            total_amount=Decimal("40.00"),
            subtotal=Decimal("40.00"),
            payment_status="PAID",
            status="DELIVERED",
        )
        db_session.add(order)
        db_session.flush()

        item = OrderItem(
            order_id=order.id,
            product_id=prod.id,
            seller_id=seller.id,
            quantity=2,
            price_at_purchase=Decimal("20.00"),
            subtotal=Decimal("40.00"),
            fulfillment_status="DELIVERED",
        )
        db_session.add(item)
    db_session.commit()

    db_session.expire_all()

    query_count = 0
    def count_queries(conn, cursor, statement, parameters, context, executemany):
        nonlocal query_count
        query_count += 1

    event.listen(db_engine, "before_cursor_execute", count_queries)
    try:
        query_count = 0
        stats = get_admin_dashboard_stats(current_admin=admin, db=db_session)
        # Pre-optimization executed 46 queries. Post-optimization executes <= 24 queries (zero queries in loops).
        assert query_count <= 24, f"Expected <= 24 queries, got {query_count}"

        # Verify mathematical consistency
        assert stats["overview"]["total_orders"] >= 5
        assert stats["overview"]["completed_orders"] >= 5
        assert stats["overview"]["completed_payments"] >= 5
        assert len(stats["top_products"]) == 5
        assert len(stats["top_sellers"]) == 5
        # Verify seller names and shop names were correctly populated from batch
        for tp in stats["top_products"]:
            assert "Stats Seller" in tp["seller_name"]
        for ts in stats["top_sellers"]:
            assert "Stats Shop" in ts["shop_name"]
            assert "Stats Seller" in ts["seller_name"]
    finally:
        event.remove(db_engine, "before_cursor_execute", count_queries)



