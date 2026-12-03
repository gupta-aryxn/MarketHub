"""MarketHub - Product Document Builder Test Suite (Stage 2)
============================================================
Verifies:
1. Eligible product document creation with all 16 required fields.
2. Ineligible product exclusion (inactive, suspended, unapproved seller, 0 price, empty name).
3. Correct category information (id, name, slug).
4. Approved seller shop name selection with fallback priority:
   - Approved SellerApplication.shop_name -> User.name -> Merchant #{seller_id}
5. Decimal price conversion to float with 2 decimal places.
6. Datetime conversion to integer Unix timestamps.
7. Availability status calculations (IN_STOCK, LOW_STOCK, OUT_OF_STOCK).
8. Missing optional values handling (None description, sku, image_url).
9. Sensitive information exclusion (no emails, passwords, phones, tax IDs, addresses).
10. Bulk document generation and N+1 query avoidance.
"""

import json
import os
import sys
import uuid
from decimal import Decimal

import pytest

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.core.auth import hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import Category, Product, SellerApplication, User  # noqa: E402
from app.search import product_document  # noqa: E402


@pytest.fixture(scope="module")
def db_session():
    """Provide a database session that is closed after all tests run."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def test_context(db_session):
    """Create test fixtures in PostgreSQL and clean them up after testing."""
    suffix = uuid.uuid4().hex[:8]
    created_entities = {
        "users": [],
        "categories": [],
        "products": [],
        "applications": [],
    }

    # 1. Reuse existing legitimate category to prevent database pollution
    cat = db_session.query(Category).filter_by(slug="electronics").first() or db_session.query(Category).first()
    assert cat is not None, "Legitimate category must exist"

    # 2. Create Approved Seller with Shop Name
    seller_approved = User(
        name=f"Seller With Shop {suffix}",
        email=f"seller_shop_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    db_session.add(seller_approved)
    db_session.commit()
    db_session.refresh(seller_approved)
    created_entities["users"].append(seller_approved.id)

    app_approved = SellerApplication(
        user_id=seller_approved.id,
        shop_name=f"Gadget Hub {suffix}",
        status="APPROVED",
        phone="+919876543210",
        gstin="22AAAAA0000A1Z5",
        pan_number="ABCDE1234F",
        business_address="123 Silicon Street",
    )
    db_session.add(app_approved)
    db_session.commit()
    db_session.refresh(app_approved)
    created_entities["applications"].append(app_approved.id)

    # 3. Create Approved Seller WITHOUT Shop Name (for fallback testing)
    seller_no_shop = User(
        name=f"Artisan {suffix}",
        email=f"artisan_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    db_session.add(seller_no_shop)
    db_session.commit()
    db_session.refresh(seller_no_shop)
    created_entities["users"].append(seller_no_shop.id)

    app_no_shop = SellerApplication(
        user_id=seller_no_shop.id,
        shop_name="",  # Empty string fallback
        status="APPROVED",
    )
    db_session.add(app_no_shop)
    db_session.commit()
    db_session.refresh(app_no_shop)
    created_entities["applications"].append(app_no_shop.id)

    # 4. Create Unapproved (Pending) Seller
    seller_pending = User(
        name=f"Pending Seller {suffix}",
        email=f"pending_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    db_session.add(seller_pending)
    db_session.commit()
    db_session.refresh(seller_pending)
    created_entities["users"].append(seller_pending.id)

    app_pending = SellerApplication(
        user_id=seller_pending.id,
        shop_name=f"Pending Shop {suffix}",
        status="PENDING",
    )
    db_session.add(app_pending)
    db_session.commit()
    db_session.refresh(app_pending)
    created_entities["applications"].append(app_pending.id)

    # 5. Create Standard Buyer
    buyer = User(
        name=f"Regular Buyer {suffix}",
        email=f"buyer_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="BUYER",
    )
    db_session.add(buyer)
    db_session.commit()
    db_session.refresh(buyer)
    created_entities["users"].append(buyer.id)

    # 6. Create Eligible Product for Approved Seller
    prod_eligible = Product(
        seller_id=seller_approved.id,
        category_id=cat.id,
        name="Pro ANC Wireless Headphones",
        description="Studio quality active noise cancelling over-ear headphones",
        price=Decimal("199.99"),
        sku="ANC-PRO-BLK",
        image_url="/uploads/products/anc_pro.jpg",
        stock_quantity=15,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod_eligible)

    # 7. Create Eligible Product for Seller with Fallback Name
    prod_fallback_name = Product(
        seller_id=seller_no_shop.id,
        category_id=cat.id,
        name="Handmade Wooden Stand",
        description=None,
        price=Decimal("45.00"),
        sku=None,
        image_url=None,
        stock_quantity=3,  # Low stock
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod_fallback_name)

    # 8. Create Out of Stock Eligible Product
    prod_out_of_stock = Product(
        seller_id=seller_approved.id,
        category_id=cat.id,
        name="Retro Bluetooth Speaker",
        price=Decimal("89.50"),
        stock_quantity=0,  # Out of stock
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod_out_of_stock)

    # 9. Create Inactive Product
    prod_inactive = Product(
        seller_id=seller_approved.id,
        category_id=cat.id,
        name="Discontinued Earbuds",
        price=Decimal("29.99"),
        stock_quantity=10,
        is_active=False,
        moderation_status="APPROVED",
    )
    db_session.add(prod_inactive)

    # 10. Create Suspended Product
    prod_suspended = Product(
        seller_id=seller_approved.id,
        category_id=cat.id,
        name="Suspended Counterfeit Item",
        price=Decimal("999.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="SUSPENDED",
        moderation_reason="Counterfeit policy violation",
    )
    db_session.add(prod_suspended)

    # 11. Create Zero-Priced Product
    prod_zero_price = Product(
        seller_id=seller_approved.id,
        category_id=cat.id,
        name="Free Sample Item",
        price=Decimal("0.00"),
        stock_quantity=5,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod_zero_price)

    # 12. Create Product for Pending Seller
    prod_pending_seller = Product(
        seller_id=seller_pending.id,
        category_id=cat.id,
        name="Pending Merchant Product",
        price=Decimal("50.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod_pending_seller)

    db_session.commit()
    db_session.refresh(prod_eligible)
    db_session.refresh(prod_fallback_name)
    db_session.refresh(prod_out_of_stock)
    db_session.refresh(prod_inactive)
    db_session.refresh(prod_suspended)
    db_session.refresh(prod_zero_price)
    db_session.refresh(prod_pending_seller)

    for p in [
        prod_eligible,
        prod_fallback_name,
        prod_out_of_stock,
        prod_inactive,
        prod_suspended,
        prod_zero_price,
        prod_pending_seller,
    ]:
        created_entities["products"].append(p.id)

    context = {
        "cat": cat,
        "seller_approved": seller_approved,
        "app_approved": app_approved,
        "seller_no_shop": seller_no_shop,
        "prod_eligible": prod_eligible,
        "prod_fallback_name": prod_fallback_name,
        "prod_out_of_stock": prod_out_of_stock,
        "prod_inactive": prod_inactive,
        "prod_suspended": prod_suspended,
        "prod_zero_price": prod_zero_price,
        "prod_pending_seller": prod_pending_seller,
    }

    yield context

    # Clean up test records
    try:
        db_session.query(Product).filter(Product.id.in_(created_entities["products"])).delete(synchronize_session=False)
        db_session.query(SellerApplication).filter(SellerApplication.id.in_(created_entities["applications"])).delete(synchronize_session=False)
        db_session.query(User).filter(User.id.in_(created_entities["users"])).delete(synchronize_session=False)
        db_session.query(Category).filter(Category.id.in_(created_entities["categories"])).delete(synchronize_session=False)
        db_session.commit()
    except Exception:
        db_session.rollback()


def test_build_product_document_eligible(db_session, test_context):
    """Verify complete document creation for an eligible product."""
    prod = test_context["prod_eligible"]
    cat = test_context["cat"]
    app = test_context["app_approved"]

    doc = product_document.build_product_document(db_session, prod.id)
    assert doc is not None

    # Verify all required fields exist (including variant pricing/count fields)
    expected_fields = {
        "id",
        "name",
        "description",
        "price",
        "min_price",
        "max_price",
        "has_variants",
        "variant_count",
        "category_id",
        "category_name",
        "category_slug",
        "seller_id",
        "seller_name",
        "sku",
        "image_url",
        "stock_quantity",
        "is_in_stock",
        "availability_status",
        "created_at",
        "updated_at",
    }
    assert set(doc.keys()) == expected_fields

    # Verify values
    assert doc["id"] == prod.id
    assert doc["name"] == "Pro ANC Wireless Headphones"
    assert doc["description"] == "Studio quality active noise cancelling over-ear headphones"
    assert doc["price"] == 199.99
    assert isinstance(doc["price"], float)
    assert doc["category_id"] == cat.id
    assert doc["category_name"] == cat.name
    assert doc["category_slug"] == cat.slug
    assert doc["seller_id"] == test_context["seller_approved"].id
    assert doc["seller_name"] == app.shop_name
    assert doc["sku"] == "ANC-PRO-BLK"
    assert doc["image_url"] == "/uploads/products/anc_pro.jpg"
    assert doc["stock_quantity"] == 15
    assert doc["is_in_stock"] is True
    assert doc["availability_status"] == "IN_STOCK"
    assert isinstance(doc["created_at"], int)
    assert isinstance(doc["updated_at"], int)

    # Verify JSON serializability
    serialized = json.dumps(doc)
    assert isinstance(serialized, str)


def test_seller_fallback_names(db_session, test_context):
    """Verify fallback priority when shop_name is empty: shop_name -> User.name -> Merchant #{id}."""
    prod = test_context["prod_fallback_name"]
    seller = test_context["seller_no_shop"]

    doc = product_document.build_product_document(db_session, prod.id)
    assert doc is not None
    # Empty shop_name falls back to User.name
    assert doc["seller_name"] == seller.name

    # Test Merchant #{id} fallback when both shop_name and user_name are empty
    fallback_res = product_document.resolve_seller_name(shop_name=None, user_name="", seller_id=99)
    assert fallback_res == "Merchant #99"


