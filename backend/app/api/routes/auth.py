"""MarketHub API Route Handler."""

import hashlib
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.core.config import (
    RATE_LIMIT_LOGIN,
    RATE_LIMIT_SIGNUP,
    REFRESH_COOKIE_NAME,
)
from app.core.dependencies import (
    get_current_user,
    rate_limit_auth,
    record_admin_audit,
    security,
)
from app.core.security import (
    clear_refresh_cookie,
    compute_token_hash,
    create_access_token,
    decode_access_token,
    hash_password,
    issue_refresh_token,
    revoke_all_user_refresh_tokens,
    revoke_refresh_family,
    revoke_token,
    set_refresh_cookie,
    verify_password,
)
from app.db.session import get_db
from app.integrations.notifications import (
    send_password_reset_notification,
    send_welcome_notification,
)
from app.models import (
    PasswordResetToken,
    RefreshToken,
    SellerApplication,
    User,
)
from app.schemas import (
    AuthResponse,
    GoogleAuthRequest,
    MessageResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    PasswordResetVerify,
    UserCreate,
    UserLogin,
    UserResponse,
)
from app.services.google_auth_service import (
    GoogleAuthVerificationError,
    verify_google_id_token,
)

logger = logging.getLogger(__name__)

router = APIRouter()



@router.post(
    "/api/auth/signup",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
@rate_limit_auth(RATE_LIMIT_SIGNUP)
def signup(
    request: Request = None,
    response: Response = None,
    user_data: UserCreate = None,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
):
    """Register a new user account with hashed password and return access token."""
    existing_user = db.query(User).filter(User.email == user_data.email).first()

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email is already registered",
        )

    new_user = User(
        name=user_data.name,
        email=user_data.email,
        hashed_password=hash_password(user_data.password),
        role="BUYER",
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    # Dispatch welcome email safely via BackgroundTasks strictly post-commit
    if background_tasks is not None:
        user_name_snapshot = str(new_user.name)
        user_email_snapshot = str(new_user.email)
        background_tasks.add_task(send_welcome_notification, user_name_snapshot, user_email_snapshot)

    token = create_access_token(new_user.id)
    ua = request.headers.get("user-agent") if request else None
    ip = request.client.host if request and request.client else None
    raw_refresh, _ = issue_refresh_token(db, new_user.id, user_agent=ua, ip_address=ip)
    db.commit()
    if response is not None:
        set_refresh_cookie(response, raw_refresh)

    return {
        "access_token": token,
        "token_type": "bearer",
        "message": "User created successfully",
        "user": new_user,
    }


@router.post("/api/auth/login", response_model=AuthResponse)
@rate_limit_auth(RATE_LIMIT_LOGIN)
def login(
    request: Request = None,
    response: Response = None,
    user_data: UserLogin = None,
    context: str | None = Query(None, description="Authentication entry point: 'home' or 'seller'"),
    db: Session = Depends(get_db),
):
    """Authenticate an account according to the selected entry point's role policy."""
    clean_email = (user_data.email or "").strip().lower()
    user = db.query(User).filter(func.lower(User.email) == clean_email).first()

    if not user or not verify_password(user_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Validate deleted_at / soft-deletion
    if getattr(user, "deleted_at", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deleted or deactivated.",
        )

    # Validate account_status
    if getattr(user, "account_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been suspended or deactivated.",
        )

    user_role = (user.role or "BUYER").upper()

    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .first()
    )

    query_context = context if isinstance(context, str) else None
    requested_context = query_context if query_context is not None else user_data.context
    login_context = "home" if requested_context is None else requested_context.strip().lower()
    if login_context == "become-a-seller":
        login_context = "seller"
    if login_context not in ("home", "seller"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid login entry point.",
        )

    # Sync legacy BUYER accounts with applications/drafts to SELLER
    if user_role == "BUYER" and latest_app:
        user.role = "SELLER"
        user_role = "SELLER"
        db.commit()

    application_status = (latest_app.status or "").upper() if latest_app else ""
    is_allowed_login = (
        user_role == "ADMIN"
        or (
            login_context == "home"
            and (
                user_role == "BUYER"
                or (user_role == "SELLER" and application_status == "APPROVED")
            )
        )
        or (
            login_context == "seller"
            and user_role == "SELLER"
            and application_status in ("APPROVED", "DRAFT", "PENDING", "REJECTED")
        )
    )
    if not is_allowed_login:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not allowed to log in here.",
        )

    token = create_access_token(user.id)

    if user.role == "ADMIN":
        record_admin_audit(
            db=db,
            admin_user=user,
            action="ADMIN_LOGIN",
            entity_type="AUTH",
            entity_id=user.id,
            previous_value=None,
            new_value={"email": user.email, "role": user.role},
            reason=f"Administrator {user.name} logged in successfully",
            request=request,
        )
        db.commit()

    ua = request.headers.get("user-agent") if request else None
    ip = request.client.host if request and request.client else None
    raw_refresh, _ = issue_refresh_token(db, user.id, user_agent=ua, ip_address=ip)
    db.commit()
    if response is not None:
        set_refresh_cookie(response, raw_refresh)

    return {
        "access_token": token,
        "token_type": "bearer",
        "message": "Login successful",
        "user": {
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
            "account_status": getattr(user, "account_status", "ACTIVE") or "ACTIVE",
            "has_password": user.hashed_password is not None,
            "has_google_linked": getattr(user, "google_sub", None) is not None,
            "created_at": user.created_at.isoformat() if getattr(user, "created_at", None) else None,
        },
    }


