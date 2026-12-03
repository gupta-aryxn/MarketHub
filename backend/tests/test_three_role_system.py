"""MarketHub 3-Role System Comprehensive Verification Suite.

Tests:
1. Database Role Constraints: Only BUYER, SELLER, ADMIN exist; 0 SELLER_APPLICANT.
2. Login Matrix:
   - Member entry point accepts BUYER, ADMIN, and APPROVED SELLER accounts.
   - Seller entry point accepts ADMIN and all recognized SELLER application states.
   - Restricted or unrelated accounts are rejected at the wrong entry point.
3. Seller Registration & Draft:
   - Save draft creates role="SELLER" with status="DRAFT".
   - GET /api/seller/draft returns restored data.
   - Submit application updates status="PENDING", role remains "SELLER".
4. Security & Seller API Permissions:
   - DRAFT, PENDING, REJECTED sellers are blocked from seller APIs (403).
   - APPROVED sellers can access seller APIs (200).
5. Admin Approval & Rejection Flow:
   - Approval sets status="APPROVED".
   - Rejection sets status="REJECTED".
   - Honest notification status reporting.
"""

import os
import sys
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)
from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app, limiter  # noqa: E402
from app.models import SellerApplication, User  # noqa: E402

client = TestClient(app)

def log(test_name: str, passed: bool, details: str = ""):
    status_str = "PASS" if passed else "FAIL"
    print(f"[{status_str}] {test_name}: {details}")
    assert passed, f"Test failed: {test_name} - {details}"

def test_1_database_role_invariants():
    """Verify that only BUYER, SELLER, ADMIN exist in database."""
    db = SessionLocal()
    try:
        roles = dict(db.execute(text("SELECT role, count(*) FROM users GROUP BY role")).fetchall())
        log("1a. Valid roles present", set(roles.keys()).issubset({"BUYER", "SELLER", "ADMIN"}), f"Roles: {roles}")
        count_applicant = db.execute(text("SELECT count(*) FROM users WHERE role = 'SELLER_APPLICANT'")).scalar()
        log("1b. Zero SELLER_APPLICANT accounts", count_applicant == 0, f"Found: {count_applicant}")
    finally:
        db.close()

