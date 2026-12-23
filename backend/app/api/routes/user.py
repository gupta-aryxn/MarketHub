"""User Profile, Account Settings, Preferences, and Security Management routes."""

import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.core.config import MAX_IMAGE_UPLOAD_BYTES
from app.core.dependencies import get_current_user, get_db, rate_limit_auth, security
from app.core.security import (
    hash_password,
    revoke_all_user_refresh_tokens,
    revoke_token,
    verify_password,
)
from app.integrations.notifications import send_verification_code_notification
from app.models.cart import CartItem
from app.models.order import Order, OrderItem, ReturnRequest
from app.models.user import SellerApplication, User, UserAddress, VerificationCode
from app.models.wishlist import WishlistItem
from app.schemas.auth import (
    AccountDeletePrecheckResponse,
    AccountDeleteRequest,
    ChangePasswordRequest,
    EmailUpdateRequest,
    EmailUpdateVerify,
    MessageResponse,
    NotificationPreferencesResponse,
    NotificationPreferencesUpdate,
    PhoneUpdateRequest,
    PhoneUpdateVerify,
    UserProfileUpdate,
    UserResponse,
)
from app.services.product_service import detect_image_type

logger = logging.getLogger(__name__)

router = APIRouter()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AVATAR_UPLOAD_DIR = os.path.join(BASE_DIR, "uploads", "avatars")
os.makedirs(AVATAR_UPLOAD_DIR, exist_ok=True)

PHONE_REGEX = re.compile(r"^\+?[0-9]{10,15}$")


def _serialize_user_profile(user: User, db: Session) -> dict:
    """Helper to build complete UserResponse dictionary."""
    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .first()
    )
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role or "BUYER",
        "profile_picture_url": getattr(user, "profile_picture_url", None),
        "seller_approval_pending_ack": False,
        "has_seller_application": latest_app is not None,
        "seller_application_status": latest_app.status if latest_app else None,
        "seller_application_step": latest_app.current_step if latest_app else None,
        "phone": getattr(user, "phone", None),
        "gender": getattr(user, "gender", None),
        "date_of_birth": str(user.date_of_birth) if getattr(user, "date_of_birth", None) else None,
        "order_emails_enabled": getattr(user, "order_emails_enabled", True),
        "promotional_emails_enabled": getattr(user, "promotional_emails_enabled", False),
        "account_status": getattr(user, "account_status", "ACTIVE"),
        "has_password": user.hashed_password is not None,
        "has_google_linked": getattr(user, "google_sub", None) is not None,
        "created_at": user.created_at.isoformat() if getattr(user, "created_at", None) else None,
    }


# =============================================================================
# 1. Profile Retrieval & Basic Update
# =============================================================================

@router.get("/api/user/profile", response_model=UserResponse)
def get_user_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve full personal profile of the authenticated user."""
    return _serialize_user_profile(current_user, db)


@router.put("/api/user/profile", response_model=UserResponse)
def update_user_profile(
    payload: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update user personal details (name, gender, date of birth)."""
    prev_name = current_user.name
    prev_gender = current_user.gender
    prev_dob = current_user.date_of_birth.isoformat() if current_user.date_of_birth else None

    if payload.name is not None:
        clean_name = payload.name.strip()
        if len(clean_name) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Full name must contain at least 2 characters.",
            )
        current_user.name = clean_name

    if payload.gender is not None:
        clean_gender = payload.gender.strip().upper() if payload.gender.strip() else None
        current_user.gender = clean_gender

    if payload.date_of_birth is not None:
        dob_str = payload.date_of_birth.strip()
        if dob_str:
            try:
                parsed_dob = date.fromisoformat(dob_str)
                # Validation: DOB must be in past and within reasonable human range
                today = date.today()
                if parsed_dob >= today:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Date of birth must be in the past.",
                    )
                if (today.year - parsed_dob.year) > 120:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Invalid date of birth.",
                    )
                current_user.date_of_birth = parsed_dob
            except ValueError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid date format for date of birth. Expected YYYY-MM-DD.",
                )
        else:
            current_user.date_of_birth = None

    if current_user.role == "SELLER":
        from app.services.seller_service import log_seller_activity
        log_seller_activity(
            db=db,
            seller_id=current_user.id,
            actor_id=current_user.id,
            category="PROFILE",
            action="UPDATE_USER_PROFILE",
            entity_type="User",
            entity_id=current_user.id,
            entity_name=current_user.name,
            previous_values={"name": prev_name, "gender": prev_gender, "date_of_birth": prev_dob},
            new_values={
                "name": current_user.name,
                "gender": current_user.gender,
                "date_of_birth": current_user.date_of_birth.isoformat() if current_user.date_of_birth else None,
            },
        )

    db.commit()
    db.refresh(current_user)
    return _serialize_user_profile(current_user, db)