@router.post("/api/auth/google", response_model=AuthResponse)
@rate_limit_auth(RATE_LIMIT_LOGIN)
def google_auth(
    request: Request = None,
    response: Response = None,
    auth_data: GoogleAuthRequest = None,
    context: str | None = Query(None, description="Authentication entry point: 'home' or 'seller'"),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
):
    """Authenticate or register a user using a Google Identity Services ID token."""
    if not auth_data or not auth_data.id_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google ID token is required.",
        )

    try:
        token_claims = verify_google_id_token(auth_data.id_token)
    except GoogleAuthVerificationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.message,
        )

    google_sub = token_claims["sub"]
    email = token_claims["email"]
    name = token_claims["name"]
    picture = token_claims["picture"]

    # 1. Determine and validate requested entry point context early
    query_context = context if isinstance(context, str) else None
    requested_context = query_context if query_context is not None else (auth_data.context if auth_data else None)
    login_context = "home" if requested_context is None else requested_context.strip().lower()
    if login_context == "become-a-seller":
        login_context = "seller"
    if login_context not in ("home", "seller"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid login entry point.",
        )

    # 2. Lookup user by google_sub first
    user = db.query(User).filter(User.google_sub == google_sub).first()
    is_new_user = False

    if not user:
        # Check by email for existing account
        existing_user = db.query(User).filter(func.lower(User.email) == email).first()
        if existing_user:
            # Critical Security Rule: Never automatically link existing accounts based solely on email matching.
            # Require authenticated session or password reauthentication.

            # Check for authenticated session via Authorization Bearer header
            is_authenticated = False
            auth_header = request.headers.get("authorization") if request else None
            if auth_header and auth_header.lower().startswith("bearer "):
                bearer_token = auth_header.split(" ", 1)[1].strip()
                try:
                    payload = decode_access_token(bearer_token, db=db)
                    if payload.get("sub") == str(existing_user.id):
                        is_authenticated = True
                except Exception as exc:
                    logger.debug("Bearer token ignored during Google account link check: %s", type(exc).__name__)

            # Check for password reauthentication in payload
            if not is_authenticated and auth_data and auth_data.password:
                if existing_user.hashed_password and verify_password(auth_data.password, existing_user.hashed_password):
                    is_authenticated = True
                else:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Invalid password provided for existing account linking.",
                    )

            if not is_authenticated:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with this email already exists. To link your Google account, please sign in with your email and password first, or provide your account password to authorize linking.",
                )

            # Account linking authorized: securely bind google_sub and preserve existing password and roles
            existing_user.google_sub = google_sub
            if not existing_user.profile_picture_url and picture:
                existing_user.profile_picture_url = picture
            db.commit()
            db.refresh(existing_user)
            user = existing_user
        else:
            # New user registration:
            # Strictly reject new registrations from seller context (sellers must apply through established flow)
            if login_context == "seller":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You are not allowed to log in here. New seller accounts must submit an application first.",
                )

            # Create new user: Strictly defaults to BUYER role
            is_new_user = True
            user = User(
                name=name,
                email=email,
                hashed_password=None,
                role="BUYER",
                google_sub=google_sub,
                profile_picture_url=picture,
                account_status="ACTIVE",
            )
            db.add(user)
            db.commit()
            db.refresh(user)

            # Schedule welcome email post-commit
            if background_tasks is not None:
                user_name_snapshot = str(user.name)
                user_email_snapshot = str(user.email)
                background_tasks.add_task(send_welcome_notification, user_name_snapshot, user_email_snapshot)
    else:
        # Existing linked user: update profile picture if missing
        if not user.profile_picture_url and picture:
            user.profile_picture_url = picture
            db.commit()
            db.refresh(user)

    # 3. Check account status & deletion
    if getattr(user, "deleted_at", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deleted or deactivated.",
        )

    if getattr(user, "account_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been suspended or deactivated.",
        )

    # 4. Enforce entry point context policy and preserve existing roles
    user_role = (user.role or "BUYER").upper()

    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .first()
    )

    # Sync legacy BUYER accounts with applications/drafts to SELLER
    if user_role == "BUYER" and latest_app:
        user.role = "SELLER"
        user_role = "SELLER"
        db.commit()

    application_status = (latest_app.status or "").upper() if latest_app else ""
    is_allowed_login = (
        user_role == "ADMIN"
        or (
            login_context == "home"
            and (
                user_role == "BUYER"
                or (user_role == "SELLER" and application_status == "APPROVED")
            )
        )
        or (
            login_context == "seller"
            and user_role == "SELLER"
            and application_status in ("APPROVED", "DRAFT", "PENDING", "REJECTED")
        )
    )
    if not is_allowed_login:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not allowed to log in here.",
        )

    token = create_access_token(user.id)

    if user.role == "ADMIN":
        record_admin_audit(
            db=db,
            admin_user=user,
            action="ADMIN_LOGIN",
            entity_type="AUTH",
            entity_id=user.id,
            previous_value=None,
            new_value={"email": user.email, "role": user.role},
            reason=f"Administrator {user.name} logged in successfully",
            request=request,
        )
        db.commit()

    ua = request.headers.get("user-agent") if request else None
    ip = request.client.host if request and request.client else None
    raw_refresh, _ = issue_refresh_token(db, user.id, user_agent=ua, ip_address=ip)
    db.commit()
    if response is not None:
        set_refresh_cookie(response, raw_refresh)

    return {
        "access_token": token,
        "token_type": "bearer",
        "message": "User registered successfully" if is_new_user else "Login successful",
        "user": {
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
            "account_status": getattr(user, "account_status", "ACTIVE") or "ACTIVE",
            "has_password": user.hashed_password is not None,
            "has_google_linked": getattr(user, "google_sub", None) is not None,
            "created_at": user.created_at.isoformat() if getattr(user, "created_at", None) else None,
        },
    }


