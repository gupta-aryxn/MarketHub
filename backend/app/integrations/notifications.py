"""MarketHub Centralized Notification Service.

Provides unified, production-grade email dispatching for platform business events
utilizing Brevo SMTP with graceful fallback, failure logging, and applicant retry capability.
Supports both synchronous delivery and asynchronous execution compatible with FastAPI BackgroundTasks.
"""

from __future__ import annotations

import logging
import os
import re
import smtplib
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Sequence

from dotenv import load_dotenv

# Ensure environment variables are loaded when module is imported independently
# without overriding existing system/container deployment variables.
_env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), ".env")
if os.path.exists(_env_path):
    load_dotenv(dotenv_path=_env_path, override=False)
load_dotenv(override=False)

from sqlalchemy.orm import Session  # noqa: E402

from app.integrations.email_templates import (  # noqa: E402
    build_order_cancellation_email,
    build_order_confirmation_email,
    build_order_delivered_email,
    build_order_shipped_email,
    build_password_reset_email,
    build_refund_status_email,
    build_return_inspection_email,
    build_return_requested_email,
    build_return_status_update_email,
    build_seller_application_approval_email,
    build_seller_application_rejection_email,
    build_seller_application_submitted_email,
    build_seller_order_cancellation_email,
    build_seller_order_email,
    build_support_query_acknowledgment_email,
    build_support_reply_email,
    build_verification_code_email,
    build_welcome_email,
)
from app.models import SellerApplication, SupportQueryReply, User  # noqa: E402

logger = logging.getLogger("markethub.notifications")


# =============================================================================
# 1. SMTP Configuration Management
# =============================================================================

def get_smtp_config() -> dict[str, Any]:
    """Retrieve SMTP settings from environment with Brevo priority and generic fallback.
    
    Priority order:
    1. BREVO_SMTP_* variables (configured for live transactional email).
    2. SMTP_* variables (standard fallback / offline testing).
    
    Security:
    Passwords and keys are strictly retained internally and never leaked into API responses.
    """
    # 1. Brevo SMTP Variables
    brevo_host = os.getenv("BREVO_SMTP_HOST", "").strip()
    brevo_port = os.getenv("BREVO_SMTP_PORT", "").strip()
    brevo_user = os.getenv("BREVO_SMTP_LOGIN", "").strip()
    brevo_key = os.getenv("BREVO_SMTP_KEY", "").strip()
    brevo_from = os.getenv("BREVO_SENDER_EMAIL", "").strip()
    brevo_name = os.getenv("BREVO_SENDER_NAME", "").strip()

    # 2. Generic SMTP Variables (Fallback)
    generic_host = os.getenv("SMTP_HOST", "").strip()
    generic_port = os.getenv("SMTP_PORT", "").strip()
    generic_user = os.getenv("SMTP_USER", "").strip()
    generic_password = os.getenv("SMTP_PASSWORD", "").strip()
    generic_from = os.getenv("SMTP_FROM_EMAIL", "").strip()

    # Prioritize Brevo settings
    host = brevo_host or generic_host
    user = brevo_user or generic_user
    password = brevo_key or generic_password
    from_email = brevo_from or generic_from or "support@markethub.com"
    sender_name = brevo_name or "MarketHub"

    port_val = brevo_port or generic_port or "587"
    try:
        port = int(port_val)
    except (ValueError, TypeError):
        port = 587

    use_tls_raw = os.getenv("SMTP_TLS", "true").strip().lower()
    use_tls = use_tls_raw in ("true", "1", "yes")

    is_configured = bool(host and user)

    return {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "from_email": from_email,
        "sender_name": sender_name,
        "use_tls": use_tls,
        "is_configured": is_configured,
    }


def _sanitize_smtp_error(err: Exception | str, password: str = "") -> str:
    """Sanitize error messages to prevent leaking SMTP keys, passwords, or tokens in logs or errors."""
    err_msg = str(err)
    if not err_msg:
        return "Unknown transmission failure"
    if password and len(password) > 3:
        err_msg = err_msg.replace(password, "[REDACTED]")
    # Scrub potential tokens or secrets matching common patterns
    err_msg = re.sub(
        r"(?:password|key|token|auth)\s*[:=]\s*([^\s,;]+)",
        r"***REDACTED***",
        err_msg,
        flags=re.IGNORECASE,
    )
    if "525" in err_msg or "5.7.1 Unauthorized IP address" in err_msg:
        err_msg = (
            f"{err_msg} - Brevo rejected connection due to Unauthorized IP address (525 5.7.1). "
            "Action required: Whitelist the server public egress IP in Brevo: "
            "Brevo Dashboard -> Settings -> Security -> Authorized IPs (or deactivate Authorized IP restrictions)."
        )
    return err_msg


def _validate_recipient_email(recipient_email: Any) -> tuple[bool, str]:
    """Validate recipient email address format and sanity."""
    if not recipient_email or not isinstance(recipient_email, str):
        return False, "Recipient email address is missing or empty"
    cleaned = recipient_email.strip()
    if not cleaned or cleaned.lower() in ("none", "null", "undefined"):
        return False, f"Invalid recipient email address: '{recipient_email}'"
    if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
        return False, f"Malformed recipient email address: '{cleaned}'"
    if cleaned.lower().endswith("@invalid.local"):
        return False, f"Delivery skipped: Recipient has anonymized invalid domain '{cleaned}'"
    return True, cleaned


