"""Regression tests for Batch 5 hardening: MH-16, MH-26, MH-31, MH-20, and S310 URL schemes."""

from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.core.config import (
    ALGORITHM,
    JWT_AUDIENCE,
    JWT_ISSUER,
    JWT_SECRET_KEY,
    REFRESH_COOKIE_NAME,
    WORKER_HEARTBEAT_FILE,
)
from app.core.security import create_access_token, decode_access_token, hash_password, issue_refresh_token
from app.db.session import Base, get_db
from app.main import app
from app.search.embeddings import OllamaEmbeddingProvider
from app.services.external_trend_service import ExternalTrendService


@pytest.fixture
def batch5_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app, raise_server_exceptions=False), SessionLocal
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_mh16_reset_verify_has_rate_limit_and_refresh_origin_validation(batch5_client, monkeypatch):
    client, SessionLocal = batch5_client
    from app.api.routes.auth import verify_password_reset_token

    # Verify @rate_limit_auth("10/minute") is wired on verify_password_reset_token
    assert hasattr(verify_password_reset_token, "__wrapped__")

    db = SessionLocal()
    user = models.User(
        name="Origin User",
        email="origin_test@example.com",
        hashed_password=hash_password("Pass1234!"),
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    raw_refresh, _ = issue_refresh_token(db, user.id)
    db.commit()
    db.close()

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.markethub.example")

    client.cookies.set(REFRESH_COOKIE_NAME, raw_refresh)

    # 1. Mismatched Origin -> 403 Forbidden
    r_evil = client.post("/api/auth/refresh", headers={"Origin": "https://evil.example"})
    assert r_evil.status_code == 403

    # 2. Missing Origin/Referer in production -> 403 Forbidden
    r_missing = client.post("/api/auth/refresh")
    assert r_missing.status_code == 403

    # 3. Trusted Origin -> 200 OK
    r_ok = client.post("/api/auth/refresh", headers={"Origin": "https://app.markethub.example"})
    assert r_ok.status_code == 200
    assert "access_token" in r_ok.json()


def test_mh26_jwt_enforces_iss_and_aud():
    tok = create_access_token(42)
    claims = decode_access_token(tok)
    assert claims["iss"] == JWT_ISSUER
    assert claims["aud"] == JWT_AUDIENCE

    now = datetime.now(timezone.utc)
    # Missing iss/aud -> rejected
    tok_missing = jwt.encode(
        {"sub": "42", "iat": now, "exp": now + timedelta(minutes=5)},
        JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(tok_missing)

    # Wrong aud -> rejected
    tok_wrong_aud = jwt.encode(
        {"sub": "42", "iss": JWT_ISSUER, "aud": "other-service", "iat": now, "exp": now + timedelta(minutes=5)},
        JWT_SECRET_KEY,
        algorithm=ALGORITHM,
    )
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(tok_wrong_aud)


def test_mh31_global_exception_handler_sanitizes_500(batch5_client, monkeypatch):
    client, _ = batch5_client
    monkeypatch.setattr("app.api.routes.search.search_service.search_products", lambda **kw: (_ for _ in ()).throw(RuntimeError("secret_db_path_/var/lib/pg")))

    res = client.get("/api/search/products?q=shoes")
    assert res.status_code == 500
    assert res.json() == {"detail": "Internal server error"}
    assert "secret_db_path" not in res.text
    assert "Traceback" not in res.text


def test_mh20_heartbeat_tempdir_and_lru_query_cache():
    assert not WORKER_HEARTBEAT_FILE.startswith("/tmp/") or WORKER_HEARTBEAT_FILE.endswith("markethub_worker_heartbeat")

    provider = OllamaEmbeddingProvider(base_url="http://localhost:11434", model="nomic-embed-text:latest")
    assert isinstance(provider._query_cache, OrderedDict)

    # Populate 256 entries
    call_count = 0

    def fake_embed(q):
        nonlocal call_count
        call_count += 1
        return [[float(call_count)]]

    with patch.object(provider, "_call_embed_api", side_effect=fake_embed):
        for i in range(256):
            provider.generate_query_embedding(f"q_{i}")
        # Touch q_0 so it moves to MRU; q_1 becomes LRU
        provider.generate_query_embedding("q_0")
        assert call_count == 256  # cache hit

        # Adding q_256 should evict q_1 (not q_0)
        provider.generate_query_embedding("q_256")
        assert "q_0" in provider._query_cache
        assert "q_1" not in provider._query_cache


def test_s310_rejects_non_http_schemes():
    svc = ExternalTrendService(feed_url="file:///etc/passwd")
    topics = svc.fetch_market_trends(force_refresh=True)
    # Falls back to offline baseline without opening file://
    assert len(topics) > 0
    assert "OFFLINE_FALLBACK" in svc._last_fetch_status