@router.get("/api/auth/me", response_model=UserResponse)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the profile details of the currently authenticated user."""
    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == current_user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .first()
    )
    if current_user.role == "BUYER" and latest_app:
        current_user.role = "SELLER"
        db.commit()

    return {
        "id": current_user.id,
        "name": current_user.name,
        "email": current_user.email,
        "role": current_user.role or "BUYER",
        "profile_picture_url": getattr(current_user, "profile_picture_url", None),
        "seller_approval_pending_ack": False,
        "has_seller_application": latest_app is not None,
        "seller_application_status": latest_app.status if latest_app else None,
        "seller_application_step": latest_app.current_step if latest_app else None,
        "phone": getattr(current_user, "phone", None),
        "gender": getattr(current_user, "gender", None),
        "date_of_birth": str(current_user.date_of_birth) if getattr(current_user, "date_of_birth", None) else None,
        "order_emails_enabled": getattr(current_user, "order_emails_enabled", True),
        "promotional_emails_enabled": getattr(current_user, "promotional_emails_enabled", False),
        "account_status": getattr(current_user, "account_status", "ACTIVE"),
        "has_password": current_user.hashed_password is not None,
        "has_google_linked": getattr(current_user, "google_sub", None) is not None,
        "created_at": current_user.created_at.isoformat() if getattr(current_user, "created_at", None) else None,
    }


def _validate_cookie_origin(request: Request | None, *, require_in_prod: bool = False) -> None:
    """Validate Origin (or Referer origin) against allowed CORS origins for cookie-authenticated endpoints."""
    if request is None:
        return

    from app.core.config import get_cors_settings

    raw_origin = (request.headers.get("origin") or "").strip()
    if not raw_origin:
        referer = (request.headers.get("referer") or "").strip()
        if referer:
            parsed_ref = urlparse(referer)
            if parsed_ref.scheme and parsed_ref.netloc:
                raw_origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}"

    env_mode = os.getenv("ENVIRONMENT", "development").strip().lower()
    if not raw_origin:
        if require_in_prod and env_mode == "production":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Origin or Referer header is required in production.",
            )
        return

    allowed_origins, origin_regex = get_cors_settings(env_mode, os.getenv("CORS_ORIGINS", ""))
    is_allowed = raw_origin in allowed_origins or (
        origin_regex is not None and re.match(origin_regex, raw_origin) is not None
    )
    if not is_allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origin not allowed for cookie-authenticated request.",
        )


@router.post("/api/auth/refresh")
@rate_limit_auth("20/minute")
def refresh_access_token(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Rotate HttpOnly refresh token with reuse detection and issue a fresh short-lived access token."""
    _validate_cookie_origin(request, require_in_prod=True)
    raw_token = (request.cookies.get(REFRESH_COOKIE_NAME) or "").strip()
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token cookie is missing.",
        )

    token_hash = compute_token_hash(raw_token)
    token_row = (
        db.query(RefreshToken)
        .filter(RefreshToken.token_hash == token_hash)
        .with_for_update()
        .first()
    )
    if not token_row:
        clear_refresh_cookie(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        )

    # Reuse Detection: presenting an already-revoked token revokes the entire session family
    if token_row.revoked_at is not None:
        revoke_refresh_family(db, token_row.family_id, reason="reuse_detected")
        db.commit()
        clear_refresh_cookie(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token reuse detected. Please sign in again.",
        )

    now = datetime.now(timezone.utc)
    exp = token_row.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp <= now:
        token_row.revoked_at = now
        token_row.revoked_reason = "expired"
        db.commit()
        clear_refresh_cookie(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired. Please sign in again.",
        )

    user = db.query(User).filter(User.id == token_row.user_id).first()
    if (
        not user
        or getattr(user, "deleted_at", None) is not None
        or getattr(user, "account_status", "ACTIVE") != "ACTIVE"
    ):
        revoke_refresh_family(db, token_row.family_id, reason="user_inactive")
        db.commit()
        clear_refresh_cookie(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive.",
        )

    created_at = token_row.created_at or now
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    for cutoff in (getattr(user, "password_changed_at", None), getattr(user, "tokens_revoked_at", None)):
        if cutoff is not None:
            c_dt = cutoff if cutoff.tzinfo is not None else cutoff.replace(tzinfo=timezone.utc)
            if created_at <= c_dt:
                revoke_refresh_family(db, token_row.family_id, reason="session_invalidated")
                db.commit()
                clear_refresh_cookie(response)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session invalidated. Please sign in again.",
                )

    # Atomic Rotation
    token_row.revoked_at = now
    token_row.revoked_reason = "rotated"
    ua = request.headers.get("user-agent")
    ip = request.client.host if request.client else None
    new_raw, new_row = issue_refresh_token(
        db,
        user.id,
        family_id=token_row.family_id,
        parent_id=token_row.id,
        user_agent=ua,
        ip_address=ip,
    )
    token_row.replaced_by_id = new_row.id
    db.commit()

    set_refresh_cookie(response, new_raw)
    return {
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
    }


