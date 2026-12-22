"""Real PostgreSQL Concurrency Proof Tests for Order Checkout & Deadlock Prevention.

Tests:
1. Oversell Prevention: 12 concurrent checkout requests competing for the last 2 units
   of a product (and a variant) — exactly 2 succeed, the rest fail cleanly with
   insufficient inventory, and final stock_quantity == 0 (never negative).
2. Deadlock Prevention: Concurrent multi-item cart checkouts requesting overlapping
   products in opposite cart orders ([Product A, Product B] vs [Product B, Product A]) —
   zero PostgreSQL deadlock errors occur, and final stock + InventoryAdjustment counts
   match exactly.
"""

import os
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.api.routes.orders import create_customer_order
from app.db.session import Base
from app.models.cart import Cart, CartItem
from app.models.product import Category, InventoryAdjustment, Product, ProductVariant
from app.models.user import SellerApplication, User
from app.schemas.base import DirectBuyItem, OrderCreateRequest
from app.services.product_service import _sync_parent_stock_from_variants

PG_PORT = 5433
PG_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "pgdata"))
PG_BIN = r"C:\Program Files\PostgreSQL\17\bin\postgres.exe"
PG_URL = os.getenv("TEST_POSTGRES_URL") or f"postgresql+psycopg://postgres@127.0.0.1:{PG_PORT}/postgres"


