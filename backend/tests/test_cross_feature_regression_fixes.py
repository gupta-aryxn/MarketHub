"""Dedicated regression tests for cross-feature fixes (search, cart, deals, reviews, cache)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import time

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token, hash_password
from app.db.session import Base, get_db
from app.models.cart import Cart, CartItem
from app.models.product import Category, Product, ProductReview, ProductVariant, SearchSyncOutbox
from app.models.seller_offer import SellerOffer
from app.models.user import SellerApplication, User
from app.services.cart_service import build_cart_response
from app.services.homepage_service import _METADATA_CACHE, invalidate_homepage_metadata_cache
from app.services.offer_service import apply_active_offers_to_public_items
from app.main import app
from app.search.product_document import build_product_document, build_product_documents
from app.search.search_service import normalize_meilisearch_hit
from app.search import search_sync


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(db: Session):
    def _override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.pop(get_db, None)


def _seed_seller_and_category(db: Session, suffix: str = "1"):
    seller = User(
        name=f"Seller {suffix}",
        email=f"reg_seller_{suffix}@markethub.test",
        hashed_password=hash_password("Pass@1234"),
        role="SELLER",
        account_status="ACTIVE",
    )
    buyer = User(
        name=f"Buyer {suffix}",
        email=f"reg_buyer_{suffix}@markethub.test",
        hashed_password=hash_password("Pass@1234"),
        role="USER",
        account_status="ACTIVE",
    )
    admin = User(
        name=f"Admin {suffix}",
        email=f"reg_admin_{suffix}@markethub.test",
        hashed_password=hash_password("Pass@1234"),
        role="ADMIN",
        account_status="ACTIVE",
    )
    db.add_all([seller, buyer, admin])
    db.flush()

    app = SellerApplication(
        user_id=seller.id,
        shop_name=f"Reg Shop {suffix}",
        status="APPROVED",
    )
    cat = Category(name=f"Reg Cat {suffix}", slug=f"reg-cat-{suffix}")
    db.add_all([app, cat])
    db.commit()
    db.refresh(seller)
    db.refresh(buyer)
    db.refresh(admin)
    db.refresh(cat)
    return seller, buyer, admin, cat


def test_search_no_double_discount_and_multivariant_deal_indexing(db: Session):
    seller, _buyer, _admin, cat = _seed_seller_and_category(db, "search1")
    now = datetime.now(timezone.utc)

    # Single-price product with 20% OFF deal (1000 -> 800)
    p1 = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Search Deal Lamp",
        price=Decimal("1000.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    # Multi-variant product (variants 500 & 1000) with product-level 20% OFF deal
    p2 = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Multi Variant Rug",
        price=Decimal("500.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add_all([p1, p2])
    db.flush()

    v1 = ProductVariant(product_id=p2.id, sku="RUG-S", title="Small", price=Decimal("500.00"), stock_quantity=5, is_active=True)
    v2 = ProductVariant(product_id=p2.id, sku="RUG-L", title="Large", price=Decimal("1000.00"), stock_quantity=5, is_active=True)
    db.add_all([v1, v2])

    off1 = SellerOffer(
        product_id=p1.id,
        seller_id=seller.id,
        title="20% Off Lamp",
        discount_type="PERCENTAGE",
        discount_value=Decimal("20.00"),
        original_price=Decimal("1000.00"),
        offer_price=Decimal("800.00"),
        status="ACTIVE",
        start_date=now - timedelta(hours=1),
        end_date=now + timedelta(days=2),
    )
    off2 = SellerOffer(
        product_id=p2.id,
        seller_id=seller.id,
        title="20% Off Rugs",
        discount_type="PERCENTAGE",
        discount_value=Decimal("20.00"),
        original_price=Decimal("1000.00"),
        offer_price=Decimal("800.00"),
        status="ACTIVE",
        start_date=now - timedelta(hours=1),
        end_date=now + timedelta(days=2),
    )
    db.add_all([off1, off2])
    db.commit()

    # 1. Meilisearch hit -> normalize -> apply_active_offers_to_public_items must NOT double-discount
    doc1 = build_product_document(db, p1.id)
    assert doc1 is not None
    assert doc1["price"] == 800.0
    assert doc1["has_deal"] is True
    assert doc1["original_price"] == 1000.0

    item1 = normalize_meilisearch_hit(doc1)
    assert item1.specifications.get("has_deal") is True
    assert item1.specifications.get("original_price") == 1000.0
    apply_active_offers_to_public_items(db, [item1])
    assert Decimal(str(item1.price)) == Decimal("800.00")

    # 2. Multi-variant product-level percentage deal applies 20% off min_variant_price (500 -> 400)
    doc2 = build_product_document(db, p2.id)
    assert doc2 is not None
    assert doc2["price"] == 400.0
    assert doc2["min_price"] == 400.0

    docs_batch = build_product_documents(db, product_ids=[p1.id, p2.id])
    by_id = {d["id"]: d for d in docs_batch}
    assert by_id[p1.id]["price"] == 800.0
    assert by_id[p2.id]["price"] == 400.0

    # 3. Variant-specific offer on active vs deactivated variant
    v3 = ProductVariant(product_id=p2.id, sku="RUG-XL", title="XL", price=Decimal("1200.00"), stock_quantity=3, is_active=True)
    db.add(v3)
    db.flush()
    off3 = SellerOffer(
        product_id=p2.id,
        variant_id=v3.id,
        seller_id=seller.id,
        title="XL Flash Deal",
        discount_type="FIXED_PRICE",
        original_price=Decimal("1200.00"),
        offer_price=Decimal("350.00"),
        status="ACTIVE",
        start_date=now - timedelta(hours=1),
        end_date=now + timedelta(days=2),
    )
    db.add(off3)
    db.commit()

    doc_xl_active = build_product_document(db, p2.id)
    assert doc_xl_active is not None
    assert doc_xl_active["price"] == 350.0
    assert doc_xl_active["min_price"] == 350.0
    assert doc_xl_active["max_price"] == 1200.0

    # Deactivate XL variant: Meilisearch doc must ignore off3 and fall back to off2 on min_variant_price (400.0)
    v3.is_active = False
    db.commit()
    doc_xl_inactive = build_product_document(db, p2.id)
    assert doc_xl_inactive is not None
    assert doc_xl_inactive["price"] == 400.0
    assert doc_xl_inactive["max_price"] == 1000.0


def test_suspended_seller_rejected_in_cart_and_storefront(db: Session, client: TestClient):
    seller, buyer, _admin, cat = _seed_seller_and_category(db, "susp1")
    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Suspendable Chair",
        price=Decimal("1500.00"),
        stock_quantity=5,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.flush()

    cart = Cart(user_id=buyer.id)
    db.add(cart)
    db.flush()
    db.add(CartItem(cart_id=cart.id, product_id=prod.id, quantity=1))
    db.commit()

    # Active seller: available in cart and storefront
    cart_resp = build_cart_response(cart, db)
    assert len(cart_resp.items) == 1
    assert cart_resp.items[0].is_available is True

    # Suspend seller
    seller.account_status = "SUSPENDED"
    db.commit()

    cart_resp_after = build_cart_response(cart, db)
    assert cart_resp_after.items[0].is_available is False

    buyer_token = create_access_token(buyer.id)
    add_res = client.post(
        "/api/cart/items",
        json={"product_id": prod.id, "quantity": 1},
        headers={"Authorization": f"Bearer {buyer_token}"},
    )
    assert add_res.status_code == 404

    store_res = client.get(f"/api/stores/{seller.id}")
    assert store_res.status_code == 404


def test_admin_resume_offer_outbox_atomicity(db: Session, client: TestClient):
    seller, _buyer, admin, cat = _seed_seller_and_category(db, "resume1")
    now = datetime.now(timezone.utc)
    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Resume Test Table",
        price=Decimal("2000.00"),
        stock_quantity=5,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.flush()

    expired_offer = SellerOffer(
        product_id=prod.id,
        seller_id=seller.id,
        title="Expired Deal",
        discount_type="FIXED_PRICE",
        original_price=Decimal("2000.00"),
        offer_price=Decimal("1500.00"),
        status="PAUSED",
        paused_by_admin=True,
        start_date=now - timedelta(days=5),
        end_date=now - timedelta(hours=1),
    )
    valid_offer = SellerOffer(
        product_id=prod.id,
        seller_id=seller.id,
        title="Valid Deal",
        discount_type="FIXED_PRICE",
        original_price=Decimal("2000.00"),
        offer_price=Decimal("1600.00"),
        status="PAUSED",
        paused_by_admin=True,
        start_date=now - timedelta(hours=1),
        end_date=now + timedelta(days=2),
    )
    db.add_all([expired_offer, valid_offer])
    db.commit()

    admin_token = create_access_token(admin.id)
    res_exp = client.post(
        f"/api/admin/offers/{expired_offer.id}/resume",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_exp.status_code == 400
    db.refresh(expired_offer)
    assert expired_offer.status == "EXPIRED"
    outbox_jobs = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.entity_id == prod.id).all()
    assert len(outbox_jobs) >= 1

    res_ok = client.post(
        f"/api/admin/offers/{valid_offer.id}/resume",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_ok.status_code == 200
    db.refresh(valid_offer)
    assert valid_offer.status == "ACTIVE"


def test_homepage_metadata_cache_invalidated_only_after_commit(db: Session):
    invalidate_homepage_metadata_cache()
    _METADATA_CACHE["cat_counts"] = {1: 42}
    _METADATA_CACHE["store_names"] = {1: "Cached Shop"}
    _METADATA_CACHE["last_updated"] = time.time()

    search_sync.enqueue_product_sync(db, 999)
    # Before commit, cache must not be invalidated yet
    assert _METADATA_CACHE["cat_counts"] == {1: 42}

    db.commit()
    # After commit, cache is invalidated
    assert _METADATA_CACHE["cat_counts"] is None
    assert _METADATA_CACHE["store_names"] is None


def test_hidden_review_excluded_everywhere_and_can_review_false(db: Session, client: TestClient):
    seller, buyer, _admin, cat = _seed_seller_and_category(db, "rev1")
    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Review Audit Vase",
        price=Decimal("500.00"),
        stock_quantity=5,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.flush()

    rev = ProductReview(
        product_id=prod.id,
        user_id=buyer.id,
        user_name=buyer.name,
        rating=1,
        title="Moderated",
        comment="[This review has been removed by platform moderation for violating guidelines.]",
        verified_purchase=True,
    )
    db.add(rev)
    db.commit()

    buyer_token = create_access_token(buyer.id)
    pdp_revs = client.get(
        f"/api/products/{prod.id}/reviews",
        headers={"Authorization": f"Bearer {buyer_token}"},
    )
    assert pdp_revs.status_code == 200
    body = pdp_revs.json()
    assert body["total_reviews"] == 0
    assert body["can_review"] is False

    seller_token = create_access_token(seller.id)
    seller_revs = client.get(
        "/api/seller/reviews",
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert seller_revs.status_code == 200
    assert seller_revs.json()["summary"]["total_reviews"] == 0

    demand_res = client.get(
        "/api/seller/analytics/demand",
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert demand_res.status_code == 200
    demand_items = demand_res.json()["items"]
    assert demand_items[0]["reviews_count"] == 0