def test_2_login_matrix():
    """Verify complete role-based login matrix across both entry points."""
    db = SessionLocal()
    try:
        unique = uuid.uuid4().hex[:6]
        pw = "TestPassword123!"
        hashed = hash_password(pw)

        # Create test users for every role and application state.
        buyer = User(name=f"Buyer_{unique}", email=f"buyer_{unique}@example.com", hashed_password=hashed, role="BUYER")
        seller_draft = User(name=f"SellerDraft_{unique}", email=f"seller_draft_{unique}@example.com", hashed_password=hashed, role="SELLER")
        seller_pending = User(name=f"SellerPending_{unique}", email=f"seller_pending_{unique}@example.com", hashed_password=hashed, role="SELLER")
        seller_approved = User(name=f"SellerApproved_{unique}", email=f"seller_approved_{unique}@example.com", hashed_password=hashed, role="SELLER")
        seller_rejected = User(name=f"SellerRejected_{unique}", email=f"seller_rejected_{unique}@example.com", hashed_password=hashed, role="SELLER")
        admin = User(name=f"Admin_{unique}", email=f"admin_{unique}@example.com", hashed_password=hashed, role="ADMIN")

        db.add_all([buyer, seller_draft, seller_pending, seller_approved, seller_rejected, admin])
        db.commit()
        for u in [buyer, seller_draft, seller_pending, seller_approved, seller_rejected, admin]:
            db.refresh(u)

        # Add corresponding applications
        app_draft = SellerApplication(user_id=seller_draft.id, shop_name=f"Shop Draft {unique}", status="DRAFT", current_step=2)
        app_pending = SellerApplication(user_id=seller_pending.id, shop_name=f"Shop Pending {unique}", status="PENDING", current_step=4)
        app_approved = SellerApplication(user_id=seller_approved.id, shop_name=f"Shop Approved {unique}", status="APPROVED", current_step=4)
        app_rejected = SellerApplication(user_id=seller_rejected.id, shop_name=f"Shop Rejected {unique}", status="REJECTED", current_step=4)
        db.add_all([app_draft, app_pending, app_approved, app_rejected])
        db.commit()

        login_cases = (
            (buyer, "BUYER", None, "home", True),
            (admin, "ADMIN", None, "home", True),
            (seller_draft, "SELLER", "DRAFT", "home", False),
            (seller_pending, "SELLER", "PENDING", "home", False),
            (seller_rejected, "SELLER", "REJECTED", "home", False),
            (seller_approved, "SELLER", "APPROVED", "home", True),
            (buyer, "BUYER", None, "seller", False),
            (admin, "ADMIN", None, "seller", True),
            (seller_approved, "SELLER", "APPROVED", "seller", True),
            (seller_draft, "SELLER", "DRAFT", "seller", True),
            (seller_pending, "SELLER", "PENDING", "seller", True),
            (seller_rejected, "SELLER", "REJECTED", "seller", True),
        )
        for user, expected_role, expected_application_status, context, allowed in login_cases:
            if hasattr(limiter, "_storage") and hasattr(limiter._storage, "reset"):
                limiter._storage.reset()
            res = client.post(f"/api/auth/login?context={context}", json={
                "email": user.email,
                "password": pw,
                "context": context,
            })
            response_user = res.json().get("user", {})
            valid_response = (
                res.status_code == 200
                and bool(res.json().get("access_token"))
                and response_user.get("role") == expected_role
                and response_user.get("seller_application_status") == expected_application_status
            )
            rejected_response = (
                res.status_code == 403
                and not res.json().get("access_token")
                and res.json().get("detail") == "You are not allowed to log in here."
            )
            log(
                f"2. {context} login {'accepts' if allowed else 'rejects'} "
                f"{expected_role} / {expected_application_status or 'no application'}",
                valid_response if allowed else rejected_response,
                f"Status: {res.status_code}, Role: {response_user.get('role')}, "
                f"Application: {response_user.get('seller_application_status')}",
            )

    finally:
        db.close()

def test_3_seller_registration_and_draft_flow():
    """Verify registration assigns SELLER role, keeps DRAFT status, and restores data."""
    unique = uuid.uuid4().hex[:6]
    draft_email = f"draft_user_{unique}@example.com"
    pw = "SecureDraftPass123!"

    # Step 1: Save draft as guest
    res = client.post("/api/seller/draft", json={
        "name": f"Draft Merchant {unique}",
        "email": draft_email,
        "password": pw,
        "phone": "+919876543210",
        "current_step": 1,
    })
    log("3a. Save draft succeeds", res.status_code == 200, f"Status: {res.status_code}")
    data = res.json()
    token = data["access_token"]
    user_info = data["user"]
    log("3b. Assigned role is SELLER", user_info.get("role") == "SELLER", f"Role: {user_info.get('role')}")
    log("3c. Application status is DRAFT", data.get("status") == "DRAFT", f"Status: {data.get('status')}")

    headers = {"Authorization": f"Bearer {token}"}

    # Step 2: Update draft with business details and categories
    res = client.post("/api/seller/draft", json={
        "shop_name": f"Crafts by {unique}",
        "business_type": "Proprietorship",
        "categories": ["Handmade", "Textiles"],
        "city": "Bengaluru",
        "state": "Karnataka",
        "pincode": "560001",
        "current_step": 3,
    }, headers=headers)
    log("3d. Update draft progress to Step 3", res.status_code == 200 and res.json()["current_step"] == 3, f"Step: {res.json().get('current_step')}")

    # Step 3: GET draft retrieves saved data
    res = client.get("/api/seller/draft", headers=headers)
    log("3e. GET /api/seller/draft retrieves data", res.status_code == 200, f"Status: {res.status_code}")
    draft_data = res.json()
    log("3f. Restored shop_name and categories", draft_data["data"]["shop_name"] == f"Crafts by {unique}" and "Handmade" in draft_data["data"]["categories"], f"Shop: {draft_data['data']['shop_name']}, Cats: {draft_data['data']['categories']}")

    # Step 4: Submit application (transitions to PENDING, role remains SELLER)
    res = client.post("/api/seller/apply", json={
        "shop_name": f"Crafts by {unique}",
        "phone": "+919876543210",
        "business_type": "Proprietorship",
        "categories": ["Handmade", "Textiles"],
        "city": "Bengaluru",
        "state": "Karnataka",
        "pincode": "560001",
        "business_description": "Finest artisan textiles.",
    }, headers=headers)
    log("3g. Submit application succeeds", res.status_code in (200, 201), f"Status: {res.status_code}")

    # Check status endpoint
    res = client.get("/api/seller/application-status", headers=headers)
    log("3h. Application status is PENDING", res.status_code == 200 and res.json()["status"] == "PENDING", f"Status: {res.json().get('status')}")

    # Check profile /api/auth/me
    res = client.get("/api/auth/me", headers=headers)
    log("3i. User role remains SELLER", res.status_code == 200 and res.json()["role"] == "SELLER", f"Role: {res.json().get('role')}")

