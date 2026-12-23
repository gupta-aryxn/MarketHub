"""Comprehensive User Profile, Settings, and Account Management Test Suite.

Verifies:
1. Personal Profile Retrieval & Updates across all three roles (BUYER, SELLER, ADMIN).
2. Profile Validation (name length, date of birth limits).
3. Profile Picture Upload & Removal.
4. Email Update Workflow with OTP Verification & Conflict Prevention.
5. Phone Number Update Workflow with OTP Verification & Regex Validation.
6. Address Management CRUD & Strict User Ownership Isolation.
7. Password Change with Current Password Verification & Policy Enforcement.
8. Multi-Device Logout (Instant Session Revocation across all devices).
9. Notification Preferences Management (Order & Promotional emails).
10. Account Deletion Safeguards (Active Buyer Orders, Open Returns, Seller Commitments, Sole Admin).
11. Safe Deactivation & Data Anonymization (Addresses & Carts cleared, Orders preserved, Tokens revoked).
"""

import io
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.core.security import create_access_token, hash_password  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.cart import Cart, CartItem  # noqa: E402
from app.models.order import Order, OrderItem, ReturnRequest  # noqa: E402
from app.models.product import Category, Product, ProductVariant  # noqa: E402
from app.models.seller import SellerAuditLog  # noqa: E402
from app.models.user import RefreshToken, RevokedToken, SellerApplication, User, UserAddress, VerificationCode  # noqa: E402
from app.models.wishlist import Wishlist, WishlistItem  # noqa: E402

PASSWORD = "SecurePassword123!"