@router.post("/api/auth/logout", response_model=MessageResponse)
def logout(
    request: Request = None,
    response: Response = None,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
):
    """Revoke the current JWT access token so it cannot be reused."""
    if request is not None:
        has_refresh_cookie = bool((request.cookies.get(REFRESH_COOKIE_NAME) or "").strip())
        _validate_cookie_origin(request, require_in_prod=has_refresh_cookie)
    if credentials and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials)
            user_id = payload.get("sub")
            if user_id:
                user = db.query(User).filter(User.id == int(user_id)).first()
                if user and user.role == "ADMIN":
                    record_admin_audit(
                        db=db,
                        admin_user=user,
                        action="ADMIN_LOGOUT",
                        entity_type="AUTH",
                        entity_id=user.id,
                        previous_value=None,
                        new_value=None,
                        reason=f"Administrator {user.name} logged out",
                        request=request,
                    )
                    db.commit()
        except Exception as exc:
            logger.debug("Skipping admin audit decode on logout: %s", type(exc).__name__)
        revoke_token(credentials.credentials, db=db)
    if request is not None:
        raw_refresh = (request.cookies.get(REFRESH_COOKIE_NAME) or "").strip()
        if raw_refresh:
            row = (
                db.query(RefreshToken)
                .filter(RefreshToken.token_hash == compute_token_hash(raw_refresh))
                .first()
            )
            if row:
                revoke_refresh_family(db, row.family_id, reason="logout")
                db.commit()
    if response is not None:
        clear_refresh_cookie(response)
    return {"message": "Successfully logged out"}