def _record_email_audit_log(
    action: str,
    entity_type: str,
    entity_id: int | str | None,
    recipient_email: str,
    subject: str,
    success: bool,
    status_message: str,
    details: dict[str, Any] | None = None,
    db: Session | None = None,
) -> None:
    """Persist notification dispatch result to admin_audit_logs."""
    should_close = False
    try:
        from app.models import AdminAuditLog
        if db is None:
            from app.db.session import SessionLocal
            db = SessionLocal()
            should_close = True

        log_payload = {
            "recipient_email": recipient_email,
            "subject": subject,
            "status": "SENT" if success else "FAILED",
            "message": status_message,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **(details or {}),
        }
        log_entry = AdminAuditLog(
            admin_user_id=None,
            admin_name="SYSTEM_NOTIFICATION",
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            previous_value=None,
            new_value=log_payload,
            reason=f"[{'SUCCESS' if success else 'FAILURE'}] {status_message[:450]}",
            request_ip=None,
            user_agent="MarketHub-Notification-Service",
            created_at=datetime.now(timezone.utc),
        )
        db.add(log_entry)
        db.commit()
    except Exception as exc:
        logger.warning("Failed to record notification audit log for %s (%s): %s", action, entity_id, exc)
    finally:
        if should_close and db is not None:
            db.close()


def check_notification_status(
    entity_type: str,
    entity_id: int | str,
    action: str | None = None,
    db: Session | None = None,
) -> dict[str, Any]:
    """Inspect admin_audit_logs to determine delivery attempts, success, and duplicate prevention."""
    close_db = False
    fallback_result = {
        "attempts": 0,
        "is_sent": False,
        "last_status": "NOT_SENT",
        "last_error": None,
        "last_attempt_at": None,
        "can_retry": True,
    }
    try:
        if db is None:
            try:
                from app.db.session import SessionLocal
                db = SessionLocal()
                close_db = True
            except Exception as e:
                logger.debug("Unable to establish DB session for check_notification_status: %s", e)
                return fallback_result

        from app.models import AdminAuditLog

        query = db.query(AdminAuditLog).filter(
            AdminAuditLog.entity_type == entity_type,
            AdminAuditLog.entity_id == str(entity_id),
        )
        if action:
            query = query.filter(AdminAuditLog.action == action)

        logs = query.order_by(AdminAuditLog.created_at.desc()).all()
        attempts = len(logs)
        is_sent = any(
            (log.reason and log.reason.startswith("[SUCCESS]")) or
            (isinstance(log.new_value, dict) and log.new_value.get("status") == "SENT")
            for log in logs
        )
        last_log = logs[0] if logs else None
        last_status = "SENT" if is_sent else ("FAILED" if attempts > 0 else "NOT_SENT")
        last_error = None
        if last_log and not is_sent:
            last_error = (
                last_log.new_value.get("message")
                if isinstance(last_log.new_value, dict)
                else (last_log.reason or "Unknown failure")
            )
        last_attempt_at = (
            last_log.created_at.isoformat() if last_log and last_log.created_at else None
        )

        return {
            "attempts": attempts,
            "is_sent": is_sent,
            "last_status": last_status,
            "last_error": last_error,
            "last_attempt_at": last_attempt_at,
            "can_retry": (not is_sent) and (attempts < MAX_NOTIFICATION_RETRIES),
        }
    except Exception as err:
        logger.debug("check_notification_status query error: %s", err)
        return fallback_result
    finally:
        if close_db and db is not None:
            try:
                db.close()
            except Exception:
                pass


MAX_NOTIFICATION_RETRIES = 5


def extract_attempt_count(error_str: Any) -> int:
    """Extract attempt count from notification/delivery error string."""
    if not isinstance(error_str, str):
        return 0
    match = re.search(r"\[Attempt\s+(\d+)\]", error_str)
    if match:
        try:
            return int(match.group(1))
        except ValueError:
            return 0
    return 1 if error_str.strip() else 0


# =============================================================================
# 2. Centralized Email Dispatchers (Sync & Async)
# =============================================================================

