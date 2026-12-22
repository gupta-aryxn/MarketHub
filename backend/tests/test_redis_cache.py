"""Tests for Task 2: Redis caching, fail-open fallback, SlowAPI storage URI, and invalidation."""

import json
import uuid
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import cache
from app.core.dependencies import get_rate_limit_storage_uri
from app.db.session import Base, get_db
from app.main import app
from app.models.product import Category, Product
from app.models.user import SellerApplication, User


class FakeRedis:
    """Minimal in-memory Redis double supporting get, setex, delete, scan_iter, ping, publish."""

    def __init__(self, fail_on_ops: bool = False):
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.published: list[tuple[str, str]] = []
        self.fail_on_ops = fail_on_ops

    def ping(self) -> bool:
        if self.fail_on_ops:
            raise ConnectionError("Simulated Redis connection refused")
        return True

    def get(self, key: str):
        if self.fail_on_ops:
            raise ConnectionError("Simulated Redis read timeout")
        return self.store.get(key)

    def setex(self, key: str, ttl: int, value: str) -> bool:
        if self.fail_on_ops:
            raise ConnectionError("Simulated Redis write timeout")
        self.store[key] = value
        self.ttls[key] = ttl
        return True

    def delete(self, *keys: str) -> int:
        if self.fail_on_ops:
            raise ConnectionError("Simulated Redis delete failure")
        removed = 0
        for k in keys:
            if k in self.store:
                del self.store[k]
                removed += 1
        return removed

    def scan_iter(self, match: str = "*", count: int = 200):
        if self.fail_on_ops:
            raise ConnectionError("Simulated Redis scan failure")
        prefix = match[:-1] if match.endswith("*") else match
        return [k for k in list(self.store.keys()) if k.startswith(prefix)]

    def publish(self, channel: str, message: str) -> int:
        if self.fail_on_ops:
            raise ConnectionError("Simulated Redis publish failure")
        self.published.append((channel, message))
        return 1

    def close(self) -> None:
        pass


def test_cache_hit_miss_ttl_and_invalidation():
    fake = FakeRedis()
    with patch("app.core.cache.get_redis_client", return_value=fake):
        assert cache.cache_get_json("mh:test:1") is None

        ok = cache.cache_set_json("mh:test:1", {"hello": "world"}, ttl_seconds=45)
        assert ok is True
        assert fake.ttls["mh:test:1"] == 45
        assert cache.cache_get_json("mh:test:1") == {"hello": "world"}

        cache.cache_set_json("mh:homepage:public:v1", {"sections": []})
        cache.cache_set_json("mh:categories:public:v1", [{"id": 1}])
        cache.invalidate_public_catalog_caches()
        assert cache.cache_get_json("mh:homepage:public:v1") is None
        assert cache.cache_get_json("mh:categories:public:v1") is None
        assert cache.cache_get_json("mh:test:1") == {"hello": "world"}


def test_cache_fails_open_when_redis_raises_connection_error():
    failing = FakeRedis(fail_on_ops=True)
    with patch("app.core.cache.get_redis_client", return_value=failing):
        assert cache.is_redis_available() is False
        assert cache.cache_get_json("mh:categories:public:v1") is None
        assert cache.cache_set_json("mh:categories:public:v1", [1, 2, 3]) is False
        assert cache.cache_delete("mh:categories:public:v1") == 0
        assert cache.cache_delete_pattern("mh:homepage:*") == 0
        assert cache.publish_event("mh:test", {"ok": True}) is False


def test_slowapi_storage_uri_selection_and_fallback(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    with patch("app.core.cache.is_redis_available", return_value=True):
        assert get_rate_limit_storage_uri() == "redis://localhost:6379/0"

    with patch("app.core.cache.is_redis_available", return_value=False):
        assert get_rate_limit_storage_uri() == "memory://"


def test_categories_read_through_cache_and_fail_open_route():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = TestingSessionLocal()
    try:
        seller = User(
            name="Cat Seller",
            email=f"catsel_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="SELLER",
        )
        db.add(seller)
        db.flush()
        db.add(SellerApplication(user_id=seller.id, shop_name="Cat Shop", status="APPROVED"))
        cat = Category(name="Audio Gear", slug=f"audio-gear-{uuid.uuid4().hex[:4]}")
        db.add(cat)
        db.flush()
        db.add(
            Product(
                seller_id=seller.id,
                category_id=cat.id,
                name="Studio Headphones",
                price=Decimal("2999.00"),
                stock_quantity=5,
                is_active=True,
                moderation_status="APPROVED",
            )
        )
        db.commit()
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
    fake = FakeRedis()

    try:
        with patch("app.core.cache.get_redis_client", return_value=fake):
            r1 = client.get("/api/categories")
            assert r1.status_code == 200
            assert len(r1.json()) == 1
            assert "mh:categories:public:v1" in fake.store

            # Mutate stored cache entry to prove second call hits Redis cache
            cached_payload = json.loads(fake.store["mh:categories:public:v1"])
            cached_payload[0]["name"] = "Cached Audio Gear"
            fake.store["mh:categories:public:v1"] = json.dumps(cached_payload)

            r2 = client.get("/api/categories")
            assert r2.status_code == 200
            assert r2.json()[0]["name"] == "Cached Audio Gear"

        # Even when Redis fails on every operation, endpoint returns 200 from DB
        failing = FakeRedis(fail_on_ops=True)
        with patch("app.core.cache.get_redis_client", return_value=failing):
            r3 = client.get("/api/categories")
            assert r3.status_code == 200
            assert r3.json()[0]["name"] == "Audio Gear"
    finally:
        app.dependency_overrides.pop(get_db, None)