# =============================================================================
# 2. Profile Picture Upload & Removal
# =============================================================================

ALLOWED_IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MAX_AVATAR_SIZE = 5 * 1024 * 1024  # 5 MB


MAX_OTP_FAILED_ATTEMPTS = 5
_OTP_FAILED_ATTEMPTS: dict[int, int] = {}
_OTP_ATTEMPTS_LOCK = threading.Lock()


def _hash_otp_code(raw_code: str) -> str:
    """Compute SHA-256 hex digest of an OTP code so plaintext codes are never persisted."""
    return hashlib.sha256(raw_code.strip().encode("utf-8")).hexdigest()


def _record_otp_failure_and_maybe_invalidate(
    db: Session,
    record: VerificationCode,
    now: datetime,
) -> bool:
    """Increment failed attempt counter for an OTP record and invalidate it after 5 failures."""
    with _OTP_ATTEMPTS_LOCK:
        attempts = _OTP_FAILED_ATTEMPTS.get(record.id, 0) + 1
        if attempts >= MAX_OTP_FAILED_ATTEMPTS:
            _OTP_FAILED_ATTEMPTS.pop(record.id, None)
            record.used_at = now
            db.commit()
            return True
        _OTP_FAILED_ATTEMPTS[record.id] = attempts
        return False


def _clear_otp_failures(record_id: int) -> None:
    with _OTP_ATTEMPTS_LOCK:
        _OTP_FAILED_ATTEMPTS.pop(record_id, None)