def create_email_message(
    recipient_email: str,
    subject: str,
    html_content: str,
    text_content: str,
    from_email: str,
    sender_name: str | None = None,
) -> MIMEMultipart:
    """Construct a standard MIME multipart/alternative email message."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    if sender_name:
        msg["From"] = f"{sender_name} <{from_email}>"
    else:
        msg["From"] = from_email
    msg["To"] = recipient_email

    # Attach plain text first, followed by HTML (email clients display the last supported alternative)
    msg.attach(MIMEText(text_content, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))
    return msg


def send_email(
    recipient_email: str,
    subject: str,
    html_content: str,
    text_content: str,
    config: dict[str, Any] | None = None,
    timeout: int = 15,
) -> tuple[bool, str]:
    """Synchronously dispatch an email via standard smtplib.
    
    Returns:
        (success: bool, status_message: str)
    """
    valid, validated_or_reason = _validate_recipient_email(recipient_email)
    if not valid:
        logger.warning("Email dispatch skipped: %s", validated_or_reason)
        return False, validated_or_reason
    recipient_email = validated_or_reason

    config = config or get_smtp_config()
    if not config.get("is_configured"):
        return False, "SMTP provider is not configured in environment."

    from_email = config.get("from_email", "support@markethub.com")
    sender_name = config.get("sender_name", "MarketHub")

    try:
        msg = create_email_message(
            recipient_email=recipient_email,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
            from_email=from_email,
            sender_name=sender_name,
        )

        server = smtplib.SMTP(config["host"], config["port"], timeout=timeout)
        if config.get("use_tls", True):
            server.starttls()
        if config.get("user") and config.get("password"):
            server.login(config["user"], config["password"])
        server.sendmail(from_email, [recipient_email], msg.as_string())
        server.quit()
        return True, f"Email delivered successfully to {recipient_email}"
    except Exception as exc:
        err_str = _sanitize_smtp_error(exc, config.get("password", ""))
        logger.error("SMTP delivery failed for %s: %s", recipient_email, err_str)
        return False, f"SMTP transmission failed: {err_str}"


async def send_email_async(
    recipient_email: str,
    subject: str,
    html_content: str,
    text_content: str,
    config: dict[str, Any] | None = None,
    timeout: int = 20,
) -> tuple[bool, str]:
    """Asynchronously dispatch an email via aiosmtplib.
    
    Safe for FastAPI background tasks or async request handlers.
    
    Returns:
        (success: bool, status_message: str)
    """
    valid, validated_or_reason = _validate_recipient_email(recipient_email)
    if not valid:
        logger.warning("Async email dispatch skipped: %s", validated_or_reason)
        return False, validated_or_reason
    recipient_email = validated_or_reason

    config = config or get_smtp_config()
    if not config.get("is_configured"):
        return False, "SMTP provider is not configured in environment."

    from_email = config.get("from_email", "support@markethub.com")
    sender_name = config.get("sender_name", "MarketHub")

    try:
        import aiosmtplib

        msg = create_email_message(
            recipient_email=recipient_email,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
            from_email=from_email,
            sender_name=sender_name,
        )

        await aiosmtplib.send(
            msg,
            hostname=config["host"],
            port=config["port"],
            username=config.get("user") or None,
            password=config.get("password") or None,
            start_tls=config.get("use_tls", True),
            timeout=timeout,
        )
        return True, f"Email delivered successfully to {recipient_email}"
    except Exception as exc:
        err_str = _sanitize_smtp_error(exc, config.get("password", ""))
        logger.error("Async SMTP delivery failed for %s: %s", recipient_email, err_str)
        return False, f"SMTP transmission failed: {err_str}"


# =============================================================================
# 3. Preserved Seller Application & Support Query Notification Functions
# =============================================================================

def send_seller_notification(
    db: Session,
    application: SellerApplication,
    user: User,
    notification_type: str,  # "APPROVAL" or "REJECTION"
) -> tuple[bool, str]:
    """Dispatch an approval or rejection notification to the applicant.
    
    Preserves exact database tracking on SellerApplication and returns (success, message).
    """
    recipient_email = application.business_email or user.email
    recipient_name = user.name
    shop_name = application.shop_name or "Your Shop"

    if notification_type == "APPROVAL":
        email_content = build_seller_application_approval_email(
            user_name=recipient_name,
            shop_name=shop_name,
        )
    elif notification_type == "REJECTION":
        reason = application.rejection_reason or "Incomplete business documentation."
        eligible_date = (
            application.reapplication_eligible_at.strftime("%B %d, %Y")
            if application.reapplication_eligible_at
            else "30 days from today"
        )
        email_content = build_seller_application_rejection_email(
            user_name=recipient_name,
            shop_name=shop_name,
            reason=reason,
            eligible_date=eligible_date,
        )
    else:
        return False, f"Unknown notification type: {notification_type}"

    config = get_smtp_config()
    is_live_smtp = config["is_configured"]

    application.notification_type = notification_type
    now = datetime.now(timezone.utc)
    attempt_num = extract_attempt_count(application.notification_error) + 1

    if not is_live_smtp:
        # Preserve existing contract for unconfigured environment
        error_msg = (
            f"[Attempt {attempt_num}] SMTP provider is not configured in backend/.env "
            "(SMTP_HOST and SMTP_USER are empty). Notification logged to dispatch records."
        )
        application.notification_status = "FAILED"
        application.notification_error = error_msg
        application.notification_sent_at = None
        db.commit()
        return False, error_msg

    # Attempt live SMTP transmission
    success, status_msg = send_email(
        recipient_email=recipient_email,
        subject=email_content.subject,
        html_content=email_content.html,
        text_content=email_content.text,
        config=config,
    )

    if success:
        application.notification_status = "SENT"
        application.notification_sent_at = now
        application.notification_error = None
        db.commit()
        return True, f"Notification sent successfully to {recipient_email}"
    else:
        formatted_err = f"[Attempt {attempt_num}] {status_msg}"
        application.notification_status = "FAILED"
        application.notification_error = formatted_err
        application.notification_sent_at = None
        db.commit()
        return False, status_msg


def send_support_reply_notification(
    query,  # SupportQuery instance
    reply_text: str,
    admin_name: str,
) -> tuple[bool, str, str]:
    """Attempt email dispatch for a customer support reply.

    Preserves exact contract: returns (email_sent: bool, delivery_status: str, message: str).
    """
    config = get_smtp_config()
    is_live_smtp = config["is_configured"]

    if not is_live_smtp:
        # Preserve exact string tested in automated test suite
        return (
            False,
            "SAVED_TO_HISTORY",
            "Reply saved to ticket conversation history. Outbound email delivery was skipped because SMTP is not configured in backend/.env.",
        )

    recipient_email = query.email
    email_content = build_support_reply_email(
        recipient_name=query.name,
        ticket_id=query.id,
        subject=query.subject,
        reply_text=reply_text,
        admin_name=admin_name,
    )

    success, status_msg = send_email(
        recipient_email=recipient_email,
        subject=email_content.subject,
        html_content=email_content.html,
        text_content=email_content.text,
        config=config,
    )

    if success:
        return True, "SENT", f"Reply delivered via email to {recipient_email}"
    else:
        return False, "FAILED", status_msg


def dispatch_seller_notification_background(
    application_id: int,
    recipient_email: str,
    recipient_name: str,
    shop_name: str,
    notification_type: str,
    rejection_reason: str | None = None,
    eligible_date: str | None = None,
    session_factory: Any = None,
) -> tuple[bool, str]:
    """Background worker task to dispatch seller approval/rejection email and update application record."""
    if session_factory is None:
        from app.db.session import SessionLocal
        session_factory = SessionLocal

    db = session_factory()
    try:
        app_rec = db.query(SellerApplication).filter(SellerApplication.id == application_id).first()
        if not app_rec:
            return False, f"SellerApplication #{application_id} not found"

        config = get_smtp_config()
        attempt_num = extract_attempt_count(app_rec.notification_error) + 1
        if not config["is_configured"]:
            app_rec.notification_status = "FAILED"
            app_rec.notification_error = (
                f"[Attempt {attempt_num}] SMTP provider is not configured in backend/.env "
                "(SMTP_HOST and SMTP_USER are empty). Notification logged to dispatch records."
            )
            app_rec.notification_sent_at = None
            db.commit()
            return False, app_rec.notification_error

        if notification_type == "APPROVAL":
            email_content = build_seller_application_approval_email(
                user_name=recipient_name,
                shop_name=shop_name,
            )
        else:
            email_content = build_seller_application_rejection_email(
                user_name=recipient_name,
                shop_name=shop_name,
                reason=rejection_reason or "Incomplete business documentation.",
                eligible_date=eligible_date or "30 days from today",
            )

        success, status_msg = send_email(
            recipient_email=recipient_email,
            subject=email_content.subject,
            html_content=email_content.html,
            text_content=email_content.text,
            config=config,
        )

        now = datetime.now(timezone.utc)
        if success:
            app_rec.notification_status = "SENT"
            app_rec.notification_sent_at = now
            app_rec.notification_error = None
            db.commit()
            return True, f"Notification sent successfully to {recipient_email}"
        else:
            app_rec.notification_status = "FAILED"
            app_rec.notification_error = f"[Attempt {attempt_num}] {status_msg}"
            app_rec.notification_sent_at = None
            db.commit()
            return False, status_msg
    except Exception as exc:
        logger.exception("Failed in background seller notification delivery for app #%s: %s", application_id, exc)
        try:
            app_rec = db.query(SellerApplication).filter(SellerApplication.id == application_id).first()
            if app_rec:
                app_rec.notification_status = "FAILED"
                app_rec.notification_error = f"Background transmission error: {str(exc)}"
                app_rec.notification_sent_at = None
                db.commit()
        except Exception:
            pass
        return False, str(exc)
    finally:
        db.close()


def dispatch_support_reply_background(
    reply_id: int,
    recipient_email: str,
    recipient_name: str,
    ticket_id: int,
    ticket_subject: str,
    reply_text: str,
    admin_name: str,
    session_factory: Any = None,
) -> tuple[bool, str]:
    """Background worker task to dispatch support ticket reply email and update reply record."""
    if session_factory is None:
        from app.db.session import SessionLocal
        session_factory = SessionLocal

    db = session_factory()
    try:
        reply = db.query(SupportQueryReply).filter(SupportQueryReply.id == reply_id).first()
        if not reply:
            return False, f"SupportQueryReply #{reply_id} not found"

        config = get_smtp_config()
        attempt_num = extract_attempt_count(reply.delivery_error) + 1
        if not config["is_configured"]:
            reply.email_sent = False
            reply.delivery_status = "SAVED_TO_HISTORY"
            reply.delivery_error = (
                "Reply saved to ticket conversation history. Outbound email delivery was "
                "skipped because SMTP is not configured in backend/.env."
            )
            db.commit()
            return False, reply.delivery_error

        email_content = build_support_reply_email(
            recipient_name=recipient_name,
            ticket_id=ticket_id,
            subject=ticket_subject,
            reply_text=reply_text,
            admin_name=admin_name,
        )

        success, status_msg = send_email(
            recipient_email=recipient_email,
            subject=email_content.subject,
            html_content=email_content.html,
            text_content=email_content.text,
            config=config,
        )

        if success:
            reply.email_sent = True
            reply.delivery_status = "SENT"
            reply.delivery_error = None
            db.commit()
            return True, f"Reply delivered via email to {recipient_email}"
        else:
            reply.email_sent = False
            reply.delivery_status = "FAILED"
            reply.delivery_error = f"[Attempt {attempt_num}] {status_msg}"
            db.commit()
            return False, status_msg
    except Exception as exc:
        logger.exception("Failed in background support reply delivery for reply #%s: %s", reply_id, exc)
        try:
            reply = db.query(SupportQueryReply).filter(SupportQueryReply.id == reply_id).first()
            if reply:
                reply.email_sent = False
                reply.delivery_status = "FAILED"
                reply.delivery_error = f"Background transmission error: {str(exc)}"
                db.commit()
        except Exception:
            pass
        return False, str(exc)
    finally:
        db.close()


# =============================================================================
# 4. Background Execution Preparation Helpers (Phase 2 & Phase 3)
# =============================================================================

def send_welcome_notification(user_name: str, user_email: str) -> tuple[bool, str]:
    """Dispatch welcome email to newly registered user."""
    content = build_welcome_email(user_name, user_email)
    return send_email(user_email, content.subject, content.html, content.text)


async def send_welcome_notification_async(user_name: str, user_email: str) -> tuple[bool, str]:
    """Asynchronously dispatch welcome email for FastAPI BackgroundTasks."""
    content = build_welcome_email(user_name, user_email)
    return await send_email_async(user_email, content.subject, content.html, content.text)


def send_order_confirmation_notification(
    customer_name: str,
    customer_email: str,
    order_number: str,
    items: Sequence[dict[str, Any]],
    subtotal: Any,
    shipping_fee: Any,
    discount_amount: Any,
    total_amount: Any,
    shipping_address: str,
    payment_method: str = "COD",
    order_id: int | str | None = None,
) -> tuple[bool, str]:
    """Dispatch order confirmation receipt to customer."""
    content = build_order_confirmation_email(
        customer_name=customer_name,
        order_number=order_number,
        items=items,
        subtotal=subtotal,
        shipping_fee=shipping_fee,
        discount_amount=discount_amount,
        total_amount=total_amount,
        shipping_address=shipping_address,
        payment_method=payment_method,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_ORDER_CONFIRMATION",
        entity_type="ORDER",
        entity_id=order_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "payment_method": payment_method},
    )
    return success, msg


async def send_order_confirmation_notification_async(
    customer_name: str,
    customer_email: str,
    order_number: str,
    items: Sequence[dict[str, Any]],
    subtotal: Any,
    shipping_fee: Any,
    discount_amount: Any,
    total_amount: Any,
    shipping_address: str,
    payment_method: str = "COD",
    order_id: int | str | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch order confirmation receipt for FastAPI BackgroundTasks."""
    content = build_order_confirmation_email(
        customer_name=customer_name,
        order_number=order_number,
        items=items,
        subtotal=subtotal,
        shipping_fee=shipping_fee,
        discount_amount=discount_amount,
        total_amount=total_amount,
        shipping_address=shipping_address,
        payment_method=payment_method,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_ORDER_CONFIRMATION",
        entity_type="ORDER",
        entity_id=order_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "payment_method": payment_method},
    )
    return success, msg


