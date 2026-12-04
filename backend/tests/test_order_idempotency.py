"""Tests for idempotent order creation preventing duplicate orders on retries."""

import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import create_access_token
from app.db.session import Base, get_db
from app.main import app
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
    finally:
        app.dependency_overrides.pop(get_db, None)