def test_availability_status_calculations(db_session, test_context):
    """Verify in-stock flags and availability status thresholds."""
    # IN_STOCK: stock > 5
    doc_in_stock = product_document.build_product_document(db_session, test_context["prod_eligible"].id)
    assert doc_in_stock["is_in_stock"] is True
    assert doc_in_stock["availability_status"] == "IN_STOCK"

    # LOW_STOCK: 1 <= stock <= 5
    doc_low_stock = product_document.build_product_document(db_session, test_context["prod_fallback_name"].id)
    assert doc_low_stock["is_in_stock"] is True
    assert doc_low_stock["availability_status"] == "LOW_STOCK"

    # OUT_OF_STOCK products do not have public search documents.
    doc_out_stock = product_document.build_product_document(db_session, test_context["prod_out_of_stock"].id)
    assert doc_out_stock is None


def test_ineligible_product_exclusions(db_session, test_context):
    """Verify that ineligible products return None."""
    # Inactive product
    assert product_document.build_product_document(db_session, test_context["prod_inactive"].id) is None

    # Suspended product
    assert product_document.build_product_document(db_session, test_context["prod_suspended"].id) is None

    # Zero-priced product
    assert product_document.build_product_document(db_session, test_context["prod_zero_price"].id) is None

    # Product owned by unapproved (pending) seller
    assert product_document.build_product_document(db_session, test_context["prod_pending_seller"].id) is None

    # Non-existent product ID
    assert product_document.build_product_document(db_session, 99999999) is None


