"""Comprehensive Unit & Compatibility Test Suite for MarketHub Centralized Email Infrastructure.

Tests:
- SMTP configuration fallback & Brevo variable priority
- Unconfigured / offline environment detection
- HTML & text template construction for all 8 business templates
- Synchronous & asynchronous email dispatching with mocked SMTP
- Credential sanitization in transmission errors
- Backward-compatible seller application notification dispatching
- Backward-compatible support query reply notification dispatching
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

if "aiosmtplib" not in sys.modules:
    sys.modules["aiosmtplib"] = MagicMock()

from app.integrations.email_templates import (
    EmailContent,
    build_order_cancellation_email,
    build_order_confirmation_email,
    build_order_shipped_email,
    build_seller_application_approval_email,
    build_seller_application_rejection_email,
    build_seller_order_email,
    build_support_reply_email,
    build_welcome_email,
    build_return_requested_email,
    build_return_status_update_email,
    build_return_inspection_email,
    build_refund_status_email,
)
from app.integrations.notifications import (
    create_email_message,
    get_smtp_config,
    send_email,
    send_email_async,
    send_order_cancellation_notification,
    send_order_confirmation_notification,
    send_order_shipped_notification,
    send_seller_notification,
    send_seller_order_notification,
    send_support_reply_notification,
    send_welcome_notification,
    send_return_requested_notification,
    send_return_status_update_notification,
    send_return_inspection_notification,
    send_refund_status_notification,
)


# =============================================================================
# 1. Configuration & Priority Tests
# =============================================================================

def test_smtp_config_unconfigured():
    """Verify that get_smtp_config detects unconfigured state when credentials are empty."""
    with patch.dict(os.environ, {}, clear=True):
        config = get_smtp_config()
        assert config["is_configured"] is False
        assert config["host"] == ""
        assert config["user"] == ""
        assert config["port"] == 587
        assert config["from_email"] == "support@markethub.com"


def test_smtp_config_generic_fallback():
    """Verify generic SMTP_* variables are used when BREVO_SMTP_* are absent."""
    custom_env = {
        "SMTP_HOST": "mail.example.org",
        "SMTP_PORT": "465",
        "SMTP_USER": "standard_user",
        "SMTP_PASSWORD": "standard_secret_password",
        "SMTP_FROM_EMAIL": "alerts@example.org",
        "SMTP_TLS": "false",
    }
    with patch.dict(os.environ, custom_env, clear=True):
        config = get_smtp_config()
        assert config["is_configured"] is True
        assert config["host"] == "mail.example.org"
        assert config["port"] == 465
        assert config["user"] == "standard_user"
        assert config["password"] == "standard_secret_password"
        assert config["from_email"] == "alerts@example.org"
        assert config["use_tls"] is False


def test_smtp_config_brevo_priority():
    """Verify BREVO_SMTP_* takes priority over generic SMTP_* variables."""
    mixed_env = {
        "BREVO_SMTP_HOST": "smtp-relay.brevo.com",
        "BREVO_SMTP_PORT": "587",
        "BREVO_SMTP_LOGIN": "brevo_account@domain.com",
        "BREVO_SMTP_KEY": "brevo_secret_api_key_123",
        "BREVO_SENDER_EMAIL": "notifications@markethub.com",
        "BREVO_SENDER_NAME": "MarketHub Store",
        "SMTP_HOST": "old-fallback-smtp.com",
        "SMTP_PORT": "25",
        "SMTP_USER": "old_user",
        "SMTP_PASSWORD": "old_password",
        "SMTP_FROM_EMAIL": "old@markethub.com",
    }
    with patch.dict(os.environ, mixed_env, clear=True):
        config = get_smtp_config()
        assert config["is_configured"] is True
        assert config["host"] == "smtp-relay.brevo.com"
        assert config["port"] == 587
        assert config["user"] == "brevo_account@domain.com"
        assert config["password"] == "brevo_secret_api_key_123"
        assert config["from_email"] == "notifications@markethub.com"
        assert config["sender_name"] == "MarketHub Store"


# =============================================================================
# 2. Template Rendering & Content Tests
# =============================================================================

def test_welcome_template():
    content = build_welcome_email("Jane Doe", "jane@example.com")
    assert isinstance(content, EmailContent)
    assert "Jane Doe" in content.html
    assert "jane@example.com" in content.html
    assert "Jane Doe" in content.text
    assert "<!DOCTYPE html>" in content.html
    assert "MarketHub" in content.subject
    # Tuple unpacking test
    subject, html_part, text_part = content
    assert subject == content.subject
    assert html_part == content.html
    assert text_part == content.text


def test_buyer_order_confirmation_template():
    items = [
        {"product_name": "Handmade Silk Scarf", "variant_title": "Crimson", "quantity": 2, "unit_price": 1200, "subtotal": 2400},
        {"product_name": "Terracotta Mug", "variant_title": None, "quantity": 1, "unit_price": 450, "subtotal": 450},
    ]
    content = build_order_confirmation_email(
        customer_name="Aarav Sharma",
        order_number="MH-20261113-ABCDEF",
        items=items,
        subtotal=2850,
        shipping_fee=50,
        discount_amount=100,
        total_amount=2800,
        shipping_address="123 Park Street, Mumbai, Maharashtra - 400001",
        payment_method="COD",
    )
    assert "MH-20261113-ABCDEF" in content.subject
    assert "Aarav Sharma" in content.html
    assert "Handmade Silk Scarf" in content.html
    assert "Crimson" in content.html
    assert "Terracotta Mug" in content.html
    assert "Mumbai" in content.html
    assert "COD" in content.html
    assert "MH-20261113-ABCDEF" in content.text
    assert "₹2,800.00" in content.html


def test_seller_new_order_template():
    items = [
        {"product_name": "Handmade Silk Scarf", "variant_title": "Crimson", "quantity": 2, "unit_price": 1200, "subtotal": 2400},
    ]
    content = build_seller_order_email(
        seller_name="Anita Roy",
        shop_name="Anita's Silk Boutique",
        order_number="MH-20261113-ABCDEF",
        items=items,
        seller_subtotal=2400,
        shipping_address="123 Park Street, Mumbai",
    )
    assert "MH-20261113-ABCDEF" in content.subject
    assert "Anita's Silk Boutique" in content.subject
    assert "Anita Roy" in content.html
    assert "Handmade Silk Scarf" in content.html
    assert "Seller Dashboard" in content.html
    assert "Anita's Silk Boutique" in content.text


def test_order_cancellation_template():
    content = build_order_cancellation_email(
        customer_name="Pooja Verma",
        order_number="MH-20261113-XYZ999",
        cancellation_reason="Item ordered by mistake",
    )
    assert "MH-20261113-XYZ999" in content.subject
    assert "Pooja Verma" in content.html
    assert "Item ordered by mistake" in content.html
    assert "Item ordered by mistake" in content.text


def test_order_shipped_template():
    content = build_order_shipped_email(
        customer_name="Vikram Singh",
        order_number="MH-20261113-777",
        item_name="Artisanal Brass Vase",
        carrier_name="BlueDart",
        tracking_number="BD123456789IN",
        tracking_url="https://bluedart.example.com/track/BD123456789IN",
    )
    assert "BD123456789IN" in content.html
    assert "BlueDart" in content.html
    assert "Artisanal Brass Vase" in content.html
    assert "https://bluedart.example.com/track/BD123456789IN" in content.html
    assert "BD123456789IN" in content.text


def test_seller_approval_template():
    content = build_seller_application_approval_email(
        user_name="Sunil Mehta",
        shop_name="Mehta Handicrafts",
    )
    assert content.subject == "Welcome to MarketHub — Your Seller Application Is Approved!"
    assert "Mehta Handicrafts" in content.html
    assert "Sunil Mehta" in content.html
    # Exact plain-text fallback match
    assert "Welcome to MarketHub — Your Seller Application Is Approved!" in content.text
    assert '"Mehta Handicrafts"' in content.text
    assert "The MarketHub Merchant Curation Team" in content.text


def test_seller_rejection_template():
    content = build_seller_application_rejection_email(
        user_name="Sunil Mehta",
        shop_name="Mehta Handicrafts",
        reason="Incomplete GSTIN and business registration documentation.",
        eligible_date="December 15, 2026",
    )
    assert content.subject == "MarketHub Seller Application Update"
    assert "Incomplete GSTIN" in content.html
    assert "December 15, 2026" in content.html
    # Exact plain-text fallback match
    assert "MarketHub Seller Application Update" in content.text
    assert "Reason for rejection: Incomplete GSTIN and business registration documentation." in content.text
    assert "December 15, 2026" in content.text


def test_support_reply_template():
    content = build_support_reply_email(
        recipient_name="Rohan Patel",
        ticket_id=42,
        subject="Delay in delivery",
        reply_text="We have contacted the courier and your parcel will arrive tomorrow afternoon.",
        admin_name="Platform Admin",
    )
    assert content.subject == "Re: [MarketHub Support #SQ-42] Delay in delivery"
    assert "Rohan Patel" in content.html
    assert "Platform Admin" in content.html
    assert "courier and your parcel will arrive" in content.html
    # Exact plain-text fallback match
    assert "Hello Rohan Patel," in content.text
    assert "#SQ-42" in content.text
    assert "Best regards,\nPlatform Admin\nMarketHub Customer Support Team" in content.text


def test_return_requested_template():
    content = build_return_requested_email(
        customer_name="Pooja Sharma",
        order_number="MH-ORD-8821",
        product_name="Ceramic Dinner Set",
        request_type="RETURN",
        return_id=101,
    )
    assert "Return Request Received: #MH-ORD-8821" in content.subject
    assert "Pooja Sharma" in content.html
    assert "Ceramic Dinner Set" in content.html
    assert "#101" in content.html
    assert "RETURN" in content.text


def test_return_status_update_template_accepted_and_rejected():
    content_acc = build_return_status_update_email(
        customer_name="Pooja Sharma",
        order_number="MH-ORD-8821",
        product_name="Ceramic Dinner Set",
        status="ACCEPTED",
        seller_notes="Courier pickup scheduled.",
    )
    assert "Return Request Accepted" in content_acc.subject
    assert "ACCEPTED" in content_acc.html
    assert "Courier pickup scheduled." in content_acc.html

    content_rej = build_return_status_update_email(
        customer_name="Pooja Sharma",
        order_number="MH-ORD-8821",
        product_name="Ceramic Dinner Set",
        status="REJECTED",
        seller_notes="Tags were removed.",
    )
    assert "Return Request Update" in content_rej.subject
    assert "REJECTED" in content_rej.html
    assert "Tags were removed." in content_rej.html


def test_return_inspection_template():
    content_pass = build_return_inspection_email(
        customer_name="Pooja Sharma",
        order_number="MH-ORD-8821",
        product_name="Ceramic Dinner Set",
        passed=True,
        notes="Product received in original pristine box.",
    )
    assert "Inspection Passed" in content_pass.subject
    assert "VERIFIED" in content_pass.html
    assert "original pristine box" in content_pass.html

    content_fail = build_return_inspection_email(
        customer_name="Pooja Sharma",
        order_number="MH-ORD-8821",
        product_name="Ceramic Dinner Set",
        passed=False,
        notes="Missing 2 bowls from the set.",
    )
    assert "Return Inspection Notice" in content_fail.subject
    assert "FAILED" in content_fail.html
    assert "Missing 2 bowls" in content_fail.html


def test_refund_status_template():
    content = build_refund_status_email(
        customer_name="Pooja Sharma",
        order_number="MH-ORD-8821",
        refund_amount=2499.00,
        status="PROCESSED",
        notes="Credited to original payment method.",
    )
    assert "Refund Completed: #MH-ORD-8821 — MarketHub" in content.subject
    assert "₹2,499.00" in content.html
    assert "PROCESSED" in content.html
    assert "Credited to original payment method." in content.html


# =============================================================================
# 3. Message Packaging & Sanitization Tests
# =============================================================================

def test_create_email_message():
    msg = create_email_message(
        recipient_email="test@domain.com",
        subject="Important Announcement",
        html_content="<p>Hello World</p>",
        text_content="Hello World",
        from_email="noreply@markethub.com",
        sender_name="MarketHub",
    )
    assert msg["To"] == "test@domain.com"
    assert msg["From"] == "MarketHub <noreply@markethub.com>"
    assert msg["Subject"] == "Important Announcement"
    parts = msg.get_payload()
    assert len(parts) == 2
    assert parts[0].get_content_type() == "text/plain"
    assert parts[1].get_content_type() == "text/html"


# =============================================================================
# 4. Dispatching & Error Handling Tests (Mocked)
# =============================================================================

@patch("smtplib.SMTP")
def test_send_email_sync_success(mock_smtp_class):
    mock_server = MagicMock()
    mock_smtp_class.return_value = mock_server

    config = {
        "host": "smtp.example.com",
        "port": 587,
        "user": "test_user",
        "password": "test_password",
        "from_email": "noreply@markethub.com",
        "sender_name": "MarketHub",
        "use_tls": True,
        "is_configured": True,
    }

    success, msg = send_email(
        recipient_email="customer@example.com",
        subject="Test Subject",
        html_content="<p>Test HTML</p>",
        text_content="Test Plain",
        config=config,
    )

    assert success is True
    assert "Email delivered successfully" in msg
    mock_smtp_class.assert_called_once_with("smtp.example.com", 587, timeout=15)
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("test_user", "test_password")
    mock_server.sendmail.assert_called_once()
    mock_server.quit.assert_called_once()


@patch("smtplib.SMTP")
def test_send_email_sync_failure_credential_sanitization(mock_smtp_class):
    secret_pass = "my_super_secret_smtp_key_999"
    mock_server = MagicMock()
    mock_server.login.side_effect = Exception(f"Auth failed with key={secret_pass} on server")
    mock_smtp_class.return_value = mock_server

    config = {
        "host": "smtp.example.com",
        "port": 587,
        "user": "test_user",
        "password": secret_pass,
        "from_email": "noreply@markethub.com",
        "sender_name": "MarketHub",
        "use_tls": True,
        "is_configured": True,
    }

    success, msg = send_email(
        recipient_email="customer@example.com",
        subject="Test Subject",
        html_content="<p>Test HTML</p>",
        text_content="Test Plain",
        config=config,
    )

    assert success is False
    assert "SMTP transmission failed" in msg
    # Verify the secret password is never leaked in the failure message
    assert secret_pass not in msg
    assert "[REDACTED]" in msg or "***REDACTED***" in msg


class ImmediateAwaitable:
    def __await__(self):
        if False:
            yield
        return None


def test_send_email_async_success():
    config = {
        "host": "smtp.example.com",
        "port": 587,
        "user": "test_user",
        "password": "test_password",
        "from_email": "noreply@markethub.com",
        "sender_name": "MarketHub",
        "use_tls": True,
        "is_configured": True,
    }

    mock_send = MagicMock(return_value=ImmediateAwaitable())

    with patch("aiosmtplib.send", mock_send):
        coro = send_email_async(
            recipient_email="async_buyer@example.com",
            subject="Async Test",
            html_content="<p>Async Content</p>",
            text_content="Async Content",
            config=config,
        )
        try:
            coro.send(None)
        except StopIteration as e:
            success, msg = e.value
            assert success is True
            assert "Email delivered successfully to async_buyer@example.com" in msg
        mock_send.assert_called_once()


def test_send_email_async_unconfigured():
    coro = send_email_async(
        recipient_email="buyer@example.com",
        subject="Test",
        html_content="<p>hi</p>",
        text_content="hi",
        config={"is_configured": False},
    )
    try:
        coro.send(None)
    except StopIteration as e:
        success, msg = e.value
        assert success is False
        assert "SMTP provider is not configured" in msg


# =============================================================================
# 5. Compatibility Tests: Seller Application Notification
# =============================================================================

def test_send_seller_notification_unconfigured():
    mock_db = MagicMock()
    mock_app = MagicMock()
    mock_app.business_email = "applicant@test.com"
    mock_app.shop_name = "Crafts Co."
    mock_user = MagicMock()
    mock_user.name = "Applicant Name"
    mock_user.email = "user@test.com"

    with patch("app.integrations.notifications.get_smtp_config", return_value={"is_configured": False}):
        success, msg = send_seller_notification(mock_db, mock_app, mock_user, "APPROVAL")

        assert success is False
        assert "SMTP provider is not configured in backend/.env" in msg
        assert mock_app.notification_status == "FAILED"
        mock_db.commit.assert_called_once()


@patch("app.integrations.notifications.send_email")
def test_send_seller_notification_success(mock_send_email):
    mock_send_email.return_value = (True, "Delivered")
    mock_db = MagicMock()
    mock_app = MagicMock()
    mock_app.business_email = "applicant@test.com"
    mock_app.shop_name = "Crafts Co."
    mock_user = MagicMock()
    mock_user.name = "Applicant Name"
    mock_user.email = "user@test.com"

    with patch("app.integrations.notifications.get_smtp_config", return_value={"is_configured": True}):
        success, msg = send_seller_notification(mock_db, mock_app, mock_user, "APPROVAL")

        assert success is True
        assert "Notification sent successfully to applicant@test.com" in msg
        assert mock_app.notification_status == "SENT"
        assert mock_app.notification_error is None
        mock_db.commit.assert_called_once()


# =============================================================================
# 6. Compatibility Tests: Customer Support Reply Notification
# =============================================================================

def test_send_support_reply_notification_unconfigured():
    mock_query = MagicMock()
    mock_query.id = 101
    mock_query.name = "Guest User"
    mock_query.email = "guest@example.com"
    mock_query.subject = "Order question"

    with patch("app.integrations.notifications.get_smtp_config", return_value={"is_configured": False}):
        email_sent, status, msg = send_support_reply_notification(
            query=mock_query,
            reply_text="We have updated your tracking info.",
            admin_name="Support Agent",
        )

        assert email_sent is False
        assert status == "SAVED_TO_HISTORY"
        assert "Outbound email delivery was skipped because SMTP is not configured in backend/.env." in msg


@patch("app.integrations.notifications.send_email")
def test_send_support_reply_notification_success(mock_send_email):
    mock_send_email.return_value = (True, "Delivered")
    mock_query = MagicMock()
    mock_query.id = 101
    mock_query.name = "Guest User"
    mock_query.email = "guest@example.com"
    mock_query.subject = "Order question"

    with patch("app.integrations.notifications.get_smtp_config", return_value={"is_configured": True}):
        email_sent, status, msg = send_support_reply_notification(
            query=mock_query,
            reply_text="We have updated your tracking info.",
            admin_name="Support Agent",
        )

        assert email_sent is True
        assert status == "SENT"
        assert "Reply delivered via email to guest@example.com" in msg


# =============================================================================
# 7. Helper Functions Test
# =============================================================================

@patch("app.integrations.notifications.send_email")
def test_notification_helpers(mock_send_email):
    mock_send_email.return_value = (True, "Delivered")

    res1, _ = send_welcome_notification("John", "john@example.com")
    assert res1 is True

    res2, _ = send_order_confirmation_notification(
        customer_name="John",
        customer_email="john@example.com",
        order_number="MH-123",
        items=[],
        subtotal=0,
        shipping_fee=0,
        discount_amount=0,
        total_amount=0,
        shipping_address="Street 1",
    )
    assert res2 is True

    res3, _ = send_seller_order_notification(
        seller_email="seller@example.com",
        seller_name="Seller",
        shop_name="Shop",
        order_number="MH-123",
        items=[],
        seller_subtotal=0,
        shipping_address="Street 1",
    )
    assert res3 is True

    res4, _ = send_order_cancellation_notification("John", "john@example.com", "MH-123", "Reason")
    assert res4 is True

    res5, _ = send_order_shipped_notification(
        customer_name="John",
        customer_email="john@example.com",
        order_number="MH-123",
        item_name="Item",
        carrier_name="Carrier",
        tracking_number="TRACK1",
    )
    assert res5 is True

    res6, _ = send_return_requested_notification(
        customer_name="John",
        customer_email="john@example.com",
        order_number="MH-123",
        product_name="Item",
        request_type="RETURN",
        return_id=55,
    )
    assert res6 is True

    res7, _ = send_return_status_update_notification(
        customer_name="John",
        customer_email="john@example.com",
        order_number="MH-123",
        product_name="Item",
        status="ACCEPTED",
        seller_notes="Notes",
    )
    assert res7 is True

    res8, _ = send_return_inspection_notification(
        customer_name="John",
        customer_email="john@example.com",
        order_number="MH-123",
        product_name="Item",
        passed=True,
        notes="All good",
    )
    assert res8 is True

    res9, _ = send_refund_status_notification(
        customer_name="John",
        customer_email="john@example.com",
        order_number="MH-123",
        refund_amount=500.00,
        status="PROCESSED",
        notes="Bank credited",
    )
    assert res9 is True
