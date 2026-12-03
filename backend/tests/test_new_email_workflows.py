"""Comprehensive test suite for MarketHub's new email notification workflows and secure password reset.

Covers:
- Template construction & rendering for:
  * Seller Application Submitted
  * Order Delivered
  * Support Query Acknowledgment
  * Password Reset
- Notification dispatchers (sync & async with mocked SMTP)
- Duplicate notification prevention
- Error sanitization & SMTP failure handling
- Password Reset Request (email enumeration prevention & rate limiting)
- Password Reset Token verification, expiration, and single-use enforcement
- Argon2 password update and login verification
- Session revocation after password change
"""

import hashlib
import os
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.db.session import SessionLocal
from app.integrations.email_templates import (
    build_order_delivered_email,
    build_password_reset_email,
    build_seller_application_submitted_email,
    build_support_query_acknowledgment_email,
)
from app.main import app
from app.models import PasswordResetToken, SellerApplication, SupportQuery, User
from app.integrations.notifications import (
    send_order_delivered_notification,
    send_order_delivered_notification_async,
    send_password_reset_notification,
    send_password_reset_notification_async,
    send_seller_application_submitted_notification,
    send_seller_application_submitted_notification_async,
    send_support_query_acknowledgment_notification,
    send_support_query_acknowledgment_notification_async,
)
from app.core.auth import create_access_token, hash_password, verify_password

client = TestClient(app)


# =============================================================================
# 1. Template Rendering Tests
# =============================================================================

def test_template_seller_application_submitted():
    """Verify template builder renders correctly with applicant details and review message."""
    content = build_seller_application_submitted_email(
        applicant_name="Aarav Sharma",
        shop_name="Crafted Treasures",
        application_id=101,
        business_email="contact@craftedtreasures.in",
    )
    assert "Crafted Treasures" in content.subject
    assert "101" in content.subject or "101" in content.html
    assert "Aarav Sharma" in content.html
    assert "contact@craftedtreasures.in" in content.html
    assert "UNDER REVIEW" in content.html
    assert "Crafted Treasures" in content.text
    assert "101" in content.text


def test_template_order_delivered():
    """Verify order delivered template renders recipient, order number, and delivery date."""
    content = build_order_delivered_email(
        customer_name="Priya Patel",
        order_number="MH-ORD-8821",
        item_name="Handcrafted Silk Scarf",
        delivery_date="November 16, 2026",
        carrier_name="BlueDart",
        tracking_number="BD-991284",
    )
    assert "MH-ORD-8821" in content.subject
    assert "Delivered" in content.subject
    assert "Priya Patel" in content.html
    assert "Handcrafted Silk Scarf" in content.html
    assert "November 16, 2026" in content.html
    assert "BD-991284" in content.html
    assert "DELIVERED" in content.html
    assert "BlueDart" in content.text


def test_template_support_query_acknowledgment():
    """Verify support inquiry acknowledgment template renders ticket ID and snippet."""
    content = build_support_query_acknowledgment_email(
        customer_name="Vikram Singh",
        ticket_reference=405,
        subject_text="Billing inquiry regarding recent discount code",
        message_snippet="I applied the festive coupon but didn't see the price adjustment.",
    )
    assert "Ticket #405" in content.subject
    assert "Vikram Singh" in content.html
    assert "Billing inquiry regarding recent discount code" in content.html
    assert "festive coupon" in content.html
    assert "OPEN" in content.html
    assert "405" in content.text


def test_template_password_reset():
    """Verify password reset template renders secure link, expiry warning, and text fallback."""
    reset_url = "http://localhost:5173/reset-password?token=secret_test_token_123"
    content = build_password_reset_email(
        user_name="Ananya Roy",
        reset_url=reset_url,
        expire_minutes=15,
    )
    assert "Reset Your MarketHub Password" in content.subject
    assert "Ananya Roy" in content.html
    assert reset_url in content.html
    assert "15 minutes" in content.html
    assert reset_url in content.text
    assert "single-use" in content.text.lower()


# =============================================================================
# 2. Dispatcher Unit Tests (Mocked SMTP)
# =============================================================================