def send_seller_order_notification(
    seller_email: str,
    seller_name: str,
    shop_name: str,
    order_number: str,
    items: Sequence[dict[str, Any]],
    seller_subtotal: Any,
    shipping_address: str,
    order_id: int | str | None = None,
) -> tuple[bool, str]:
    """Dispatch new order notification to a merchant."""
    content = build_seller_order_email(
        seller_name=seller_name,
        shop_name=shop_name,
        order_number=order_number,
        items=items,
        seller_subtotal=seller_subtotal,
        shipping_address=shipping_address,
    )
    success, msg = send_email(seller_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_SELLER_ORDER",
        entity_type="ORDER",
        entity_id=order_id or order_number,
        recipient_email=seller_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "seller_name": seller_name, "shop_name": shop_name},
    )
    return success, msg


async def send_seller_order_notification_async(
    seller_email: str,
    seller_name: str,
    shop_name: str,
    order_number: str,
    items: Sequence[dict[str, Any]],
    seller_subtotal: Any,
    shipping_address: str,
    order_id: int | str | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch new order notification to a merchant for BackgroundTasks."""
    content = build_seller_order_email(
        seller_name=seller_name,
        shop_name=shop_name,
        order_number=order_number,
        items=items,
        seller_subtotal=seller_subtotal,
        shipping_address=shipping_address,
    )
    success, msg = await send_email_async(seller_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_SELLER_ORDER",
        entity_type="ORDER",
        entity_id=order_id or order_number,
        recipient_email=seller_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "seller_name": seller_name, "shop_name": shop_name},
    )
    return success, msg


def send_order_cancellation_notification(
    customer_name: str,
    customer_email: str,
    order_number: str,
    cancellation_reason: str,
    order_id: int | str | None = None,
    order_item_id: int | str | None = None,
    item_name: str | None = None,
    quantity: int | None = None,
    shop_name: str | None = None,
) -> tuple[bool, str]:
    """Dispatch order cancellation notice to customer."""
    content = build_order_cancellation_email(
        customer_name=customer_name,
        order_number=order_number,
        cancellation_reason=cancellation_reason,
        item_name=item_name,
        quantity=quantity,
        shop_name=shop_name,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_ORDER_CANCELLATION",
        entity_type="ORDER_ITEM" if order_item_id else "ORDER",
        entity_id=order_item_id or order_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={
            "order_number": order_number,
            "cancellation_reason": cancellation_reason,
            "item_name": item_name,
            "shop_name": shop_name,
        },
    )
    return success, msg


async def send_order_cancellation_notification_async(
    customer_name: str,
    customer_email: str,
    order_number: str,
    cancellation_reason: str,
    order_id: int | str | None = None,
    order_item_id: int | str | None = None,
    item_name: str | None = None,
    quantity: int | None = None,
    shop_name: str | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch order cancellation notice for BackgroundTasks."""
    content = build_order_cancellation_email(
        customer_name=customer_name,
        order_number=order_number,
        cancellation_reason=cancellation_reason,
        item_name=item_name,
        quantity=quantity,
        shop_name=shop_name,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_ORDER_CANCELLATION",
        entity_type="ORDER_ITEM" if order_item_id else "ORDER",
        entity_id=order_item_id or order_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={
            "order_number": order_number,
            "cancellation_reason": cancellation_reason,
            "item_name": item_name,
            "shop_name": shop_name,
        },
    )
    return success, msg


def send_seller_order_cancellation_notification(
    seller_email: str,
    seller_name: str,
    shop_name: str,
    order_number: str,
    customer_name: str,
    cancellation_reason: str,
    items: Sequence[dict[str, Any]],
    order_id: int | str | None = None,
) -> tuple[bool, str]:
    """Dispatch order cancellation notice to merchant whose items were cancelled by customer."""
    content = build_seller_order_cancellation_email(
        seller_name=seller_name,
        shop_name=shop_name,
        order_number=order_number,
        customer_name=customer_name,
        cancellation_reason=cancellation_reason,
        items=items,
    )
    success, msg = send_email(seller_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_SELLER_ORDER_CANCELLATION",
        entity_type="ORDER",
        entity_id=order_id or order_number,
        recipient_email=seller_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={
            "order_number": order_number,
            "seller_name": seller_name,
            "shop_name": shop_name,
            "customer_name": customer_name,
            "items_count": len(items),
            "cancellation_reason": cancellation_reason,
        },
    )
    return success, msg


async def send_seller_order_cancellation_notification_async(
    seller_email: str,
    seller_name: str,
    shop_name: str,
    order_number: str,
    customer_name: str,
    cancellation_reason: str,
    items: Sequence[dict[str, Any]],
    order_id: int | str | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch order cancellation notice to merchant for BackgroundTasks."""
    content = build_seller_order_cancellation_email(
        seller_name=seller_name,
        shop_name=shop_name,
        order_number=order_number,
        customer_name=customer_name,
        cancellation_reason=cancellation_reason,
        items=items,
    )
    success, msg = await send_email_async(seller_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_SELLER_ORDER_CANCELLATION",
        entity_type="ORDER",
        entity_id=order_id or order_number,
        recipient_email=seller_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={
            "order_number": order_number,
            "seller_name": seller_name,
            "shop_name": shop_name,
            "customer_name": customer_name,
            "items_count": len(items),
            "cancellation_reason": cancellation_reason,
        },
    )
    return success, msg


def send_order_shipped_notification(
    customer_name: str,
    customer_email: str,
    order_number: str,
    item_name: str,
    carrier_name: str,
    tracking_number: str,
    tracking_url: str | None = None,
    order_item_id: int | str | None = None,
    order_id: int | str | None = None,
) -> tuple[bool, str]:
    """Dispatch shipment and tracking update notice to customer."""
    content = build_order_shipped_email(
        customer_name=customer_name,
        order_number=order_number,
        item_name=item_name,
        carrier_name=carrier_name,
        tracking_number=tracking_number,
        tracking_url=tracking_url,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_ORDER_SHIPPED",
        entity_type="ORDER_ITEM",
        entity_id=order_item_id or order_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={
            "order_number": order_number,
            "carrier_name": carrier_name,
            "tracking_number": tracking_number,
            "order_item_id": str(order_item_id) if order_item_id else None,
        },
    )
    return success, msg


async def send_order_shipped_notification_async(
    customer_name: str,
    customer_email: str,
    order_number: str,
    item_name: str,
    carrier_name: str,
    tracking_number: str,
    tracking_url: str | None = None,
    order_item_id: int | str | None = None,
    order_id: int | str | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch shipment notice for BackgroundTasks."""
    content = build_order_shipped_email(
        customer_name=customer_name,
        order_number=order_number,
        item_name=item_name,
        carrier_name=carrier_name,
        tracking_number=tracking_number,
        tracking_url=tracking_url,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_ORDER_SHIPPED",
        entity_type="ORDER_ITEM",
        entity_id=order_item_id or order_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={
            "order_number": order_number,
            "carrier_name": carrier_name,
            "tracking_number": tracking_number,
            "order_item_id": str(order_item_id) if order_item_id else None,
        },
    )
    return success, msg


# =============================================================================
# 5. Returns & Refunds Notification Helpers (Phase 4)
# =============================================================================

def send_return_requested_notification(
    customer_name: str,
    customer_email: str,
    order_number: str,
    product_name: str,
    request_type: str,
    return_id: int | str,
) -> tuple[bool, str]:
    """Dispatch return/exchange receipt notification to customer."""
    content = build_return_requested_email(
        customer_name=customer_name,
        order_number=order_number,
        product_name=product_name,
        request_type=request_type,
        return_id=return_id,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_RETURN_REQUESTED",
        entity_type="RETURN",
        entity_id=return_id,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "request_type": request_type},
    )
    return success, msg


async def send_return_requested_notification_async(
    customer_name: str,
    customer_email: str,
    order_number: str,
    product_name: str,
    request_type: str,
    return_id: int | str,
) -> tuple[bool, str]:
    """Asynchronously dispatch return/exchange receipt notification for BackgroundTasks."""
    content = build_return_requested_email(
        customer_name=customer_name,
        order_number=order_number,
        product_name=product_name,
        request_type=request_type,
        return_id=return_id,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_RETURN_REQUESTED",
        entity_type="RETURN",
        entity_id=return_id,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "request_type": request_type},
    )
    return success, msg