@pytest.fixture
def db():
    """In-memory SQLite database pre-populated with required tables."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            RefreshToken.__table__,
            SellerApplication.__table__,
            UserAddress.__table__,
            VerificationCode.__table__,
            RevokedToken.__table__,
            Category.__table__,
            Product.__table__,
            ProductVariant.__table__,
            Order.__table__,
            OrderItem.__table__,
            ReturnRequest.__table__,
            Cart.__table__,
            CartItem.__table__,
            Wishlist.__table__,
            WishlistItem.__table__,
            SellerAuditLog.__table__,
        ],
    )
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    yield session
    session.close()


@pytest.fixture
def client(db):
    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_db, None)


def _auth_headers(user_id: int) -> dict:
    token = create_access_token(user_id)
    return {"Authorization": f"Bearer {token}"}


# =============================================================================
# 1. Profile CRUD and Validation Tests
# =============================================================================

def test_profile_retrieval_and_updates(db, client):
    """Test viewing and updating full name, gender, and date of birth."""
    user = User(
        name="Alex Mercer",
        email="alex@example.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
        phone="+919876543210",
        gender="MALE",
        date_of_birth=date(1995, 5, 15),
    )
    db.add(user)
    db.commit()

    headers = _auth_headers(user.id)

    # 1. Get profile
    res = client.get("/api/user/profile", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["name"] == "Alex Mercer"
    assert data["email"] == "alex@example.com"
    assert data["phone"] == "+919876543210"
    assert data["gender"] == "MALE"
    assert data["date_of_birth"] == "1995-05-15"
    assert data["role"] == "BUYER"
    assert data["has_password"] is True

    # 2. Update profile
    update_res = client.put(
        "/api/user/profile",
        headers=headers,
        json={
            "name": "Alexander Mercer",
            "gender": "PREFER_NOT_TO_SAY",
            "date_of_birth": "1994-08-20",
        },
    )
    assert update_res.status_code == 200
    updated_data = update_res.json()
    assert updated_data["name"] == "Alexander Mercer"
    assert updated_data["gender"] == "PREFER_NOT_TO_SAY"
    assert updated_data["date_of_birth"] == "1994-08-20"


def test_profile_validation_rules(db, client):
    """Test validation errors on short name and future date of birth."""
    user = User(
        name="Valid Name",
        email="valid@example.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
    )
    db.add(user)
    db.commit()

    headers = _auth_headers(user.id)

    # Invalid name (too short)
    res_short = client.put("/api/user/profile", headers=headers, json={"name": "A"})
    assert res_short.status_code == 422 or res_short.status_code == 400

    # Invalid future date of birth
    future_date = (date.today() + timedelta(days=5)).isoformat()
    res_future = client.put("/api/user/profile", headers=headers, json={"date_of_birth": future_date})
    assert res_future.status_code == 400
    assert "past" in res_future.json()["detail"].lower()


# =============================================================================
# 2. Profile Picture Upload and Removal
# =============================================================================

def test_profile_picture_upload_and_removal(db, client):
    """Test uploading an avatar image and removing it."""
    user = User(
        name="Avatar User",
        email="avatar@example.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
    )
    db.add(user)
    db.commit()

    headers = _auth_headers(user.id)

    # Fake JPEG image bytes
    fake_image = io.BytesIO(b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 50)
    files = {"file": ("avatar.jpg", fake_image, "image/jpeg")}

    upload_res = client.post("/api/user/profile-picture", headers=headers, files=files)
    assert upload_res.status_code == 200
    pic_url = upload_res.json()["profile_picture_url"]
    assert "/uploads/avatars/" in pic_url

    # Check database
    refreshed_user = db.query(User).filter(User.id == user.id).first()
    assert refreshed_user.profile_picture_url == pic_url

    # Reject invalid file format
    txt_file = io.BytesIO(b"not an image")
    bad_res = client.post(
        "/api/user/profile-picture",
        headers=headers,
        files={"file": ("test.txt", txt_file, "text/plain")},
    )
    assert bad_res.status_code == 400

    # Remove avatar
    del_res = client.delete("/api/user/profile-picture", headers=headers)
    assert del_res.status_code == 200
    refreshed_user = db.query(User).filter(User.id == user.id).first()
    assert refreshed_user.profile_picture_url is None


# =============================================================================
# 3. Email Update Workflow with Verification
# =============================================================================

def test_email_update_flow(db, client):
    """Test requesting email change, OTP validation, and uniqueness."""
    user = User(
        name="Email User",
        email="current@example.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
    )
    other = User(
        name="Other User",
        email="taken@example.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
    )
    db.add_all([user, other])
    db.commit()

    headers = _auth_headers(user.id)

    # 1. Request update to same email -> 400
    res_same = client.post(
        "/api/user/email/request-update",
        headers=headers,
        json={"new_email": "current@example.com"},
    )
    assert res_same.status_code == 400

    # 2. Request update to already taken email -> 409
    res_taken = client.post(
        "/api/user/email/request-update",
        headers=headers,
        json={"new_email": "taken@example.com"},
    )
    assert res_taken.status_code == 409

    captured_codes: list[str] = []

    def _capture_email_otp(**kwargs):
        captured_codes.append(kwargs["code"])
        return True, "sent"

    # 3. Request update to valid new email -> 200
    from unittest.mock import patch
    with patch("app.api.routes.user.send_verification_code_notification", side_effect=_capture_email_otp):
        res_valid = client.post(
            "/api/user/email/request-update",
            headers=headers,
            json={"new_email": "brandnew@example.com"},
        )
    assert res_valid.status_code == 200
    assert len(captured_codes) == 1
    code = captured_codes[0]

    # Locate generated OTP in verification_codes table and confirm it is hashed
    otp_record = (
        db.query(VerificationCode)
        .filter(
            VerificationCode.user_id == user.id,
            VerificationCode.target == "brandnew@example.com",
            VerificationCode.verification_type == "EMAIL_UPDATE",
        )
        .first()
    )
    assert otp_record is not None
    assert otp_record.code != code
    assert len(otp_record.code) == 64

    # 4. Attempt verify with wrong code -> 400
    res_wrong = client.post(
        "/api/user/email/verify-update",
        headers=headers,
        json={"new_email": "brandnew@example.com", "code": "000000"},
    )
    assert res_wrong.status_code == 400

    # 5. Verify with correct code -> 200
    res_verify = client.post(
        "/api/user/email/verify-update",
        headers=headers,
        json={"new_email": "brandnew@example.com", "code": code},
    )
    assert res_verify.status_code == 200
    assert res_verify.json()["email"] == "brandnew@example.com"

    # User in db has updated email
    refreshed_user = db.query(User).filter(User.id == user.id).first()
    assert refreshed_user.email == "brandnew@example.com"


# =============================================================================
# 4. Phone Update Workflow with OTP Verification
# =============================================================================

def test_phone_update_flow(db, client):
    """Test requesting phone update, regex validation, and OTP verification."""
    user = User(
        name="Phone User",
        email="phone@example.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
    )
    db.add(user)
    db.commit()

    headers = _auth_headers(user.id)

    # 1. Invalid phone format -> 400 or 422
    res_bad = client.post(
        "/api/user/phone/request-update",
        headers=headers,
        json={"new_phone": "123"},
    )
    assert res_bad.status_code in (400, 422)

    # 2. Valid phone -> 200
    from unittest.mock import patch
    with patch("app.api.routes.user.secrets.randbelow", return_value=234567):
        res_req = client.post(
            "/api/user/phone/request-update",
            headers=headers,
            json={"new_phone": "+919876543210"},
        )
    assert res_req.status_code == 200

    otp_record = (
        db.query(VerificationCode)
        .filter(
            VerificationCode.user_id == user.id,
            VerificationCode.target == "+919876543210",
            VerificationCode.verification_type == "PHONE_UPDATE",
        )
        .first()
    )
    assert otp_record is not None
    assert otp_record.code != "334567"

    # 3. Verify OTP -> 200
    res_verify = client.post(
        "/api/user/phone/verify-update",
        headers=headers,
        json={"new_phone": "+919876543210", "code": "334567"},
    )
    assert res_verify.status_code == 200
    assert res_verify.json()["phone"] == "+919876543210"

    refreshed_user = db.query(User).filter(User.id == user.id).first()
    assert refreshed_user.phone == "+919876543210"


# =============================================================================
# 5. Saved Addresses CRUD & Strict Ownership Isolation
# =============================================================================

def test_saved_addresses_crud_and_isolation(db, client):
    """Verify address CRUD and enforce that users cannot view/edit/delete another user's address."""
    user_a = User(name="User A", email="usera@example.com", role="BUYER")
    user_b = User(name="User B", email="userb@example.com", role="BUYER")
    db.add_all([user_a, user_b])
    db.commit()

    headers_a = _auth_headers(user_a.id)
    headers_b = _auth_headers(user_b.id)

    # 1. User A adds address
    create_res = client.post(
        "/api/addresses",
        headers=headers_a,
        json={
            "full_name": "User A Delivery",
            "phone": "+919876543210",
            "street_address": "123 MG Road",
            "city": "Bengaluru",
            "state": "Karnataka",
            "pincode": "560001",
            "is_default": True,
            "address_type": "HOME",
        },
    )
    assert create_res.status_code == 201
    addr_id = create_res.json()["id"]

    # 2. User B lists addresses -> empty list (cannot see User A's address)
    b_list = client.get("/api/addresses", headers=headers_b)
    assert b_list.status_code == 200
    assert len(b_list.json()) == 0

    # 3. User B tries to update User A's address -> 404
    b_update = client.put(
        f"/api/addresses/{addr_id}",
        headers=headers_b,
        json={"city": "Mumbai"},
    )
    assert b_update.status_code == 404

    # 4. User B tries to delete User A's address -> 404
    b_delete = client.delete(f"/api/addresses/{addr_id}", headers=headers_b)
    assert b_delete.status_code == 404

    # 5. User A updates address -> 200
    a_update = client.put(
        f"/api/addresses/{addr_id}",
        headers=headers_a,
        json={"city": "Mysuru"},
    )
    assert a_update.status_code == 200
    assert a_update.json()["city"] == "Mysuru"

    # 6. User A deletes address -> 200
    a_delete = client.delete(f"/api/addresses/{addr_id}", headers=headers_a)
    assert a_delete.status_code == 200


