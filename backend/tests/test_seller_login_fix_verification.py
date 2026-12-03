"""Verification test suite for Seller Login Fix & User Profile Integration.

Validates:
1. Active approved seller (including Jamal Bhai / Zam Zam Electronics) token generation, /api/auth/me, and seller portal endpoints.
2. 3-Role Login Matrix (BUYER, SELLER, ADMIN) across home and seller contexts.
3. Account status enforcement: ACTIVE allowed; SUSPENDED and DEACTIVATED blocked at login with 403.
4. get_current_user rejects suspended/deactivated/deleted accounts with 401.
5. Session revocation precision: tokens issued after tokens_revoked_at are NOT rejected prematurely.
6. Admin users listing returns accurate account_status field for each user.
"""

from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import hash_password, create_access_token
from app.db.session import Base, get_db
from app.models.user import User, SellerApplication, RevokedToken
from app.models.product import Category, Product, ProductVariant
from app.models.order import Order, OrderItem
from app.models.cart import Cart
from app.models.wishlist import Wishlist
from app.main import app

PASSWORD = "SecurePassword123!"


@pytest.fixture
def test_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    yield session
    session.close()


@pytest.fixture
def client(test_db):
    def override_get_db():
        yield test_db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)


def _auth_headers(user_id: int) -> dict:
    token = create_access_token(user_id)
    return {"Authorization": f"Bearer {token}"}


# =============================================================================
# 1. 3-Role Authentication & Entry Point Context Tests
# =============================================================================

def test_buyer_login_flow(test_db, client):
    """Buyer can log in via home context, but is blocked from seller context."""
    buyer = User(
        name="Test Buyer",
        email="buyer@test.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
        account_status="ACTIVE",
    )
    test_db.add(buyer)
    test_db.commit()

    # Home context -> 200 OK
    res_home = client.post(
        "/api/auth/login?context=home",
        json={"email": "buyer@test.com", "password": PASSWORD, "context": "home"},
    )
    assert res_home.status_code == 200
    token = res_home.json()["access_token"]
    assert res_home.json()["user"]["role"] == "BUYER"
    assert res_home.json()["user"]["account_status"] == "ACTIVE"

    # /api/auth/me returns valid buyer profile
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "buyer@test.com"

    # Seller context -> 403 Forbidden
    res_seller = client.post(
        "/api/auth/login?context=seller",
        json={"email": "buyer@test.com", "password": PASSWORD, "context": "seller"},
    )
    assert res_seller.status_code == 403


def test_approved_seller_login_flow(test_db, client):
    """Approved seller can log in via both home and seller contexts."""
    seller = User(
        name="Jamal Bhai",
        email="jamal@zamzam.com",
        hashed_password=hash_password(PASSWORD),
        role="SELLER",
        account_status="ACTIVE",
    )
    test_db.add(seller)
    test_db.commit()

    app_rec = SellerApplication(
        user_id=seller.id,
        shop_name="Zam Zam Electronics",
        status="APPROVED",
    )
    test_db.add(app_rec)
    test_db.commit()

    # Seller context login -> 200 OK
    res = client.post(
        "/api/auth/login?context=seller",
        json={"email": "jamal@zamzam.com", "password": PASSWORD, "context": "seller"},
    )
    assert res.status_code == 200
    token = res.json()["access_token"]
    assert res.json()["user"]["role"] == "SELLER"
    assert res.json()["user"]["account_status"] == "ACTIVE"
    assert res.json()["user"]["seller_application_status"] == "APPROVED"

    # /api/auth/me returns valid seller payload
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["name"] == "Jamal Bhai"
    assert me_res.json()["role"] == "SELLER"
    assert me_res.json()["seller_application_status"] == "APPROVED"

    # Seller dashboard application status gate passes
    status_res = client.get("/api/seller/application-status", headers={"Authorization": f"Bearer {token}"})
    assert status_res.status_code == 200
    assert status_res.json()["status"] == "APPROVED"
    assert status_res.json()["shop_name"] == "Zam Zam Electronics"


def test_admin_login_flow(test_db, client):
    """Admin can log in via both home and seller contexts."""
    admin = User(
        name="Platform Admin",
        email="admin@test.com",
        hashed_password=hash_password(PASSWORD),
        role="ADMIN",
        account_status="ACTIVE",
    )
    test_db.add(admin)
    test_db.commit()

    for ctx in ["home", "seller"]:
        res = client.post(
            f"/api/auth/login?context={ctx}",
            json={"email": "admin@test.com", "password": PASSWORD, "context": ctx},
        )
        assert res.status_code == 200
        assert res.json()["user"]["role"] == "ADMIN"
        token = res.json()["access_token"]

        me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_res.status_code == 200
        assert me_res.json()["role"] == "ADMIN"