@pytest.fixture(scope="module")
def pg_server():
    """Start local PostgreSQL test server on port 5433 unless TEST_POSTGRES_URL is provided."""
    if os.getenv("TEST_POSTGRES_URL"):
        yield None
        return
    if not os.path.exists(PG_BIN):
        pytest.skip(f"Standalone PostgreSQL server binary not found at {PG_BIN}")

    proc = subprocess.Popen(
        [PG_BIN, "-D", PG_DATA, "-p", str(PG_PORT), "-h", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    import psycopg

    deadline = time.time() + 15
    connected = False
    raw_conn_url = f"postgresql://postgres@127.0.0.1:{PG_PORT}/postgres"
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"PostgreSQL exited prematurely with code {proc.returncode}")
        try:
            with psycopg.connect(raw_conn_url, connect_timeout=2):
                connected = True
                break
        except Exception:
            time.sleep(0.5)

    if not connected:
        proc.terminate()
        raise RuntimeError("PostgreSQL test instance on port 5433 timed out starting up.")

    yield proc
    subprocess.run(
        [r"C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe", "stop", "-D", PG_DATA, "-m", "immediate"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        proc.kill()
    except Exception:
        pass


@pytest.fixture(scope="module")
def pg_engine(pg_server):
    engine = create_engine(
        PG_URL,
        poolclass=NullPool,
        isolation_level="READ COMMITTED",
    )
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def pg_session_factory(pg_engine):
    return sessionmaker(bind=pg_engine, expire_on_commit=False)


@pytest.fixture(scope="module")
def concurrency_fixtures(pg_engine):
    Session = sessionmaker(bind=pg_engine, expire_on_commit=False)
    db = Session()

    run_id = uuid.uuid4().hex[:8]
    seller = User(
        email=f"order_conc_seller_{run_id}@example.com",
        name="Order Concurrency Seller",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(seller)
    db.commit()

    seller_app = SellerApplication(
        user_id=seller.id,
        shop_name="Order Concurrency Shop",
        status="APPROVED",
    )
    cat = Category(
        name=f"Order Concurrency Cat {run_id}",
        slug=f"order-conc-cat-{run_id}",
        description="Concurrency test category",
    )
    db.add_all([seller_app, cat])

    buyers = [
        User(
            email=f"order_conc_buyer_{run_id}_{i}@example.com",
            name=f"Concurrency Buyer {i}",
            role="BUYER",
            account_status="ACTIVE",
        )
        for i in range(1, 17)
    ]
    db.add_all(buyers)
    db.commit()

    data = {
        "seller_id": seller.id,
        "category_id": cat.id,
        "buyer_ids": [b.id for b in buyers],
    }
    db.close()
    return data


def test_oversell_prevention_last_two_units(pg_session_factory, concurrency_fixtures):
    """12 concurrent checkout requests competing for the last 2 units must yield 2 successes, 10 rejections, stock == 0."""
    seller_id = concurrency_fixtures["seller_id"]
    category_id = concurrency_fixtures["category_id"]
    buyer_ids = concurrency_fixtures["buyer_ids"][:12]

    setup_db = pg_session_factory()
    prod = Product(
        seller_id=seller_id,
        category_id=category_id,
        name="Last Two Units Product",
        price=Decimal("499.00"),
        stock_quantity=2,
        sku=f"LAST2-{uuid.uuid4().hex[:6]}",
        is_active=True,
        moderation_status="APPROVED",
    )
    setup_db.add(prod)
    setup_db.commit()
    prod_id = prod.id
    setup_db.close()

    def attempt_checkout(buyer_id: int) -> str:
        db = pg_session_factory()
        try:
            buyer = db.query(User).filter(User.id == buyer_id).first()
            req = OrderCreateRequest(
                direct_buy_item=DirectBuyItem(product_id=prod_id, variant_id=None, quantity=1),
                shipping_address="123 Lock Street",
                shipping_city="Mumbai",
                shipping_state="Maharashtra",
                shipping_pincode="400001",
                payment_method="COD",
            )
            order = create_customer_order(payload=req, background_tasks=None, current_user=buyer, db=db)
            return f"OK:{order.id}"
        except HTTPException as exc:
            if exc.status_code == 400 and "Insufficient inventory" in str(exc.detail):
                return "INSUFFICIENT"
            raise
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(attempt_checkout, bid) for bid in buyer_ids]
        results = [f.result() for f in as_completed(futures)]

    successes = [r for r in results if r.startswith("OK:")]
    failures = [r for r in results if r == "INSUFFICIENT"]

    assert len(successes) == 2
    assert len(failures) == 10

    verify_db = pg_session_factory()
    updated_prod = verify_db.query(Product).filter(Product.id == prod_id).first()
    adj_count = verify_db.query(InventoryAdjustment).filter(InventoryAdjustment.product_id == prod_id).count()
    assert updated_prod.stock_quantity == 0
    assert adj_count == 2
    verify_db.close()


def test_oversell_prevention_variant_last_two_units(pg_session_factory, concurrency_fixtures):
    """12 concurrent checkout requests competing for the last 2 units of a variant must never oversell."""
    seller_id = concurrency_fixtures["seller_id"]
    category_id = concurrency_fixtures["category_id"]
    buyer_ids = concurrency_fixtures["buyer_ids"][:12]

    setup_db = pg_session_factory()
    prod = Product(
        seller_id=seller_id,
        category_id=category_id,
        name="Last Two Units Variant Product",
        price=Decimal("799.00"),
        stock_quantity=2,
        sku=f"VLAST2-{uuid.uuid4().hex[:6]}",
        is_active=True,
        moderation_status="APPROVED",
    )
    setup_db.add(prod)
    setup_db.flush()
    var = ProductVariant(
        product_id=prod.id,
        sku=f"VAR2-{uuid.uuid4().hex[:6]}",
        title="Limited Edition",
        price=Decimal("799.00"),
        stock_quantity=2,
        is_active=True,
    )
    setup_db.add(var)
    _sync_parent_stock_from_variants(setup_db, prod)
    setup_db.commit()
    prod_id, var_id = prod.id, var.id
    setup_db.close()

    def attempt_checkout(buyer_id: int) -> str:
        db = pg_session_factory()
        try:
            buyer = db.query(User).filter(User.id == buyer_id).first()
            req = OrderCreateRequest(
                direct_buy_item=DirectBuyItem(product_id=prod_id, variant_id=var_id, quantity=1),
                shipping_address="123 Variant Lane",
                shipping_city="Delhi",
                shipping_state="Delhi",
                shipping_pincode="110001",
                payment_method="COD",
            )
            order = create_customer_order(payload=req, background_tasks=None, current_user=buyer, db=db)
            return f"OK:{order.id}"
        except HTTPException as exc:
            if exc.status_code == 400 and "Insufficient inventory" in str(exc.detail):
                return "INSUFFICIENT"
            raise
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = [f.result() for f in as_completed([pool.submit(attempt_checkout, bid) for bid in buyer_ids])]

    assert len([r for r in results if r.startswith("OK:")]) == 2
    assert len([r for r in results if r == "INSUFFICIENT"]) == 10

    verify_db = pg_session_factory()
    v = verify_db.query(ProductVariant).filter(ProductVariant.id == var_id).first()
    p = verify_db.query(Product).filter(Product.id == prod_id).first()
    assert v.stock_quantity == 0
    assert p.stock_quantity == 0
    verify_db.close()


def test_deadlock_prevention_opposite_cart_orders(pg_session_factory, concurrency_fixtures):
    """Concurrent multi-item cart checkouts with opposite insertion orders ([A, B] vs [B, A]) must not deadlock."""
    seller_id = concurrency_fixtures["seller_id"]
    category_id = concurrency_fixtures["category_id"]
    buyer_ids = concurrency_fixtures["buyer_ids"][:12]

    setup_db = pg_session_factory()
    prod_a = Product(
        seller_id=seller_id,
        category_id=category_id,
        name="Deadlock Test Product A",
        price=Decimal("250.00"),
        stock_quantity=20,
        sku=f"DL-A-{uuid.uuid4().hex[:6]}",
        is_active=True,
        moderation_status="APPROVED",
    )
    prod_b = Product(
        seller_id=seller_id,
        category_id=category_id,
        name="Deadlock Test Product B",
        price=Decimal("350.00"),
        stock_quantity=20,
        sku=f"DL-B-{uuid.uuid4().hex[:6]}",
        is_active=True,
        moderation_status="APPROVED",
    )
    setup_db.add_all([prod_a, prod_b])
    setup_db.flush()
    pid_a, pid_b = prod_a.id, prod_b.id

    # Half the buyers insert [A, B], the other half insert [B, A]
    for idx, bid in enumerate(buyer_ids):
        cart = setup_db.query(Cart).filter(Cart.user_id == bid).first()
        if not cart:
            cart = Cart(user_id=bid)
            setup_db.add(cart)
            setup_db.flush()
        else:
            setup_db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
            setup_db.flush()

        pair = [pid_a, pid_b] if idx % 2 == 0 else [pid_b, pid_a]
        for pid in pair:
            setup_db.add(CartItem(cart_id=cart.id, product_id=pid, variant_id=None, quantity=1))

    setup_db.commit()
    setup_db.close()

    def checkout_cart(buyer_id: int) -> int:
        db = pg_session_factory()
        try:
            buyer = db.query(User).filter(User.id == buyer_id).first()
            req = OrderCreateRequest(
                direct_buy_item=None,
                shipping_address="456 Deadlock Ave",
                shipping_city="Bengaluru",
                shipping_state="Karnataka",
                shipping_pincode="560001",
                payment_method="COD",
            )
            order = create_customer_order(payload=req, background_tasks=None, current_user=buyer, db=db)
            return order.id
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=12) as pool:
        order_ids = [f.result() for f in as_completed([pool.submit(checkout_cart, bid) for bid in buyer_ids])]

    assert len(order_ids) == 12

    verify_db = pg_session_factory()
    pa = verify_db.query(Product).filter(Product.id == pid_a).first()
    pb = verify_db.query(Product).filter(Product.id == pid_b).first()
    adj_a = verify_db.query(InventoryAdjustment).filter(InventoryAdjustment.product_id == pid_a).count()
    adj_b = verify_db.query(InventoryAdjustment).filter(InventoryAdjustment.product_id == pid_b).count()

    assert pa.stock_quantity == 8  # 20 - 12
    assert pb.stock_quantity == 8  # 20 - 12
    assert adj_a == 12
    assert adj_b == 12
    verify_db.close()


def test_concurrent_duplicate_idempotency_key_creates_single_order(pg_session_factory, concurrency_fixtures):
    """Simultaneous requests by the same buyer with the same Idempotency-Key must create only 1 order."""
    seller_id = concurrency_fixtures["seller_id"]
    category_id = concurrency_fixtures["category_id"]
    buyer_id = concurrency_fixtures["buyer_ids"][15]

    setup_db = pg_session_factory()
    prod = Product(
        seller_id=seller_id,
        category_id=category_id,
        name="Idempotent Race Product",
        price=Decimal("500.00"),
        stock_quantity=10,
        sku=f"IDEM-RACE-{uuid.uuid4().hex[:6]}",
        is_active=True,
        moderation_status="APPROVED",
    )
    setup_db.add(prod)
    setup_db.commit()
    prod_id = prod.id
    setup_db.close()

    idem_key = f"race-key-{uuid.uuid4().hex}"

    def attempt_duplicate_order() -> int:
        db = pg_session_factory()
        try:
            buyer = db.query(User).filter(User.id == buyer_id).first()
            req = OrderCreateRequest(
                direct_buy_item=DirectBuyItem(product_id=prod_id, variant_id=None, quantity=2),
                shipping_address="789 Race Condition Blvd",
                shipping_city="Pune",
                shipping_state="Maharashtra",
                shipping_pincode="411001",
                payment_method="COD",
                idempotency_key=idem_key,
            )
            order = create_customer_order(
                payload=req,
                background_tasks=None,
                idempotency_key=idem_key,
                current_user=buyer,
                db=db,
            )
            return order.id
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=6) as pool:
        order_ids = [f.result() for f in as_completed([pool.submit(attempt_duplicate_order) for _ in range(6)])]

    assert len(set(order_ids)) == 1

    verify_db = pg_session_factory()
    updated_prod = verify_db.query(Product).filter(Product.id == prod_id).first()
    adj_count = verify_db.query(InventoryAdjustment).filter(InventoryAdjustment.product_id == prod_id).count()
    assert updated_prod.stock_quantity == 8  # Deducted only once (10 - 2)
    assert adj_count == 1
    verify_db.close()


def test_concurrent_cancellation_restock_ordered_locking(pg_session_factory, concurrency_fixtures):
    """Concurrent multi-product order cancellations must restore stock atomically without deadlocks."""
    from app.api.routes.orders import cancel_buyer_order
    from app.schemas.base import OrderCancelRequest

    seller_id = concurrency_fixtures["seller_id"]
    category_id = concurrency_fixtures["category_id"]
    buyer_ids = concurrency_fixtures["buyer_ids"][:6]

    setup_db = pg_session_factory()
    try:
        prod_a = Product(
            seller_id=seller_id,
            category_id=category_id,
            name="Cancel Lock Product A",
            price=Decimal("200.00"),
            stock_quantity=20,
            sku=f"CL-A-{uuid.uuid4().hex[:6]}",
            is_active=True,
            moderation_status="APPROVED",
        )
        prod_b = Product(
            seller_id=seller_id,
            category_id=category_id,
            name="Cancel Lock Product B",
            price=Decimal("300.00"),
            stock_quantity=20,
            sku=f"CL-B-{uuid.uuid4().hex[:6]}",
            is_active=True,
            moderation_status="APPROVED",
        )
        setup_db.add_all([prod_a, prod_b])
        setup_db.flush()
        pid_a, pid_b = prod_a.id, prod_b.id

        order_pairs: list[tuple[int, int]] = []
        for idx, bid in enumerate(buyer_ids):
            cart = setup_db.query(Cart).filter(Cart.user_id == bid).first()
            if not cart:
                cart = Cart(user_id=bid)
                setup_db.add(cart)
                setup_db.flush()
            else:
                setup_db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
                setup_db.flush()

            pair = [pid_a, pid_b] if idx % 2 == 0 else [pid_b, pid_a]
            for pid in pair:
                setup_db.add(CartItem(cart_id=cart.id, product_id=pid, variant_id=None, quantity=1))
            setup_db.commit()

            buyer = setup_db.query(User).filter(User.id == bid).first()
            req = OrderCreateRequest(
                direct_buy_item=None,
                shipping_address="100 Cancel Way",
                shipping_city="Mumbai",
                shipping_state="Maharashtra",
                shipping_pincode="400001",
                payment_method="COD",
            )
            ord_resp = create_customer_order(payload=req, background_tasks=None, current_user=buyer, db=setup_db)
            order_pairs.append((bid, ord_resp.id))
    finally:
        setup_db.close()

    def cancel_one(pair: tuple[int, int]) -> str:
        bid, oid = pair
        db = pg_session_factory()
        try:
            buyer = db.query(User).filter(User.id == bid).first()
            res = cancel_buyer_order(
                order_id=oid,
                payload=OrderCancelRequest(reason="Changed mind"),
                background_tasks=None,
                current_user=buyer,
                db=db,
            )
            return res.status
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = [f.result() for f in as_completed([pool.submit(cancel_one, p) for p in order_pairs])]

    assert all(s == "CANCELLED" for s in statuses)

    verify_db = pg_session_factory()
    try:
        pa = verify_db.query(Product).filter(Product.id == pid_a).first()
        pb = verify_db.query(Product).filter(Product.id == pid_b).first()
        assert pa.stock_quantity == 20
        assert pb.stock_quantity == 20
    finally:
        verify_db.close()