def test_missing_optional_values_handling(db_session, test_context):
    """Verify safe handling of products with null descriptions, skus, and images."""
    prod = test_context["prod_fallback_name"]
    doc = product_document.build_product_document(db_session, prod.id)
    assert doc is not None
    assert doc["description"] is None
    assert doc["sku"] is None
    assert doc["image_url"] is None


def test_sensitive_information_exclusion(db_session, test_context):
    """Ensure no private user, seller, tax, or moderation data is present in the document."""
    doc = product_document.build_product_document(db_session, test_context["prod_eligible"].id)
    assert doc is not None

    prohibited_keys = {
        "email",
        "password",
        "hashed_password",
        "phone",
        "business_phone",
        "gstin",
        "pan_number",
        "business_address",
        "pickup_address",
        "moderation_reason",
        "rejection_reason",
        "customer_name",
        "order_id",
    }
    for key in prohibited_keys:
        assert key not in doc


def test_bulk_document_generation(db_session, test_context):
    """Verify build_product_documents retrieves multiple eligible records and respects IDs filter."""
    eligible_ids = [
        test_context["prod_eligible"].id,
        test_context["prod_fallback_name"].id,
    ]
    ineligible_ids = [
        test_context["prod_inactive"].id,
        test_context["prod_suspended"].id,
        test_context["prod_zero_price"].id,
        test_context["prod_pending_seller"].id,
    ]

    # Query with specific list of IDs (mixed eligible and ineligible)
    all_test_ids = eligible_ids + ineligible_ids
    docs = product_document.build_product_documents(db_session, product_ids=all_test_ids)

    returned_ids = {d["id"] for d in docs}
    assert returned_ids == set(eligible_ids)
    assert not returned_ids.intersection(set(ineligible_ids))

    # Empty list parameter returns empty list without error
    assert product_document.build_product_documents(db_session, product_ids=[]) == []


def test_single_query_bulk_fetch(db_session, test_context):
    """Verify that build_product_documents executes a single SQL query without N+1 joins."""
    eligible_ids = [
        test_context["prod_eligible"].id,
        test_context["prod_fallback_name"].id,
    ]

    from sqlalchemy import event

    query_count = 0

    def query_listener(conn, cursor, statement, parameters, context, executemany):
        nonlocal query_count
        query_count += 1

    engine = db_session.bind
    event.listen(engine, "before_cursor_execute", query_listener)
    try:
        docs = product_document.build_product_documents(db_session, product_ids=eligible_ids)
        assert len(docs) == 2
        # Constant O(1) bulk queries (products + variant stats + active offers), no N+1
        assert query_count <= 3, f"Expected <=3 bulk SQL queries, but executed {query_count} queries (N+1 detected)"
    finally:
        event.remove(engine, "before_cursor_execute", query_listener)


if __name__ == "__main__":
    pytest.main(["-v", __file__])

