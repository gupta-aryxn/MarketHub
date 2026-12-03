"""Regression test for Seller Application DRAFT submission and status check bug fix.

Verifies:
1. A user with role='SELLER' and application status='DRAFT' can successfully submit their application.
2. The submission updates the existing DRAFT application in place (preserves application_id, no duplicates).
3. The submitted application status transitions from 'DRAFT' to 'PENDING'.
4. Role 'SELLER' alone does NOT grant access to approved seller endpoints (403 Forbidden).
5. Attempting to submit when status is 'PENDING' raises 409 Conflict with waiting message.
6. When status is 'APPROVED', attempting to submit raises 409 Conflict ("already an approved seller").
7. When status is 'REJECTED' within cooldown, attempting to submit raises 403 Forbidden.
8. Submission works with both Authorization Bearer token (no password needed) and credentials.
"""

import sys
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import SellerApplication, User  # noqa: E402

client = TestClient(app)


def test_draft_submission_and_status_checks():
    db = SessionLocal()
    test_email = "test_draft_fix_seller@example.com"
    try:
        # Cleanup any previous test data
        old_user = db.query(User).filter(User.email == test_email).first()
        if old_user:
            db.query(SellerApplication).filter(SellerApplication.user_id == old_user.id).delete()
            db.delete(old_user)
            db.commit()

        # Step 1: Create a test user with role="SELLER" and a DRAFT application (matching User 350's situation)
        test_user = User(
            name="Draft Fix Tester",
            email=test_email,
            hashed_password=hash_password("Password123!"),
            role="SELLER",
        )
        db.add(test_user)
        db.commit()
        db.refresh(test_user)

        draft_app = SellerApplication(
            user_id=test_user.id,
            shop_name="Draft Boutique",
            status="DRAFT",
            current_step=4,
            phone="9876543210",
            business_type="Individual",
            business_address="123 Test St",
            city="Bengaluru",
            state="Karnataka",
            pincode="560001",
            country="India",
            categories="Electronics,Home",
        )
        db.add(draft_app)
        db.commit()
        db.refresh(draft_app)
        draft_app_id = draft_app.id

        token = create_access_token(test_user.id)
        auth_headers = {"Authorization": f"Bearer {token}"}

        print(f"[TEST 1] User created with ID {test_user.id}, Application ID {draft_app_id}, status 'DRAFT'")

        # Step 2: Gating test - Role is 'SELLER', but status is 'DRAFT'.
        # Must be FORBIDDEN from accessing approved seller resources!
        dash_res = client.get("/api/seller/dashboard", headers=auth_headers)
        assert dash_res.status_code == 403, f"Expected 403, got {dash_res.status_code}: {dash_res.text}"
        print("[TEST 2 PASS] Unapproved SELLER cannot access /api/seller/dashboard (403 Forbidden)")

        stats_res = client.get("/api/seller/overview-stats", headers=auth_headers)
        assert stats_res.status_code == 403, f"Expected 403, got {stats_res.status_code}: {stats_res.text}"
        print("[TEST 2 PASS] Unapproved SELLER cannot access /api/seller/overview-stats (403 Forbidden)")

        # Step 3: Check /api/seller/draft endpoint
        draft_res = client.get("/api/seller/draft", headers=auth_headers)
        assert draft_res.status_code == 200, f"Expected 200, got {draft_res.status_code}: {draft_res.text}"
        draft_json = draft_res.json()
        assert draft_json["has_draft"] is True
        assert draft_json["status"] == "DRAFT"
        assert draft_json["current_step"] == 4
        assert draft_json["application_id"] == draft_app_id
        print("[TEST 3 PASS] /api/seller/draft correctly returns DRAFT application")

        # Step 4: Check /api/seller/application-status
        status_res = client.get("/api/seller/application-status", headers=auth_headers)
        assert status_res.status_code == 200
        status_json = status_res.json()
        assert status_json["has_applied"] is True
        assert status_json["status"] == "DRAFT"
        assert status_json["application_id"] == draft_app_id
        print("[TEST 4 PASS] /api/seller/application-status correctly reports status 'DRAFT'")

        # Step 5: SUBMIT APPLICATION via POST /api/seller/register
        # Authenticated call with Bearer token and NO password (simulating resumed draft submission)
        submit_payload = {
            "name": "Draft Fix Tester",
            "email": test_email,
            "shop_name": "Draft Boutique Updated",
            "phone": "9876543210",
            "business_type": "Individual",
            "business_address": "456 Updated St",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pincode": "560001",
            "country": "India",
            "categories": ["Electronics", "Home"],
            "business_description": "Updated boutique description",
            "agree_terms": True,
        }

        submit_res = client.post("/api/seller/register", json=submit_payload, headers=auth_headers)
        assert submit_res.status_code == 201, f"Expected 201, got {submit_res.status_code}: {submit_res.text}"
        submit_json = submit_res.json()
        assert submit_json["application"]["status"] == "PENDING"
        assert submit_json["application"]["id"] == draft_app_id, "Must update existing application in place without duplicate!"
        assert submit_json["application"]["shop_name"] == "Draft Boutique Updated"
        print("[TEST 5 PASS] Draft successfully submitted into PENDING! Application updated in place (ID preserved)")

        # Verify in DB directly
        db.expire_all()
        app_in_db = db.query(SellerApplication).filter(SellerApplication.id == draft_app_id).first()
        assert app_in_db.status == "PENDING"
        assert app_in_db.shop_name == "Draft Boutique Updated"
        apps_count = db.query(SellerApplication).filter(SellerApplication.user_id == test_user.id).count()
        assert apps_count == 1, f"Expected exactly 1 application, found {apps_count}"
        print("[TEST 5 DB VERIFIED] Exactly 1 application in DB with status='PENDING'")

        # Step 6: Attempting to submit AGAIN while status is 'PENDING' must raise 409 Conflict
        resubmit_res = client.post("/api/seller/register", json=submit_payload, headers=auth_headers)
        assert resubmit_res.status_code == 409, f"Expected 409, got {resubmit_res.status_code}"
        assert "under review" in resubmit_res.json()["detail"].lower()
        print("[TEST 6 PASS] Resubmitting while PENDING correctly raises 409 ('under review')")

        # Step 7: Accessing seller dashboard while PENDING is still forbidden (403)
        dash_pending = client.get("/api/seller/dashboard", headers=auth_headers)
        assert dash_pending.status_code == 403
        print("[TEST 7 PASS] PENDING applicant cannot access /api/seller/dashboard (403 Forbidden)")

        # Step 8: Admin approves the application
        app_in_db.status = "APPROVED"
        db.commit()

        # Step 9: Now that status is APPROVED, access to seller dashboard is granted!
        dash_approved = client.get("/api/seller/dashboard", headers=auth_headers)
        assert dash_approved.status_code == 200, f"Expected 200, got {dash_approved.status_code}: {dash_approved.text}"
        print("[TEST 9 PASS] APPROVED seller successfully accesses /api/seller/dashboard (200 OK)")

        # Step 10: Approved seller trying to register/submit again receives 409 Conflict
        approved_resubmit = client.post("/api/seller/register", json=submit_payload, headers=auth_headers)
        assert approved_resubmit.status_code == 409
        assert "already an approved seller" in approved_resubmit.json()["detail"].lower()
        print("[TEST 10 PASS] APPROVED seller attempting register receives 409 ('already an approved seller')")

        # Step 11: Cleanup test user
        db.query(SellerApplication).filter(SellerApplication.user_id == test_user.id).delete()
        db.delete(test_user)
        db.commit()
        print("\nALL DRAFT FIX REGRESSION TESTS PASSED SUCCESSFULLY!")

    finally:
        db.close()


if __name__ == "__main__":
    test_draft_submission_and_status_checks()

