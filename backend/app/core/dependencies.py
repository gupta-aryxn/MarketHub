"""FastAPI route dependencies, security helpers, and context managers."""

import ipaddress
import logging
import sys
from datetime import datetime, timezone
from functools import wraps
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.core.config import (
    RATE_LIMIT_DEFAULT,
    RATELIMIT_ENABLED,
    SELLER_REAPPLICATION_COOLDOWN_DAYS,
    TRUSTED_PROXY_CIDRS,
)
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.admin import AdminAuditLog, PlatformSetting
from app.models.product import Product, ProductVariant
from app.models.user import SellerApplication, User

logger = logging.getLogger(__name__)

__all__ = [
    "get_client_ip",
    "limiter",
    "rate_limit_auth",
    "security",
    "get_current_user",
    "get_optional_current_user",
    "get_current_admin",
    "record_admin_audit",
    "SellerContext",
    "get_current_approved_seller",
    "get_seller_reapplication_cooldown_days",
    "_sellable_products_query",
    "_get_sellable_product",
    "_has_product_variants",
    "_get_default_variant",
]


def get_client_ip(request: Request) -> str:
    """Use forwarded addresses only when the immediate peer is a trusted proxy."""
    peer = request.client.host if request.client else get_remote_address(request)
    try:
        peer_ip = ipaddress.ip_address(peer)
    except ValueError:
        return peer

    main_mod = sys.modules.get("app.main") or sys.modules.get("main")
    trusted_cidrs = getattr(main_mod, "TRUSTED_PROXY_CIDRS", TRUSTED_PROXY_CIDRS)
    if not any(peer_ip in network for network in trusted_cidrs):
        return str(peer_ip)

    forwarded = request.headers.get("X-Forwarded-For")
    if not forwarded:
        return str(peer_ip)
    try:
        chain = [ipaddress.ip_address(value.strip()) for value in forwarded.split(",")]
    except ValueError:
        return str(peer_ip)

    chain.append(peer_ip)
    while len(chain) > 1 and any(chain[-1] in network for network in trusted_cidrs):
        chain.pop()
    return str(chain[-1])


def get_rate_limit_storage_uri() -> str:
    """Use Redis for SlowAPI rate-limiting storage when enabled & reachable, else in-memory."""
    import os

    from app.core.cache import is_redis_available
    from app.core.config import REDIS_URL

    url = os.getenv("REDIS_URL", REDIS_URL).strip()
    if url and is_redis_available():
        return url
    return "memory://"


limiter = Limiter(
    key_func=get_client_ip,
    default_limits=[RATE_LIMIT_DEFAULT],
    enabled=RATELIMIT_ENABLED,
    storage_uri=get_rate_limit_storage_uri(),
)


def rate_limit_auth(limit_str: str):
    """Rate limit decorator supporting both FastAPI HTTP requests and direct unit-test function calls."""
    def decorator(func):
        slowapi_wrapper = limiter.limit(limit_str)(func)

        @wraps(func)
        def wrapper(*args, **kwargs):
            has_req = any(isinstance(a, Request) for a in args) or any(isinstance(v, Request) for v in kwargs.values())
            if not has_req:
                return func(*args, **kwargs)
            return slowapi_wrapper(*args, **kwargs)

        return wrapper

    return decorator


# HTTPBearer extracts the "Authorization: Bearer <token>" header automatically
security = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    """Dependency: Validates JWT token and returns the authenticated User record.

    Raises:
    - 401 Unauthorized if token is missing, expired, revoked, or invalid.
    """
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    try:
        payload = decode_access_token(token, db=db)
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e) or "Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id_raw = payload.get("sub")
    try:
        user_id = int(user_id_raw)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if getattr(user, "deleted_at", None) is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account has been deleted or deactivated.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if getattr(user, "account_status", "ACTIVE") != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account has been suspended or deactivated.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Session revocation: reject tokens issued before user's last password change or global logout
    iat = payload.get("iat")
    if iat is not None:
        iat_dt = datetime.fromtimestamp(iat, tz=timezone.utc) if isinstance(iat, (int, float)) else iat

        tokens_revoked = getattr(user, "tokens_revoked_at", None)
        if tokens_revoked:
            if tokens_revoked.tzinfo is None:
                tokens_revoked = tokens_revoked.replace(tzinfo=timezone.utc)
            if iat_dt <= tokens_revoked:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session has been revoked. Please log in again.",
                    headers={"WWW-Authenticate": "Bearer"},
                )

        pwd_changed = getattr(user, "password_changed_at", None)
        if pwd_changed:
            if pwd_changed.tzinfo is None:
                pwd_changed = pwd_changed.replace(tzinfo=timezone.utc)
            if iat_dt <= pwd_changed:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session has been revoked due to a password change. Please log in again.",
                    headers={"WWW-Authenticate": "Bearer"},
                )

    return user