def send_return_status_update_notification(
    customer_name: str,
    customer_email: str,
    order_number: str,
    product_name: str,
    status: str,
    seller_notes: str | None = None,
    return_id: int | str | None = None,
) -> tuple[bool, str]:
    """Dispatch return review decision (accepted/rejected) notification to customer."""
    content = build_return_status_update_email(
        customer_name=customer_name,
        order_number=order_number,
        product_name=product_name,
        status=status,
        seller_notes=seller_notes,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_RETURN_STATUS",
        entity_type="RETURN",
        entity_id=return_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "status": status},
    )
    return success, msg


async def send_return_status_update_notification_async(
    customer_name: str,
    customer_email: str,
    order_number: str,
    product_name: str,
    status: str,
    seller_notes: str | None = None,
    return_id: int | str | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch return review decision notification for BackgroundTasks."""
    content = build_return_status_update_email(
        customer_name=customer_name,
        order_number=order_number,
        product_name=product_name,
        status=status,
        seller_notes=seller_notes,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_RETURN_STATUS",
        entity_type="RETURN",
        entity_id=return_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "status": status},
    )
    return success, msg


def send_return_inspection_notification(
    customer_name: str,
    customer_email: str,
    order_number: str,
    product_name: str,
    passed: bool,
    notes: str | None = None,
    return_id: int | str | None = None,
) -> tuple[bool, str]:
    """Dispatch return inspection outcome notification to customer."""
    content = build_return_inspection_email(
        customer_name=customer_name,
        order_number=order_number,
        product_name=product_name,
        passed=passed,
        notes=notes,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_RETURN_INSPECTION",
        entity_type="RETURN",
        entity_id=return_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "passed": passed},
    )
    return success, msg


async def send_return_inspection_notification_async(
    customer_name: str,
    customer_email: str,
    order_number: str,
    product_name: str,
    passed: bool,
    notes: str | None = None,
    return_id: int | str | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch return inspection outcome notification for BackgroundTasks."""
    content = build_return_inspection_email(
        customer_name=customer_name,
        order_number=order_number,
        product_name=product_name,
        passed=passed,
        notes=notes,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_RETURN_INSPECTION",
        entity_type="RETURN",
        entity_id=return_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "passed": passed},
    )
    return success, msg