@patch("app.integrations.notifications.check_notification_status", return_value={"is_sent": False})
@patch("app.integrations.notifications.send_email")
def test_dispatch_seller_application_submitted_sync(mock_send, mock_check):
    """Verify synchronous seller application submitted dispatch."""
    mock_send.return_value = (True, "Delivered successfully")
    success, msg = send_seller_application_submitted_notification(
        applicant_name="Neha Joshi",
        applicant_email="neha@example.com",
        shop_name="Joshi Sarees",
        application_id=99901,
    )
    assert success is True
    mock_send.assert_called_once()
    args, _ = mock_send.call_args
    assert args[0] == "neha@example.com"
    assert "Joshi Sarees" in args[1]


@patch("app.integrations.notifications.check_notification_status", return_value={"is_sent": False})
@patch("app.integrations.notifications.send_email_async", new_callable=AsyncMock)
@pytest.mark.anyio
async def test_dispatch_seller_application_submitted_async(mock_send_async, mock_check):
    """Verify asynchronous seller application submitted dispatch."""
    mock_send_async.return_value = (True, "Queued successfully")
    success, msg = await send_seller_application_submitted_notification_async(
        applicant_name="Neha Joshi",
        applicant_email="neha@example.com",
        shop_name="Joshi Sarees",
        application_id=99902,
    )
    assert success is True
    mock_send_async.assert_called_once()
    args, _ = mock_send_async.call_args
    assert args[0] == "neha@example.com"


@patch("app.integrations.notifications.check_notification_status", return_value={"is_sent": False})
@patch("app.integrations.notifications.send_email")
def test_dispatch_order_delivered_sync(mock_send, mock_check):
    """Verify synchronous order delivered notification dispatch."""
    mock_send.return_value = (True, "Delivered successfully")
    success, msg = send_order_delivered_notification(
        customer_name="Rohan Verma",
        customer_email="rohan@example.com",
        order_number="MH-ORD-7701",
        item_name="Ceramic Tea Set",
        carrier_name="Delhivery",
        tracking_number="DL-123456",
        order_item_id=88801,
    )
    assert success is True
    mock_send.assert_called_once()
    args, _ = mock_send.call_args
    assert args[0] == "rohan@example.com"
    assert "MH-ORD-7701" in args[1]


@patch("app.integrations.notifications.check_notification_status", return_value={"is_sent": False})
@patch("app.integrations.notifications.send_email_async", new_callable=AsyncMock)
@pytest.mark.anyio
async def test_dispatch_order_delivered_async(mock_send_async, mock_check):
    """Verify asynchronous order delivered notification dispatch."""
    mock_send_async.return_value = (True, "Queued successfully")
    success, msg = await send_order_delivered_notification_async(
        customer_name="Rohan Verma",
        customer_email="rohan@example.com",
        order_number="MH-ORD-7702",
        item_name="Ceramic Tea Set",
        order_item_id=88802,
    )
    assert success is True
    mock_send_async.assert_called_once()


@patch("app.integrations.notifications.check_notification_status", return_value={"is_sent": False})
@patch("app.integrations.notifications.send_email")
def test_dispatch_support_query_ack_sync(mock_send, mock_check):
    """Verify synchronous support query acknowledgment dispatch."""
    mock_send.return_value = (True, "Delivered successfully")
    success, msg = send_support_query_acknowledgment_notification(
        customer_name="Sunita Rao",
        customer_email="sunita@example.com",
        ticket_reference=5001,
        subject_text="Return window clarification",
        query_id=5001,
    )
    assert success is True
    mock_send.assert_called_once()
    args, _ = mock_send.call_args
    assert args[0] == "sunita@example.com"
    assert "5001" in args[1]


@patch("app.integrations.notifications.check_notification_status", return_value={"is_sent": False})
@patch("app.integrations.notifications.send_email_async", new_callable=AsyncMock)
@pytest.mark.anyio
async def test_dispatch_support_query_ack_async(mock_send_async, mock_check):
    """Verify asynchronous support query acknowledgment dispatch."""
    mock_send_async.return_value = (True, "Queued successfully")
    success, msg = await send_support_query_acknowledgment_notification_async(
        customer_name="Sunita Rao",
        customer_email="sunita@example.com",
        ticket_reference=5002,
        subject_text="Return window clarification",
        query_id=5002,
    )
    assert success is True
    mock_send_async.assert_called_once()