def get_optional_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Optional user dependency: returns User if valid Bearer token provided, None otherwise."""
    if not credentials or not credentials.credentials:
        return None
    try:
        payload = decode_access_token(credentials.credentials, db=db)
        user_id_raw = payload.get("sub")
        if user_id_raw:
            user = db.query(User).filter(User.id == int(user_id_raw)).first()
            if not user or getattr(user, "deleted_at", None) is not None or getattr(user, "account_status", "ACTIVE") != "ACTIVE":
                return None
            iat = payload.get("iat")
            if iat is not None:
                iat_dt = datetime.fromtimestamp(iat, tz=timezone.utc) if isinstance(iat, (int, float)) else iat
                tokens_revoked = getattr(user, "tokens_revoked_at", None)
                if tokens_revoked:
                    if tokens_revoked.tzinfo is None:
                        tokens_revoked = tokens_revoked.replace(tzinfo=timezone.utc)
                    if iat_dt <= tokens_revoked:
                        return None
                pwd_changed = getattr(user, "password_changed_at", None)
                if pwd_changed:
                    if pwd_changed.tzinfo is None:
                        pwd_changed = pwd_changed.replace(tzinfo=timezone.utc)
                    if iat_dt <= pwd_changed:
                        return None
            return user
    except Exception:
        return None
    return None


def get_current_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Dependency: Restricts endpoint access strictly to users with the ADMIN role.

    Raises:
    - 403 Forbidden if the authenticated user is a BUYER or SELLER.
    """
    if current_user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )

    return current_user


def record_admin_audit(
    db: Session,
    admin_user: Optional[User],
    action: str,
    entity_type: str,
    entity_id: Optional[str | int] = None,
    previous_value: Optional[dict] = None,
    new_value: Optional[dict] = None,
    reason: Optional[str] = None,
    request: Optional[Request] = None,
) -> AdminAuditLog:
    """Helper to record immutable administrative audit log entries."""
    request_ip = None
    user_agent = None
    if request:
        try:
            request_ip = get_client_ip(request)
            user_agent = request.headers.get("User-Agent")
        except Exception as exc:
            logger.debug("Could not extract request metadata for admin audit log: %s", exc)

    log_entry = AdminAuditLog(
        admin_user_id=admin_user.id if admin_user else None,
        admin_name=admin_user.name if admin_user else "System",
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        previous_value=previous_value,
        new_value=new_value,
        reason=reason,
        request_ip=request_ip,
        user_agent=user_agent,
    )
    db.add(log_entry)
    db.flush()
    return log_entry


class SellerContext:
    """Encapsulates the authenticated merchant and their verified boutique storefront."""
    def __init__(self, user: User, application: SellerApplication):
        self.user = user
        self.application = application
        self.seller_id = user.id
        self.shop_name = application.shop_name


def get_current_approved_seller(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SellerContext:
    """Dependency: Restricts access strictly to merchants with an APPROVED seller application.

    Raises:
    - 403 Forbidden if the user is a BUYER or if their seller application is pending/rejected.
    """
    if current_user.role not in ("SELLER", "ADMIN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Approved seller privileges required to access this resource",
        )

    application = (
        db.query(SellerApplication)
        .filter(
            SellerApplication.user_id == current_user.id,
            SellerApplication.status == "APPROVED",
        )
        .order_by(SellerApplication.id.desc())
        .first()
    )

    if not application:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An approved seller account is required to access the seller dashboard",
        )

    return SellerContext(user=current_user, application=application)


def get_seller_reapplication_cooldown_days(db: Session) -> int:
    """Fetch seller reapplication cooldown in days from PlatformSetting with validation and fallback."""
    try:
        setting = db.query(PlatformSetting).filter(PlatformSetting.key == "seller_reapplication_cooldown_days").first()
        if setting and setting.value:
            val = int(setting.value)
            if 1 <= val <= 90:
                return val
    except Exception as exc:
        logger.debug("Using fallback seller reapplication cooldown: %s", exc)
    return SELLER_REAPPLICATION_COOLDOWN_DAYS


def _sellable_products_query(db: Session):
    approved_application = (
        db.query(SellerApplication.id)
        .filter(
            SellerApplication.user_id == Product.seller_id,
            SellerApplication.status == "APPROVED",
        )
        .exists()
    )
    return (
        db.query(Product)
        .join(User, User.id == Product.seller_id)
        .filter(
            User.role.in_(("SELLER", "ADMIN")),
            User.account_status == "ACTIVE",
            User.deleted_at.is_(None),
            approved_application,
            Product.is_active.is_(True),
            Product.moderation_status == "APPROVED",
            Product.price > 0,
            Product.name.isnot(None),
            func.length(func.trim(Product.name)) > 0,
        )
    )


def _get_sellable_product(db: Session, product_id: int, *, for_update: bool = False) -> Optional[Product]:
    query = _sellable_products_query(db).filter(Product.id == product_id)
    if for_update:
        query = query.with_for_update(of=Product)
    return query.first()


def _has_product_variants(db: Session, product_id: int, active_only: bool = True) -> bool:
    query = db.query(ProductVariant.id).filter(ProductVariant.product_id == product_id)
    if active_only:
        query = query.filter(ProductVariant.is_active.is_(True))
    return query.first() is not None


def _get_default_variant(
    db: Session,
    product_id: int,
    *,
    for_update: bool = False,
) -> Optional[ProductVariant]:
    """Return the first active in-stock variant, or the first active variant if none in stock."""
    query = (
        db.query(ProductVariant)
        .filter(
            ProductVariant.product_id == product_id,
            ProductVariant.is_active.is_(True),
            ProductVariant.stock_quantity > 0,
        )
        .order_by(ProductVariant.id.asc())
    )
    if for_update:
        query = query.with_for_update()
    var = query.first()
    if var:
        return var
    fallback_query = (
        db.query(ProductVariant)
        .filter(
            ProductVariant.product_id == product_id,
            ProductVariant.is_active.is_(True),
        )
        .order_by(ProductVariant.id.asc())
    )
    if for_update:
        fallback_query = fallback_query.with_for_update()
    return fallback_query.first()