# =============================================================================
# 2. Account Status Validation Tests (SUSPENDED & DEACTIVATED)
# =============================================================================

def test_suspended_seller_login_blocked(test_db, client):
    """Suspended accounts are strictly blocked at login with 403."""
    suspended_seller = User(
        name="Suspended Merchant",
        email="suspended@test.com",
        hashed_password=hash_password(PASSWORD),
        role="SELLER",
        account_status="SUSPENDED",
    )
    test_db.add(suspended_seller)
    test_db.commit()

    app_rec = SellerApplication(
        user_id=suspended_seller.id,
        shop_name="Suspended Shop",
        status="APPROVED",
    )
    test_db.add(app_rec)
    test_db.commit()

    # Login fails immediately with 403
    res = client.post(
        "/api/auth/login?context=seller",
        json={"email": "suspended@test.com", "password": PASSWORD, "context": "seller"},
    )
    assert res.status_code == 403
    assert "suspended" in res.json()["detail"].lower()


def test_deactivated_user_login_blocked(test_db, client):
    """Deactivated / soft-deleted accounts are strictly blocked at login with 403."""
    deactivated_user = User(
        name="Deactivated User",
        email="deactivated@test.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
        account_status="DEACTIVATED",
        deleted_at=datetime.now(timezone.utc),
    )
    test_db.add(deactivated_user)
    test_db.commit()

    res = client.post(
        "/api/auth/login?context=home",
        json={"email": "deactivated@test.com", "password": PASSWORD, "context": "home"},
    )
    assert res.status_code == 403


def test_existing_token_for_suspended_user_rejected(test_db, client):
    """If an account is suspended while a token is in flight, get_current_user rejects with 401."""
    seller = User(
        name="Active Seller",
        email="active_then_suspended@test.com",
        hashed_password=hash_password(PASSWORD),
        role="SELLER",
        account_status="ACTIVE",
    )
    test_db.add(seller)
    test_db.commit()

    token = create_access_token(seller.id)

    # First request succeeds
    res_ok = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res_ok.status_code == 200

    # Suspend user
    seller.account_status = "SUSPENDED"
    test_db.commit()

    # Next request is rejected with 401
    res_blocked = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res_blocked.status_code == 401
    assert "suspended" in res_blocked.json()["detail"].lower()


# =============================================================================
# 3. Session Revocation Precision Tests
# =============================================================================

def test_session_revocation_does_not_revoke_newly_issued_tokens(test_db, client):
    """Tokens issued after tokens_revoked_at are valid and accepted."""
    user = User(
        name="Revoke User",
        email="revoke@test.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
        account_status="ACTIVE",
    )
    test_db.add(user)
    test_db.commit()

    import jwt
    import uuid
    from app.core.config import JWT_SECRET_KEY, ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES

    now = datetime.now(timezone.utc)
    # 1. Old token issued 10 seconds ago
    past_time = now - timedelta(seconds=10)
    old_payload = {
        "sub": str(user.id),
        "iat": past_time,
        "exp": past_time + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
        "jti": str(uuid.uuid4()),
    }
    old_token = jwt.encode(old_payload, JWT_SECRET_KEY, algorithm=ALGORITHM)

    # 2. Revoke all sessions 5 seconds ago
    user.tokens_revoked_at = now - timedelta(seconds=5)
    test_db.commit()

    # Old token must be rejected because iat <= tokens_revoked_at
    res_old = client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"})
    assert res_old.status_code == 401

    # 3. Issue a new token right now (after tokens_revoked_at)
    new_token = create_access_token(user.id)

    # New token MUST be accepted
    res_new = client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_token}"})
    assert res_new.status_code == 200


# =============================================================================
# 4. Admin Users Listing account_status Serialization Test
# =============================================================================

def test_admin_users_list_serializes_account_status(test_db, client):
    """GET /api/admin/users accurately returns account_status for all users."""
    admin = User(name="Admin", email="admin_test@test.com", role="ADMIN", hashed_password=hash_password(PASSWORD))
    seller_active = User(name="Seller Active", email="s_act@test.com", role="SELLER", account_status="ACTIVE")
    seller_susp = User(name="Seller Susp", email="s_susp@test.com", role="SELLER", account_status="SUSPENDED")
    test_db.add_all([admin, seller_active, seller_susp])
    test_db.commit()

    admin_headers = _auth_headers(admin.id)
    res = client.get("/api/admin/users", headers=admin_headers)
    assert res.status_code == 200
    users = res.json()["users"]

    users_by_email = {u["email"]: u for u in users}
    assert users_by_email["s_act@test.com"]["account_status"] == "ACTIVE"
    assert users_by_email["s_susp@test.com"]["account_status"] == "SUSPENDED"