def test_4_seller_api_permission_guards():
    """Verify that unapproved SELLERs are blocked from seller APIs, and approved SELLERs are allowed."""
    db = SessionLocal()
    try:
        unique = uuid.uuid4().hex[:6]
        pw = "TestSecure123!"
        hashed = hash_password(pw)

        # Unapproved seller
        unapproved = User(name=f"PendingSeller_{unique}", email=f"pending_{unique}@example.com", hashed_password=hashed, role="SELLER")
        # Approved seller
        approved = User(name=f"ApprovedSeller_{unique}", email=f"approved_{unique}@example.com", hashed_password=hashed, role="SELLER")

        db.add_all([unapproved, approved])
        db.commit()
        db.refresh(unapproved)
        db.refresh(approved)

        app_unapproved = SellerApplication(user_id=unapproved.id, shop_name=f"Pending Shop {unique}", status="PENDING")
        app_approved = SellerApplication(user_id=approved.id, shop_name=f"Approved Shop {unique}", status="APPROVED")
        db.add_all([app_unapproved, app_approved])
        db.commit()

        unapproved_token = create_access_token(unapproved.id)
        approved_token = create_access_token(approved.id)

        unapproved_headers = {"Authorization": f"Bearer {unapproved_token}"}
        approved_headers = {"Authorization": f"Bearer {approved_token}"}

        # Check endpoints for unapproved seller -> MUST BE 403 Forbidden
        endpoints = [
            ("GET", "/api/seller/overview-stats"),
            ("GET", "/api/seller/products"),
            ("GET", "/api/seller/inventory"),
            ("GET", "/api/seller/orders"),
            ("GET", "/api/seller/profile"),
        ]

        for method, ep in endpoints:
            if method == "GET":
                res = client.get(ep, headers=unapproved_headers)
            log(f"4a. Unapproved blocked on {ep}", res.status_code == 403, f"Status: {res.status_code}, Detail: {res.json().get('detail')}")

        # Check endpoints for approved seller -> MUST BE 200 OK
        res = client.get("/api/seller/overview-stats", headers=approved_headers)
        log("4b. Approved seller allowed on /api/seller/overview-stats", res.status_code == 200, f"Status: {res.status_code}")

        res = client.get("/api/seller/products", headers=approved_headers)
        log("4c. Approved seller allowed on /api/seller/products", res.status_code == 200, f"Status: {res.status_code}")

    finally:
        db.close()