def send_refund_status_notification(
    customer_name: str,
    customer_email: str,
    order_number: str,
    refund_amount: Any,
    status: str,
    notes: str | None = None,
    refund_id: int | str | None = None,
) -> tuple[bool, str]:
    """Dispatch refund status update (approved/processed/rejected) to customer."""
    content = build_refund_status_email(
        customer_name=customer_name,
        order_number=order_number,
        refund_amount=refund_amount,
        status=status,
        notes=notes,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_REFUND_STATUS",
        entity_type="REFUND",
        entity_id=refund_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "refund_amount": str(refund_amount), "status": status},
    )
    return success, msg


async def send_refund_status_notification_async(
    customer_name: str,
    customer_email: str,
    order_number: str,
    refund_amount: Any,
    status: str,
    notes: str | None = None,
    refund_id: int | str | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch refund status update for BackgroundTasks."""
    content = build_refund_status_email(
        customer_name=customer_name,
        order_number=order_number,
        refund_amount=refund_amount,
        status=status,
        notes=notes,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_REFUND_STATUS",
        entity_type="REFUND",
        entity_id=refund_id or order_number,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"order_number": order_number, "refund_amount": str(refund_amount), "status": status},
    )
    return success, msg


# =============================================================================
# 11. Seller Application Submitted Notifications
# =============================================================================

def send_seller_application_submitted_notification(
    applicant_name: str,
    applicant_email: str,
    shop_name: str,
    application_id: int | str,
    business_email: str | None = None,
    db: Session | None = None,
) -> tuple[bool, str]:
    """Dispatch confirmation to applicant upon submitting a new seller application."""
    if application_id:
        status_check = check_notification_status(
            entity_type="SELLER_APPLICATION",
            entity_id=application_id,
            action="EMAIL_SELLER_APPLICATION_SUBMITTED",
            db=db,
        )
        if status_check.get("is_sent"):
            return True, f"Seller application submission notification already sent for #{application_id}"

    content = build_seller_application_submitted_email(
        applicant_name=applicant_name,
        shop_name=shop_name,
        application_id=application_id,
        business_email=business_email,
    )
    success, msg = send_email(applicant_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_SELLER_APPLICATION_SUBMITTED",
        entity_type="SELLER_APPLICATION",
        entity_id=application_id,
        recipient_email=applicant_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"shop_name": shop_name, "application_id": str(application_id)},
        db=db,
    )
    return success, msg


async def send_seller_application_submitted_notification_async(
    applicant_name: str,
    applicant_email: str,
    shop_name: str,
    application_id: int | str,
    business_email: str | None = None,
    db: Session | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch seller application submission notification for BackgroundTasks."""
    if application_id:
        status_check = check_notification_status(
            entity_type="SELLER_APPLICATION",
            entity_id=application_id,
            action="EMAIL_SELLER_APPLICATION_SUBMITTED",
            db=db,
        )
        if status_check.get("is_sent"):
            return True, f"Seller application submission notification already sent for #{application_id}"

    content = build_seller_application_submitted_email(
        applicant_name=applicant_name,
        shop_name=shop_name,
        application_id=application_id,
        business_email=business_email,
    )
    success, msg = await send_email_async(applicant_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_SELLER_APPLICATION_SUBMITTED",
        entity_type="SELLER_APPLICATION",
        entity_id=application_id,
        recipient_email=applicant_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"shop_name": shop_name, "application_id": str(application_id)},
        db=db,
    )
    return success, msg