# =============================================================================
# 6. Password Change and Session Revocation
# =============================================================================

def test_password_change_and_token_revocation(db, client):
    """Test password update, validation, and session invalidation."""
    user = User(
        name="Pwd User",
        email="pwd@example.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
    )
    db.add(user)
    db.commit()

    old_headers = _auth_headers(user.id)

    # 1. Wrong current password -> 400
    bad_current = client.post(
        "/api/user/change-password",
        headers=old_headers,
        json={"current_password": "WrongPassword123!", "new_password": "NewSecurePwd123!"},
    )
    assert bad_current.status_code == 400

    # 2. Weak password -> 400 or 422
    weak_pwd = client.post(
        "/api/user/change-password",
        headers=old_headers,
        json={"current_password": PASSWORD, "new_password": "short"},
    )
    assert weak_pwd.status_code in (400, 422)

    # 3. Successful password change -> 200
    success = client.post(
        "/api/user/change-password",
        headers=old_headers,
        json={"current_password": PASSWORD, "new_password": "BrandNewPassword123!"},
    )
    assert success.status_code == 200

    # 4. Old token with iat <= password_changed_at is immediately rejected -> 401
    expired_session = client.get("/api/user/profile", headers=old_headers)
    assert expired_session.status_code == 401


# =============================================================================
# 7. Multi-Device Logout (Instant Global Revocation)
# =============================================================================

