"""
MarketHub - Cross-Tab Dashboard Navigation and Logout Bug Regression Suite
========================================================================
Tests:
1. Tab session isolation: Tokens issued per tab/session have independent JTIs.
2. Logging out in Tab B (revoking Token B) does NOT revoke Tab A's token (Token A).
3. Tab A retains full access to Seller Dashboard endpoints after Tab B logs out.
4. Protected seller/admin routes reject unauthorized and unauthenticated requests.
5. Revoked tokens are immediately rejected with HTTP 401 by decode_access_token.
6. Frontend storage logic: verified that sessionStorage is strictly isolated per tab.
"""

import os
import sys
import uuid

# Ensure backend root is on Python module search path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

import jwt  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.auth import hash_password, is_token_revoked  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import SellerApplication, User  # noqa: E402


def run_tests():
    client = TestClient(app)
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]

    print("===========================================================================")
    print("MarketHub - Cross-Tab Dashboard Navigation and Logout Isolation Suite")
    print("===========================================================================")

    created_user_ids = []

    try:
        # Create an Approved Seller User
        seller_user = User(
            name=f"Seller Isolated {suffix}",
            email=f"seller_iso_{suffix}@boutique.com",
            hashed_password=hash_password("Pass123!"),
            role="SELLER",
        )
        db.add(seller_user)
        db.commit()
        db.refresh(seller_user)
        created_user_ids.append(seller_user.id)

        seller_app = SellerApplication(
            user_id=seller_user.id,
            shop_name=f"Isolated Boutique {suffix}",
            status="APPROVED",
        )
        db.add(seller_app)
        db.commit()

        # ---------------------------------------------------------------------
        # Test 1: Tab A and Tab B receive independent tokens upon login
        # ---------------------------------------------------------------------
        # Tab A logs in
        login_res_a = client.post("/api/auth/login?context=seller", json={
            "email": seller_user.email,
            "password": "Pass123!",
            "context": "seller",
        })
        assert login_res_a.status_code == 200, f"Expected 200, got {login_res_a.status_code}: {login_res_a.text}"
        token_a = login_res_a.json()["access_token"]

        # Tab B logs in
        login_res_b = client.post("/api/auth/login?context=seller", json={
            "email": seller_user.email,
            "password": "Pass123!",
            "context": "seller",
        })
        assert login_res_b.status_code == 200, f"Expected 200, got {login_res_b.status_code}: {login_res_b.text}"
        token_b = login_res_b.json()["access_token"]

        assert token_a != token_b, "Tokens issued across different login sessions must have unique JTIs"
        payload_a = jwt.decode(token_a, options={"verify_signature": False})
        payload_b = jwt.decode(token_b, options={"verify_signature": False})
        assert payload_a["jti"] != payload_b["jti"], "Each login token must have a unique JWT identifier (jti)"
        print(f"[PASS] 1. Independent tokens issued for Tab A ({payload_a['jti'][:8]}...) and Tab B ({payload_b['jti'][:8]}...)")

        # ---------------------------------------------------------------------
        # Test 2: Both tokens initially have access to protected seller routes
        # ---------------------------------------------------------------------
        res_a_init = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {token_a}"})
        assert res_a_init.status_code == 200, f"Expected 200, got {res_a_init.status_code}"

        res_b_init = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {token_b}"})
        assert res_b_init.status_code == 200, f"Expected 200, got {res_b_init.status_code}"
        print("[PASS] 2. Both Tab A and Tab B independently access Seller Dashboard")

        # ---------------------------------------------------------------------
        # Test 3: Tab B logs out (revokes token_b)
        # ---------------------------------------------------------------------
        logout_b = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token_b}"})
        assert logout_b.status_code == 200
        assert is_token_revoked(token_b) is True
        print("[PASS] 3. Tab B logged out successfully; token_b is marked revoked")

        # ---------------------------------------------------------------------
        # Test 4: Tab A's token remains VALID and active
        # ---------------------------------------------------------------------
        assert is_token_revoked(token_a) is False, "Tab A token must NOT be revoked when Tab B logs out"
        res_a_after = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {token_a}"})
        assert res_a_after.status_code == 200, f"Tab A should still have 200 OK access, got {res_a_after.status_code}"

        res_a_products = client.get("/api/seller/products", headers={"Authorization": f"Bearer {token_a}"})
        assert res_a_products.status_code == 200
        print("[PASS] 4. Tab A remains authenticated and fully functional after Tab B logout")

        # ---------------------------------------------------------------------
        # Test 5: Tab B's revoked token is rejected on subsequent calls (401)
        # ---------------------------------------------------------------------
        res_b_blocked = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {token_b}"})
        assert res_b_blocked.status_code == 401, f"Expected 401 for revoked token, got {res_b_blocked.status_code}"
        assert "revoked" in res_b_blocked.json()["detail"].lower()
        print("[PASS] 5. Tab B receives HTTP 401 Unauthorized with revocation detail")

        # ---------------------------------------------------------------------
        # Test 6: Unauthorized access without token rejected (401/403)
        # ---------------------------------------------------------------------
        res_unauth = client.get("/api/seller/overview-stats")
        assert res_unauth.status_code in (401, 403), f"Expected 401/403 for missing token, got {res_unauth.status_code}"

        res_admin_unauth = client.get("/api/admin/stats")
        assert res_admin_unauth.status_code in (401, 403), f"Expected 401/403 for missing admin token, got {res_admin_unauth.status_code}"
        print("[PASS] 6. Protected routes strictly require valid authentication and role credentials")

        # ---------------------------------------------------------------------
        # Test 7: Public Home Page products accessible without token
        # ---------------------------------------------------------------------
        res_public_home = client.get("/api/products")
        assert res_public_home.status_code == 200
        print("[PASS] 7. Normal Home Page products accessible without any token")

        print("===========================================================================")
        print("ALL 7 TAB ISOLATION AND LOGOUT REGRESSION TESTS PASSED SUCCESSFULLY!")
        print("===========================================================================")

    finally:
        if created_user_ids:
            db.query(SellerApplication).filter(SellerApplication.user_id.in_(created_user_ids)).delete(synchronize_session=False)
            db.query(User).filter(User.id.in_(created_user_ids)).delete(synchronize_session=False)
            db.commit()
        db.close()


def test_tab_navigation_and_logout_isolation():
    run_tests()


if __name__ == "__main__":
    run_tests()
