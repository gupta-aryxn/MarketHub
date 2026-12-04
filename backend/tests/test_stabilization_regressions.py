from __future__ import annotations

import ipaddress
import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as _SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app import main, models
from app.db.session import Base
from app.schemas import DirectBuyItem, OrderCreateRequest, ReturnRequestCreate
from app.search.product_document import build_product_document


def SimpleNamespace(**kwargs: Any) -> Any:
    return _SimpleNamespace(**kwargs)


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    test_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = test_session()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def create_marketplace_fixture(db, *, stock=0, variant_stocks=None, cod_eligible=True):
    suffix = uuid.uuid4().hex[:12]
    category = models.Category(name=f"Test {suffix}", slug=f"test-{suffix}")
    seller = models.User(
        name="Seller",
        email=f"seller-{suffix}@example.test",
        hashed_password="not-a-real-password-hash",
        role="SELLER",
    )
    buyer = models.User(
        name="Buyer",
        email=f"buyer-{suffix}@example.test",
        hashed_password="not-a-real-password-hash",
        role="BUYER",
    )
    db.add_all([category, seller, buyer])
    db.flush()
    application = models.SellerApplication(
        user_id=seller.id,
        shop_name="Regression Shop",
        status="APPROVED",
    )
    product = models.Product(
        seller_id=seller.id,
        category_id=category.id,
        name="Regression Product",
        price=Decimal("10.00"),
        stock_quantity=stock,
        is_cod_eligible=cod_eligible,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add_all([application, product])
    db.flush()

    variants = []
    for index, variant_stock in enumerate(variant_stocks or []):
        variant = models.ProductVariant(
            product_id=product.id,
            sku=f"SKU-{suffix}-{index}",
            title=f"Option {index}",
            attributes={"option": index},
            price=Decimal("10.00"),
            stock_quantity=variant_stock,
            is_active=True,
        )
        db.add(variant)
        variants.append(variant)
    db.flush()
    return SimpleNamespace(
        buyer=buyer,
        seller=seller,
        application=application,
        product=product,
        variants=variants,
    )


def place_order(db, fixture, *, variant_id=None, quantity=1, payment_method="COD"):
    return main.create_customer_order(
        OrderCreateRequest(
            shipping_address="1 Regression Road",
            payment_method=payment_method,
            direct_buy_item=DirectBuyItem(
                product_id=fixture.product.id,
                variant_id=variant_id,
                quantity=quantity,
            ),
        ),
        current_user=fixture.buyer,
        db=db,
    )


def test_variant_order_reserves_variant_and_updates_parent_and_search(db_session):
    fixture = create_marketplace_fixture(db_session, variant_stocks=[1, 2])

    order = place_order(db_session, fixture, variant_id=fixture.variants[0].id)

    db_session.refresh(fixture.product)
    db_session.refresh(fixture.variants[0])
    db_session.refresh(fixture.variants[1])
    document = build_product_document(db_session, fixture.product.id)
    adjustment = (
        db_session.query(models.InventoryAdjustment)
        .filter(models.InventoryAdjustment.reason == "ORDER_PURCHASE")
        .one()
    )
    assert order.status in ("CONFIRMED", "PROCESSING")
    assert fixture.variants[0].stock_quantity == 0
    assert fixture.variants[1].stock_quantity == 2
    assert fixture.product.stock_quantity == 2
    assert (adjustment.previous_stock, adjustment.new_stock) == (1, 0)
    assert document is not None
    assert document["stock_quantity"] == 2
    assert document["is_in_stock"] is True
    sync_job = db_session.query(models.SearchSyncOutbox).one()
    assert sync_job.action == "SYNC_PRODUCT"
    assert sync_job.entity_id == fixture.product.id


def test_variant_order_rejects_insufficient_stock_and_non_variant_fulfillment(db_session):
    fixture = create_marketplace_fixture(db_session, variant_stocks=[1, 2])

    with pytest.raises(HTTPException) as insufficient:
        place_order(db_session, fixture, variant_id=fixture.variants[0].id, quantity=2)
    assert insufficient.value.status_code == 400

    # When no active variant is available, selecting a variant is required (409)
    for v in fixture.variants:
        v.is_active = False
    db_session.flush()

    with pytest.raises(HTTPException) as missing_variant:
        place_order(db_session, fixture)
    assert missing_variant.value.status_code == 409
    assert db_session.query(models.Order).count() == 0


def test_non_variant_order_still_uses_parent_inventory(db_session, monkeypatch):
    fixture = create_marketplace_fixture(db_session, stock=3)
    monkeypatch.setattr(main.search_sync, "enqueue_product_sync", lambda db, product_id: None)

    place_order(db_session, fixture, quantity=2)

    db_session.refresh(fixture.product)
    assert fixture.product.stock_quantity == 1
    assert db_session.query(models.InventoryAdjustment).one().new_stock == 1


def test_fulfillment_timestamps_enable_return_eligibility(db_session):
    fixture = create_marketplace_fixture(db_session)
    order = models.Order(
        order_number=f"MH-{uuid.uuid4().hex[:10]}",
        buyer_id=fixture.buyer.id,
        customer_name=fixture.buyer.name,
        customer_email=fixture.buyer.email,
        shipping_address="1 Regression Road",
        total_amount=Decimal("10.00"),
        payment_method="COD",
        payment_status="PENDING",
        status="CONFIRMED",
    )
    db_session.add(order)
    db_session.flush()
    item = models.OrderItem(
        order_id=order.id,
        product_id=fixture.product.id,
        seller_id=fixture.seller.id,
        quantity=1,
        price_at_purchase=Decimal("10.00"),
        fulfillment_status="PROCESSING",
    )
    db_session.add(item)
    db_session.commit()
    seller_context = SimpleNamespace(
        user=fixture.seller,
        application=fixture.application,
        seller_id=fixture.seller.id,
        shop_name=fixture.application.shop_name,
    )

    main.update_order_fulfillment(
        item.id,
        SimpleNamespace(fulfillment_status="SHIPPED", tracking_number="T-1", carrier_name=None),
        seller=seller_context,
        db=db_session,
    )
    db_session.refresh(item)
    shipped_at = item.shipped_at
    main.update_order_fulfillment(
        item.id,
        SimpleNamespace(fulfillment_status="DELIVERED", tracking_number=None, carrier_name=None),
        seller=seller_context,
        db=db_session,
    )
    db_session.refresh(item)
    db_session.refresh(order)
    buyer_order = main.format_order_response(order, db_session)
    assert buyer_order.items[0].delivered_at == item.delivered_at

    result = main.submit_order_item_return(
        item.id,
        SimpleNamespace(
            request_type="RETURN",
            reason="Changed my mind",
            quantity=1,
            requested_variant_id=None,
            evidence_urls=[],
        ),
        current_user=fixture.buyer,
        db=db_session,
    )

    assert item.shipped_at == shipped_at
    assert item.delivered_at is not None
    assert order.status == "DELIVERED"
    assert result["status"] == "PENDING"


def test_rejected_return_can_be_resubmitted_but_active_request_blocks_duplicates(db_session):
    fixture = create_marketplace_fixture(db_session)
    order = models.Order(
        order_number=f"MH-{uuid.uuid4().hex[:10]}",
        buyer_id=fixture.buyer.id,
        customer_name=fixture.buyer.name,
        customer_email=fixture.buyer.email,
        shipping_address="1 Regression Road",
        total_amount=Decimal("10.00"),
        payment_method="COD",
        payment_status="PENDING",
        status="DELIVERED",
    )
    db_session.add(order)
    db_session.flush()
    item = models.OrderItem(
        order_id=order.id,
        product_id=fixture.product.id,
        seller_id=fixture.seller.id,
        quantity=1,
        price_at_purchase=Decimal("10.00"),
        fulfillment_status="DELIVERED",
        delivered_at=datetime.now(timezone.utc),
    )
    db_session.add(item)
    db_session.commit()
    payload = ReturnRequestCreate(reason="Product did not fit", quantity=1)

    first = main.submit_order_item_return(
        item.id, payload, current_user=fixture.buyer, db=db_session
    )
    first_request = db_session.query(models.ReturnRequest).filter_by(id=first["request_id"]).one()
    first_request.status = "REJECTED"
    first_request.seller_notes = "Outside our return policy"
    db_session.commit()

    retry = main.submit_order_item_return(
        item.id, payload, current_user=fixture.buyer, db=db_session
    )
    assert retry["status"] == "PENDING"
    assert retry["request_id"] != first["request_id"]

    with pytest.raises(HTTPException) as duplicate:
        main.submit_order_item_return(
            item.id, payload, current_user=fixture.buyer, db=db_session
        )
    assert duplicate.value.status_code == 409
    assert db_session.query(models.ReturnRequest).filter_by(order_item_id=item.id).count() == 2


def test_invalid_delivery_transition_does_not_stamp_timestamps(db_session):
    fixture = create_marketplace_fixture(db_session)
    order = models.Order(
        order_number=f"MH-{uuid.uuid4().hex[:10]}",
        buyer_id=fixture.buyer.id,
        customer_name=fixture.buyer.name,
        customer_email=fixture.buyer.email,
        shipping_address="1 Regression Road",
        total_amount=Decimal("10.00"),
        status="CONFIRMED",
    )
    db_session.add(order)
    db_session.flush()
    item = models.OrderItem(
        order_id=order.id,
        product_id=fixture.product.id,
        seller_id=fixture.seller.id,
        quantity=1,
        price_at_purchase=Decimal("10.00"),
        fulfillment_status="PROCESSING",
    )
    db_session.add(item)
    db_session.commit()
    seller_context = SimpleNamespace(
        user=fixture.seller,
        application=fixture.application,
        seller_id=fixture.seller.id,
        shop_name=fixture.application.shop_name,
    )

    with pytest.raises(HTTPException) as invalid_transition:
        main.update_order_fulfillment(
            item.id,
            SimpleNamespace(fulfillment_status="DELIVERED", tracking_number=None, carrier_name=None),
            seller=seller_context,
            db=db_session,
        )
    assert invalid_transition.value.status_code == 400
    assert item.shipped_at is None
    assert item.delivered_at is None


def test_buyer_cancellation_is_idempotent_and_restocks_once(db_session, monkeypatch):
    fixture = create_marketplace_fixture(db_session, stock=2)
    order = models.Order(
        order_number=f"MH-{uuid.uuid4().hex[:10]}",
        buyer_id=fixture.buyer.id,
        customer_name=fixture.buyer.name,
        customer_email=fixture.buyer.email,
        shipping_address="1 Regression Road",
        total_amount=Decimal("10.00"),
        status="CONFIRMED",
    )
    db_session.add(order)
    db_session.flush()
    item = models.OrderItem(
        order_id=order.id,
        product_id=fixture.product.id,
        seller_id=fixture.seller.id,
        quantity=1,
        price_at_purchase=Decimal("10.00"),
        fulfillment_status="PROCESSING",
    )
    fixture.product.stock_quantity = 1
    db_session.add(item)
    db_session.commit()
    monkeypatch.setattr(main.search_sync, "enqueue_product_sync", lambda db, product_id: None)
    cancel_payload = SimpleNamespace(reason="Buyer cancellation")

    first = main.cancel_buyer_order(order.id, cancel_payload, current_user=fixture.buyer, db=db_session)
    second = main.cancel_buyer_order(order.id, cancel_payload, current_user=fixture.buyer, db=db_session)

    db_session.refresh(fixture.product)
    assert first.status == second.status == "CANCELLED"
    assert fixture.product.stock_quantity == 2
    assert db_session.query(models.InventoryAdjustment).filter_by(reason="ORDER_CANCELLED").count() == 1


def test_variant_cancellation_restores_variant_and_parent_once(db_session):
    fixture = create_marketplace_fixture(db_session, variant_stocks=[2])
    order = place_order(db_session, fixture, variant_id=fixture.variants[0].id)
    payload = SimpleNamespace(reason="Buyer cancellation")

    main.cancel_buyer_order(order.id, payload, current_user=fixture.buyer, db=db_session)
    main.cancel_buyer_order(order.id, payload, current_user=fixture.buyer, db=db_session)

    db_session.refresh(fixture.product)
    db_session.refresh(fixture.variants[0])
    assert fixture.variants[0].stock_quantity == 2
    assert fixture.product.stock_quantity == 2
    assert db_session.query(models.InventoryAdjustment).filter_by(reason="ORDER_CANCELLED").count() == 1
    assert db_session.query(models.SearchSyncOutbox).count() == 2


def test_seller_cancellation_restores_inventory_once(db_session, monkeypatch):
    fixture = create_marketplace_fixture(db_session, stock=1)
    order = models.Order(
        order_number=f"MH-{uuid.uuid4().hex[:10]}",
        buyer_id=fixture.buyer.id,
        customer_name=fixture.buyer.name,
        customer_email=fixture.buyer.email,
        shipping_address="1 Regression Road",
        total_amount=Decimal("10.00"),
        status="CONFIRMED",
    )
    db_session.add(order)
    db_session.flush()
    item = models.OrderItem(
        order_id=order.id,
        product_id=fixture.product.id,
        seller_id=fixture.seller.id,
        quantity=1,
        price_at_purchase=Decimal("10.00"),
        fulfillment_status="PROCESSING",
    )
    fixture.product.stock_quantity = 0
    db_session.add(item)
    db_session.commit()
    monkeypatch.setattr(main.search_sync, "enqueue_product_sync", lambda db, product_id: None)
    seller_context = SimpleNamespace(
        user=fixture.seller,
        application=fixture.application,
        seller_id=fixture.seller.id,
        shop_name=fixture.application.shop_name,
    )
    cancel_payload = SimpleNamespace(fulfillment_status="CANCELLED", tracking_number=None, carrier_name=None)

    main.update_order_fulfillment(item.id, cancel_payload, seller=seller_context, db=db_session)
    main.update_order_fulfillment(item.id, cancel_payload, seller=seller_context, db=db_session)

    db_session.refresh(fixture.product)
    assert fixture.product.stock_quantity == 1
    assert db_session.query(models.InventoryAdjustment).filter_by(reason="ORDER_CANCELLED").count() == 1


def test_order_eligibility_and_cod_are_revalidated(db_session):
    fixture = create_marketplace_fixture(db_session, stock=2, cod_eligible=False)
    with pytest.raises(HTTPException) as cod_error:
        place_order(db_session, fixture, payment_method="COD")
    assert cod_error.value.status_code == 400

    fixture.product.moderation_status = "SUSPENDED"
    db_session.flush()
    with pytest.raises(HTTPException) as moderated:
        place_order(db_session, fixture, payment_method="PREPAID_PENDING")
    assert moderated.value.status_code == 409
    assert db_session.query(models.Order).count() == 0


def test_prepaid_orders_remain_pending_and_cannot_be_fulfilled(db_session):
    fixture = create_marketplace_fixture(db_session, stock=2, cod_eligible=False)
    order_response = place_order(db_session, fixture, payment_method="PREPAID_PENDING")
    order = db_session.query(models.Order).one()
    item = db_session.query(models.OrderItem).one()
    seller_context = SimpleNamespace(
        user=fixture.seller,
        application=fixture.application,
        seller_id=fixture.seller.id,
        shop_name=fixture.application.shop_name,
    )

    assert order_response.payment_status == "PENDING"
    assert order.payment_status == "PENDING"
    assert order.status == "PENDING"
    with pytest.raises(HTTPException) as fulfillment_error:
        main.update_order_fulfillment(
            item.id,
            SimpleNamespace(fulfillment_status="SHIPPED", tracking_number=None, carrier_name=None),
            seller=seller_context,
            db=db_session,
        )
    assert fulfillment_error.value.status_code == 409


def test_multiple_variant_stock_appears_in_search_document(db_session):
    fixture = create_marketplace_fixture(db_session, variant_stocks=[0, 7, 3])
    document = build_product_document(db_session, fixture.product.id)
    assert document is not None
    assert document["stock_quantity"] == 10
    assert document["availability_status"] == "IN_STOCK"


def test_unapproved_seller_product_is_not_sellable(db_session):
    fixture = create_marketplace_fixture(db_session, stock=2)
    fixture.application.status = "PENDING"
    db_session.flush()

    assert main._get_sellable_product(db_session, fixture.product.id) is None
    with pytest.raises(HTTPException) as unavailable:
        place_order(db_session, fixture)
    assert unavailable.value.status_code == 409


def test_guest_cart_sync_preserves_variant_and_caps_variant_quantity(db_session):
    fixture = create_marketplace_fixture(db_session, variant_stocks=[1, 2])
    payload = SimpleNamespace(items=[
        SimpleNamespace(
            productId=fixture.product.id,
            variantId=fixture.variants[1].id,
            quantity=2,
        )
    ])

    main.sync_guest_cart(payload, current_user=fixture.buyer, db=db_session)
    main.sync_guest_cart(payload, current_user=fixture.buyer, db=db_session)

    cart_items = db_session.query(models.CartItem).all()
    assert len(cart_items) == 1
    assert cart_items[0].variant_id == fixture.variants[1].id
    assert cart_items[0].quantity == 2
    assert fixture.product.stock_quantity == 0


def test_client_ip_ignores_untrusted_forwarded_header_and_trusts_configured_proxy(monkeypatch):
    request = Request({
        "type": "http",
        "headers": [(b"x-forwarded-for", b"203.0.113.8, 198.51.100.20")],
        "client": ("192.0.2.10", 1234),
        "server": ("market.test", 80),
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "query_string": b"",
    })
    from app.core.dependencies import get_client_ip

    monkeypatch.setattr(main, "TRUSTED_PROXY_CIDRS", (), raising=False)
    assert get_client_ip(request) == "192.0.2.10"

    monkeypatch.setattr(
        main,
        "TRUSTED_PROXY_CIDRS",
        (
            ipaddress.ip_network("192.0.2.0/24"),
            ipaddress.ip_network("198.51.100.0/24"),
        ),
        raising=False,
    )
    assert get_client_ip(request) == "203.0.113.8"


def test_return_evidence_requires_ownership(db_session, monkeypatch, tmp_path):
    fixture = create_marketplace_fixture(db_session)
    order = models.Order(
        order_number=f"MH-{uuid.uuid4().hex[:10]}",
        buyer_id=fixture.buyer.id,
        customer_name=fixture.buyer.name,
        customer_email=fixture.buyer.email,
        shipping_address="1 Regression Road",
        total_amount=Decimal("10.00"),
        status="DELIVERED",
    )
    db_session.add(order)
    db_session.flush()
    item = models.OrderItem(
        order_id=order.id,
        product_id=fixture.product.id,
        seller_id=fixture.seller.id,
        quantity=1,
        price_at_purchase=Decimal("10.00"),
        fulfillment_status="DELIVERED",
    )
    db_session.add(item)
    db_session.flush()

    filename = f"return_{uuid.uuid4().hex}_123.jpg"
    evidence_url = f"/api/orders/returns/evidence/{filename}"
    db_session.add(models.ReturnRequest(
        order_item_id=item.id,
        seller_id=fixture.seller.id,
        buyer_id=fixture.buyer.id,
        quantity=1,
        reason="Damaged",
        evidence_urls=json.dumps([evidence_url]),
    ))
    db_session.commit()

    private_dir = tmp_path / "private"
    private_dir.mkdir()
    evidence_path = private_dir / filename
    evidence_path.write_bytes(b"test evidence")
    monkeypatch.setattr(main, "RETURN_UPLOAD_DIR", str(private_dir))
    monkeypatch.setattr(main, "LEGACY_RETURN_UPLOAD_DIR", str(tmp_path / "legacy"))

    response = main.get_return_evidence(filename, current_user=fixture.buyer, db=db_session)
    assert response.path == str(evidence_path)

    other_buyer = models.User(
        name="Other Buyer",
        email=f"other-{uuid.uuid4().hex[:12]}@example.test",
        hashed_password="not-a-real-password-hash",
        role="BUYER",
    )
    db_session.add(other_buyer)
    db_session.commit()
    with pytest.raises(HTTPException) as denied:
        main.get_return_evidence(filename, current_user=other_buyer, db=db_session)
    assert denied.value.status_code == 404