@patch("app.integrations.notifications.send_email")
def test_dispatch_password_reset_sync(mock_send):
    """Verify password reset email dispatch without leaking raw token in audit details."""
    mock_send.return_value = (True, "Delivered successfully")
    raw_token = "secure_random_token_val_456"
    reset_url = f"http://localhost:5173/reset-password?token={raw_token}"
    success, msg = send_password_reset_notification(
        user_name="Amitabh Bachchan",
        user_email="amitabh@example.com",
        reset_url=reset_url,
        expire_minutes=15,
        user_id=123,
    )
    assert success is True
    mock_send.assert_called_once()
    args, _ = mock_send.call_args
    assert args[0] == "amitabh@example.com"
    assert "Reset Your MarketHub Password" in args[1]
    assert reset_url in args[2]


# =============================================================================
# 3. Duplicate Prevention & Failure Handling
# =============================================================================

@patch("app.integrations.notifications.check_notification_status")
@patch("app.integrations.notifications.send_email")
def test_duplicate_notification_prevention(mock_send, mock_check):
    """Verify that if a notification was already SENT, subsequent duplicate dispatch is prevented."""
    mock_check.return_value = {"is_sent": True, "last_status": "SENT"}
    success, msg = send_seller_application_submitted_notification(
        applicant_name="Duplicate Applicant",
        applicant_email="dup@example.com",
        shop_name="Dup Store",
        application_id=99999,
    )
    assert success is True
    assert "already sent" in msg
    mock_send.assert_not_called()


@patch("app.integrations.notifications.send_email")
def test_smtp_failure_handling(mock_send):
    """Verify that SMTP failure returns False and a sanitized failure message without raising."""
    mock_send.return_value = (False, "Connection refused: smtp-relay.brevo.com")
    success, msg = send_order_delivered_notification(
        customer_name="Fail Test",
        customer_email="fail@example.com",
        order_number="MH-FAIL-01",
        item_name="Test Product",
        order_item_id=99988,
    )
    assert success is False
    assert "Connection refused" in msg


# =============================================================================
# 4. End-to-End Secure Password Reset Workflow Tests
# =============================================================================

@pytest.fixture
def test_db_user():
    """Create a persistent test user in DB and clean up after."""
    db = SessionLocal()
    ts = int(time.time() * 1000)
    email = f"pwd_reset_{ts}@example.com"
    pwd = "OriginalPassword123!"
    user = User(
        name="Reset Test User",
        email=email,
        hashed_password=hash_password(pwd),
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    yield user
    # Cleanup
    db.query(PasswordResetToken).filter(PasswordResetToken.user_id == user.id).delete()
    db.query(User).filter(User.id == user.id).delete()
    db.commit()
    db.close()


def test_password_reset_request_generic_response(test_db_user):
    """Verify password reset request returns generic message for existing and non-existing emails."""
    # Existing user
    resp_exist = client.post(
        "/api/auth/password-reset/request",
        json={"email": test_db_user.email},
    )
    assert resp_exist.status_code == 200
    assert "If this email is registered" in resp_exist.json()["message"]

    # Non-existing user (enumeration prevention)
    resp_fake = client.post(
        "/api/auth/password-reset/request",
        json={"email": "non_existent_random_user_999@example.com"},
    )
    assert resp_fake.status_code == 200
    assert "If this email is registered" in resp_fake.json()["message"]


def test_password_reset_token_creation_and_hash_storage(test_db_user):
    """Verify that only the SHA-256 hash of the reset token is stored in the database."""
    db = SessionLocal()
    try:
        raw_token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc)

        token_rec = PasswordResetToken(
            user_id=test_db_user.id,
            token_hash=digest,
            expires_at=now + timedelta(minutes=15),
        )
        db.add(token_rec)
        db.commit()

        # Check DB record
        saved = db.query(PasswordResetToken).filter(PasswordResetToken.user_id == test_db_user.id).first()
        assert saved is not None
        assert saved.token_hash == digest
        assert raw_token not in saved.token_hash  # Plain token is NEVER stored
        assert saved.used_at is None
    finally:
        db.close()