@router.post("/api/user/profile-picture")
async def upload_profile_picture(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Upload and set avatar image for current user account."""
    file_bytes = await file.read(MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(file_bytes) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image size exceeds the 5 MB limit.",
        )
    if len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    ext = detect_image_type(file_bytes)
    if not ext or ext not in ("jpg", "jpeg", "png", "webp"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image format. Supported formats: JPEG, PNG, WebP.",
        )

    filename = f"avatar_{current_user.id}_{secrets.token_hex(8)}.{ext}"
    dest_path = os.path.join(AVATAR_UPLOAD_DIR, filename)

    with open(dest_path, "wb") as f:
        f.write(file_bytes)

    # Delete previous local avatar file if it was locally hosted
    old_avatar = getattr(current_user, "profile_picture_url", None)
    if old_avatar and old_avatar.startswith("/uploads/avatars/"):
        old_path = os.path.join(BASE_DIR, old_avatar.lstrip("/"))
        if os.path.exists(old_path) and os.path.abspath(old_path) != os.path.abspath(dest_path):
            try:
                os.remove(old_path)
            except Exception:
                pass

    current_user.profile_picture_url = f"/uploads/avatars/{filename}"

    if current_user.role == "SELLER":
        from app.services.seller_service import log_seller_activity
        log_seller_activity(
            db=db,
            seller_id=current_user.id,
            actor_id=current_user.id,
            category="PROFILE",
            action="UPDATE_PROFILE_PICTURE",
            entity_type="User",
            entity_id=current_user.id,
            entity_name=current_user.name,
            new_values={"profile_picture_url": current_user.profile_picture_url},
        )

    db.commit()
    db.refresh(current_user)

    return {
        "message": "Profile picture updated successfully.",
        "profile_picture_url": current_user.profile_picture_url,
    }


@router.delete("/api/user/profile-picture")
def remove_profile_picture(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove user avatar image."""
    old_avatar = getattr(current_user, "profile_picture_url", None)
    if old_avatar and old_avatar.startswith("/uploads/avatars/"):
        old_path = os.path.join(BASE_DIR, old_avatar.lstrip("/"))
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except Exception:
                pass

    current_user.profile_picture_url = None

    if current_user.role == "SELLER":
        from app.services.seller_service import log_seller_activity
        log_seller_activity(
            db=db,
            seller_id=current_user.id,
            actor_id=current_user.id,
            category="PROFILE",
            action="DELETE_PROFILE_PICTURE",
            entity_type="User",
            entity_id=current_user.id,
            entity_name=current_user.name,
            previous_values={"profile_picture_url": old_avatar},
            new_values={"profile_picture_url": None},
        )

    db.commit()
    db.refresh(current_user)

    return {"message": "Profile picture removed successfully."}


# =============================================================================
# 3. Email Update with Verification
# =============================================================================

@router.post("/api/user/email/request-update", response_model=MessageResponse)
@rate_limit_auth("5/minute")
def request_email_update(
    payload: EmailUpdateRequest,
    request: Request = None,
    background_tasks: BackgroundTasks = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Initiate email update by sending a 6-digit OTP verification code to the target new email."""
    clean_email = str(payload.new_email).strip().lower()

    if clean_email == current_user.email.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The requested email is already your current account email.",
        )

    existing = db.query(User).filter(func.lower(User.email) == clean_email, User.id != current_user.id).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This email address is already associated with another account.",
        )

    # Invalidate existing unused codes for this user & type
    now = datetime.now(timezone.utc)
    db.query(VerificationCode).filter(
        VerificationCode.user_id == current_user.id,
        VerificationCode.verification_type == "EMAIL_UPDATE",
        VerificationCode.used_at.is_(None),
    ).update({"used_at": now})

    # Generate 6-digit numeric OTP
    code = f"{secrets.randbelow(900000) + 100000}"

    record = VerificationCode(
        user_id=current_user.id,
        target=clean_email,
        code=_hash_otp_code(code),
        verification_type="EMAIL_UPDATE",
        expires_at=now + timedelta(minutes=15),
    )
    db.add(record)
    db.commit()

    if background_tasks is not None:
        background_tasks.add_task(
            send_verification_code_notification,
            user_name=current_user.name,
            target_email=clean_email,
            code=code,
            purpose="Email Update Verification",
            expire_minutes=15,
            user_id=current_user.id,
        )

    return {"message": f"Verification code sent to {clean_email}. Please enter it to verify."}


@router.post("/api/user/email/verify-update", response_model=UserResponse)
@rate_limit_auth("5/minute")
def verify_email_update(
    payload: EmailUpdateVerify,
    request: Request = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Verify code and apply new email address to user account."""
    clean_email = str(payload.new_email).strip().lower()
    clean_code = payload.code.strip()
    now = datetime.now(timezone.utc)

    record = (
        db.query(VerificationCode)
        .filter(
            VerificationCode.user_id == current_user.id,
            VerificationCode.target == clean_email,
            VerificationCode.verification_type == "EMAIL_UPDATE",
            VerificationCode.used_at.is_(None),
        )
        .order_by(VerificationCode.id.desc())
        .first()
    )

    if not record:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used verification code.",
        )

    exp = record.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired. Please request a new one.",
        )

    if not hmac.compare_digest(record.code, _hash_otp_code(clean_code)):
        invalidated = _record_otp_failure_and_maybe_invalidate(db, record, now)
        if invalidated:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Too many failed verification attempts. Please request a new code.",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used verification code.",
        )

    # Double check uniqueness before final commit
    conflict = db.query(User).filter(func.lower(User.email) == clean_email, User.id != current_user.id).first()
    if conflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This email address was recently registered by another account.",
        )

    _clear_otp_failures(record.id)
    current_user.email = clean_email
    record.used_at = now
    db.commit()
    db.refresh(current_user)

    return _serialize_user_profile(current_user, db)


# =============================================================================
# 4. Phone Number Update with OTP Verification
# =============================================================================

