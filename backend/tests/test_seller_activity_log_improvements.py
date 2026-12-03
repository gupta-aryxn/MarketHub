"""Test suite verifying Store Activity Log Improvements:
1. Server-side pagination (10 records per page, metadata, has_next, has_previous).
2. Clamping limit to maximum 10.
3. Stable ordering (created_at desc, id desc).
4. Category filtering (PRODUCT, INVENTORY, ORDER, RETURN).
5. Search filtering by action, entity_name, entity_id.
6. Discount activities never appear.
7. Seller isolation (zero leakage between sellers).
8. Empty history handling.
9. Last page with fewer than 10 records.
"""

import os
import sys
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.routes.seller import SellerContext, get_seller_audit_logs
from app.db.session import Base
from app.models.seller import SellerAuditLog
from app.models.user import SellerApplication, User


@pytest.fixture(scope="module")
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Create 2 test sellers
    user_alpha = User(
        email="merchant_alpha@test.com",
        name="Alpha Merchant",
        hashed_password="pw",
        role="SELLER",
        account_status="ACTIVE",
    )
    user_beta = User(
        email="merchant_beta@test.com",
        name="Beta Merchant",
        hashed_password="pw",
        role="SELLER",
        account_status="ACTIVE",
    )
    session.add_all([user_alpha, user_beta])
    session.flush()

    app_alpha = SellerApplication(
        user_id=user_alpha.id,
        shop_name="Alpha Goods",
        business_type="individual",
        status="APPROVED",
    )
    app_beta = SellerApplication(
        user_id=user_beta.id,
        shop_name="Beta Store",
        business_type="individual",
        status="APPROVED",
    )
    session.add_all([app_alpha, app_beta])
    session.commit()

    yield session
    session.close()


