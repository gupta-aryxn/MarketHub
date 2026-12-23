"""Automated test suite verifying session expiration, token revocation,
and forced logout behaviors across ADMIN, SELLER, and BUYER roles.
"""

import os
import sys
import time
from datetime import datetime, timedelta, timezone

import jwt

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient  # noqa: E402

from app.core.auth import (  # noqa: E402
    ALGORITHM,
    JWT_SECRET_KEY,
    create_access_token,
    hash_password,
)
from app.core.config import JWT_AUDIENCE, JWT_ISSUER  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import SellerApplication, User  # noqa: E402

client = TestClient(app)


def log(name: str, passed: bool, detail: str = ""):
    tag = "[PASS]" if passed else "[FAIL]"
    print(f"{tag} {name}" + (f" -> {detail}" if detail else ""))
    if not passed:
        raise AssertionError(f"Test failed: {name} ({detail})")


def create_expired_token(user_id: int) -> str:
    """Helper creating a token with past expiration timestamp."""
    past = datetime.now(timezone.utc) - timedelta(hours=2)
    payload = {
        "sub": str(user_id),
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": past - timedelta(minutes=30),
        "exp": past,
        "jti": "expired-test-token",
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=ALGORITHM)


def run_tests():
    db = SessionLocal()
    print("=" * 75)
    print("MarketHub - Forced Logout & Session Expiration Verification Suite")
    print("=" * 75)

    try:
        # Setup: Create Admin, Approved Seller, Pending Seller, and Buyer
        ts = int(time.time())
        pwd = "Password123!"
        hashed = hash_password(pwd)

        admin = User(name="Test Admin", email=f"admin_{ts}@markethub.com", hashed_password=hashed, role="ADMIN")
        seller_approved = User(name="Approved Seller", email=f"seller_app_{ts}@markethub.com", hashed_password=hashed, role="SELLER")
        seller_pending = User(name="Pending Seller", email=f"seller_pend_{ts}@markethub.com", hashed_password=hashed, role="SELLER")
        buyer = User(name="Test Buyer", email=f"buyer_{ts}@markethub.com", hashed_password=hashed, role="BUYER")

        db.add_all([admin, seller_approved, seller_pending, buyer])
        db.commit()
        for u in [admin, seller_approved, seller_pending, buyer]:
            db.refresh(u)

        # Link seller applications
        app_approved = SellerApplication(user_id=seller_approved.id, shop_name="Approved Boutique", status="APPROVED")
        app_pending = SellerApplication(user_id=seller_pending.id, shop_name="Pending Boutique", status="PENDING")
        db.add_all([app_approved, app_pending])
        db.commit()

        # ---------------------------------------------------------------------
        # Scenario 1: Expired ADMIN token returns 401 Unauthorized
        # ---------------------------------------------------------------------
        admin_exp_token = create_expired_token(admin.id)
        exp_admin_headers = {"Authorization": f"Bearer {admin_exp_token}"}

        res_admin_stats = client.get("/api/admin/stats", headers=exp_admin_headers)
        log("1a. Expired ADMIN token returns 401 on /api/admin/stats", res_admin_stats.status_code == 401, f"Status: {res_admin_stats.status_code}")

        res_admin_users = client.get("/api/admin/users", headers=exp_admin_headers)
        log("1b. Expired ADMIN token returns 401 on /api/admin/users", res_admin_users.status_code == 401, f"Status: {res_admin_users.status_code}")

        res_admin_me = client.get("/api/auth/me", headers=exp_admin_headers)
        log("1c. Expired ADMIN token returns 401 on /api/auth/me", res_admin_me.status_code == 401, f"Status: {res_admin_me.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 2: Invalid / malformed ADMIN token returns 401 Unauthorized
        # ---------------------------------------------------------------------
        bad_headers = {"Authorization": "Bearer completely-invalid-malformed-token-string"}
        res_bad_token = client.get("/api/admin/stats", headers=bad_headers)
        log("2. Invalid/malformed token returns 401 on protected route", res_bad_token.status_code == 401, f"Status: {res_bad_token.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 3: Expired approved SELLER token returns 401 Unauthorized
        # ---------------------------------------------------------------------
        seller_exp_token = create_expired_token(seller_approved.id)
        exp_seller_headers = {"Authorization": f"Bearer {seller_exp_token}"}

        res_seller_overview = client.get("/api/seller/overview-stats", headers=exp_seller_headers)
        log("3a. Expired SELLER token returns 401 on /api/seller/overview-stats", res_seller_overview.status_code == 401, f"Status: {res_seller_overview.status_code}")

        res_seller_products = client.get("/api/seller/products", headers=exp_seller_headers)
        log("3b. Expired SELLER token returns 401 on /api/seller/products", res_seller_products.status_code == 401, f"Status: {res_seller_products.status_code}")

        res_seller_orders = client.get("/api/seller/orders", headers=exp_seller_headers)
        log("3c. Expired SELLER token returns 401 on /api/seller/orders", res_seller_orders.status_code == 401, f"Status: {res_seller_orders.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 4: BUYER session expiration behaves consistently on /api/auth/me
        # ---------------------------------------------------------------------
        buyer_exp_token = create_expired_token(buyer.id)
        exp_buyer_headers = {"Authorization": f"Bearer {buyer_exp_token}"}

        res_buyer_me = client.get("/api/auth/me", headers=exp_buyer_headers)
        log("4. Expired BUYER token returns 401 on /api/auth/me", res_buyer_me.status_code == 401, f"Status: {res_buyer_me.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 5: Token Revocation via POST /api/auth/logout
        # ---------------------------------------------------------------------
        active_admin_token = create_access_token(admin.id)
        active_headers = {"Authorization": f"Bearer {active_admin_token}"}

        # Active token works
        res_active = client.get("/api/admin/stats", headers=active_headers)
        log("5a. Valid ADMIN token works before logout (200 OK)", res_active.status_code == 200)

        # Logout revokes token on backend
        res_logout = client.post("/api/auth/logout", headers=active_headers)
        log("5b. Logout endpoint succeeds (200 OK)", res_logout.status_code == 200)

        # Subsequent call with revoked token returns 401
        res_revoked = client.get("/api/admin/stats", headers=active_headers)
        log("5c. Revoked token returns 401 Unauthorized", res_revoked.status_code == 401, f"Status: {res_revoked.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 6: Incorrect login credentials returns 401 without affecting session
        # ---------------------------------------------------------------------
        bad_login = client.post("/api/auth/login?context=home", json={"email": buyer.email, "password": "WrongPassword!"})
        log("6a. Wrong password returns 401 Unauthorized", bad_login.status_code == 401)
        log("6b. Detail is 'Invalid email or password'", "invalid email or password" in bad_login.json().get("detail", "").lower())

        # ---------------------------------------------------------------------
        # Scenario 7: Normal 403 Forbidden does NOT return 401 (Unapproved Seller)
        # ---------------------------------------------------------------------
        pending_token = create_access_token(seller_pending.id)
        pending_headers = {"Authorization": f"Bearer {pending_token}"}

        res_pending_dash = client.get("/api/seller/dashboard", headers=pending_headers)
        log("7a. Unapproved seller receives 403 Forbidden (NOT 401)", res_pending_dash.status_code == 403, f"Status: {res_pending_dash.status_code}")

        res_pending_products = client.get("/api/seller/products", headers=pending_headers)
        log("7b. Unapproved seller blocked on products with 403 Forbidden", res_pending_products.status_code == 403, f"Status: {res_pending_products.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 8: ADMIN can log in and reach Admin Dashboard
        # ---------------------------------------------------------------------
        admin_login = client.post("/api/auth/login?context=home", json={"email": admin.email, "password": pwd})
        log("8a. Admin login succeeds (200 OK)", admin_login.status_code == 200)
        new_admin_token = admin_login.json()["access_token"]
        new_admin_headers = {"Authorization": f"Bearer {new_admin_token}"}
        res_new_admin_stats = client.get("/api/admin/stats", headers=new_admin_headers)
        log("8b. New admin token accesses Admin Dashboard (200 OK)", res_new_admin_stats.status_code == 200)

        # ---------------------------------------------------------------------
        # Scenario 9: Approved SELLER can log in and reach Seller Dashboard
        # ---------------------------------------------------------------------
        seller_login = client.post("/api/auth/login?context=seller", json={"email": seller_approved.email, "password": pwd})
        log("9a. Approved seller login succeeds (200 OK)", seller_login.status_code == 200)
        new_seller_token = seller_login.json()["access_token"]
        new_seller_headers = {"Authorization": f"Bearer {new_seller_token}"}
        res_new_seller_overview = client.get("/api/seller/overview-stats", headers=new_seller_headers)
        log("9b. New seller token accesses Seller Dashboard (200 OK)", res_new_seller_overview.status_code == 200)

        # Cleanup
        for u in [admin, seller_approved, seller_pending, buyer]:
            db.query(SellerApplication).filter(SellerApplication.user_id == u.id).delete()
            db.delete(u)
        db.commit()

        print("\n" + "=" * 75)
        print("ALL SESSION EXPIRATION & FORCED LOGOUT TESTS PASSED WITH ZERO ERRORS!")
        print("=" * 75)

    finally:
        db.close()


def test_forced_logout_and_session_expiration():
    run_tests()


if __name__ == "__main__":
    run_tests()
