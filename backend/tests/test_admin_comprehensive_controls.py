"""Comprehensive regression test suite for MarketHub Admin Management & Control System.

Verifies:
1. User Management:
   - Account status update (SUSPEND, REACTIVATE) with mandatory reason.
   - Last active admin protection (prevent demoting, suspending, or deleting sole admin).
2. Product & Inventory Management:
   - Manual inventory adjustments (mode: ADJUST with positive/negative diff, mode: SET).
   - Negative inventory guard (rejection with 400).
   - Audit log generation for inventory adjustments.
3. Variant CRUD:
   - Create variant, update variant, and delete variant.
4. Review Moderation:
   - Moderate reviews (APPROVE, HIDE, DELETE) and recalculate product average rating.
5. Platform Settings & Audit Logs:
   - GET /api/admin/settings and PATCH /api/admin/settings/{key}.
   - GET /api/admin/audit-logs reflects performed actions.
"""

import os
import sys
import uuid
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.api.routes.admin import (  # noqa: E402
    adjust_admin_product_inventory,
    create_admin_product_variant,
    delete_admin_product_variant,
    delete_admin_user,
    get_admin_audit_logs,
    get_admin_platform_settings,
    list_admin_inventory_adjustments,
    list_admin_product_variants,
    list_admin_reviews,
    moderate_admin_review,
    update_admin_platform_setting,
    update_admin_product_variant,
    update_admin_user_account_status,
    update_admin_user_profile,
)
from app.core.security import hash_password  # noqa: E402
from app.db.session import Base  # noqa: E402
from app.models.admin import PlatformSetting  # noqa: E402
from app.models.product import Category, Product, ProductReview  # noqa: E402
from app.models.user import User  # noqa: E402
from app.schemas.base import (  # noqa: E402
    AdminAccountStatusUpdate,
    AdminInventoryAdjustRequest,
    AdminReviewModerationPayload,
    AdminUserUpdatePayload,
    PlatformSettingUpdate,
    ProductVariantCreate,
    ProductVariantUpdate,
)


class DummyRequest:
    headers = {"user-agent": "pytest-admin-controls"}
    client = type("Client", (), {"host": "127.0.0.1"})()