# =============================================================================
# 12. Order Delivered Notifications
# =============================================================================

def send_order_delivered_notification(
    customer_name: str,
    customer_email: str,
    order_number: str,
    item_name: str,
    delivery_date: str | None = None,
    carrier_name: str | None = None,
    tracking_number: str | None = None,
    order_item_id: int | str | None = None,
    order_id: int | str | None = None,
    db: Session | None = None,
    force: bool = False,
) -> tuple[bool, str]:
    """Dispatch delivery confirmation notice to buyer upon order fulfillment completion."""
    check_id = order_item_id or order_id or order_number
    if check_id and not force:
        status_check = check_notification_status(
            entity_type="ORDER_ITEM",
            entity_id=check_id,
            action="EMAIL_ORDER_DELIVERED",
            db=db,
        )
        if status_check.get("is_sent"):
            return True, f"Order delivery notification already sent for #{check_id}"

    content = build_order_delivered_email(
        customer_name=customer_name,
        order_number=order_number,
        item_name=item_name,
        delivery_date=delivery_date,
        carrier_name=carrier_name,
        tracking_number=tracking_number,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_ORDER_DELIVERED",
        entity_type="ORDER_ITEM",
        entity_id=check_id,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={
            "order_number": order_number,
            "item_name": item_name,
            "carrier_name": carrier_name,
            "tracking_number": tracking_number,
            "delivery_date": delivery_date,
        },
        db=db,
    )
    return success, msg


async def send_order_delivered_notification_async(
    customer_name: str,
    customer_email: str,
    order_number: str,
    item_name: str,
    delivery_date: str | None = None,
    carrier_name: str | None = None,
    tracking_number: str | None = None,
    order_item_id: int | str | None = None,
    order_id: int | str | None = None,
    db: Session | None = None,
    force: bool = False,
) -> tuple[bool, str]:
    """Asynchronously dispatch delivery confirmation notice for BackgroundTasks."""
    check_id = order_item_id or order_id or order_number
    if check_id and not force:
        status_check = check_notification_status(
            entity_type="ORDER_ITEM",
            entity_id=check_id,
            action="EMAIL_ORDER_DELIVERED",
            db=db,
        )
        if status_check.get("is_sent"):
            return True, f"Order delivery notification already sent for #{check_id}"

    content = build_order_delivered_email(
        customer_name=customer_name,
        order_number=order_number,
        item_name=item_name,
        delivery_date=delivery_date,
        carrier_name=carrier_name,
        tracking_number=tracking_number,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_ORDER_DELIVERED",
        entity_type="ORDER_ITEM",
        entity_id=check_id,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={
            "order_number": order_number,
            "item_name": item_name,
            "carrier_name": carrier_name,
            "tracking_number": tracking_number,
            "delivery_date": delivery_date,
        },
        db=db,
    )
    return success, msg


# =============================================================================
# 13. Support Query Acknowledgment Notifications
# =============================================================================

def send_support_query_acknowledgment_notification(
    customer_name: str,
    customer_email: str,
    ticket_reference: str | int,
    subject_text: str,
    message_snippet: str | None = None,
    query_id: int | str | None = None,
    db: Session | None = None,
) -> tuple[bool, str]:
    """Dispatch immediate ticket acknowledgment to customer upon submitting a support query."""
    check_id = query_id or ticket_reference
    if check_id:
        status_check = check_notification_status(
            entity_type="SUPPORT_QUERY",
            entity_id=check_id,
            action="EMAIL_SUPPORT_QUERY_ACK",
            db=db,
        )
        if status_check.get("is_sent"):
            return True, f"Support query acknowledgment already sent for #{check_id}"

    content = build_support_query_acknowledgment_email(
        customer_name=customer_name,
        ticket_reference=ticket_reference,
        subject_text=subject_text,
        message_snippet=message_snippet,
    )
    success, msg = send_email(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_SUPPORT_QUERY_ACK",
        entity_type="SUPPORT_QUERY",
        entity_id=check_id,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"ticket_reference": str(ticket_reference), "subject": subject_text},
        db=db,
    )
    return success, msg