@router.post("/api/auth/google/link", response_model=MessageResponse)
def link_google_account(
    link_data: GoogleAuthRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Securely link a Google Identity Services account to the authenticated user."""
    if not link_data or not link_data.id_token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Google ID token is required.")

    token_claims = verify_google_id_token(link_data.id_token)
    google_sub = token_claims["sub"]
    picture = token_claims["picture"]

    # Check if this Google sub is already linked to a different account
    existing_owner = db.query(User).filter(User.google_sub == google_sub).first()
    if existing_owner and existing_owner.id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Google account is already linked to another user account.",
        )

    current_user.google_sub = google_sub
    if not current_user.profile_picture_url and picture:
        current_user.profile_picture_url = picture
    db.commit()
    return {"message": "Google account linked successfully"}


@router.post("/api/auth/google/unlink", response_model=MessageResponse)
def unlink_google_account(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Unlink Google account from current user (requires password to already be set)."""
    if not current_user.hashed_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot unlink Google account without a password set. Please set an account password first.",
        )
    current_user.google_sub = None
    db.commit()
    return {"message": "Google account unlinked successfully"}


# =============================================================================
# Password Reset Workflows
# =============================================================================

@router.post("/api/auth/password-reset/request", response_model=MessageResponse)
@rate_limit_auth("5/minute")
def request_password_reset(
    reset_data: PasswordResetRequest,
    request: Request = None,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
):
    """Initiate a secure password reset request.
    
    Generates a cryptographically random token, stores its SHA-256 digest with an expiration
    timestamp, and dispatches instructions via transactional Brevo email.
    Always returns a generic success message to prevent account/email enumeration.
    """
    clean_email = str(reset_data.email).strip().lower()
    user = db.query(User).filter(func.lower(User.email) == clean_email).first()

    if user and user.account_status == "ACTIVE":
        # Invalidate any previously unexpired tokens for this user
        now = datetime.now(timezone.utc)
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        ).update({"used_at": now})

        # Generate cryptographically secure token
        raw_token = secrets.token_urlsafe(32)
        token_digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

        reset_record = PasswordResetToken(
            user_id=user.id,
            token_hash=token_digest,
            expires_at=now + timedelta(minutes=15),
        )
        db.add(reset_record)
        db.commit()

        if background_tasks is not None:
            frontend_url = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
            reset_url = f"{frontend_url}/reset-password?token={raw_token}"
            background_tasks.add_task(
                send_password_reset_notification,
                user_name=user.name,
                user_email=user.email,
                reset_url=reset_url,
                expire_minutes=15,
                user_id=user.id,
            )

    return {"message": "If this email is registered in MarketHub, password reset instructions have been sent."}


@router.post("/api/auth/password-reset/verify", response_model=MessageResponse)
@rate_limit_auth("10/minute")
def verify_password_reset_token(
    verify_data: PasswordResetVerify,
    request: Request = None,
    db: Session = Depends(get_db),
):
    """Validate whether a password reset token is active, unused, and not expired."""
    raw_token = verify_data.token.strip()
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset token is required.",
        )

    token_digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)

    token_record = (
        db.query(PasswordResetToken)
        .filter(PasswordResetToken.token_hash == token_digest)
        .with_for_update()
        .first()
    )

    if not token_record or token_record.used_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    exp = token_record.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset token has expired. Please request a new link.",
        )

    return {"message": "Password reset token is valid."}


@router.post("/api/auth/password-reset/confirm", response_model=MessageResponse)
@rate_limit_auth("10/minute")
def confirm_password_reset(
    confirm_data: PasswordResetConfirm,
    request: Request = None,
    db: Session = Depends(get_db),
):
    """Finalize password reset by validating token, updating hashed password, and revoking active sessions."""
    raw_token = confirm_data.token.strip()
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset token is required.",
        )

    token_digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)

    token_record = (
        db.query(PasswordResetToken)
        .filter(PasswordResetToken.token_hash == token_digest)
        .with_for_update()
        .first()
    )

    if not token_record or token_record.used_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token.",
        )

    exp = token_record.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset token has expired. Please request a new link.",
        )

    user = db.query(User).filter(User.id == token_record.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User account associated with this token was not found.",
        )

    if user.account_status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is suspended. Password reset cannot be completed.",
        )

    # Securely hash new password with Argon2
    user.hashed_password = hash_password(confirm_data.new_password)
    user.password_changed_at = now
    token_record.used_at = now
    revoke_all_user_refresh_tokens(db, user.id, reason="password_reset")
    db.commit()

    return {"message": "Password has been successfully reset. You can now log in with your new password."}