@router.post("/api/user/phone/request-update", response_model=MessageResponse)
@rate_limit_auth("5/minute")
def request_phone_update(
    payload: PhoneUpdateRequest,
    request: Request = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send an OTP code to verify and link a new phone number."""
    raw_phone = re.sub(r"[\s\-]", "", payload.new_phone.strip())
    if not PHONE_REGEX.match(raw_phone):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid phone number format. Must contain 10-15 digits.",
        )

    now = datetime.now(timezone.utc)
    db.query(VerificationCode).filter(
        VerificationCode.user_id == current_user.id,
        VerificationCode.verification_type == "PHONE_UPDATE",
        VerificationCode.used_at.is_(None),
    ).update({"used_at": now})

    # Generate 6-digit numeric OTP
    otp = f"{secrets.randbelow(900000) + 100000}"

    record = VerificationCode(
        user_id=current_user.id,
        target=raw_phone,
        code=_hash_otp_code(otp),
        verification_type="PHONE_UPDATE",
        expires_at=now + timedelta(minutes=10),
    )
    db.add(record)
    db.commit()

    logger.info("Phone verification OTP generated for user #%s", current_user.id)

    # In development/test mode, or if SMS provider not configured, returns confirmation
    return {"message": f"OTP sent to {raw_phone}. Please enter the 6-digit code to verify."}


@router.post("/api/user/phone/verify-update", response_model=UserResponse)
@rate_limit_auth("5/minute")
def verify_phone_update(
    payload: PhoneUpdateVerify,
    request: Request = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Verify phone OTP and update user phone number."""
    raw_phone = re.sub(r"[\s\-]", "", payload.new_phone.strip())
    clean_code = payload.code.strip()
    now = datetime.now(timezone.utc)

    record = (
        db.query(VerificationCode)
        .filter(
            VerificationCode.user_id == current_user.id,
            VerificationCode.target == raw_phone,
            VerificationCode.verification_type == "PHONE_UPDATE",
            VerificationCode.used_at.is_(None),
        )
        .order_by(VerificationCode.id.desc())
        .first()
    )

    if not record:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired phone verification OTP.",
        )

    exp = record.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Phone verification OTP has expired. Please request a new one.",
        )

    if not hmac.compare_digest(record.code, _hash_otp_code(clean_code)):
        invalidated = _record_otp_failure_and_maybe_invalidate(db, record, now)
        if invalidated:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Too many failed verification attempts. Please request a new OTP.",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired phone verification OTP.",
        )

    _clear_otp_failures(record.id)
    current_user.phone = raw_phone
    record.used_at = now
    db.commit()
    db.refresh(current_user)

    return _serialize_user_profile(current_user, db)


# =============================================================================
# 5. Security & Session Settings
# =============================================================================

