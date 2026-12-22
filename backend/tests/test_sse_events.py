"""Tests for Task 3: Server-Sent Events (SSE), auth/tenant isolation, post-commit publishing, and cleanup."""

import asyncio
import json
import threading
import time
import uuid
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import create_access_token
from app.core.cache import _inproc_subscribers
from app.db.session import Base, get_db
from app.main import app
from app.models.order import Order
from app.models.user import SellerApplication, User
from app.services.event_bus import (
    emit_after_commit,
    emit_domain_event,
    format_sse_message,
    order_channel,
    seller_channel,
    stream_channel_events,
)


def _setup_sqlite_users_and_order():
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
            name="Buyer 1",
            email=f"sse_b1_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="BUYER",
        )
        buyer2 = User(
            name="Buyer 2",
            email=f"sse_b2_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="BUYER",
        )
        seller = User(
            name="Approved Seller",
            email=f"sse_sel_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="SELLER",
        )
        db.add_all([buyer1, buyer2, seller])
        db.flush()

        db.add(SellerApplication(user_id=seller.id, shop_name="SSE Shop", status="APPROVED"))
        order = Order(
            order_number=f"MH-SSE-{uuid.uuid4().hex[:6]}",
            buyer_id=buyer1.id,
            customer_name="Buyer 1",
            customer_email=buyer1.email,
            shipping_address="123 SSE Way",
            total_amount=Decimal("100.00"),
            payment_method="COD",
            payment_status="PENDING",
            status="CONFIRMED",
        )
        db.add(order)
        db.commit()
        return TestingSessionLocal, buyer1.id, buyer2.id, seller.id, order.id
    finally:
        db.close()


def test_sse_auth_and_tenant_isolation():
    TestingSessionLocal, buyer1_id, buyer2_id, seller_id, order_id = _setup_sqlite_users_and_order()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    try:
        # 1. Unauthenticated requests must return 401
        assert client.get("/api/seller/events/stream").status_code == 401
        assert client.get(f"/api/orders/{order_id}/events/stream").status_code == 401

        # 2. Buyer cannot access seller SSE stream -> 403
        b1_token = create_access_token(buyer1_id)
        assert client.get("/api/seller/events/stream", headers={"Authorization": f"Bearer {b1_token}"}).status_code == 403

        # 3. Buyer 2 cannot access Buyer 1's order SSE stream -> 403
        b2_token = create_access_token(buyer2_id)
        assert (
            client.get(
                f"/api/orders/{order_id}/events/stream",
                headers={"Authorization": f"Bearer {b2_token}"},
            ).status_code
            == 403
        )

        # 4. Non-existent order -> 404
        assert (
            client.get(
                "/api/orders/999999/events/stream",
                headers={"Authorization": f"Bearer {b1_token}"},
            ).status_code
            == 404
        )
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_sse_formatting_and_post_commit_emit():
    TestingSessionLocal, buyer1_id, _b2, seller_id, order_id = _setup_sqlite_users_and_order()

    envelope = {
        "event_id": "ev-123",
        "event": "order.updated",
        "entity_id": order_id,
        "data": {"status": "SHIPPED"},
        "created_at": "2026-12-22T00:00:00+00:00",
    }
    frame = format_sse_message(envelope)
    assert frame.startswith("id: ev-123\nevent: order.updated\ndata: ")
    assert frame.endswith("\n\n")
    parsed = json.loads(frame.split("data: ", 1)[1].strip())
    assert parsed["entity_id"] == order_id

    # Verify post-commit semantics: rolled-back transaction must NOT emit
    db = TestingSessionLocal()
    received: list[dict] = []
    try:
        from unittest.mock import patch

        with patch("app.services.event_bus.publish_event", side_effect=lambda ch, pl: received.append(pl)):
            emit_after_commit(db, order_channel(order_id), "order.updated", order_id, {"status": "CANCELLED"})
            assert len(received) == 0
            db.rollback()
            assert len(received) == 0

            emit_after_commit(db, order_channel(order_id), "order.updated", order_id, {"status": "SHIPPED"})
            assert len(received) == 0
            db.commit()
            assert len(received) == 1
            assert received[0]["data"]["status"] == "SHIPPED"
    finally:
        db.close()


def test_sse_stream_delivers_event_and_cleans_up_subscriber():
    channel = seller_channel(777)

    class FakeRequest:
        def __init__(self):
            self._disconnected = False

        async def is_disconnected(self) -> bool:
            return self._disconnected

    async def _run():
        req = FakeRequest()
        gen = stream_channel_events(req, channel, heartbeat_seconds=0.2, max_events=1)

        # Publish an event shortly after subscription starts
        def _emit():
            time.sleep(0.05)
            emit_domain_event(channel, "notification.created", 777, {"title": "New Order"})

        t = threading.Thread(target=_emit, daemon=True)
        t.start()

        chunks: list[str] = []
        async for chunk in gen:
            chunks.append(chunk)
        t.join(timeout=2.0)
        return chunks

    chunks = asyncio.run(_run())
    assert any("event: notification.created" in c for c in chunks)
    # Subscriber must be cleaned up from in-process registry
    assert channel not in _inproc_subscribers


def test_sse_endpoint_streams_event_end_to_end():
    TestingSessionLocal, buyer1_id, _b2, seller_id, order_id = _setup_sqlite_users_and_order()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    seller_token = create_access_token(seller_id)

    def _delayed_emit():
        time.sleep(0.15)
        emit_domain_event(seller_channel(seller_id), "order.item_updated", order_id, {"status": "PROCESSING"})

    t = threading.Thread(target=_delayed_emit, daemon=True)
    t.start()

    try:
        with client.stream(
            "GET",
            "/api/seller/events/stream?max_events=1",
            headers={"Authorization": f"Bearer {seller_token}"},
        ) as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")
            body = "".join(resp.iter_text())
            assert "event: order.item_updated" in body
            assert "PROCESSING" in body
    finally:
        t.join(timeout=2.0)
        app.dependency_overrides.pop(get_db, None)
