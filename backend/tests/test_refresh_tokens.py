"""Tests for Task 2: Access + Refresh token rotation, reuse detection, and revocation."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import REFRESH_COOKIE_NAME
from app.core.security import compute_token_hash, hash_password
from app.db.session import Base, get_db
from app.main import app
from app.models.user import RefreshToken, User


def _setup_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def test_refresh_token_rotation_and_reuse_detection():
    client, SessionLocal = _setup_client()
    email = f"rt_{uuid.uuid4().hex[:6]}@example.com"

    try:
        # 1. Signup sets HttpOnly refresh cookie and stores only SHA-256 hash in DB
        r_signup = client.post(
            "/api/auth/signup",
            json={"name": "Refresh User", "email": email, "password": "Password123!"},
        )
        assert r_signup.status_code == 201, r_signup.text
        cookie_val_1 = client.cookies.get(REFRESH_COOKIE_NAME)
        assert cookie_val_1 is not None

        db = SessionLocal()
        try:
            rows = db.query(RefreshToken).all()
            assert len(rows) == 1
            assert rows[0].token_hash == compute_token_hash(cookie_val_1)
            assert rows[0].token_hash != cookie_val_1
            family_id = rows[0].family_id
        finally:
            db.close()

        # 2. Refresh rotates cookie, revokes old token, returns working new access token
        r_ref1 = client.post("/api/auth/refresh")
        assert r_ref1.status_code == 200, r_ref1.text
        new_access = r_ref1.json()["access_token"]
        cookie_val_2 = client.cookies.get(REFRESH_COOKIE_NAME)
        assert cookie_val_2 is not None and cookie_val_2 != cookie_val_1

        r_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_access}"})
        assert r_me.status_code == 200
        assert r_me.json()["email"] == email

        # 3. Reuse Detection: replaying old cookie_val_1 revokes the ENTIRE family_id
        client.cookies.set(REFRESH_COOKIE_NAME, cookie_val_1)
        r_reuse = client.post("/api/auth/refresh")
        assert r_reuse.status_code == 401
        assert "reuse" in r_reuse.json()["detail"].lower()

        # Even presenting the newest token cookie_val_2 in that family must now fail with 401
        client.cookies.set(REFRESH_COOKIE_NAME, cookie_val_2)
        r_blocked = client.post("/api/auth/refresh")
        assert r_blocked.status_code == 401

        db = SessionLocal()
        try:
            family_rows = db.query(RefreshToken).filter(RefreshToken.family_id == family_id).all()
            assert len(family_rows) == 2
            assert all(r.revoked_at is not None for r in family_rows)
        finally:
            db.close()
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_refresh_token_expiry_logout_and_password_change_revocation():
    client, SessionLocal = _setup_client()
    email = f"rt2_{uuid.uuid4().hex[:6]}@example.com"

    db = SessionLocal()
    try:
        user = User(
            name="Sec User",
            email=email,
            hashed_password=hash_password("OldPass123!"),
            role="BUYER",
            account_status="ACTIVE",
        )
        db.add(user)
        db.commit()
        user_id = user.id
    finally:
        db.close()

    try:
        # 1. Login and then logout revokes refresh family
        r_login = client.post("/api/auth/login", json={"email": email, "password": "OldPass123!"})
        assert r_login.status_code == 200
        access_tok = r_login.json()["access_token"]
        refresh_tok = client.cookies.get(REFRESH_COOKIE_NAME)
        assert refresh_tok is not None

        r_logout = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {access_tok}"})
        assert r_logout.status_code == 200

        client.cookies.clear()
        client.cookies.set(REFRESH_COOKIE_NAME, refresh_tok, path="/api/auth")
        assert client.post("/api/auth/refresh").status_code == 401

        # 2. Expired refresh token returns 401
        r_login2 = client.post("/api/auth/login", json={"email": email, "password": "OldPass123!"})
        assert r_login2.status_code == 200
        refresh_tok2 = r_login2.cookies.get(REFRESH_COOKIE_NAME)
        assert refresh_tok2 is not None

        db = SessionLocal()
        try:
            row = db.query(RefreshToken).filter(RefreshToken.token_hash == compute_token_hash(refresh_tok2)).first()
            assert row is not None
            row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
            db.commit()
        finally:
            db.close()

        assert client.post("/api/auth/refresh").status_code == 401

        # 3. Password change revokes active refresh tokens
        r_login3 = client.post("/api/auth/login", json={"email": email, "password": "OldPass123!"})
        assert r_login3.status_code == 200
        access_tok3 = r_login3.json()["access_token"]
        refresh_tok3 = r_login3.cookies.get(REFRESH_COOKIE_NAME)

        r_pw = client.post(
            "/api/user/change-password",
            json={"current_password": "OldPass123!", "new_password": "NewPass123!"},
            headers={"Authorization": f"Bearer {access_tok3}"},
        )
        assert r_pw.status_code == 200

        client.cookies.clear()
        client.cookies.set(REFRESH_COOKIE_NAME, refresh_tok3, path="/api/auth")
        assert client.post("/api/auth/refresh").status_code == 401

        # 4. Suspended user cannot refresh
        r_login4 = client.post("/api/auth/login", json={"email": email, "password": "NewPass123!"})
        assert r_login4.status_code == 200
        db = SessionLocal()
        try:
            u = db.query(User).filter(User.id == user_id).first()
            assert u is not None
            u.account_status = "SUSPENDED"
            db.commit()
        finally:
            db.close()

        assert client.post("/api/auth/refresh").status_code == 401
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_cors_production_gating():
    from app.core.config import get_cors_settings

    prod_origins, prod_regex = get_cors_settings("production", "https://shop.markethub.com, https://admin.markethub.com")
    assert prod_origins == ["https://shop.markethub.com", "https://admin.markethub.com"]
    assert prod_regex is None

    dev_origins, dev_regex = get_cors_settings("development", "https://custom.local")
    assert "http://localhost:5173" in dev_origins
    assert "https://custom.local" in dev_origins
    assert dev_regex is not None