async def send_support_query_acknowledgment_notification_async(
    customer_name: str,
    customer_email: str,
    ticket_reference: str | int,
    subject_text: str,
    message_snippet: str | None = None,
    query_id: int | str | None = None,
    db: Session | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch support ticket acknowledgment for BackgroundTasks."""
    check_id = query_id or ticket_reference
    if check_id:
        status_check = check_notification_status(
            entity_type="SUPPORT_QUERY",
            entity_id=check_id,
            action="EMAIL_SUPPORT_QUERY_ACK",
            db=db,
        )
        if status_check.get("is_sent"):
            return True, f"Support query acknowledgment already sent for #{check_id}"

    content = build_support_query_acknowledgment_email(
        customer_name=customer_name,
        ticket_reference=ticket_reference,
        subject_text=subject_text,
        message_snippet=message_snippet,
    )
    success, msg = await send_email_async(customer_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_SUPPORT_QUERY_ACK",
        entity_type="SUPPORT_QUERY",
        entity_id=check_id,
        recipient_email=customer_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"ticket_reference": str(ticket_reference), "subject": subject_text},
        db=db,
    )
    return success, msg


# =============================================================================
# 14. Password Reset Notifications
# =============================================================================

def send_password_reset_notification(
    user_name: str,
    user_email: str,
    reset_url: str,
    expire_minutes: int = 15,
    user_id: int | str | None = None,
    db: Session | None = None,
) -> tuple[bool, str]:
    """Dispatch password reset link to user. Never stores or logs plain reset token."""
    content = build_password_reset_email(
        user_name=user_name,
        reset_url=reset_url,
        expire_minutes=expire_minutes,
    )
    success, msg = send_email(user_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_PASSWORD_RESET",
        entity_type="USER",
        entity_id=user_id or user_email,
        recipient_email=user_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"user_id": str(user_id) if user_id else None, "expire_minutes": expire_minutes},
        db=db,
    )
    return success, msg


async def send_password_reset_notification_async(
    user_name: str,
    user_email: str,
    reset_url: str,
    expire_minutes: int = 15,
    user_id: int | str | None = None,
    db: Session | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch password reset link for BackgroundTasks."""
    content = build_password_reset_email(
        user_name=user_name,
        reset_url=reset_url,
        expire_minutes=expire_minutes,
    )
    success, msg = await send_email_async(user_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_PASSWORD_RESET",
        entity_type="USER",
        entity_id=user_id or user_email,
        recipient_email=user_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"user_id": str(user_id) if user_id else None, "expire_minutes": expire_minutes},
        db=db,
    )
    return success, msg


# =============================================================================
# 15. Verification Code Notifications
# =============================================================================

def send_verification_code_notification(
    user_name: str,
    target_email: str,
    code: str,
    purpose: str = "Email Verification",
    expire_minutes: int = 15,
    user_id: int | str | None = None,
    db: Session | None = None,
) -> tuple[bool, str]:
    """Dispatch verification code/OTP to user via Brevo email."""
    content = build_verification_code_email(
        user_name=user_name,
        code=code,
        purpose=purpose,
        expire_minutes=expire_minutes,
    )
    success, msg = send_email(target_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_VERIFICATION_CODE",
        entity_type="USER",
        entity_id=user_id or target_email,
        recipient_email=target_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"user_id": str(user_id) if user_id else None, "purpose": purpose, "expire_minutes": expire_minutes},
        db=db,
    )
    return success, msg


async def send_verification_code_notification_async(
    user_name: str,
    target_email: str,
    code: str,
    purpose: str = "Email Verification",
    expire_minutes: int = 15,
    user_id: int | str | None = None,
    db: Session | None = None,
) -> tuple[bool, str]:
    """Asynchronously dispatch verification code/OTP for BackgroundTasks."""
    content = build_verification_code_email(
        user_name=user_name,
        code=code,
        purpose=purpose,
        expire_minutes=expire_minutes,
    )
    success, msg = await send_email_async(target_email, content.subject, content.html, content.text)
    _record_email_audit_log(
        action="EMAIL_VERIFICATION_CODE",
        entity_type="USER",
        entity_id=user_id or target_email,
        recipient_email=target_email,
        subject=content.subject,
        success=success,
        status_message=msg,
        details={"user_id": str(user_id) if user_id else None, "purpose": purpose, "expire_minutes": expire_minutes},
        db=db,
    )
    return success, msg



def send_newsletter_confirmation_email(
    recipient_email: str,
    confirm_url: str,
    unsubscribe_url: str,
) -> tuple[bool, str]:
    """Send double opt-in confirmation email with unsubscribe link."""
    subject = "Confirm your MarketHub Newsletter subscription"
    html_content = (
        "<div style='font-family:sans-serif;max-width:560px;margin:0 auto;padding:24px;'>"
        "<h2 style='margin-bottom:12px;'>Confirm your MarketHub subscription</h2>"
        "<p style='color:#444;line-height:1.5;'>Thanks for signing up for MarketHub updates and curated deals. "
        "Click the button below to confirm your email address:</p>"
        f"<p style='margin:24px 0;'><a href='{confirm_url}' "
        "style='background:#16a34a;color:#fff;padding:12px 20px;border-radius:8px;text-decoration:none;font-weight:600;'>"
        "Confirm Subscription</a></p>"
        "<p style='color:#666;font-size:12px;'>This link expires in 24 hours. "
        f"If you didn't request this, you can safely ignore this email or <a href='{unsubscribe_url}'>unsubscribe</a>.</p>"
        "</div>"
    )
    text_content = (
        f"Confirm your MarketHub newsletter subscription: {confirm_url}\n\n"
        f"To unsubscribe at any time: {unsubscribe_url}\n"
    )
    return send_email(recipient_email, subject, html_content, text_content)