@router.post("/api/user/change-password", response_model=MessageResponse)
@rate_limit_auth("5/minute")
def change_password(
    payload: ChangePasswordRequest,
    request: Request = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change account password with current password verification and password policy checks."""
    # If account has an existing password set, current_password is mandatory
    if current_user.hashed_password:
        if not payload.current_password or not verify_password(payload.current_password, current_user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect.",
            )

    new_pwd = payload.new_password
    if len(new_pwd) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 8 characters long.",
        )

    # Basic strength check: requires at least 1 digit or symbol
    if not any(ch.isdigit() or not ch.isalnum() for ch in new_pwd):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must include at least one number or special character.",
        )

    if current_user.hashed_password and verify_password(new_pwd, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password cannot be identical to your current password.",
        )

    now = datetime.now(timezone.utc)
    current_user.hashed_password = hash_password(new_pwd)
    current_user.password_changed_at = now
    revoke_all_user_refresh_tokens(db, current_user.id, reason="password_changed")

    if current_user.role == "SELLER":
        from app.services.seller_service import log_seller_activity
        log_seller_activity(
            db=db,
            seller_id=current_user.id,
            actor_id=current_user.id,
            category="SECURITY",
            action="CHANGE_PASSWORD",
            entity_type="User",
            entity_id=current_user.id,
            entity_name=current_user.name,
            new_values={"status": "PASSWORD_CHANGED"},
        )

    db.commit()

    return {"message": "Password changed successfully. Other active sessions have been revoked."}


@router.post("/api/user/logout-all-devices", response_model=MessageResponse)
def logout_all_devices(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Terminate and invalidate all active sessions/tokens across all browsers and devices."""
    now = datetime.now(timezone.utc)
    current_user.tokens_revoked_at = now
    revoke_all_user_refresh_tokens(db, current_user.id, reason="logout_all")
    db.commit()

    # Also blacklist the current access token
    if credentials and credentials.credentials:
        revoke_token(credentials.credentials, db=db)

    return {"message": "All devices and sessions have been logged out successfully."}


# =============================================================================
# 6. Email Notification Preferences
# =============================================================================

@router.get("/api/user/notification-preferences", response_model=NotificationPreferencesResponse)
def get_notification_preferences(
    current_user: User = Depends(get_current_user),
):
    """Get current email notification preferences."""
    return {
        "order_emails_enabled": getattr(current_user, "order_emails_enabled", True),
        "promotional_emails_enabled": getattr(current_user, "promotional_emails_enabled", False),
    }


@router.put("/api/user/notification-preferences", response_model=NotificationPreferencesResponse)
def update_notification_preferences(
    payload: NotificationPreferencesUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update order-related and promotional email notification preferences."""
    prev_order = getattr(current_user, "order_emails_enabled", True)
    prev_promo = getattr(current_user, "promotional_emails_enabled", False)
    current_user.order_emails_enabled = payload.order_emails_enabled
    current_user.promotional_emails_enabled = payload.promotional_emails_enabled

    if current_user.role == "SELLER":
        from app.services.seller_service import log_seller_activity
        log_seller_activity(
            db=db,
            seller_id=current_user.id,
            actor_id=current_user.id,
            category="SETTINGS",
            action="UPDATE_NOTIFICATION_PREFERENCES",
            entity_type="NotificationPreferences",
            entity_id=current_user.id,
            entity_name=f"Preferences for {current_user.name}",
            previous_values={
                "order_emails_enabled": prev_order,
                "promotional_emails_enabled": prev_promo,
            },
            new_values={
                "order_emails_enabled": current_user.order_emails_enabled,
                "promotional_emails_enabled": current_user.promotional_emails_enabled,
            },
        )

    db.commit()
    db.refresh(current_user)

    return {
        "order_emails_enabled": current_user.order_emails_enabled,
        "promotional_emails_enabled": current_user.promotional_emails_enabled,
    }


# =============================================================================
# 7. Safe Account Deactivation & Deletion
# =============================================================================

@router.get("/api/user/delete-account/precheck", response_model=AccountDeletePrecheckResponse)
def precheck_account_deletion(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Evaluate whether user is eligible for account deletion or blocked by active commitments."""
    blockers = []
    warnings = []

    # 1. Buyer: Active / In-transit Orders
    active_orders = (
        db.query(Order)
        .filter(
            Order.buyer_id == current_user.id,
            Order.status.in_(["CONFIRMED", "PENDING", "PROCESSING", "SHIPPED"]),
        )
        .all()
    )
    pending_orders_count = len(active_orders)
    if pending_orders_count > 0:
        blockers.append(
            f"You have {pending_orders_count} active order(s) currently being processed or shipped. "
            "Please wait until your orders are delivered or cancelled before deleting your account."
        )

    # 2. Buyer: Active Returns / Replacements
    active_returns = (
        db.query(ReturnRequest)
        .filter(
            ReturnRequest.buyer_id == current_user.id,
            ReturnRequest.status.in_([
                "PENDING",
                "REQUESTED",
                "APPROVED",
                "PICKUP_SCHEDULED",
                "IN_TRANSIT",
                "INSPECTION_PENDING",
                "REPLACEMENT_PROCESSING",
            ]),
        )
        .all()
    )
    active_returns_count = len(active_returns)
    if active_returns_count > 0:
        blockers.append(
            f"You have {active_returns_count} return/replacement request(s) in progress. "
            "Please wait for your returns to be resolved before deleting your account."
        )

    # 3. Seller: Open unfulfilled orders or open returns
    if current_user.role == "SELLER":
        unfulfilled_items = (
            db.query(OrderItem)
            .filter(
                OrderItem.seller_id == current_user.id,
                OrderItem.fulfillment_status.in_(["PENDING", "PROCESSING"]),
            )
            .count()
        )
        if unfulfilled_items > 0:
            blockers.append(
                f"You have {unfulfilled_items} unfulfilled customer order(s) awaiting fulfillment in your boutique. "
                "Fulfill or cancel them prior to account deletion."
            )

        seller_open_returns = (
            db.query(ReturnRequest)
            .filter(
                ReturnRequest.seller_id == current_user.id,
                ReturnRequest.status.in_([
                    "PENDING",
                    "REQUESTED",
                    "APPROVED",
                    "PICKUP_SCHEDULED",
                    "IN_TRANSIT",
                    "INSPECTION_PENDING",
                    "REPLACEMENT_PROCESSING",
                ]),
            )
            .count()
        )
        if seller_open_returns > 0:
            blockers.append(
                f"You have {seller_open_returns} active customer return case(s) requiring merchant attention."
            )

    # 4. Admin: Prevent deleting the last remaining active administrator
    if current_user.role == "ADMIN":
        other_admins = (
            db.query(User)
            .filter(
                User.role == "ADMIN",
                User.account_status == "ACTIVE",
                User.id != current_user.id,
            )
            .count()
        )
        if other_admins == 0:
            blockers.append(
                "You are the sole active administrator on MarketHub. "
                "Designate another administrator before deleting this account."
            )

    # Warnings for informational clarity
    warnings.append("All saved delivery addresses will be permanently deleted.")
    warnings.append("Active shopping carts and saved wishlists will be cleared.")
    warnings.append("Past completed order transaction records will be retained for accounting and compliance, but personal profile info will be anonymized.")

    can_delete = len(blockers) == 0

    return {
        "can_delete": can_delete,
        "blockers": blockers,
        "warnings": warnings,
        "pending_orders_count": pending_orders_count,
        "active_returns_count": active_returns_count,
        "requires_password": current_user.hashed_password is not None,
    }


@router.post("/api/user/delete-account", response_model=MessageResponse)
def delete_user_account(
    payload: AccountDeleteRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Safely deactivate and anonymize user account after verifying security credentials and obligations."""
    # 1. Check deletion blockers
    precheck = precheck_account_deletion(current_user=current_user, db=db)
    if not precheck["can_delete"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="; ".join(precheck["blockers"]),
        )

    # 2. Verify password or confirmation
    if current_user.hashed_password:
        if not payload.password or not verify_password(payload.password, current_user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect account password provided for account deletion.",
            )
    else:
        # For Google OAuth users with no password set, verify explicit email match or OTP
        confirm_text = payload.confirmation.strip()
        if confirm_text != current_user.email and confirm_text.upper() != "DELETE":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please type 'DELETE' or your exact account email to confirm account deletion.",
            )

    # 3. Verify confirmation keyword
    if payload.confirmation.strip().upper() != "DELETE" and payload.confirmation.strip() != current_user.email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please type 'DELETE' or your account email to confirm deactivation.",
        )

    now = datetime.now(timezone.utc)

    # 4. Anonymize user record
    current_user.account_status = "DEACTIVATED"
    current_user.deleted_at = now
    current_user.name = "Deactivated User"
    current_user.email = f"deleted_{current_user.id}_{secrets.token_hex(4)}@deleted.markethub.local"
    current_user.phone = None
    current_user.gender = None
    current_user.date_of_birth = None
    current_user.profile_picture_url = None
    current_user.google_sub = None
    current_user.hashed_password = None
    current_user.tokens_revoked_at = now
    revoke_all_user_refresh_tokens(db, current_user.id, reason="account_deleted")

    # 5. Remove personal delivery addresses
    db.query(UserAddress).filter(UserAddress.user_id == current_user.id).delete()

    # 6. Clear shopping cart and wishlist
    if current_user.cart:
        db.query(CartItem).filter(CartItem.cart_id == current_user.cart.id).delete()
    if current_user.wishlist:
        db.query(WishlistItem).filter(WishlistItem.wishlist_id == current_user.wishlist.id).delete()

    # 7. Update seller application if applicable
    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == current_user.id)
        .order_by(SellerApplication.created_at.desc())
        .first()
    )
    if latest_app:
        latest_app.status = "DEACTIVATED"

    # 8. Revoke current token
    if credentials and credentials.credentials:
        revoke_token(credentials.credentials, db=db)

    db.commit()

    return {"message": "Account has been successfully deactivated and personal data anonymized."}
