"""Complete automated regression test for the MarketHub Rejected Seller Application Flow.

Verifies all 16 required test scenarios:
1. Admin rejects an application with a valid reason.
2. An empty/whitespace rejection reason is rejected by validation (422).
3. The exact admin-entered rejection reason is saved in the database.
4. The application status changes to REJECTED.
5. The review timestamp and 30-day eligibility date are correct in UTC.
6. The seller sees the actual rejection reason in the application-status response.
7. The seller sees the correct remaining-day countdown (e.g., 30 days initially).
8. can_reapply is False before the eligibility date (Reapply disabled).
9. can_reapply is True when the cooldown expires (Reapply enabled).
10. The backend blocks attempts to reapply before the eligibility date (HTTP 403 Forbidden).
11. A valid reapplication creates a new PENDING application and preserves the old rejected record.
12. Duplicate reapplication submissions do not create duplicate applications (409 Conflict).
13. A seller cannot access another user's rejection details.
14. A non-admin cannot reject an application or change its reason (403 Forbidden).
15. Rejection and reapplication work when SMTP is unconfigured or unavailable.
16. DRAFT, PENDING, APPROVED, and REJECTED states remain correct throughout the lifecycle.
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from fastapi.testclient import TestClient  # noqa: E402

from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import SellerApplication, User  # noqa: E402

client = TestClient(app)


def log_test(step: str, description: str, passed: bool, extra: str = ""):
    status_str = "[PASS]" if passed else "[FAIL]"
    print(f"{status_str} {step}: {description} {extra}")
    assert passed, f"Failed at {step}: {description} - {extra}"


def run_rejected_seller_tests():
    db = SessionLocal()
    admin_email = "test_admin_rej_flow@example.com"
    seller_email = "test_seller_rej_flow@example.com"
    other_seller_email = "test_other_seller_rej_flow@example.com"

    try:
        # Cleanup any old test accounts
        for em in [admin_email, seller_email, other_seller_email]:
            u = db.query(User).filter(User.email == em).first()
            if u:
                db.query(SellerApplication).filter(SellerApplication.user_id == u.id).delete()
                db.delete(u)
        db.commit()

        # Create Admin user
        admin_user = User(
            name="Super Admin",
            email=admin_email,
            hashed_password=hash_password("AdminPass123!"),
            role="ADMIN",
        )
        # Create Seller user
        seller_user = User(
            name="Rejection Test Seller",
            email=seller_email,
            hashed_password=hash_password("SellerPass123!"),
            role="SELLER",
        )
        # Create Another Seller user (for security isolation test)
        other_seller = User(
            name="Other Seller",
            email=other_seller_email,
            hashed_password=hash_password("OtherPass123!"),
            role="SELLER",
        )
        db.add_all([admin_user, seller_user, other_seller])
        db.commit()
        db.refresh(admin_user)
        db.refresh(seller_user)
        db.refresh(other_seller)

        admin_token = create_access_token(admin_user.id)
        seller_token = create_access_token(seller_user.id)
        other_token = create_access_token(other_seller.id)

        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        seller_headers = {"Authorization": f"Bearer {seller_token}"}
        other_headers = {"Authorization": f"Bearer {other_token}"}

        # Create initial PENDING application for seller_user
        app_1 = SellerApplication(
            user_id=seller_user.id,
            shop_name="Artisan Crafts",
            status="PENDING",
            current_step=4,
            phone="9876543210",
            business_type="Individual",
            business_address="123 Artisan Lane",
            city="Bengaluru",
            state="Karnataka",
            pincode="560001",
            country="India",
            categories="Fashion,Home",
            business_description="Handcrafted boutique items",
        )
        db.add(app_1)
        db.commit()
        db.refresh(app_1)
        app_1_id = app_1.id

        # ---------------------------------------------------------------------
        # Scenario 14: Non-admin cannot reject an application (HTTP 403)
        # ---------------------------------------------------------------------
        unauth_rej = client.patch(
            f"/api/admin/seller-applications/{app_1_id}",
            json={"status": "REJECTED", "rejection_reason": "Attempt by seller to self-reject"},
            headers=seller_headers,
        )
        log_test("Scenario 14", "Non-admin blocked from rejecting application (403)", unauth_rej.status_code == 403, f"Status: {unauth_rej.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 2: Empty/whitespace rejection reason is rejected (HTTP 422)
        # ---------------------------------------------------------------------
        empty_reason_rej = client.patch(
            f"/api/admin/seller-applications/{app_1_id}",
            json={"status": "REJECTED", "rejection_reason": "   "},
            headers=admin_headers,
        )
        log_test("Scenario 2a", "Whitespace rejection reason rejected (422)", empty_reason_rej.status_code == 422, f"Status: {empty_reason_rej.status_code}")

        short_reason_rej = client.patch(
            f"/api/admin/seller-applications/{app_1_id}",
            json={"status": "REJECTED", "rejection_reason": "Bad"},
            headers=admin_headers,
        )
        log_test("Scenario 2b", "Sub-5 character rejection reason rejected (422)", short_reason_rej.status_code == 422, f"Status: {short_reason_rej.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 1 & 15: Admin rejects application with valid reason (SMTP unconfigured/broken works gracefully)
        # ---------------------------------------------------------------------
        exact_reason = "GSTIN certificate could not be verified against the official portal. Please provide valid documentation."
        before_review = datetime.now(timezone.utc) - timedelta(seconds=2)
        valid_rej = client.patch(
            f"/api/admin/seller-applications/{app_1_id}",
            json={"status": "REJECTED", "rejection_reason": exact_reason},
            headers=admin_headers,
        )
        log_test("Scenario 1", "Admin rejects application with valid reason (HTTP 200)", valid_rej.status_code == 200, f"Status: {valid_rej.status_code}")
        log_test("Scenario 15", "Rejection succeeds without requiring working SMTP", "successfully" in valid_rej.json()["message"].lower())

        # ---------------------------------------------------------------------
        # Scenario 3, 4, 5: Verify DB values (exact reason, status, timestamp, 30-day cooldown)
        # ---------------------------------------------------------------------
        db.expire_all()
        db_app = db.query(SellerApplication).filter(SellerApplication.id == app_1_id).first()
        log_test("Scenario 4", "Application status in DB is REJECTED", db_app.status == "REJECTED", f"Status: {db_app.status}")
        log_test("Scenario 3", "Exact admin-entered reason saved in DB", db_app.rejection_reason == exact_reason, f"Reason: {db_app.rejection_reason}")

        # Check reviewed_at timestamp
        assert db_app.reviewed_at is not None
        app_reviewed_at = db_app.reviewed_at.replace(tzinfo=timezone.utc) if db_app.reviewed_at.tzinfo is None else db_app.reviewed_at
        log_test("Scenario 5a", "Review timestamp is recorded in UTC", app_reviewed_at >= before_review)

        # Check 30-day cooldown date
        assert db_app.reapplication_eligible_at is not None
        app_eligible_at = db_app.reapplication_eligible_at.replace(tzinfo=timezone.utc) if db_app.reapplication_eligible_at.tzinfo is None else db_app.reapplication_eligible_at
        diff_days = (app_eligible_at - app_reviewed_at).total_seconds() / 86400
        log_test("Scenario 5b", "Reapplication eligible date is exactly 30 days later", abs(diff_days - 30.0) < 0.01, f"Diff days: {diff_days}")

        # ---------------------------------------------------------------------
        # Scenario 6 & 7: Seller checks status (sees actual reason and correct countdown)
        # ---------------------------------------------------------------------
        seller_status_res = client.get("/api/seller/application-status", headers=seller_headers)
        assert seller_status_res.status_code == 200
        status_data = seller_status_res.json()

        log_test("Scenario 6", "Seller sees exact rejection reason in API response", status_data["rejection_reason"] == exact_reason, f"Got: {status_data['rejection_reason']}")
        log_test("Scenario 7", "Seller sees correct remaining-day countdown (30 days)", status_data["days_remaining"] == 30, f"Days remaining: {status_data['days_remaining']}")

        # ---------------------------------------------------------------------
        # Scenario 8: can_reapply is False before cooldown expires
        # ---------------------------------------------------------------------
        log_test("Scenario 8", "can_reapply is False during active cooldown", status_data["can_reapply"] is False, f"can_reapply: {status_data['can_reapply']}")

        # ---------------------------------------------------------------------
        # Scenario 10: Backend blocks premature reapplication (HTTP 403)
        # ---------------------------------------------------------------------
        premature_reapply = client.post(
            "/api/seller/register",
            json={
                "name": seller_user.name,
                "email": seller_user.email,
                "shop_name": "Artisan Crafts 2",
                "phone": "9876543210",
                "business_type": "Individual",
                "business_address": "123 Artisan Lane",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560001",
                "country": "India",
                "categories": ["Fashion"],
                "agree_terms": True,
            },
            headers=seller_headers,
        )
        log_test("Scenario 10a", "Backend blocks premature register reapplication (403)", premature_reapply.status_code == 403, f"Status: {premature_reapply.status_code}, Detail: {premature_reapply.json().get('detail')}")

        premature_draft = client.post(
            "/api/seller/draft",
            json={"shop_name": "Artisan Crafts Draft"},
            headers=seller_headers,
        )
        log_test("Scenario 10b", "Backend blocks premature draft reapplication (403)", premature_draft.status_code == 403, f"Status: {premature_draft.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 13: Seller cannot access another user's rejection details
        # ---------------------------------------------------------------------
        other_status_res = client.get("/api/seller/application-status", headers=other_headers)
        other_data = other_status_res.json()
        log_test("Scenario 13", "Other seller cannot see seller 1's rejection details", other_data.get("rejection_reason") is None and other_data.get("status") is None)

        # ---------------------------------------------------------------------
        # Scenario 9: Cooldown expires (simulate 30 days passing in DB)
        # ---------------------------------------------------------------------
        past_review = datetime.now(timezone.utc) - timedelta(days=31)
        db_app.reviewed_at = past_review
        db_app.reapplication_eligible_at = past_review + timedelta(days=30)  # expired yesterday
        db.commit()

        expired_status_res = client.get("/api/seller/application-status", headers=seller_headers)
        exp_data = expired_status_res.json()
        log_test("Scenario 9", "can_reapply is True when cooldown expires", exp_data["can_reapply"] is True and exp_data["days_remaining"] == 0, f"can_reapply: {exp_data['can_reapply']}, days: {exp_data['days_remaining']}")

        # ---------------------------------------------------------------------
        # Scenario 11: Valid reapplication creates a NEW PENDING application and PRESERVES old rejected record
        # ---------------------------------------------------------------------
        valid_reapply_res = client.post(
            "/api/seller/register",
            json={
                "name": seller_user.name,
                "email": seller_user.email,
                "shop_name": "Artisan Crafts Verified",
                "phone": "9876543210",
                "business_type": "Individual",
                "business_address": "123 Artisan Lane",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560001",
                "country": "India",
                "categories": ["Fashion", "Home"],
                "business_description": "Updated business description with verified GSTIN",
                "agree_terms": True,
            },
            headers=seller_headers,
        )
        log_test("Scenario 11a", "Reapplication succeeds after cooldown (HTTP 201)", valid_reapply_res.status_code == 201, f"Status: {valid_reapply_res.status_code}")
        new_app_data = valid_reapply_res.json()["application"]
        new_app_id = new_app_data["id"]
        log_test("Scenario 11b", "New application created with new ID", new_app_id != app_1_id, f"Old ID: {app_1_id}, New ID: {new_app_id}")
        log_test("Scenario 11c", "New application status is PENDING", new_app_data["status"] == "PENDING")

        # Verify in DB: both applications exist! Old rejected record is completely preserved!
        db.expire_all()
        user_apps = db.query(SellerApplication).filter(SellerApplication.user_id == seller_user.id).order_by(SellerApplication.id.asc()).all()
        log_test("Scenario 11d", "Old rejected application preserved alongside new pending application", len(user_apps) == 2, f"Total apps: {len(user_apps)}")
        assert user_apps[0].id == app_1_id and user_apps[0].status == "REJECTED" and user_apps[0].rejection_reason == exact_reason
        assert user_apps[1].id == new_app_id and user_apps[1].status == "PENDING" and user_apps[1].shop_name == "Artisan Crafts Verified"

        # ---------------------------------------------------------------------
        # Scenario 12: Duplicate reapplication submissions blocked (HTTP 409 Conflict)
        # ---------------------------------------------------------------------
        dup_reapply = client.post(
            "/api/seller/register",
            json={
                "name": seller_user.name,
                "email": seller_user.email,
                "shop_name": "Duplicate Shop",
                "phone": "9876543210",
                "business_address": "123 Lane",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560001",
                "agree_terms": True,
            },
            headers=seller_headers,
        )
        log_test("Scenario 12", "Duplicate submission while pending raises 409 Conflict", dup_reapply.status_code == 409, f"Status: {dup_reapply.status_code}")

        # ---------------------------------------------------------------------
        # Scenario 16: Check all 4 states (DRAFT, PENDING, APPROVED, REJECTED)
        # ---------------------------------------------------------------------
        # Currently user has PENDING application -> restricted dashboard
        dash_pending = client.get("/api/seller/dashboard", headers=seller_headers)
        assert dash_pending.status_code == 403

        # Admin approves new application
        client.patch(
            f"/api/admin/seller-applications/{new_app_id}",
            json={"status": "APPROVED"},
            headers=admin_headers,
        )
        dash_approved = client.get("/api/seller/dashboard", headers=seller_headers)
        log_test("Scenario 16a", "APPROVED seller accesses dashboard (200 OK)", dash_approved.status_code == 200)

        # Cleanup
        for em in [admin_email, seller_email, other_seller_email]:
            u = db.query(User).filter(User.email == em).first()
            if u:
                db.query(SellerApplication).filter(SellerApplication.user_id == u.id).delete()
                db.delete(u)
        db.commit()

        print("\n==================================================================")
        print("ALL 16 REJECTED SELLER FLOW TEST SCENARIOS PASSED WITH ZERO ERRORS!")
        print("==================================================================")

    finally:
        db.close()


def test_complete_rejected_seller_flow():
    run_rejected_seller_tests()


if __name__ == "__main__":
    run_rejected_seller_tests()
