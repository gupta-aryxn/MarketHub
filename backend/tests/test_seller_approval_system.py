"""Comprehensive test suite for MarketHub Seller Registration & Approval System.
Validates all 13 requirements specified in prompt Section 10.
"""

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import requests

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import SellerApplication, User  # noqa: E402

BASE_URL = "http://127.0.0.1:8000"

def get_db():
    return SessionLocal()

def log(test_name: str, passed: bool, detail: str = ""):
    status_icon = "PASS" if passed else "FAIL"
    print(f"[{status_icon}] {test_name}" + (f" -> {detail}" if detail else ""))
    if not passed:
        sys.exit(1)

def run_tests():
    print("=" * 70)
    print("MarketHub - Seller Registration & Approval System Test Suite")
    print("=" * 70)

    unique_suffix = uuid.uuid4().hex[:6]
    db = get_db()

    # Setup: Ensure Admin User exists
    admin_email = f"admin_test_{unique_suffix}@markethub.com"
    admin_user = User(
        name="Test Admin",
        email=admin_email,
        hashed_password=hash_password("AdminPass123!"),
        role="ADMIN",
    )
    db.add(admin_user)
    db.commit()
    db.refresh(admin_user)
    admin_token = create_access_token(admin_user.id)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # -------------------------------------------------------------------------
    # 1. Invalid and missing fields validation
    # -------------------------------------------------------------------------
    res = requests.post(
        f"{BASE_URL}/api/seller/register",
        json={
            "name": "",
            "email": "invalid_email",
            "password": "short",
            "phone": "123",
            "shop_name": "S",
            "business_address": "bad",
            "city": "",
            "state": "",
            "pincode": "12",
        },
    )
    log("Validation: Missing and short fields rejected", res.status_code == 422)

    # -------------------------------------------------------------------------
    # 2. GSTIN & PAN format validation
    # -------------------------------------------------------------------------
    bad_gstin_res = requests.post(
        f"{BASE_URL}/api/seller/register",
        json={
            "name": "Applicant One",
            "email": f"applicant_bad_gstin_{unique_suffix}@example.com",
            "password": "Password123!",
            "phone": "9876543210",
            "shop_name": "Valid Shop Name",
            "business_type": "Proprietorship",
            "gstin": "INVALID_GSTIN_123",
            "business_address": "123 MG Road",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pincode": "560001",
        },
    )
    log("Validation: Bad GSTIN rejected", bad_gstin_res.status_code == 422, bad_gstin_res.text)

    bad_pan_res = requests.post(
        f"{BASE_URL}/api/seller/register",
        json={
            "name": "Applicant One",
            "email": f"applicant_bad_pan_{unique_suffix}@example.com",
            "password": "Password123!",
            "phone": "9876543210",
            "shop_name": "Valid Shop Name",
            "business_type": "Proprietorship",
            "pan_number": "BADPAN12",
            "business_address": "123 MG Road",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pincode": "560001",
        },
    )
    log("Validation: Bad PAN rejected", bad_pan_res.status_code == 422, bad_pan_res.text)

    # -------------------------------------------------------------------------
    # 3. Valid seller registration and successful submission (all fields)
    # -------------------------------------------------------------------------
    valid_email = f"seller_candidate_{unique_suffix}@example.com"
    valid_payload = {
        "name": "Aarav Patel",
        "email": valid_email,
        "password": "SecurePassword123!",
        "phone": "+919876543210",
        "shop_name": f"Patel Handicrafts {unique_suffix}",
        "business_type": "Partnership",
        "gstin": "29ABCDE1234F1Z5",
        "pan_number": "ABCDE1234F",
        "business_email": f"patel_biz_{unique_suffix}@example.com",
        "business_phone": "+919876543211",
        "business_address": "Plot 45, Industrial Suburb, Peenya",
        "city": "Bengaluru",
        "state": "Karnataka",
        "pincode": "560058",
        "country": "India",
        "pickup_address": "Warehouse Bay 3, Peenya Phase 1",
        "categories": ["Handcrafted & Artisan", "Home & Living"],
        "business_description": "Hand-carved rosewood artifacts and artisanal pottery.",
        "agree_terms": True,
    }

    reg_res = requests.post(f"{BASE_URL}/api/seller/register", json=valid_payload)
    log(
        "Registration: Valid seller application accepted",
        reg_res.status_code == 201,
        f"HTTP {reg_res.status_code}",
    )
    reg_data = reg_res.json()
    applicant_token = reg_data["access_token"]
    app_id = reg_data["application"]["id"]
    applicant_user_id = reg_data["user"]["id"]
    log("Registration: Status is PENDING", reg_data["application"]["status"] == "PENDING")

    # Verify extended fields persisted in PostgreSQL database
    app_db = db.query(SellerApplication).filter(SellerApplication.id == app_id).first()
    log(
        "Database: All extended application fields persisted",
        app_db is not None
        and app_db.gstin == "29ABCDE1234F1Z5"
        and app_db.pan_number == "ABCDE1234F"
        and app_db.business_type == "Partnership"
        and app_db.pincode == "560058"
        and "Handcrafted & Artisan" in (app_db.categories or []),
    )

    # -------------------------------------------------------------------------
    # 4. Duplicate application attempts while PENDING are blocked
    # -------------------------------------------------------------------------
    dup_res = requests.post(f"{BASE_URL}/api/seller/register", json=valid_payload)
    log(
        "Security: Duplicate application blocked while PENDING",
        dup_res.status_code == 409,
        dup_res.json().get("detail", ""),
    )

    # -------------------------------------------------------------------------
    # 5. Pending applicants cannot access protected Seller features
    # -------------------------------------------------------------------------
    seller_dash_res = requests.get(
        f"{BASE_URL}/api/seller/dashboard",
        headers={"Authorization": f"Bearer {applicant_token}"},
    )
    log(
        "RBAC: Pending applicant blocked from Seller Dashboard (403)",
        seller_dash_res.status_code == 403,
        seller_dash_res.json().get("detail", ""),
    )

    # -------------------------------------------------------------------------
    # 6. Unauthorized users cannot approve or reject applications
    # -------------------------------------------------------------------------
    unauth_review = requests.patch(
        f"{BASE_URL}/api/admin/seller-applications/{app_id}",
        json={"status": "APPROVED"},
    )
    log(
        "RBAC: Unauthenticated admin action rejected (401)",
        unauth_review.status_code == 401,
    )

    buyer_review = requests.patch(
        f"{BASE_URL}/api/admin/seller-applications/{app_id}",
        headers={"Authorization": f"Bearer {applicant_token}"},
        json={"status": "APPROVED"},
    )
    log(
        "RBAC: Non-admin buyer cannot review applications (403)",
        buyer_review.status_code == 403,
    )

    # -------------------------------------------------------------------------
    # 7. Admin rejection without a reason must fail
    # -------------------------------------------------------------------------
    empty_reject_res = requests.patch(
        f"{BASE_URL}/api/admin/seller-applications/{app_id}",
        headers=admin_headers,
        json={"status": "REJECTED", "rejection_reason": ""},
    )
    log(
        "Validation: Rejection without a reason fails (422)",
        empty_reject_res.status_code == 422,
        empty_reject_res.text,
    )

    # -------------------------------------------------------------------------
    # 8. Rejection Workflow: Reason, 30-day date, and notification
    # -------------------------------------------------------------------------
    rejection_reason = "Physical verification failed: warehouse location is in a restricted residential zone."
    reject_res = requests.patch(
        f"{BASE_URL}/api/admin/seller-applications/{app_id}",
        headers=admin_headers,
        json={"status": "REJECTED", "rejection_reason": rejection_reason},
    )
    log("Workflow: Rejection with reason succeeds", reject_res.status_code == 200)

    db.refresh(app_db)
    log("Workflow: Rejection status is REJECTED", app_db.status == "REJECTED")
    log("Workflow: Rejection reason stored accurately", app_db.rejection_reason == rejection_reason)
    log(
        "Workflow: 30-day reapplication eligibility date calculated",
        app_db.reapplication_eligible_at is not None
        and (app_db.reapplication_eligible_at - app_db.reviewed_at).days == 30,
        f"Eligible at: {app_db.reapplication_eligible_at}",
    )
    log(
        "Notification: Delivery status tracked",
        app_db.notification_status in ["SENT", "FAILED", "PENDING", "SKIPPED"],
        f"Status: {app_db.notification_status}",
    )

    # -------------------------------------------------------------------------
    # 9. Reapplication is blocked before 30 days
    # -------------------------------------------------------------------------
    reapply_blocked = requests.post(f"{BASE_URL}/api/seller/register", json=valid_payload)
    log(
        "Policy: Reapplication blocked before 30 days (403)",
        reapply_blocked.status_code == 403,
        reapply_blocked.json().get("detail", ""),
    )

    # -------------------------------------------------------------------------
    # 10. Reapplication succeeds after waiting period (30 days)
    # -------------------------------------------------------------------------
    # Simulate passage of 31 days in database
    past_reviewed_at = datetime.now(timezone.utc) - timedelta(days=32)
    past_eligible_at = past_reviewed_at + timedelta(days=30)
    app_db.reviewed_at = past_reviewed_at
    app_db.reapplication_eligible_at = past_eligible_at
    db.commit()

    reapply_payload = dict(valid_payload)
    reapply_payload["shop_name"] = f"Patel Artisans Updated {unique_suffix}"
    reapply_payload["business_address"] = "Plot 99, Commercial Zone, Peenya"
    reapply_res = requests.post(f"{BASE_URL}/api/seller/register", json=reapply_payload)
    log(
        "Policy: Reapplication succeeds after 30 days (201)",
        reapply_res.status_code == 201,
        reapply_res.text if reapply_res.status_code != 201 else "Created",
    )
    reapply_data = reapply_res.json()
    new_app_id = reapply_data["application"]["id"]

    # Verify previous applications remain available for Admin auditing
    all_apps = db.query(SellerApplication).filter(SellerApplication.user_id == applicant_user_id).all()
    log(
        "Auditing: Previous applications preserved in PostgreSQL",
        len(all_apps) >= 2,
        f"Found {len(all_apps)} applications for user #{applicant_user_id}",
    )

    # -------------------------------------------------------------------------
    # 11. Admin Approval Workflow: Role updated to SELLER & notification
    # -------------------------------------------------------------------------
    approve_res = requests.patch(
        f"{BASE_URL}/api/admin/seller-applications/{new_app_id}",
        headers=admin_headers,
        json={"status": "APPROVED"},
    )
    log("Workflow: Admin approval succeeds", approve_res.status_code == 200)

    applicant_user = db.query(User).filter(User.id == applicant_user_id).first()
    log("Workflow: Applicant role promoted to SELLER", applicant_user.role == "SELLER")

    # Seller can now access protected Seller Dashboard
    approved_seller_token = create_access_token(applicant_user_id)
    dash_res_approved = requests.get(
        f"{BASE_URL}/api/seller/dashboard",
        headers={"Authorization": f"Bearer {approved_seller_token}"},
    )
    log(
        "RBAC: Approved seller can access Seller Dashboard (200)",
        dash_res_approved.status_code == 200,
        dash_res_approved.json().get("message", ""),
    )

    # -------------------------------------------------------------------------
    # 12. Notification Retry Endpoint
    # -------------------------------------------------------------------------
    retry_notif_res = requests.post(
        f"{BASE_URL}/api/admin/seller-applications/{new_app_id}/notify",
        headers=admin_headers,
    )
    log(
        "Notifications: Admin retry notification endpoint works (200)",
        retry_notif_res.status_code == 200,
        f"Response: {retry_notif_res.json()}",
    )

    unauth_retry = requests.post(
        f"{BASE_URL}/api/admin/seller-applications/{new_app_id}/notify",
    )
    log(
        "Security: Unauthenticated notification retry rejected (401)",
        unauth_retry.status_code == 401,
    )

    # -------------------------------------------------------------------------
    # 13. Admin Seller Applications List returns all extended fields
    # -------------------------------------------------------------------------
    admin_list_res = requests.get(
        f"{BASE_URL}/api/admin/seller-applications?status=ALL",
        headers=admin_headers,
    )
    log("Admin: Applications list returns 200", admin_list_res.status_code == 200)
    apps_list = admin_list_res.json().get("applications", [])
    found_app = next((a for a in apps_list if a["id"] == app_id), None)
    log(
        "Admin: Application record has GSTIN, address, and reapplication date",
        found_app is not None
        and found_app.get("gstin") == "29ABCDE1234F1Z5"
        and found_app.get("reapplication_eligible_at") is not None
        and found_app.get("city") == "Bengaluru",
        f"GSTIN: {found_app.get('gstin') if found_app else 'N/A'}",
    )

    # -------------------------------------------------------------------------
    # 14. Existing Buyer signup & login remains intact
    # -------------------------------------------------------------------------
    buyer_email = f"regular_buyer_{unique_suffix}@example.com"
    buyer_res = requests.post(
        f"{BASE_URL}/api/auth/signup",
        json={"name": "Regular Buyer", "email": buyer_email, "password": "Password123!"},
    )
    log("Auth: Regular buyer signup intact (200/201)", buyer_res.status_code in [200, 201])

    buyer_login_res = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": buyer_email, "password": "Password123!"},
    )
    log("Auth: Regular buyer login intact (200)", buyer_login_res.status_code == 200)

    print("=" * 70)
    print("ALL 14 TEST CASES PASSED SUCCESSFULLY!")
    print("=" * 70)

if __name__ == "__main__":
    run_tests()
