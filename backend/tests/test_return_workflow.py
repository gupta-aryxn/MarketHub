import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import models
from app.core.auth import create_access_token, hash_password
from app.db.session import SessionLocal
from app.main import app

client = TestClient(app)


@pytest.fixture
def return_workflow_data():
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:10]
    category = models.Category(
        name=f"Returns {suffix}",
        slug=f"returns-{suffix}",
        description="Return workflow tests",
    )
    seller = models.User(
        name="Return Seller",
        email=f"seller-{suffix}@example.test",
        hashed_password=hash_password("workflow-test-password"),
        role="SELLER",
    )
    other_seller = models.User(
        name="Other Return Seller",
        email=f"other-seller-{suffix}@example.test",
        hashed_password=hash_password("workflow-test-password"),
        role="SELLER",
    )
    buyer = models.User(
        name="Return Buyer",
        email=f"buyer-{suffix}@example.test",
        hashed_password=hash_password("workflow-test-password"),
        role="BUYER",
    )
    other_buyer = models.User(
        name="Other Buyer",
        email=f"other-{suffix}@example.test",
        hashed_password=hash_password("workflow-test-password"),
        role="BUYER",
    )
    db.add_all([category, seller, other_seller, buyer, other_buyer])
    db.flush()
    application = models.SellerApplication(
        user_id=seller.id,
        shop_name="Return Test Shop",
        status="APPROVED",
    )
    other_application = models.SellerApplication(
        user_id=other_seller.id,
        shop_name="Other Return Test Shop",
        status="APPROVED",
    )
    product = models.Product(
        seller_id=seller.id,
        category_id=category.id,
        name=f"Test product {suffix}",
        price=Decimal("10.00"),
        stock_quantity=20,
        is_active=True,
        is_returnable=True,
        return_window_days=30,
        sku=f"TEST-{suffix}",
    )
    other_product = models.Product(
        seller_id=seller.id,
        category_id=category.id,
        name=f"Other product {suffix}",
        price=Decimal("20.00"),
        stock_quantity=10,
        is_active=True,
        is_returnable=True,
        return_window_days=30,
        sku=f"OTHER-{suffix}",
    )
    db.add_all([application, other_application, product, other_product])
    db.flush()
    old_variant = models.ProductVariant(
        product_id=product.id,
        sku=f"OLD-{suffix}",
        title="Small / Blue",
        attributes={"size": "S", "color": "Blue"},
        price=Decimal("10.00"),
        stock_quantity=5,
    )
    exchange_variant = models.ProductVariant(
        product_id=product.id,
        sku=f"NEW-{suffix}",
        title="Large / Blue",
        attributes={"size": "L", "color": "Blue"},
        price=Decimal("15.00"),
        stock_quantity=5,
    )
    cheaper_variant = models.ProductVariant(
        product_id=product.id,
        sku=f"CHEAP-{suffix}",
        title="Small / Green",
        attributes={"size": "S", "color": "Green"},
        price=Decimal("5.00"),
        stock_quantity=5,
    )
    equal_variant = models.ProductVariant(
        product_id=product.id,
        sku=f"EQUAL-{suffix}",
        title="Medium / Blue",
        attributes={"size": "M", "color": "Blue"},
        price=Decimal("10.00"),
        stock_quantity=5,
    )
    wrong_product_variant = models.ProductVariant(
        product_id=other_product.id,
        sku=f"WRONG-{suffix}",
        title="Other product variant",
        attributes={"size": "L"},
        price=Decimal("25.00"),
        stock_quantity=5,
    )
    db.add_all([old_variant, exchange_variant, cheaper_variant, equal_variant, wrong_product_variant])
    db.flush()
    order = models.Order(
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="10 Test Street",
        shipping_phone="9876543210",
        shipping_city="Jaipur",
        shipping_state="Rajasthan",
        shipping_pincode="302001",
        total_amount=Decimal("20.00"),
        subtotal=Decimal("20.00"),
        payment_status="PAID",
        payment_method="PREPAID_PENDING",
        status="DELIVERED",
    )
    db.add(order)
    db.flush()
    item = models.OrderItem(
        order_id=order.id,
        product_id=product.id,
        variant_id=old_variant.id,
        seller_id=seller.id,
        quantity=2,
        price_at_purchase=Decimal("10.00"),
        subtotal=Decimal("20.00"),
        product_name_snapshot=product.name,
        variant_title_snapshot=old_variant.title,
        fulfillment_status="DELIVERED",
        delivered_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    db.add(item)
    db.commit()
    data = {
        "seller_id": seller.id,
        "other_seller_id": other_seller.id,
        "buyer_id": buyer.id,
        "other_buyer_id": other_buyer.id,
        "order_id": order.id,
        "item_id": item.id,
        "category_id": category.id,
        "product_id": product.id,
        "other_product_id": other_product.id,
        "old_variant_id": old_variant.id,
        "exchange_variant_id": exchange_variant.id,
        "cheaper_variant_id": cheaper_variant.id,
        "equal_variant_id": equal_variant.id,
        "wrong_product_variant_id": wrong_product_variant.id,
        "seller_token": create_access_token(seller.id),
        "other_seller_token": create_access_token(other_seller.id),
        "buyer_token": create_access_token(buyer.id),
        "other_buyer_token": create_access_token(other_buyer.id),
        "suffix": suffix,
    }
    db.close()
    yield data

    cleanup = SessionLocal()
    try:
        return_records = cleanup.query(models.ReturnRequest).filter(
            models.ReturnRequest.order_item_id == data["item_id"]
        ).all()
        for return_record in return_records:
            for url in json.loads(return_record.evidence_urls or "[]"):
                name = Path(url).name
                if url.startswith("/uploads/returns/") and name.startswith("return_"):
                    evidence_file = Path(__file__).resolve().parent.parent / "uploads" / "returns" / name
                    if evidence_file.is_file():
                        evidence_file.unlink()
        cleanup.query(models.ReturnRequest).filter(
            models.ReturnRequest.order_item_id == data["item_id"]
        ).delete(synchronize_session=False)
        cleanup.query(models.RefundRequest).filter(
            models.RefundRequest.order_item_id == data["item_id"]
        ).delete(synchronize_session=False)
        cleanup.query(models.OrderItem).filter(
            models.OrderItem.id == data["item_id"]
        ).delete(synchronize_session=False)
        cleanup.query(models.Order).filter(
            models.Order.id == data["order_id"]
        ).delete(synchronize_session=False)
        cleanup.query(models.ProductVariant).filter(
            models.ProductVariant.product_id.in_([data["product_id"], data["other_product_id"]])
        ).delete(synchronize_session=False)
        cleanup.query(models.InventoryAdjustment).filter(
            models.InventoryAdjustment.product_id.in_([data["product_id"], data["other_product_id"]])
        ).delete(synchronize_session=False)
        cleanup.query(models.Product).filter(
            models.Product.id.in_([data["product_id"], data["other_product_id"]])
        ).delete(synchronize_session=False)
        cleanup.query(models.SellerApplication).filter(
            models.SellerApplication.user_id.in_([data["seller_id"], data["other_seller_id"]])
        ).delete(synchronize_session=False)
        cleanup.query(models.User).filter(
            models.User.email.in_([
                f"seller-{data['suffix']}@example.test",
                f"other-seller-{data['suffix']}@example.test",
                f"buyer-{data['suffix']}@example.test",
                f"other-{data['suffix']}@example.test",
            ])
        ).delete(synchronize_session=False)
        cleanup.query(models.Category).filter(
            models.Category.id == data["category_id"]
        ).delete(synchronize_session=False)
        cleanup.commit()
    finally:
        cleanup.close()


def _create_request(data, request_type="RETURN", quantity=1, **overrides):
    payload = {
        "request_type": request_type,
        "reason": "Product did not fit as expected",
        "quantity": quantity,
    }
    payload.update(overrides)
    return client.post(
        f"/api/orders/items/{data['item_id']}/return",
        json=payload,
        headers={"Authorization": f"Bearer {data['buyer_token']}"},
    )


def test_buyer_returns_list_is_not_captured_as_order_id(return_workflow_data):
    response = client.get(
        "/api/orders/returns",
        headers={"Authorization": "Bearer " + return_workflow_data["buyer_token"]},
    )

    assert response.status_code == 200
    assert response.json() == {"total": 0, "requests": []}


def _review_request(data, request_id, status="ACCEPTED", seller_notes=None):
    return client.patch(
        f"/api/seller/returns/{request_id}",
        json={"status": status, "seller_notes": seller_notes},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )


def _schedule_pickup(data, request_id, **overrides):
    payload = {
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        "pickup_name": "Return Buyer",
        "pickup_phone": "9876543210",
        "pickup_address": "10 Test Street",
        "pickup_city": "Jaipur",
        "pickup_state": "Rajasthan",
        "pickup_pincode": "302001",
    }
    payload.update(overrides)
    return client.post(
        f"/api/seller/returns/{request_id}/pickup/schedule",
        json=payload,
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )


def _set_pickup_status(data, request_id, pickup_status, **extra):
    return client.patch(
        f"/api/seller/returns/{request_id}/pickup",
        json={"status": pickup_status, **extra},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )


def test_return_quantity_window_duplicate_and_owner_checks(return_workflow_data):
    data = return_workflow_data
    assert _create_request(data, quantity=3).status_code == 422

    order_response = client.get(
        f"/api/orders/{data['order_id']}",
        headers={"Authorization": f"Bearer {data['buyer_token']}"},
    )
    assert order_response.status_code == 200
    assert order_response.json()["items"][0]["delivered_at"] is not None

    db = SessionLocal()
    item = db.query(models.OrderItem).filter(models.OrderItem.id == data["item_id"]).one()
    original_delivery = item.delivered_at
    item.delivered_at = datetime.now(timezone.utc) - timedelta(days=31)
    db.commit()
    expired = _create_request(data)
    assert expired.status_code == 400
    assert expired.json()["detail"] == "The return window for this item has expired"
    item.delivered_at = original_delivery
    db.commit()
    db.close()

    created = _create_request(data)
    assert created.status_code == 200
    assert _create_request(data).status_code == 409
    request_id = created.json()["request_id"]
    denied = client.get(
        f"/api/orders/returns/{request_id}",
        headers={"Authorization": f"Bearer {data['other_buyer_token']}"},
    )
    assert denied.status_code == 404


def test_missing_delivery_timestamp_remains_ineligible(return_workflow_data):
    data = return_workflow_data
    db = SessionLocal()
    item = db.query(models.OrderItem).filter(models.OrderItem.id == data["item_id"]).one()
    item.delivered_at = None
    db.commit()
    db.close()

    order_response = client.get(
        f"/api/orders/{data['order_id']}",
        headers={"Authorization": f"Bearer {data['buyer_token']}"},
    )
    assert order_response.status_code == 200
    assert order_response.json()["items"][0]["delivered_at"] is None

    missing_timestamp = _create_request(data)
    assert missing_timestamp.status_code == 400
    assert missing_timestamp.json()["detail"] == (
        "Delivery date is unavailable; contact support to verify eligibility"
    )


def test_seller_rejection_note_is_visible_to_buyer(return_workflow_data):
    data = return_workflow_data
    created = _create_request(data)
    request_id = created.json()["request_id"]
    assert _review_request(data, request_id, "REJECTED").status_code == 422
    rejected = _review_request(data, request_id, "REJECTED", "Outside our return policy")
    assert rejected.status_code == 200
    order = client.get(
        f"/api/orders/{data['order_id']}",
        headers={"Authorization": f"Bearer {data['buyer_token']}"},
    )
    assert order.status_code == 200
    assert order.json()["items"][0]["return_seller_notes"] == "Outside our return policy"
    other_seller_review = client.patch(
        f"/api/seller/returns/{request_id}",
        json={"status": "ACCEPTED"},
        headers={"Authorization": f"Bearer {data['other_seller_token']}"},
    )
    assert other_seller_review.status_code == 404


def test_return_pickup_inspection_restock_and_refund_are_idempotent(return_workflow_data):
    data = return_workflow_data
    request_id = _create_request(data, quantity=2).json()["request_id"]
    accepted = _review_request(data, request_id)
    assert accepted.status_code == 200
    assert accepted.json()["pickup_status"] == "NOT_SCHEDULED"

    db = SessionLocal()
    product = db.query(models.Product).filter(models.Product.id == data["product_id"]).one()
    variant = db.query(models.ProductVariant).filter(models.ProductVariant.id == data["old_variant_id"]).one()
    assert product.stock_quantity == 20
    assert variant.stock_quantity == 5
    db.close()

    assert _set_pickup_status(data, request_id, "PICKED_UP").status_code == 409
    assert _schedule_pickup(data, request_id).status_code == 200
    assert _set_pickup_status(data, request_id, "ASSIGNED").status_code == 200
    assert _set_pickup_status(data, request_id, "PICKED_UP").status_code == 200
    assert _set_pickup_status(data, request_id, "IN_TRANSIT").status_code == 200
    delivered = _set_pickup_status(data, request_id, "DELIVERED_TO_SELLER")
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "RECEIVED"

    inspected = client.post(
        f"/api/seller/returns/{request_id}/inspection",
        json={"passed": True, "notes": "Item received and passed inspection"},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )
    assert inspected.status_code == 200
    assert inspected.json()["status"] == "APPROVED"
    assert client.post(
        f"/api/seller/returns/{request_id}/inspection",
        json={"passed": True, "notes": "Duplicate inspection"},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    ).status_code == 409

    db = SessionLocal()
    product = db.query(models.Product).filter(models.Product.id == data["product_id"]).one()
    variant = db.query(models.ProductVariant).filter(models.ProductVariant.id == data["old_variant_id"]).one()
    refund = db.query(models.RefundRequest).filter(models.RefundRequest.return_request_id == request_id).one()
    assert product.stock_quantity == 22
    assert variant.stock_quantity == 7
    assert refund.amount == Decimal("20.00")
    db.close()

    # Verify seller CANNOT authorize financial refund (403 Forbidden)
    seller_attempt = client.patch(
        f"/api/seller/refunds/{refund.id}",
        json={"status": "APPROVED", "notes": "Seller cannot approve financial refund"},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )
    assert seller_attempt.status_code == 403

    # Only Admin can approve or reject financial refund
    db = SessionLocal()
    admin = db.query(models.User).filter(models.User.role == "ADMIN").first()
    if not admin:
        admin = models.User(name="Admin", email="admin_workflow@example.com", hashed_password=hash_password("pass"), role="ADMIN")
        db.add(admin)
        db.commit()
        db.refresh(admin)
    admin_token = create_access_token(admin.id)
    db.close()

    approved_refund = client.patch(
        f"/api/admin/refunds/{refund.id}",
        json={"status": "APPROVED", "notes": "Approved by platform finance"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert approved_refund.status_code == 200
    assert approved_refund.json()["status"] == "APPROVED"

    buyer_detail = client.get(
        f"/api/orders/returns/{request_id}",
        headers={"Authorization": f"Bearer {data['buyer_token']}"},
    )
    assert buyer_detail.status_code == 200
    assert len(buyer_detail.json()["tracking_events"]) >= 5
    assert buyer_detail.json()["refunds"][0]["status"] == "APPROVED"


def test_accepted_return_without_pickup_can_be_scheduled_once(return_workflow_data):
    data = return_workflow_data
    request_id = _create_request(data).json()["request_id"]
    assert _review_request(data, request_id).status_code == 200

    db = SessionLocal()
    pickup = db.query(models.ReturnPickup).filter_by(return_request_id=request_id).one()
    db.delete(pickup)
    db.commit()
    db.close()

    listing = client.get(
        "/api/seller/returns",
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )
    assert listing.status_code == 200
    accepted = next(item for item in listing.json()["returns"] if item["id"] == request_id)
    assert accepted["status"] == "ACCEPTED"
    assert accepted["pickup"] is None
    assert accepted["pickup_status"] == "NOT_SCHEDULED"

    invalid = _schedule_pickup(data, request_id, pickup_city="")
    assert invalid.status_code == 422
    past_date = _schedule_pickup(
        data,
        request_id,
        scheduled_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
    )
    assert past_date.status_code == 422
    db = SessionLocal()
    assert db.query(models.ReturnPickup).filter_by(return_request_id=request_id).count() == 0
    db.close()

    scheduled = _schedule_pickup(data, request_id)
    assert scheduled.status_code == 200
    assert scheduled.json()["pickup_status"] == "SCHEDULED"
    db = SessionLocal()
    pickup = db.query(models.ReturnPickup).filter_by(return_request_id=request_id).one()
    assert pickup.status == "SCHEDULED"
    assert pickup.pickup_name == "Return Buyer"
    assert pickup.pickup_city == "Jaipur"
    pickup_id = pickup.id
    db.close()

    duplicate = _schedule_pickup(data, request_id)
    assert duplicate.status_code == 409
    db = SessionLocal()
    assert db.query(models.ReturnPickup).filter_by(return_request_id=request_id).count() == 1
    assert db.query(models.ReturnPickup).filter_by(id=pickup_id).one().status == "SCHEDULED"
    db.close()


def test_failed_return_pickup_can_be_rescheduled_without_duplication(return_workflow_data):
    data = return_workflow_data
    request_id = _create_request(data).json()["request_id"]
    assert _review_request(data, request_id).status_code == 200
    assert _schedule_pickup(data, request_id).status_code == 200
    assert _set_pickup_status(
        data,
        request_id,
        "FAILED",
        failure_reason="Courier could not reach the address",
    ).status_code == 200

    db = SessionLocal()
    pickup = db.query(models.ReturnPickup).filter_by(return_request_id=request_id).one()
    pickup_id = pickup.id
    db.close()

    rescheduled = _schedule_pickup(
        data,
        request_id,
        pickup_name="Updated Contact",
        pickup_address="20 New Test Street",
    )
    assert rescheduled.status_code == 200
    assert rescheduled.json()["pickup_status"] == "SCHEDULED"
    db = SessionLocal()
    pickups = db.query(models.ReturnPickup).filter_by(return_request_id=request_id).all()
    assert len(pickups) == 1
    assert pickups[0].id == pickup_id
    assert pickups[0].pickup_name == "Updated Contact"
    assert pickups[0].pickup_address == "20 New Test Street"
    db.close()


def test_pending_and_rejected_returns_cannot_schedule_pickup(return_workflow_data):
    data = return_workflow_data
    pending_id = _create_request(data).json()["request_id"]
    assert _schedule_pickup(data, pending_id).status_code == 409
    assert _review_request(data, pending_id, "REJECTED", "Outside the return window").status_code == 200
    assert _schedule_pickup(data, pending_id).status_code == 409


def test_exchange_must_use_same_product_and_reserves_stock(return_workflow_data):
    data = return_workflow_data
    wrong = _create_request(
        data,
        "EXCHANGE",
        requested_variant_id=data["wrong_product_variant_id"],
    )
    assert wrong.status_code == 422

    created = _create_request(
        data,
        "EXCHANGE",
        quantity=1,
        requested_variant_id=data["exchange_variant_id"],
    )
    assert created.status_code == 200
    assert created.json()["price_difference_amount"] == 5.0
    assert created.json()["price_difference_status"] == "PAYMENT_REQUIRED"
    request_id = created.json()["request_id"]
    assert _review_request(data, request_id).status_code == 200

    db = SessionLocal()
    product = db.query(models.Product).filter(models.Product.id == data["product_id"]).one()
    variant = db.query(models.ProductVariant).filter(models.ProductVariant.id == data["exchange_variant_id"]).one()
    ret = db.query(models.ReturnRequest).filter(models.ReturnRequest.id == request_id).one()
    assert product.stock_quantity == 19
    assert variant.stock_quantity == 4
    assert ret.inventory_reserved is True
    db.close()

    blocked_dispatch = client.post(
        f"/api/seller/returns/{request_id}/replacement-dispatch",
        json={"carrier_name": "Manual", "tracking_number": "TRACK-123"},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )
    assert blocked_dispatch.status_code == 409


def test_exchange_stock_is_checked_on_acceptance(return_workflow_data):
    data = return_workflow_data
    created = _create_request(
        data,
        "EXCHANGE",
        requested_variant_id=data["exchange_variant_id"],
    )
    db = SessionLocal()
    variant = db.query(models.ProductVariant).filter(models.ProductVariant.id == data["exchange_variant_id"]).one()
    variant.stock_quantity = 0
    db.commit()
    db.close()
    assert _review_request(data, created.json()["request_id"]).status_code == 409


def test_exchange_price_differences_include_refund_eligible_and_equal_price(return_workflow_data):
    data = return_workflow_data
    equal = _create_request(
        data,
        "EXCHANGE",
        requested_variant_id=data["equal_variant_id"],
    )
    assert equal.status_code == 200
    assert equal.json()["price_difference_amount"] == 0
    assert equal.json()["price_difference_status"] == "NONE"
    assert _review_request(data, equal.json()["request_id"], "REJECTED", "Buyer changed exchange selection").status_code == 200

    cheaper = _create_request(
        data,
        "EXCHANGE",
        requested_variant_id=data["cheaper_variant_id"],
    )
    assert cheaper.status_code == 200
    assert cheaper.json()["price_difference_amount"] == -5.0
    assert cheaper.json()["price_difference_status"] == "REFUND_ELIGIBLE"
    request_id = cheaper.json()["request_id"]
    assert _review_request(data, request_id).status_code == 200
    assert _schedule_pickup(data, request_id).status_code == 200
    for pickup_status in ("ASSIGNED", "PICKED_UP", "IN_TRANSIT", "DELIVERED_TO_SELLER"):
        assert _set_pickup_status(data, request_id, pickup_status).status_code == 200
    assert client.post(
        f"/api/seller/returns/{request_id}/inspection",
        json={"passed": True, "notes": "Exchange item received and checked"},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    ).status_code == 200
    db = SessionLocal()
    refund = db.query(models.RefundRequest).filter(
        models.RefundRequest.return_request_id == request_id
    ).one()
    assert refund.amount == Decimal("5.00")
    db.close()


def test_replacement_failure_releases_reservation_and_never_restocked(return_workflow_data):
    data = return_workflow_data
    created = _create_request(
        data,
        "REPLACEMENT",
        reason="The item arrived damaged on the side",
    )
    request_id = created.json()["request_id"]
    assert _review_request(data, request_id).status_code == 200
    assert _schedule_pickup(data, request_id).status_code == 200
    for pickup_status in ("ASSIGNED", "PICKED_UP", "IN_TRANSIT", "DELIVERED_TO_SELLER"):
        assert _set_pickup_status(data, request_id, pickup_status).status_code == 200
    failed = client.post(
        f"/api/seller/returns/{request_id}/inspection",
        json={"passed": False, "notes": "Damage confirmed; item is not safe to resell"},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )
    assert failed.status_code == 200
    assert failed.json()["status"] == "REJECTED"
    db = SessionLocal()
    product = db.query(models.Product).filter(models.Product.id == data["product_id"]).one()
    variant = db.query(models.ProductVariant).filter(models.ProductVariant.id == data["old_variant_id"]).one()
    ret = db.query(models.ReturnRequest).filter(models.ReturnRequest.id == request_id).one()
    assert product.stock_quantity == 20
    assert variant.stock_quantity == 5
    assert ret.inventory_reserved is False
    assert ret.inspection_passed is False
    db.close()


def test_replacement_inspection_and_dispatch(return_workflow_data):
    data = return_workflow_data
    created = _create_request(
        data,
        "REPLACEMENT",
        reason="A component is missing from the package",
    )
    request_id = created.json()["request_id"]
    assert _review_request(data, request_id).status_code == 200
    assert _schedule_pickup(data, request_id).status_code == 200
    for pickup_status in ("ASSIGNED", "PICKED_UP", "IN_TRANSIT", "DELIVERED_TO_SELLER"):
        assert _set_pickup_status(data, request_id, pickup_status).status_code == 200
    assert client.post(
        f"/api/seller/returns/{request_id}/inspection",
        json={"passed": True, "notes": "All original contents checked"},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    ).status_code == 200
    dispatched = client.post(
        f"/api/seller/returns/{request_id}/replacement-dispatch",
        json={
            "carrier_name": "Manual Courier",
            "tracking_number": "MH-REPLACE-123",
            "tracking_url": "https://tracking.example.test/MH-REPLACE-123",
        },
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )
    assert dispatched.status_code == 200
    assert dispatched.json()["replacement_tracking_number"] == "MH-REPLACE-123"
    assert client.post(
        f"/api/seller/returns/{request_id}/replacement-dispatch",
        json={"carrier_name": "Manual", "tracking_number": "SECOND"},
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    ).status_code == 409


def test_evidence_upload_and_seller_isolation(return_workflow_data):
    data = return_workflow_data
    upload = client.post(
        "/api/orders/returns/evidence",
        files={"file": ("evidence.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 24, "image/png")},
        headers={"Authorization": f"Bearer {data['buyer_token']}"},
    )
    assert upload.status_code == 200
    evidence_url = upload.json()["image_url"]
    request = _create_request(
        data,
        "REPLACEMENT",
        evidence_urls=[evidence_url],
        reason="The item arrived with a visible defect",
    )
    assert request.status_code == 200
    request_id = request.json()["request_id"]
    assert client.get(
        "/api/seller/returns",
        headers={"Authorization": f"Bearer {data['other_buyer_token']}"},
    ).status_code == 403
    seller_list = client.get(
        "/api/seller/returns?request_type=REPLACEMENT",
        headers={"Authorization": f"Bearer {data['seller_token']}"},
    )
    assert seller_list.status_code == 200
    assert seller_list.json()["returns"][0]["evidence_urls"] == [evidence_url]
    assert seller_list.json()["returns"][0]["id"] == request_id


def test_shiprocket_webhook_uses_documented_header_and_payload(return_workflow_data, monkeypatch):
    data = return_workflow_data
    monkeypatch.setenv("SHIPROCKET_WEBHOOK_SECRET", "test-webhook-token")
    request_id = _create_request(data).json()["request_id"]
    assert _review_request(data, request_id).status_code == 200
    assert _schedule_pickup(data, request_id).status_code == 200
    assert _set_pickup_status(data, request_id, "ASSIGNED").status_code == 200
    db = SessionLocal()
    ret = db.query(models.ReturnRequest).filter(models.ReturnRequest.id == request_id).one()
    ret.pickup.pickup_mode = "SHIPROCKET"
    ret.pickup.provider_order_id = "50001"
    ret.pickup.provider_awb = "AWB-RETURN-50001"
    db.commit()
    db.close()

    unauthorized = client.post(
        "/api/webhooks/returns/tracking",
        json={"awb": "AWB-RETURN-50001", "current_status": "PICKED UP", "sr_order_id": 50001},
    )
    assert unauthorized.status_code == 401
    updated = client.post(
        "/api/webhooks/returns/tracking",
        json={
            "awb": "AWB-RETURN-50001",
            "current_status": "PICKED UP",
            "sr_order_id": 50001,
            "courier_name": "Test Courier",
            "scans": [{"activity": "Return parcel moving", "location": "Jaipur"}],
        },
        headers={"X-API-Key": "test-webhook-token"},
    )
    assert updated.status_code == 200
    in_transit = client.post(
        "/api/webhooks/returns/tracking",
        json={"awb": "AWB-RETURN-50001", "current_status": "IN TRANSIT", "sr_order_id": 50001},
        headers={"X-API-Key": "test-webhook-token"},
    )
    assert in_transit.status_code == 200
    tracking = client.get(
        f"/api/orders/returns/{request_id}",
        headers={"Authorization": f"Bearer {data['buyer_token']}"},
    )
    assert tracking.json()["pickup_status"] == "IN_TRANSIT"
    assert any(event["location"] == "Jaipur" for event in tracking.json()["tracking_events"])


def test_accepting_return_with_preexisting_pickup_updates_without_duplicate(return_workflow_data):
    data = return_workflow_data
    request_id = _create_request(data).json()["request_id"]

    db = SessionLocal()
    preexisting = models.ReturnPickup(
        return_request_id=request_id,
        pickup_mode="MANUAL",
        status="NOT_SCHEDULED",
        pickup_name="Stale Name",
    )
    db.add(preexisting)
    db.commit()
    preexisting_id = preexisting.id
    db.close()

    accepted = _review_request(data, request_id)
    assert accepted.status_code == 200
    assert accepted.json()["pickup_status"] == "NOT_SCHEDULED"

    assert _schedule_pickup(data, request_id).status_code == 200
    assert _set_pickup_status(data, request_id, "FAILED", failure_reason="Buyer unavailable").status_code == 200
    assert _schedule_pickup(data, request_id).status_code == 200

    db = SessionLocal()
    pickups = db.query(models.ReturnPickup).filter(models.ReturnPickup.return_request_id == request_id).all()
    assert len(pickups) == 1
    assert pickups[0].id == preexisting_id
    assert pickups[0].pickup_name == "Return Buyer"
    assert pickups[0].status == "SCHEDULED"
    db.close()
