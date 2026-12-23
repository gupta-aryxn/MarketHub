"""Privacy, GDPR/DPDP erasure cascade, self-serve data export, and token retention helpers."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, inspect, or_
from sqlalchemy.orm import Session

from app.core.security import revoke_all_user_refresh_tokens
from app.models.admin import AdminAuditLog
from app.models.cart import CartItem
from app.models.newsletter import NewsletterSubscriber
from app.models.order import Order
from app.models.product import Product, ProductReview
from app.models.support import SupportQuery
from app.models.user import (
    PasswordResetToken,
    SellerApplication,
    User,
    UserAddress,
    VerificationCode,
)
from app.models.wishlist import WishlistItem
from app.search import search_sync


def anonymize_user_data(
    db: Session,
    user: User,
    *,
    now: datetime | None = None,
) -> None:
    """Anonymize user PII across profile, orders, support, newsletter, and seller records.

    Preserves financial/tax/invoice ledger records (`orders`, `order_items`, and
    statutory `gstin`/`pan_number` on `seller_applications`) while scrubbing personal
    contact fields and enqueueing Meilisearch `SYNC_SELLER` when applicable.
    """
    ts = now or datetime.now(timezone.utc)
    original_email = (user.email or "").strip().lower()

    # 1. Anonymize User profile & revoke all active refresh/access sessions
    user.account_status = "DEACTIVATED"
    user.deleted_at = ts
    user.name = "Deactivated User"
    user.email = f"deleted_{user.id}_{secrets.token_hex(4)}@deleted.markethub.local"
    user.phone = None
    user.gender = None
    user.date_of_birth = None
    user.profile_picture_url = None
    user.google_sub = None
    user.hashed_password = None
    user.tokens_revoked_at = ts
    revoke_all_user_refresh_tokens(db, user.id, reason="account_deleted")

    # 2. Delete saved delivery addresses, cart items, and wishlist items
    db.query(UserAddress).filter(UserAddress.user_id == user.id).delete(synchronize_session=False)
    if user.cart:
        db.query(CartItem).filter(CartItem.cart_id == user.cart.id).delete(synchronize_session=False)
    if user.wishlist:
        db.query(WishlistItem).filter(WishlistItem.wishlist_id == user.wishlist.id).delete(synchronize_session=False)

    conn = db.connection()
    inspector = inspect(conn)
    has_table = inspector.has_table

    # 3. Anonymize personal contact fields on historical Orders while preserving ledger rows
    anon_email = f"deleted-{user.id}@anonymized.local"
    if has_table(Order.__tablename__):
        db.query(Order).filter(Order.buyer_id == user.id).update(
            {
                Order.customer_name: "Deleted User",
                Order.customer_email: anon_email,
                Order.shipping_address: "Anonymized",
                Order.shipping_phone: None,
            },
            synchronize_session=False,
        )

    # 4. Scrub SupportQuery personal contact fields
    if has_table(SupportQuery.__tablename__):
        db.query(SupportQuery).filter(SupportQuery.user_id == user.id).update(
            {
                SupportQuery.name: "Deleted User",
                SupportQuery.email: anon_email,
            },
            synchronize_session=False,
        )

    # 5. Unsubscribe & scrub NewsletterSubscriber matching original email
    if original_email and has_table(NewsletterSubscriber.__tablename__):
        subs = (
            db.query(NewsletterSubscriber)
            .filter(func.lower(NewsletterSubscriber.email) == original_email)
            .all()
        )
        for sub in subs:
            sub.status = "UNSUBSCRIBED"
            sub.unsubscribed_at = ts
            sub.confirm_token_hash = None
            sub.confirm_expires_at = None
            sub.unsubscribe_token_hash = None
            sub.email = f"deleted_{sub.id}_{secrets.token_hex(4)}@anonymized.local"

    # 6. Deactivate SellerApplication & scrub non-statutory contact PII; sync Meilisearch
    seller_apps = (
        db.query(SellerApplication).filter(SellerApplication.user_id == user.id).all()
        if has_table(SellerApplication.__tablename__)
        else []
    )
    for s_app in seller_apps:
        s_app.status = "DEACTIVATED"
        s_app.phone = None
        s_app.business_email = None
        s_app.business_phone = None
        s_app.business_address = None
        s_app.pickup_address = None

    has_products = (
        db.query(Product.id).filter(Product.seller_id == user.id).first() is not None
        if has_table(Product.__tablename__)
        else False
    )
    if has_products:
        db.query(Product).filter(Product.seller_id == user.id).update(
            {Product.is_active: False},
            synchronize_session=False,
        )
    if (seller_apps or has_products or (user.role or "").upper() == "SELLER") and has_table("search_sync_outbox"):
        search_sync.enqueue_seller_sync(db, user.id)


def build_user_data_export(db: Session, user: User) -> dict[str, Any]:
    """Assemble a self-serve JSON export of the authenticated user's personal data."""
    clean_email = (user.email or "").strip().lower()

    addresses = (
        db.query(UserAddress)
        .filter(UserAddress.user_id == user.id)
        .order_by(UserAddress.id.asc())
        .all()
    )
    orders = (
        db.query(Order)
        .filter(Order.buyer_id == user.id)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .all()
    )
    reviews = (
        db.query(ProductReview)
        .filter(ProductReview.user_id == user.id)
        .order_by(ProductReview.created_at.desc(), ProductReview.id.desc())
        .all()
    )
    support_queries = (
        db.query(SupportQuery)
        .filter(SupportQuery.user_id == user.id)
        .order_by(SupportQuery.created_at.desc(), SupportQuery.id.desc())
        .all()
    )
    seller_apps = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == user.id)
        .order_by(SellerApplication.id.desc())
        .all()
    )
    newsletter_sub = (
        db.query(NewsletterSubscriber)
        .filter(func.lower(NewsletterSubscriber.email) == clean_email)
        .first()
        if clean_email
        else None
    )

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "account_status": user.account_status,
            "phone": user.phone,
            "gender": user.gender,
            "date_of_birth": str(user.date_of_birth) if user.date_of_birth else None,
            "order_emails_enabled": bool(user.order_emails_enabled),
            "promotional_emails_enabled": bool(user.promotional_emails_enabled),
            "has_google_linked": user.google_sub is not None,
            "created_at": user.created_at.isoformat() if user.created_at else None,
        },
        "addresses": [
            {
                "id": a.id,
                "full_name": a.full_name,
                "phone": a.phone,
                "street_address": a.street_address,
                "apartment": a.apartment,
                "city": a.city,
                "state": a.state,
                "pincode": a.pincode,
                "country": a.country,
                "address_type": a.address_type,
                "is_default": bool(a.is_default),
            }
            for a in addresses
        ],
        "orders": [
            {
                "id": o.id,
                "order_number": o.order_number,
                "status": o.status,
                "payment_status": o.payment_status,
                "payment_method": o.payment_method,
                "total_amount": float(o.total_amount),
                "shipping_address": o.shipping_address,
                "shipping_phone": o.shipping_phone,
                "created_at": o.created_at.isoformat() if o.created_at else None,
                "items": [
                    {
                        "product_id": oi.product_id,
                        "product_name": oi.product_name_snapshot,
                        "quantity": oi.quantity,
                        "price_at_purchase": float(oi.price_at_purchase),
                        "fulfillment_status": oi.fulfillment_status,
                    }
                    for oi in (o.items or [])
                ],
            }
            for o in orders
        ],
        "reviews": [
            {
                "id": r.id,
                "product_id": r.product_id,
                "rating": r.rating,
                "title": r.title,
                "comment": r.comment,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in reviews
        ],
        "support_queries": [
            {
                "id": q.id,
                "subject": q.subject,
                "message": q.message,
                "status": q.status,
                "created_at": q.created_at.isoformat() if q.created_at else None,
            }
            for q in support_queries
        ],
        "seller_applications": [
            {
                "id": s.id,
                "shop_name": s.shop_name,
                "status": s.status,
                "business_type": s.business_type,
                "business_email": s.business_email,
                "business_phone": s.business_phone,
                "city": s.city,
                "state": s.state,
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in seller_apps
        ],
        "newsletter": (
            {
                "status": newsletter_sub.status,
                "confirmed_at": newsletter_sub.confirmed_at.isoformat() if newsletter_sub.confirmed_at else None,
                "unsubscribed_at": newsletter_sub.unsubscribed_at.isoformat() if newsletter_sub.unsubscribed_at else None,
            }
            if newsletter_sub
            else None
        ),
    }


def purge_expired_auth_tokens(
    db: Session,
    *,
    retention_days: int = 30,
    now: datetime | None = None,
) -> dict[str, int]:
    """Delete expired or used VerificationCode and PasswordResetToken rows older than retention_days."""
    ts = now or datetime.now(timezone.utc)
    cutoff = ts - timedelta(days=max(0, int(retention_days)))

    vc_deleted = (
        db.query(VerificationCode)
        .filter(
            or_(
                VerificationCode.expires_at < cutoff,
                (VerificationCode.used_at.isnot(None)) & (VerificationCode.used_at < cutoff),
            )
        )
        .delete(synchronize_session=False)
    )
    pr_deleted = (
        db.query(PasswordResetToken)
        .filter(
            or_(
                PasswordResetToken.expires_at < cutoff,
                (PasswordResetToken.used_at.isnot(None)) & (PasswordResetToken.used_at < cutoff),
            )
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return {
        "verification_codes_deleted": int(vc_deleted or 0),
        "password_reset_tokens_deleted": int(pr_deleted or 0),
    }


def anonymize_old_admin_audit_logs(
    db: Session,
    *,
    retention_days: int = 90,
    now: datetime | None = None,
) -> int:
    """Clear request_ip and user_agent on AdminAuditLog rows older than retention_days.

    Preserves audit trail integrity (admin_user_id, admin_name, action, entity_type,
    entity_id, previous_value, new_value, reason, created_at).
    Recommended hook point: periodic background execution alongside purge_expired_auth_tokens().
    """
    ts = now or datetime.now(timezone.utc)
    cutoff = ts - timedelta(days=max(0, int(retention_days)))
    updated = (
        db.query(AdminAuditLog)
        .filter(
            AdminAuditLog.created_at < cutoff,
            or_(
                AdminAuditLog.request_ip.isnot(None),
                AdminAuditLog.user_agent.isnot(None),
            ),
        )
        .update(
            {
                AdminAuditLog.request_ip: None,
                AdminAuditLog.user_agent: None,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    return int(updated or 0)