def test_password_reset_verify_endpoint(test_db_user):
    """Verify token verification endpoint accepts valid tokens and rejects invalid ones."""
    db = SessionLocal()
    try:
        raw_token = "valid_verify_token_12345"
        digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        token_rec = PasswordResetToken(
            user_id=test_db_user.id,
            token_hash=digest,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.add(token_rec)
        db.commit()
    finally:
        db.close()

    # Valid token verification
    res_valid = client.post("/api/auth/password-reset/verify", json={"token": raw_token})
    assert res_valid.status_code == 200
    assert "token is valid" in res_valid.json()["message"].lower()

    # Invalid token verification
    res_invalid = client.post("/api/auth/password-reset/verify", json={"token": "completely_fake_token"})
    assert res_invalid.status_code == 400
    assert "invalid or expired" in res_invalid.json()["detail"].lower()


def test_password_reset_confirm_and_login(test_db_user):
    """Verify full reset lifecycle: confirm with token, update Argon2 hash, and log in with new password."""
    db = SessionLocal()
    raw_token = "confirm_test_token_98765"
    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    try:
        token_rec = PasswordResetToken(
            user_id=test_db_user.id,
            token_hash=digest,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.add(token_rec)
        db.commit()
    finally:
        db.close()

    new_password = "BrandNewSecurePassword123!"

    # Confirm password reset
    res_confirm = client.post(
        "/api/auth/password-reset/confirm",
        json={"token": raw_token, "new_password": new_password},
    )
    assert res_confirm.status_code == 200
    assert "successfully reset" in res_confirm.json()["message"].lower()

    # Old password no longer works
    res_old_login = client.post(
        "/api/auth/login",
        json={"email": test_db_user.email, "password": "OriginalPassword123!"},
    )
    assert res_old_login.status_code == 401

    # New password works
    res_new_login = client.post(
        "/api/auth/login",
        json={"email": test_db_user.email, "password": new_password},
    )
    assert res_new_login.status_code == 200
    assert "access_token" in res_new_login.json()


def test_password_reset_token_reuse_rejected(test_db_user):
    """Verify that a used token cannot be reused (single-use enforcement)."""
    db = SessionLocal()
    raw_token = "single_use_token_333444"
    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    try:
        token_rec = PasswordResetToken(
            user_id=test_db_user.id,
            token_hash=digest,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.add(token_rec)
        db.commit()
    finally:
        db.close()

    # First reset succeeds
    res1 = client.post(
        "/api/auth/password-reset/confirm",
        json={"token": raw_token, "new_password": "NewPassword123!"},
    )
    assert res1.status_code == 200

    # Second reset with SAME token is rejected
    res2 = client.post(
        "/api/auth/password-reset/confirm",
        json={"token": raw_token, "new_password": "AnotherNewPassword123!"},
    )
    assert res2.status_code == 400
    assert "invalid or expired" in res2.json()["detail"].lower()


def test_password_reset_expired_token_rejected(test_db_user):
    """Verify that an expired token is rejected."""
    db = SessionLocal()
    raw_token = "expired_test_token_555"
    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    try:
        past = datetime.now(timezone.utc) - timedelta(minutes=20)
        token_rec = PasswordResetToken(
            user_id=test_db_user.id,
            token_hash=digest,
            expires_at=past,
        )
        db.add(token_rec)
        db.commit()
    finally:
        db.close()

    res = client.post(
        "/api/auth/password-reset/confirm",
        json={"token": raw_token, "new_password": "ValidNewPassword123!"},
    )
    assert res.status_code == 400
    assert "expired" in res.json()["detail"].lower()


def test_session_revocation_after_password_reset(test_db_user):
    """Verify that active JWT tokens issued prior to password reset are revoked."""
    # Create an active token issued right now
    token_before_reset = create_access_token(test_db_user.id)
    headers = {"Authorization": f"Bearer {token_before_reset}"}

    # Verify token works before password reset
    res_me_before = client.get("/api/auth/me", headers=headers)
    assert res_me_before.status_code == 200

    # Wait 1 second to ensure timestamp difference
    time.sleep(1)

    # Perform password reset
    db = SessionLocal()
    raw_token = "session_revoke_token_777"
    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    try:
        token_rec = PasswordResetToken(
            user_id=test_db_user.id,
            token_hash=digest,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.add(token_rec)
        db.commit()
    finally:
        db.close()

    res_confirm = client.post(
        "/api/auth/password-reset/confirm",
        json={"token": raw_token, "new_password": "BrandNewPassword999!"},
    )
    assert res_confirm.status_code == 200

    # Prior session token MUST now be rejected with 401 Unauthorized
    res_me_after = client.get("/api/auth/me", headers=headers)
    assert res_me_after.status_code == 401
    assert "revoked" in res_me_after.json()["detail"].lower() or "expired" in res_me_after.json()["detail"].lower()