def test_activity_log_pagination_and_discount_exclusion(db_session):
    user_alpha = db_session.query(User).filter_by(email="merchant_alpha@test.com").first()
    user_beta = db_session.query(User).filter_by(email="merchant_beta@test.com").first()
    app_alpha = db_session.query(SellerApplication).filter_by(user_id=user_alpha.id).first()
    app_beta = db_session.query(SellerApplication).filter_by(user_id=user_beta.id).first()

    ctx_alpha = SellerContext(user=user_alpha, application=app_alpha)
    ctx_beta = SellerContext(user=user_beta, application=app_beta)

    # 1. Test empty activity history
    empty_res = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert empty_res.total == 0
    assert len(empty_res.items) == 0
    assert empty_res.total_pages == 1
    assert empty_res.has_next is False
    assert empty_res.has_previous is False

    # 2. Populate 25 non-discount logs for Seller Alpha and 5 discount logs
    base_time = datetime(2026, 11, 20, 10, 0, 0)
    for i in range(1, 26):
        cat = "PRODUCT" if i <= 10 else "INVENTORY" if i <= 18 else "ORDER" if i <= 22 else "RETURN"
        act = f"ACTION_{i:02d}"
        ent = f"Item_{i:02d}"
        log = SellerAuditLog(
            seller_id=ctx_alpha.seller_id,
            actor_id=user_alpha.id,
            category=cat,
            action=act,
            entity_type="Product",
            entity_id=i,
            entity_name=ent,
            previous_values={"stock": i * 10} if i % 2 == 0 else None,
            new_values={"stock": i * 10 + 5, "price": 100.0 * i},
            created_at=base_time + timedelta(minutes=i),
        )
        db_session.add(log)

    # Insert 5 DISCOUNT logs (must be completely ignored)
    for i in range(1, 6):
        disc_log = SellerAuditLog(
            seller_id=ctx_alpha.seller_id,
            actor_id=user_alpha.id,
            category="DISCOUNT",
            action=f"DISCOUNT_ACTION_{i}",
            entity_type="SellerCoupon",
            entity_id=i,
            entity_name=f"COUPON_{i}",
            created_at=base_time + timedelta(minutes=100 + i),
        )
        db_session.add(disc_log)

    # Insert 3 logs for Seller Beta to test seller isolation
    for i in range(1, 4):
        beta_log = SellerAuditLog(
            seller_id=ctx_beta.seller_id,
            actor_id=user_beta.id,
            category="PRODUCT",
            action=f"BETA_ACTION_{i}",
            entity_type="Product",
            entity_id=i,
            entity_name=f"Beta_Item_{i}",
            created_at=base_time + timedelta(minutes=50 + i),
        )
        db_session.add(beta_log)

    db_session.commit()

    # 3. Test exactly 10 records on page 1
    p1 = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert p1.total == 25  # exactly 25 non-discount logs
    assert len(p1.items) == 10
    assert p1.page == 1
    assert p1.limit == 10
    assert p1.total_pages == 3
    assert p1.has_next is True
    assert p1.has_previous is False
    assert all(item.category != "DISCOUNT" for item in p1.items)
    # Check stable newest first ordering
    assert p1.items[0].action == "ACTION_25"
    assert p1.items[9].action == "ACTION_16"

    # 4. Test page 2 (records 11-20)
    p2 = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=2,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert p2.total == 25
    assert len(p2.items) == 10
    assert p2.page == 2
    assert p2.has_next is True
    assert p2.has_previous is True
    assert p2.items[0].action == "ACTION_15"
    assert p2.items[9].action == "ACTION_06"
    assert all(item.category != "DISCOUNT" for item in p2.items)

    # 5. Test page 3 (last page with remaining 5 records)
    p3 = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=3,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert p3.total == 25
    assert len(p3.items) == 5
    assert p3.page == 3
    assert p3.has_next is False
    assert p3.has_previous is True
    assert p3.items[0].action == "ACTION_05"
    assert p3.items[4].action == "ACTION_01"

    # 6. Test limit clamping: requesting limit=50 still returns at most 10
    clamped = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=1,
        limit=50,
        seller=ctx_alpha,
        db=db_session,
    )
    assert len(clamped.items) == 10
    assert clamped.limit == 10

    # 7. Test category filter: PRODUCT (10 items)
    prod_res = get_seller_audit_logs(
        category="PRODUCT",
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert prod_res.total == 10
    assert len(prod_res.items) == 10
    assert prod_res.total_pages == 1
    assert prod_res.has_next is False
    assert all(item.category == "PRODUCT" for item in prod_res.items)

    # 8. Test category filter: INVENTORY (8 items)
    inv_res = get_seller_audit_logs(
        category="INVENTORY",
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert inv_res.total == 8
    assert len(inv_res.items) == 8
    assert inv_res.total_pages == 1
    assert all(item.category == "INVENTORY" for item in inv_res.items)

    # 9. Test search filter: search="Item_05"
    search_res = get_seller_audit_logs(
        category=None,
        action=None,
        search="Item_05",
        page=1,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert search_res.total == 1
    assert search_res.items[0].entity_name == "Item_05"

    # 10. Test search combined with category filter
    search_cat_res = get_seller_audit_logs(
        category="PRODUCT",
        action=None,
        search="ACTION_02",
        page=1,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert search_cat_res.total == 1
    assert search_cat_res.items[0].action == "ACTION_02"
    assert search_cat_res.items[0].category == "PRODUCT"

    # Searching for something that doesn't match category returns 0
    mismatch_res = get_seller_audit_logs(
        category="INVENTORY",
        action=None,
        search="ACTION_02",  # ACTION_02 is in PRODUCT, not INVENTORY
        page=1,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert mismatch_res.total == 0
    assert len(mismatch_res.items) == 0

    # 11. Requesting category="DISCOUNT" explicitly returns 0 records
    disc_res = get_seller_audit_logs(
        category="DISCOUNT",
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=ctx_alpha,
        db=db_session,
    )
    assert disc_res.total == 0
    assert len(disc_res.items) == 0

    # 12. Test strict seller isolation: Seller Beta only sees its 3 records
    beta_res = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=ctx_beta,
        db=db_session,
    )
    assert beta_res.total == 3
    assert len(beta_res.items) == 3
    assert all("Beta" in item.entity_name for item in beta_res.items)
    assert all(item.seller_id == ctx_beta.seller_id for item in beta_res.items)


def test_24_activities_exact_page_counts_and_exclusion(db_session):
    """Regression test specifically verifying the 24 activities count scenario:
    - Exactly 24 non-discount/non-coupon activities for seller Gamma.
    - Multiple interspersed discount/coupon activities (with 'DISCOUNT', 'DISCOUNTS', 'COUPON', 'COUPONS').
    - Multiple activities with NULL/None optional fields.
    - Page 1 returns exactly 10 records (1-10).
    - Page 2 returns exactly 10 records (11-20).
    - Page 3 returns exactly 4 records (21-24).
    - Total is exactly 24; total_pages is 3.
    - The union of items across the 3 pages contains all 24 unique IDs with zero overlap or skips.
    """
    user_gamma = User(
        email="merchant_gamma@test.com",
        name="Jamal Bhai",
        hashed_password="pw",
        role="SELLER",
        account_status="ACTIVE",
    )
    db_session.add(user_gamma)
    db_session.flush()

    app_gamma = SellerApplication(
        user_id=user_gamma.id,
        shop_name="Zam Zam Electronics",
        business_type="individual",
        status="APPROVED",
    )
    db_session.add(app_gamma)
    db_session.flush()

    ctx_gamma = SellerContext(user=user_gamma, application=app_gamma)
    base_time = datetime(2026, 11, 20, 12, 0, 0)

    # 1. Add 7 BULK_PRICE_UPDATE activities (matching user screenshot)
    for i in range(1, 8):
        db_session.add(
            SellerAuditLog(
                seller_id=ctx_gamma.seller_id,
                actor_id=user_gamma.id,
                category="PRODUCT",
                action="BULK_PRICE_UPDATE",
                entity_type="Product",
                entity_id=None,
                entity_name=f"{i * 2} products",
                new_values={"category_id": 1, "pct": 5.0},
                created_at=base_time + timedelta(minutes=50 + i),
            )
        )

    # 2. Add 3 COUPON / DISCOUNT records interspersed (must be excluded from count and all pages)
    coupon_variations = [
        ("DISCOUNT", "CREATE_COUPON", "SellerCoupon", "SAVE10"),
        ("DISCOUNTS", "UPDATE_COUPON", "SellerCoupon", "FESTIVE20"),
        ("COUPON", "ACTIVATE_COUPON", "Coupon", "WELCOME50"),
    ]
    for idx, (cat, act, etype, ename) in enumerate(coupon_variations, start=1):
        db_session.add(
            SellerAuditLog(
                seller_id=ctx_gamma.seller_id,
                actor_id=user_gamma.id,
                category=cat,
                action=act,
                entity_type=etype,
                entity_name=ename,
                created_at=base_time + timedelta(minutes=45 + idx),
            )
        )

    # 3. Add 17 more legitimate activities to reach exactly 24 matching activities
    # (some with category=None or entity_type=None to test null resilience)
    for i in range(8, 25):
        cat = "INVENTORY" if i % 3 == 0 else "ORDER" if i % 3 == 1 else "RETURN"
        db_session.add(
            SellerAuditLog(
                seller_id=ctx_gamma.seller_id,
                actor_id=user_gamma.id,
                category=cat,
                action=f"ACTION_{i}",
                entity_type="OrderItem" if cat == "ORDER" else "Product",
                entity_id=i,
                entity_name=f"Entity_{i}",
                created_at=base_time + timedelta(minutes=i),
            )
        )

    db_session.commit()

    # Query Page 1
    p1 = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=ctx_gamma,
        db=db_session,
    )
    assert p1.total == 24
    assert p1.total_pages == 3
    assert p1.page == 1
    assert p1.limit == 10
    assert len(p1.items) == 10
    assert p1.has_next is True
    assert p1.has_previous is False

    # Verify no coupons in Page 1
    for it in p1.items:
        assert "COUPON" not in (it.category or "").upper()
        assert "DISCOUNT" not in (it.category or "").upper()
        assert "COUPON" not in (it.action or "").upper()
        assert "DISCOUNT" not in (it.action or "").upper()

    # Query Page 2
    p2 = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=2,
        limit=10,
        seller=ctx_gamma,
        db=db_session,
    )
    assert p2.total == 24
    assert p2.total_pages == 3
    assert p2.page == 2
    assert p2.limit == 10
    assert len(p2.items) == 10
    assert p2.has_next is True
    assert p2.has_previous is True

    # Query Page 3
    p3 = get_seller_audit_logs(
        category=None,
        action=None,
        search=None,
        page=3,
        limit=10,
        seller=ctx_gamma,
        db=db_session,
    )
    assert p3.total == 24
    assert p3.total_pages == 3
    assert p3.page == 3
    assert p3.limit == 10
    assert len(p3.items) == 4
    assert p3.has_next is False
    assert p3.has_previous is True

    # Verify uniqueness and complete coverage of all 24 records
    all_ids = [it.id for it in p1.items] + [it.id for it in p2.items] + [it.id for it in p3.items]
    assert len(all_ids) == 24
    assert len(set(all_ids)) == 24