def test_5_admin_approval_and_rejection_workflow():
    """Verify admin review flow: status changes to APPROVED/REJECTED, role stays SELLER, honest email result."""
    db = SessionLocal()
    try:
        unique = uuid.uuid4().hex[:6]
        pw = "TestSecure123!"
        hashed = hash_password(pw)

        admin = db.query(User).filter(User.role == "ADMIN").first()
        if not admin:
            admin = User(name="Admin", email=f"admin_{unique}@test.com", hashed_password=hashed, role="ADMIN")
            db.add(admin)
            db.commit()
            db.refresh(admin)

        admin_token = create_access_token(admin.id)
        admin_headers = {"Authorization": f"Bearer {admin_token}"}

        # Create two applicants
        user_to_approve = User(name=f"ApproveMe_{unique}", email=f"approve_{unique}@example.com", hashed_password=hashed, role="SELLER")
        user_to_reject = User(name=f"RejectMe_{unique}", email=f"reject_{unique}@example.com", hashed_password=hashed, role="SELLER")
        db.add_all([user_to_approve, user_to_reject])
        db.commit()
        db.refresh(user_to_approve)
        db.refresh(user_to_reject)

        app_to_approve = SellerApplication(user_id=user_to_approve.id, shop_name=f"Shop Approve {unique}", status="PENDING")
        app_to_reject = SellerApplication(user_id=user_to_reject.id, shop_name=f"Shop Reject {unique}", status="PENDING")
        db.add_all([app_to_approve, app_to_reject])
        db.commit()
        db.refresh(app_to_approve)
        db.refresh(app_to_reject)

        # 1. Admin Approves Application
        res = client.patch(f"/api/admin/seller-applications/{app_to_approve.id}", json={
            "status": "APPROVED",
        }, headers=admin_headers)
        log("5a. Admin approval succeeds", res.status_code == 200, f"Status: {res.status_code}")
        body = res.json()
        log("5b. Application status is APPROVED", body["application"]["status"] == "APPROVED", f"Status: {body['application']['status']}")
        log("5c. Honest notification reporting", "notification" in body, f"Notification: {body.get('notification')}")

        # Verify user role is SELLER
        db.refresh(user_to_approve)
        log("5d. Approved user role is SELLER", user_to_approve.role == "SELLER", f"Role: {user_to_approve.role}")

        # Approved user can now access seller dashboard APIs
        token_approve = create_access_token(user_to_approve.id)
        res = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {token_approve}"})
        log("5e. Newly approved seller has immediate API access", res.status_code == 200, f"Status: {res.status_code}")

        # 2. Admin Rejects Application
        res = client.patch(f"/api/admin/seller-applications/{app_to_reject.id}", json={
            "status": "REJECTED",
            "rejection_reason": "Incomplete business tax documentation provided.",
        }, headers=admin_headers)
        log("5f. Admin rejection succeeds", res.status_code == 200, f"Status: {res.status_code}")
        body = res.json()
        log("5g. Application status is REJECTED", body["application"]["status"] == "REJECTED", f"Status: {body['application']['status']}")

        # Verify user role remains SELLER
        db.refresh(user_to_reject)
        log("5h. Rejected user role remains SELLER", user_to_reject.role == "SELLER", f"Role: {user_to_reject.role}")

        # Rejected user is blocked from seller dashboard APIs
        token_reject = create_access_token(user_to_reject.id)
        res = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {token_reject}"})
        log("5i. Rejected seller blocked from seller APIs", res.status_code == 403, f"Status: {res.status_code}")

    finally:
        db.close()

if __name__ == "__main__":
    print("\n=======================================================")
    print("RUNNING MARKETHUB 3-ROLE SYSTEM VERIFICATION SUITE")
    print("=======================================================\n")
    test_1_database_role_invariants()
    test_2_login_matrix()
    test_3_seller_registration_and_draft_flow()
    test_4_seller_api_permission_guards()
    test_5_admin_approval_and_rejection_workflow()
    print("\n=======================================================")
    print("ALL TESTS PASSED SUCCESSFULLY! 3-ROLE SYSTEM VERIFIED!")
    print("=======================================================\n")
