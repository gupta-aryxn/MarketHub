"""Tests for idempotent order creation preventing duplicate orders on retries."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import create_access_token
from app.db.session import Base, get_db
from app.main import app
from app.models.order import IdempotencyKey
from app.models.product import Category, Product
from app.models.user import SellerApplication, User, UserAddress


def test_create_order_idempotency_prevents_duplicates_and_double_deduction():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = TestingSessionLocal()
    try:
        buyer = User(
            name="Buyer One",
            email=f"buyer_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="BUYER",
        )
        seller = User(
            name="Seller One",
            email=f"seller_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="SELLER",
        )
        db.add_all([buyer, seller])
        db.flush()

        db.add(
            SellerApplication(
                user_id=seller.id,
                shop_name="Verified Shop",
                business_email="shop@example.com",
                status="APPROVED",
            )
        )
        cat = Category(name="Electronics", slug=f"electronics-{uuid.uuid4().hex[:4]}")
        db.add(cat)
        db.flush()

        prod = Product(
            seller_id=seller.id,
            category_id=cat.id,
            name="Wireless Mouse",
            price=Decimal("999.00"),
            stock_quantity=10,
            is_active=True,
            is_cod_eligible=True,
            moderation_status="APPROVED",
        )
        db.add(prod)
        db.flush()

        addr = UserAddress(
            user_id=buyer.id,
            full_name="Buyer One",
            phone="9999999999",
            street_address="123 Main St",
            city="Delhi",
            state="DL",
            pincode="110001",
            is_default=True,
        )
        db.add(addr)
        db.commit()

        buyer_id = buyer.id
        prod_id = prod.id
        addr_id = addr.id
    finally:
        db.close()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_access_token(buyer_id)
    idem_key = f"idem-{uuid.uuid4().hex}"

    try:
        payload = {
            "address_id": addr_id,
            "payment_method": "COD",
            "direct_buy_item": {"product_id": prod_id, "quantity": 2},
            "idempotency_key": idem_key,
        }
        r1 = client.post(
            "/api/orders",
            json=payload,
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": idem_key},
        )
        assert r1.status_code == 201, r1.text
        d1 = r1.json()

        # Retry with the exact same idempotency key must return the same order without deducting stock again
        r2 = client.post(
            "/api/orders",
            json=payload,
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": idem_key},
        )
        assert r2.status_code == 201, r2.text
        d2 = r2.json()

        assert d1["id"] == d2["id"]
        assert d1["order_number"] == d2["order_number"]

        check_db = TestingSessionLocal()
        try:
            refreshed_prod = check_db.query(Product).filter(Product.id == prod_id).first()
            assert refreshed_prod is not None
            assert refreshed_prod.stock_quantity == 8
        finally:
            check_db.close()

        # Reusing the same key with a different payload (e.g. different quantity) must return 409 Conflict
        modified_payload = {
            "address_id": addr_id,
            "payment_method": "COD",
            "direct_buy_item": {"product_id": prod_id, "quantity": 3},
            "idempotency_key": idem_key,
        }
        r3 = client.post(
            "/api/orders",
            json=modified_payload,
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": idem_key},
        )
        assert r3.status_code == 409, r3.text
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_idempotency_key_scoped_per_user_and_cart_modification():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = TestingSessionLocal()
    try:
        buyer1 = User(
            name="Buyer One",
            email=f"b1_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="BUYER",
        )
        buyer2 = User(
            name="Buyer Two",
            email=f"b2_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="BUYER",
        )
        seller = User(
            name="Seller One",
            email=f"s1_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="SELLER",
        )
        db.add_all([buyer1, buyer2, seller])
        db.flush()

        db.add(
            SellerApplication(
                user_id=seller.id,
                shop_name="Verified Shop",
                business_email="shop@example.com",
                status="APPROVED",
            )
        )
        cat = Category(name="Gadgets", slug=f"gadgets-{uuid.uuid4().hex[:4]}")
        db.add(cat)
        db.flush()

        prod = Product(
            seller_id=seller.id,
            category_id=cat.id,
            name="Mechanical Keyboard",
            price=Decimal("2499.00"),
            stock_quantity=20,
            is_active=True,
            is_cod_eligible=True,
            moderation_status="APPROVED",
        )
        db.add(prod)
        db.flush()

        addr1 = UserAddress(
            user_id=buyer1.id,
            full_name="Buyer One",
            phone="9999999991",
            street_address="1 First St",
            city="Delhi",
            state="DL",
            pincode="110001",
            is_default=True,
        )
        addr2 = UserAddress(
            user_id=buyer2.id,
            full_name="Buyer Two",
            phone="9999999992",
            street_address="2 Second St",
            city="Mumbai",
            state="MH",
            pincode="400001",
            is_default=True,
        )
        db.add_all([addr1, addr2])
        db.commit()

        b1_id, b2_id = buyer1.id, buyer2.id
        a1_id, a2_id = addr1.id, addr2.id
        prod_id = prod.id
    finally:
        db.close()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    shared_key = f"shared-key-{uuid.uuid4().hex[:8]}"

    try:
        # 1. Buyer 1 places a cart order
        t1 = create_access_token(b1_id)
        t2 = create_access_token(b2_id)

        client.post("/api/cart", json={"product_id": prod_id, "quantity": 1}, headers={"Authorization": f"Bearer {t1}"})
        r1 = client.post(
            "/api/orders",
            json={"address_id": a1_id, "payment_method": "COD"},
            headers={"Authorization": f"Bearer {t1}", "Idempotency-Key": shared_key},
        )
        assert r1.status_code == 201, r1.text

        # 2. Buyer 1 replays exact same cart order (cart is now empty) -> returns cached 201
        r1_replay = client.post(
            "/api/orders",
            json={"address_id": a1_id, "payment_method": "COD"},
            headers={"Authorization": f"Bearer {t1}", "Idempotency-Key": shared_key},
        )
        assert r1_replay.status_code == 201, r1_replay.text
        assert r1_replay.json()["id"] == r1.json()["id"]

        # 3. Buyer 1 adds new items to cart and reuses same key -> 409 Conflict
        client.post("/api/cart", json={"product_id": prod_id, "quantity": 2}, headers={"Authorization": f"Bearer {t1}"})
        r1_modified = client.post(
            "/api/orders",
            json={"address_id": a1_id, "payment_method": "COD"},
            headers={"Authorization": f"Bearer {t1}", "Idempotency-Key": shared_key},
        )
        assert r1_modified.status_code == 409, r1_modified.text

        # 4. Buyer 2 uses the EXACT same Idempotency-Key string -> succeeds independently
        r2 = client.post(
            "/api/orders",
            json={"address_id": a2_id, "payment_method": "COD", "direct_buy_item": {"product_id": prod_id, "quantity": 1}},
            headers={"Authorization": f"Bearer {t2}", "Idempotency-Key": shared_key},
        )
        assert r2.status_code == 201, r2.text
        assert r2.json()["id"] != r1.json()["id"]
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_expired_and_whitespace_idempotency_keys():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = TestingSessionLocal()
    try:
        buyer = User(
            name="Expiry Buyer",
            email=f"exp_buyer_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="BUYER",
        )
        seller = User(
            name="Expiry Seller",
            email=f"exp_seller_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="SELLER",
        )
        db.add_all([buyer, seller])
        db.flush()

        db.add(
            SellerApplication(
                user_id=seller.id,
                shop_name="Expiry Shop",
                business_email="exp_shop@example.com",
                status="APPROVED",
            )
        )
        cat = Category(name="Expiry Cat", slug=f"exp-cat-{uuid.uuid4().hex[:4]}")
        db.add(cat)
        db.flush()

        prod = Product(
            seller_id=seller.id,
            category_id=cat.id,
            name="Expiry Mouse",
            price=Decimal("500.00"),
            stock_quantity=10,
            is_active=True,
            is_cod_eligible=True,
            moderation_status="APPROVED",
        )
        addr = UserAddress(
            user_id=buyer.id,
            full_name="Expiry Buyer",
            phone="9999999999",
            street_address="123 Expiry St",
            city="Delhi",
            state="DL",
            pincode="110001",
            is_default=True,
        )
        db.add_all([prod, addr])
        db.flush()

        expired_key = f"expired-key-{uuid.uuid4().hex[:8]}"
        db.add(
            IdempotencyKey(
                user_id=buyer.id,
                idempotency_key=expired_key,
                request_hash="stale-hash",
                response_status_code=201,
                response_body={"id": 999999, "order_number": "STALE-ORDER"},
                order_id=None,
                expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
            )
        )
        db.commit()
        buyer_id, prod_id, addr_id = buyer.id, prod.id, addr.id
    finally:
        db.close()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = create_access_token(buyer_id)

    try:
        # 1. Reusing an expired key creates a fresh order instead of returning stale response or crashing
        r1 = client.post(
            "/api/orders",
            json={
                "address_id": addr_id,
                "payment_method": "COD",
                "direct_buy_item": {"product_id": prod_id, "quantity": 1},
            },
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": expired_key},
        )
        assert r1.status_code == 201, r1.text
        assert r1.json()["order_number"] != "STALE-ORDER"

        # 2. Whitespace-only Idempotency-Key is ignored cleanly (each request creates a new order)
        r2 = client.post(
            "/api/orders",
            json={
                "address_id": addr_id,
                "payment_method": "COD",
                "direct_buy_item": {"product_id": prod_id, "quantity": 1},
            },
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "   "},
        )
        r3 = client.post(
            "/api/orders",
            json={
                "address_id": addr_id,
                "payment_method": "COD",
                "direct_buy_item": {"product_id": prod_id, "quantity": 1},
            },
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "   "},
        )
        assert r2.status_code == 201, r2.text
        assert r3.status_code == 201, r3.text
        assert r2.json()["id"] != r3.json()["id"]
    finally:
        app.dependency_overrides.pop(get_db, None)