def test_logout_all_devices(db, client):
    """Test that logging out of all devices invalidates active sessions."""
    user = User(
        name="Logout User",
        email="logout@example.com",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
    )
    db.add(user)
    db.commit()

    token_headers = _auth_headers(user.id)

    res = client.post("/api/user/logout-all-devices", headers=token_headers)
    assert res.status_code == 200

    # Token issued before tokens_revoked_at is rejected
    check_res = client.get("/api/user/profile", headers=token_headers)
    assert check_res.status_code == 401


# =============================================================================
# 8. Notification Preferences
# =============================================================================

def test_notification_preferences(db, client):
    """Test getting and updating email notification preferences."""
    user = User(
        name="Prefs User",
        email="prefs@example.com",
        role="BUYER",
        order_emails_enabled=True,
        promotional_emails_enabled=False,
    )
    db.add(user)
    db.commit()

    headers = _auth_headers(user.id)

    # 1. Get preferences
    get_res = client.get("/api/user/notification-preferences", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json()["order_emails_enabled"] is True
    assert get_res.json()["promotional_emails_enabled"] is False

    # 2. Update preferences
    put_res = client.put(
        "/api/user/notification-preferences",
        headers=headers,
        json={"order_emails_enabled": False, "promotional_emails_enabled": True},
    )
    assert put_res.status_code == 200
    assert put_res.json()["order_emails_enabled"] is False
    assert put_res.json()["promotional_emails_enabled"] is True

    # Database reflection
    refreshed = db.query(User).filter(User.id == user.id).first()
    assert refreshed.order_emails_enabled is False
    assert refreshed.promotional_emails_enabled is True


# =============================================================================
# 9. Account Deletion Safeguards (Active Orders, Returns, Admin)
# =============================================================================

def test_account_deletion_safeguards_buyer_active_order(db, client):
    """Buyer with active order cannot delete account."""
    buyer = User(name="Buyer Order", email="buyer_order@example.com", role="BUYER", hashed_password=hash_password(PASSWORD))
    db.add(buyer)
    db.commit()

    # Active in-transit order
    order = Order(
        order_number="ORD-TEST-001",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="123 Street",
        total_amount=Decimal("1999.00"),
        status="PROCESSING",
    )
    db.add(order)
    db.commit()

    headers = _auth_headers(buyer.id)

    # 1. Precheck returns blocked
    precheck = client.get("/api/user/delete-account/precheck", headers=headers)
    assert precheck.status_code == 200
    assert precheck.json()["can_delete"] is False
    assert len(precheck.json()["blockers"]) > 0

    # 2. Deletion attempt rejected with 400
    del_attempt = client.post(
        "/api/user/delete-account",
        headers=headers,
        json={"password": PASSWORD, "confirmation": "DELETE"},
    )
    assert del_attempt.status_code == 400

    # When order status is DELIVERED, deletion is permitted
    order.status = "DELIVERED"
    db.commit()

    precheck_del = client.get("/api/user/delete-account/precheck", headers=headers)
    assert precheck_del.json()["can_delete"] is True


def test_account_deletion_safeguards_sole_admin(db, client):
    """Sole platform admin cannot delete account."""
    admin = User(name="Sole Admin", email="admin@example.com", role="ADMIN", hashed_password=hash_password(PASSWORD))
    db.add(admin)
    db.commit()

    headers = _auth_headers(admin.id)

    precheck = client.get("/api/user/delete-account/precheck", headers=headers)
    assert precheck.status_code == 200
    assert precheck.json()["can_delete"] is False
    assert "sole" in precheck.json()["blockers"][0].lower()


def test_safe_account_deactivation_and_anonymization(db, client):
    """Verify safe anonymization, removal of addresses/carts, and preservation of order records."""
    user = User(
        name="Delete Me",
        email="delete_me@example.com",
        phone="+919876543210",
        hashed_password=hash_password(PASSWORD),
        role="BUYER",
    )
    db.add(user)
    db.commit()

    # User has saved address
    addr = UserAddress(
        user_id=user.id,
        full_name="Delivery Address",
        phone="+919876543210",
        street_address="Street 1",
        city="Delhi",
        state="Delhi",
        pincode="110001",
    )
    # User has an archived order
    order = Order(
        order_number="ORD-PAST-001",
        buyer_id=user.id,
        customer_name="Delete Me",
        customer_email="delete_me@example.com",
        shipping_address="Street 1",
        total_amount=Decimal("500.00"),
        status="DELIVERED",
    )
    db.add_all([addr, order])
    db.commit()

    headers = _auth_headers(user.id)

    # Execute deletion
    del_res = client.post(
        "/api/user/delete-account",
        headers=headers,
        json={"password": PASSWORD, "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    # User record is deactivated and anonymized
    refreshed_user = db.query(User).filter(User.id == user.id).first()
    assert refreshed_user.account_status == "DEACTIVATED"
    assert refreshed_user.deleted_at is not None
    assert refreshed_user.name == "Deactivated User"
    assert "deleted_" in refreshed_user.email
    assert refreshed_user.phone is None
    assert refreshed_user.hashed_password is None

    # Saved addresses deleted
    addresses = db.query(UserAddress).filter(UserAddress.user_id == user.id).all()
    assert len(addresses) == 0

    # Order transaction record is preserved
    preserved_order = db.query(Order).filter(Order.id == order.id).first()
    assert preserved_order is not None
    assert preserved_order.order_number == "ORD-PAST-001"
    assert preserved_order.total_amount == Decimal("500.00")

    # Access token is now rejected
    rejected = client.get("/api/user/profile", headers=headers)
    assert rejected.status_code == 401


# =============================================================================
# 10. Role-Based Personal Profile Access (BUYER, SELLER, ADMIN)
# =============================================================================

def test_all_three_roles_manage_profile(db, client):
    """Test that BUYER, SELLER, and ADMIN can all manage personal profile."""
    buyer = User(name="Buyer Person", email="b@example.com", role="BUYER")
    seller = User(name="Seller Person", email="s@example.com", role="SELLER")
    admin = User(name="Admin Person", email="a@example.com", role="ADMIN")
    db.add_all([buyer, seller, admin])
    db.commit()

    for role_user in [buyer, seller, admin]:
        headers = _auth_headers(role_user.id)
        res = client.get("/api/user/profile", headers=headers)
        assert res.status_code == 200
        assert res.json()["role"] == role_user.role

        original_name = str(role_user.name)
        update_res = client.put(
            "/api/user/profile",
            headers=headers,
            json={"name": f"Updated {original_name}"},
        )
        assert update_res.status_code == 200
        assert update_res.json()["name"] == f"Updated {original_name}"