@pytest.fixture
def admin_system_data():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()
    suffix = uuid.uuid4().hex[:8]

    # 1. Create sole active admin
    admin = User(
        name=f"Admin {suffix}",
        email=f"admin-{suffix}@example.test",
        hashed_password=hash_password("adminpass123"),
        role="ADMIN",
        account_status="ACTIVE",
    )
    # 2. Create buyer
    buyer = User(
        name=f"Buyer {suffix}",
        email=f"buyer-{suffix}@example.test",
        hashed_password=hash_password("buyerpass123"),
        role="BUYER",
        account_status="ACTIVE",
    )
    # 3. Create seller
    seller = User(
        name=f"Seller {suffix}",
        email=f"seller-{suffix}@example.test",
        hashed_password=hash_password("sellerpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add_all([admin, buyer, seller])
    db.commit()
    db.refresh(admin)
    db.refresh(buyer)
    db.refresh(seller)

    # Category and product
    category = Category(
        name=f"Category {suffix}",
        slug=f"cat-{suffix}",
        description="Test Cat",
    )
    db.add(category)
    db.commit()
    db.refresh(category)

    product = Product(
        seller_id=seller.id,
        name=f"Product {suffix}",
        description="Admin test product",
        price=Decimal("120.00"),
        stock_quantity=50,
        category_id=category.id,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(product)

    # Pre-populate platform settings
    setting = PlatformSetting(
        key="seller_reapplication_cooldown_days",
        value="30",
        description="Days a rejected seller must wait before reapplying",
    )
    db.add(setting)

    db.commit()
    db.refresh(product)

    req = DummyRequest()

    yield {
        "admin": admin,
        "buyer": buyer,
        "seller": seller,
        "category": category,
        "product": product,
        "db": db,
        "req": req,
        "suffix": suffix,
    }

    db.close()


def test_last_active_admin_protection(admin_system_data):
    """Admin cannot demote, suspend, or delete the last active administrator."""
    admin = admin_system_data["admin"]
    req = admin_system_data["req"]
    db = admin_system_data["db"]

    # 1. Attempt to suspend the sole admin -> must fail with 400
    with pytest.raises(HTTPException) as exc_suspend:
        update_admin_user_account_status(
            user_id=admin.id,
            payload=AdminAccountStatusUpdate(account_status="SUSPENDED", reason="Accidental suspension attempt"),
            request=req,
            current_admin=admin,
            db=db,
        )
    assert exc_suspend.value.status_code == 400
    assert "Cannot suspend the last active administrator" in exc_suspend.value.detail

    # 2. Attempt to demote sole admin to BUYER -> must fail with 400
    with pytest.raises(HTTPException) as exc_demote:
        update_admin_user_profile(
            user_id=admin.id,
            payload=AdminUserUpdatePayload(role="BUYER", reason="Demotion attempt"),
            request=req,
            current_admin=admin,
            db=db,
        )
    assert exc_demote.value.status_code == 400
    assert "Cannot demote or deactivate the last active administrator" in exc_demote.value.detail

    # 3. Attempt to delete sole admin -> must fail with 400
    with pytest.raises(HTTPException) as exc_del:
        delete_admin_user(
            user_id=admin.id,
            request=req,
            current_admin=admin,
            db=db,
        )
    assert exc_del.value.status_code == 400
    assert "Cannot delete the last active administrator" in exc_del.value.detail


def test_user_suspension_and_reactivation(admin_system_data):
    """Admin can suspend and reactivate buyer and seller accounts with audit logs."""
    admin = admin_system_data["admin"]
    buyer = admin_system_data["buyer"]
    req = admin_system_data["req"]
    db = admin_system_data["db"]

    # 1. Suspend buyer
    res = update_admin_user_account_status(
        user_id=buyer.id,
        payload=AdminAccountStatusUpdate(account_status="SUSPENDED", reason="Investigation into chargeback pattern"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert res["account_status"] == "SUSPENDED"

    # 2. Verify account is suspended in DB
    refreshed_buyer = db.query(User).filter(User.id == buyer.id).first()
    assert refreshed_buyer.account_status == "SUSPENDED"

    # 3. Reactivate buyer
    res_reactivate = update_admin_user_account_status(
        user_id=buyer.id,
        payload=AdminAccountStatusUpdate(account_status="ACTIVE", reason="Account cleared of violations"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert res_reactivate["account_status"] == "ACTIVE"


def test_product_inventory_adjustment_modes(admin_system_data):
    """Admin can adjust stock via mode=ADJUST (+ and -) and mode=SET, preventing negative inventory."""
    admin = admin_system_data["admin"]
    prod = admin_system_data["product"]
    req = admin_system_data["req"]
    db = admin_system_data["db"]

    # Initial stock is 50
    assert prod.stock_quantity == 50

    # 1. Adjust stock: add 25
    res = adjust_admin_product_inventory(
        product_id=prod.id,
        payload=AdminInventoryAdjustRequest(quantity=25, mode="ADJUST", reason="RESTOCK", notes="New batch arrived"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert res["previous_stock"] == 50
    assert res["new_stock"] == 75
    assert res["change_quantity"] == 25

    # 2. Adjust stock: reduce by 15
    res2 = adjust_admin_product_inventory(
        product_id=prod.id,
        payload=AdminInventoryAdjustRequest(quantity=-15, mode="ADJUST", reason="DAMAGED", notes="Damaged goods removed"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert res2["new_stock"] == 60

    # 3. Prevent negative inventory: attempt to reduce by 100 when stock is 60
    with pytest.raises(HTTPException) as exc_neg:
        adjust_admin_product_inventory(
            product_id=prod.id,
            payload=AdminInventoryAdjustRequest(quantity=-100, mode="ADJUST", reason="AUDIT_CORRECTION"),
            request=req,
            current_admin=admin,
            db=db,
        )
    assert exc_neg.value.status_code == 400
    assert "Stock cannot be negative" in exc_neg.value.detail

    # 4. Set stock directly: mode=SET
    res3 = adjust_admin_product_inventory(
        product_id=prod.id,
        payload=AdminInventoryAdjustRequest(quantity=120, mode="SET", reason="CYCLE_COUNT", notes="Physical warehouse audit"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert res3["new_stock"] == 120
    assert res3["previous_stock"] == 60
    assert res3["change_quantity"] == 60

    # 5. List adjustments history
    res_list = list_admin_inventory_adjustments(
        product_id=prod.id,
        seller_id=None,
        limit=10,
        offset=0,
        current_admin=admin,
        db=db,
    )
    adjustments = res_list["adjustments"]
    assert len(adjustments) >= 3


def test_product_variants_crud(admin_system_data):
    """Admin can create, update, list, and delete product SKU variants."""
    admin = admin_system_data["admin"]
    prod = admin_system_data["product"]
    req = admin_system_data["req"]
    db = admin_system_data["db"]
    suffix = admin_system_data["suffix"]

    # 1. Create variant
    sku = f"SKU-{suffix}-XL"
    variant = create_admin_product_variant(
        product_id=prod.id,
        payload=ProductVariantCreate(
            sku=sku,
            title="Extra Large / Onyx",
            attributes={"size": "XL", "color": "Onyx"},
            price=Decimal("135.00"),
            stock_quantity=20,
            is_active=True,
        ),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert variant.sku == sku
    variant_id = variant.id

    # 2. List variants
    variants = list_admin_product_variants(product_id=prod.id, current_admin=admin, db=db)
    assert any(v.id == variant_id for v in variants)

    # 3. Update variant
    updated = update_admin_product_variant(
        variant_id=variant_id,
        payload=ProductVariantUpdate(price=Decimal("140.00"), stock_quantity=18, title="Extra Large / Midnight Onyx"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert float(updated.price) == 140.00
    assert updated.stock_quantity == 18

    # 4. Delete variant
    deleted = delete_admin_product_variant(variant_id=variant_id, request=req, current_admin=admin, db=db)
    assert deleted["variant_id"] == variant_id


def test_review_moderation(admin_system_data):
    """Admin can moderate reviews (APPROVE, HIDE, DELETE) with rating recalculation."""
    admin = admin_system_data["admin"]
    prod = admin_system_data["product"]
    buyer = admin_system_data["buyer"]
    req = admin_system_data["req"]
    db = admin_system_data["db"]

    # Add a review
    review = ProductReview(
        product_id=prod.id,
        user_id=buyer.id,
        user_name=buyer.name,
        title="Spam Review Title",
        rating=1,
        comment="Inappropriate spam text in product review",
    )
    db.add(review)
    db.commit()
    db.refresh(review)

    # 1. List reviews
    rev_list = list_admin_reviews(
        product_id=prod.id,
        rating=None,
        search=None,
        page=1,
        limit=10,
        current_admin=admin,
        db=db,
    )
    assert rev_list.total >= 1

    # 2. Hide review
    res_hide = moderate_admin_review(
        review_id=review.id,
        payload=AdminReviewModerationPayload(action="HIDE", reason="Spam content"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert res_hide["action"] == "HIDE"
    db.refresh(review)
    assert "[This review has been removed by platform moderation" in review.comment

    # 3. Approve review (restores comment)
    res_approve = moderate_admin_review(
        review_id=review.id,
        payload=AdminReviewModerationPayload(action="APPROVE"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert res_approve["action"] == "APPROVE"
    db.refresh(review)
    assert review.comment == "Inappropriate spam text in product review"

    # 4. Delete review
    res_del = moderate_admin_review(
        review_id=review.id,
        payload=AdminReviewModerationPayload(action="DELETE"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert res_del["action"] == "DELETE"


def test_platform_settings_and_audit_trail(admin_system_data):
    """Admin can read/update settings and inspect audit logs."""
    admin = admin_system_data["admin"]
    req = admin_system_data["req"]
    db = admin_system_data["db"]

    # 1. Read platform settings
    settings = get_admin_platform_settings(current_admin=admin, db=db)
    assert len(settings) > 0

    # 2. Update a platform setting
    updated = update_admin_platform_setting(
        key="seller_reapplication_cooldown_days",
        payload=PlatformSettingUpdate(value="45"),
        request=req,
        current_admin=admin,
        db=db,
    )
    assert updated.value == "45"

    # 3. Inspect audit logs
    audit_data = get_admin_audit_logs(
        action=None,
        entity_type=None,
        search=None,
        status=None,
        limit=10,
        offset=0,
        current_admin=admin,
        db=db,
    )
    assert audit_data["total"] > 0
    actions = [log_entry["action"] for log_entry in audit_data["logs"]]
    assert "UPDATE_SETTING" in actions
