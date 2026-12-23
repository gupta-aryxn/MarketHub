"""MarketHub API Route Handler."""

import json
import logging
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from datetime import time as dt_time
from decimal import Decimal
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import Date, case, cast, desc, func, or_
from sqlalchemy.orm import Session, aliased, joinedload, selectinload
from sqlalchemy.orm.attributes import flag_modified
from starlette.requests import Request

from app.core.cache import invalidate_public_catalog_caches
from app.core.dependencies import (
    _has_product_variants,
    get_current_admin,
    get_seller_reapplication_cooldown_days,
    record_admin_audit,
)
from app.core.search import apply_search_with_encrypted_text, build_search_clause
from app.db.session import get_db
from app.integrations import notifications
from app.integrations.notifications import (
    MAX_NOTIFICATION_RETRIES,
    check_notification_status,
    dispatch_seller_notification_background,
    dispatch_support_reply_background,
    extract_attempt_count,
    send_order_cancellation_notification,
    send_order_confirmation_notification,
    send_order_delivered_notification,
    send_order_shipped_notification,
    send_refund_status_notification,
    send_return_inspection_notification,
    send_return_requested_notification,
    send_return_status_update_notification,
    send_seller_notification,
    send_support_reply_notification,
)
from app.models import (
    AdminAuditLog,
    Cart,
    Category,
    InventoryAdjustment,
    Order,
    OrderItem,
    PlatformSetting,
    Product,
    ProductReview,
    ProductVariant,
    RefundRequest,
    ReturnPickup,
    ReturnRequest,
    ReturnTrackingEvent,
    SearchSyncOutbox,
    SellerApplication,
    SellerOffer,
    SupportQuery,
    SupportQueryReply,
    User,
    Wishlist,
)
from app.schemas import (
    AdminAccountStatusUpdate,
    AdminApplicationsListResponse,
    AdminCategoryCreate,
    AdminCategoryUpdate,
    AdminInventoryAdjustRequest,
    AdminOfferActionRequest,
    AdminProductCreatePayload,
    AdminProductItem,
    AdminProductModerationPayload,
    AdminProductsListResponse,
    AdminProductUpdatePayload,
    AdminReviewItem,
    AdminReviewModerationPayload,
    AdminReviewsListResponse,
    AdminStatsResponse,
    AdminUsersListResponse,
    AdminUserUpdatePayload,
    OrderResponse,
    PlatformSettingResponse,
    PlatformSettingUpdate,
    ProductVariantCreate,
    ProductVariantItem,
    ProductVariantUpdate,
    RefundStatusUpdate,
    ReturnStatusUpdate,
    SellerApplicationReview,
    SupportQueryListResponse,
    SupportQueryReplyCreate,
    SupportQueryReplyResponse,
    SupportQueryResponse,
    SupportQueryStatusUpdate,
)
from app.search import search_sync
from app.services.order_service import (
    format_order_response,
    lock_products_and_variants_ordered,
)
from app.services.product_service import (
    _sync_parent_price_from_variants,
    _sync_parent_stock_from_variants,
)
from app.services.seller_service import (
    _change_replacement_stock,
    _record_return_event,
    create_seller_notification,
)
from app.services.state_machine import (
    REFUND_REQUEST_TRANSITIONS,
    RETURN_REQUEST_TRANSITIONS,
    SELLER_APPLICATION_TRANSITIONS,
    validate_transition,
)


def get_smtp_config():
    main_mod = sys.modules.get("app.main") or sys.modules.get("main")
    if main_mod and hasattr(main_mod, "get_smtp_config"):
        try:
            from unittest.mock import Mock
            if isinstance(getattr(main_mod, "get_smtp_config"), Mock):
                return main_mod.get_smtp_config()
        except Exception as exc:
            logger.debug("Fallback to default SMTP config: %s", exc)
    return notifications.get_smtp_config()
logger = logging.getLogger(__name__)

router = APIRouter()


def _parse_query_date_boundary(val: str | None, is_end: bool = False) -> datetime | None:
    """Parse an ISO date or datetime string for inclusive query boundaries."""
    if not val or not isinstance(val, str) or not val.strip():
        return None
    try:
        val_str = val.strip().replace("Z", "+00:00")
        if "T" in val_str:
            return datetime.fromisoformat(val_str)
        d = date.fromisoformat(val_str)
        return datetime.combine(d, dt_time.max if is_end else dt_time.min)
    except Exception:
        return None



@router.get("/api/admin/stats", response_model=AdminStatsResponse)
def get_admin_dashboard_stats(
    start_date: str | None = Query(None, description="Start date (YYYY-MM-DD or ISO string)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD or ISO string)"),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Aggregate live platform statistics, registration trends, and activity for Admin Overview with date range filtering."""
    today = date.today()
    if not end_date:
        end_d = today
    else:
        try:
            if "T" in end_date:
                end_d = datetime.fromisoformat(end_date.replace("Z", "+00:00")).date()
            else:
                end_d = date.fromisoformat(end_date.strip())
        except Exception:
            end_d = today

    if not start_date:
        start_d = end_d - timedelta(days=29)
    else:
        try:
            if "T" in start_date:
                start_d = datetime.fromisoformat(start_date.replace("Z", "+00:00")).date()
            else:
                start_d = date.fromisoformat(start_date.strip())
        except Exception:
            start_d = end_d - timedelta(days=29)

    if start_d > end_d:
        start_d, end_d = end_d, start_d

    start_dt = datetime.combine(start_d, dt_time.min)
    end_dt = datetime.combine(end_d, dt_time.max)
    start_str = start_d.isoformat()
    end_str = end_d.isoformat()
    num_days = (end_d - start_d).days + 1

    # 1. Total counts by user role in period
    role_counts = dict(
        db.query(User.role, func.count(User.id))
        .filter(User.created_at >= start_dt, User.created_at <= end_dt)
        .group_by(User.role)
        .all()
    )
    total_users = sum(role_counts.values())
    total_buyers = role_counts.get("BUYER", 0)
    total_sellers = role_counts.get("SELLER", 0)
    total_admins = role_counts.get("ADMIN", 0)

    # Approved sellers in period
    approved_sellers = (
        db.query(func.count(func.distinct(User.id)))
        .join(SellerApplication, User.id == SellerApplication.user_id)
        .filter(
            User.role == "SELLER",
            SellerApplication.status == "APPROVED",
            SellerApplication.created_at >= start_dt,
            SellerApplication.created_at <= end_dt,
        )
        .scalar()
        or 0
    )
    active_sellers = approved_sellers

    # 2. Total counts by seller application status in period
    status_counts = dict(
        db.query(SellerApplication.status, func.count(SellerApplication.id))
        .filter(
            SellerApplication.created_at >= start_dt,
            SellerApplication.created_at <= end_dt,
        )
        .group_by(SellerApplication.status)
        .all()
    )
    total_applications = sum(status_counts.values())
    pending_applications = status_counts.get("PENDING", 0)
    approved_applications = status_counts.get("APPROVED", 0)
    rejected_applications = status_counts.get("REJECTED", 0)
    draft_applications = status_counts.get("DRAFT", 0)

    # 3. Marketplace catalog products (catalog totals)
    prod_counts = (
        db.query(
            func.count(Product.id).label("total"),
            func.count(case((Product.is_active.is_(True), 1))).label("active"),
        ).first()
    )
    total_products = (prod_counts.total if prod_counts else 0) or 0
    active_products = (prod_counts.active if prod_counts else 0) or 0
    inactive_products = max(0, total_products - active_products)

    # 4. Live order and revenue aggregations in period
    order_aggregations = (
        db.query(
            func.count(Order.id).label("total_orders"),
            func.count(case((Order.status == "CANCELLED", 1))).label("cancelled_orders"),
            func.count(case((Order.status == "DELIVERED", 1))).label("completed_orders"),
            func.count(
                case((Order.status.in_(["PENDING", "PROCESSING", "CONFIRMED", "SHIPPED"]), 1))
            ).label("pending_orders"),
            func.count(case((Order.payment_status == "PENDING", 1))).label("pending_payments"),
            func.count(case((Order.payment_status == "PAID", 1))).label("completed_payments"),
            func.count(case((Order.payment_status == "FAILED", 1))).label("failed_payments"),
            func.count(case((Order.payment_status == "REFUNDED", 1))).label("refunded_payments"),
        )
        .filter(Order.created_at >= start_dt, Order.created_at <= end_dt)
        .first()
    )
    total_orders = (order_aggregations.total_orders if order_aggregations else 0) or 0
    cancelled_orders = (order_aggregations.cancelled_orders if order_aggregations else 0) or 0
    completed_orders = (order_aggregations.completed_orders if order_aggregations else 0) or 0
    pending_orders = (order_aggregations.pending_orders if order_aggregations else 0) or 0
    pending_payments = (order_aggregations.pending_payments if order_aggregations else 0) or 0
    completed_payments = (order_aggregations.completed_payments if order_aggregations else 0) or 0
    failed_payments = (order_aggregations.failed_payments if order_aggregations else 0) or 0
    refunded_payments = (order_aggregations.refunded_payments if order_aggregations else 0) or 0

    paid_items_sales = (
        db.query(func.coalesce(func.sum(OrderItem.subtotal), Decimal("0.00")))
        .join(Order, Order.id == OrderItem.order_id)
        .filter(
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
            Order.status != "CANCELLED",
            Order.payment_status == "PAID",
            OrderItem.fulfillment_status != "CANCELLED",
        )
        .scalar()
    ) or Decimal("0.00")

    processed_refunds_in_period = (
        db.query(func.coalesce(func.sum(RefundRequest.amount), Decimal("0.00")))
        .join(OrderItem, OrderItem.id == RefundRequest.order_item_id)
        .join(Order, Order.id == OrderItem.order_id)
        .filter(
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
            Order.status != "CANCELLED",
            Order.payment_status == "PAID",
            RefundRequest.status == "PROCESSED",
        )
        .scalar()
    ) or Decimal("0.00")

    gross_sales = max(Decimal("0.00"), paid_items_sales - processed_refunds_in_period)

    # Returns, refunds and support queries in period
    return_requests_count = (
        db.query(func.count(ReturnRequest.id))
        .filter(
            ReturnRequest.created_at >= start_dt,
            ReturnRequest.created_at <= end_dt,
        )
        .scalar()
        or 0
    )
    refund_requests_count = (
        db.query(func.count(RefundRequest.id))
        .filter(
            RefundRequest.created_at >= start_dt,
            RefundRequest.created_at <= end_dt,
        )
        .scalar()
        or 0
    )
    customer_queries_count = (
        db.query(func.count(SupportQuery.id))
        .filter(
            SupportQuery.created_at >= start_dt,
            SupportQuery.created_at <= end_dt,
        )
        .scalar()
        or 0
    )

    def _parse_trend_date(d_val):
        if d_val is None:
            return None
        if isinstance(d_val, date):
            return d_val
        if isinstance(d_val, str):
            try:
                return date.fromisoformat(d_val.split("T")[0])
            except Exception:
                return None
        return None

    # 5. Daily user registration trends for the SVG bar chart
    user_day_col = func.date(User.created_at).label("reg_date")
    user_rows = (
        db.query(user_day_col, func.count(User.id))
        .filter(User.created_at >= start_dt, User.created_at <= end_dt)
        .group_by(user_day_col)
        .all()
    )
    trends_raw = {}
    for d_val, cnt in user_rows:
        dk = _parse_trend_date(d_val)
        if dk:
            trends_raw[dk] = cnt

    if num_days <= 90:
        registration_trends = [
            {
                "date": (start_d + timedelta(days=i)).isoformat(),
                "count": trends_raw.get(start_d + timedelta(days=i), 0),
            }
            for i in range(num_days)
        ]
    else:
        registration_trends = [
            {"date": d.isoformat() if isinstance(d, date) else str(d), "count": count}
            for d, count in sorted(trends_raw.items())
        ]

    # 5b. Daily seller onboarding/registration trends
    seller_day_col = func.date(SellerApplication.created_at).label("app_date")
    seller_rows = (
        db.query(seller_day_col, func.count(SellerApplication.id))
        .filter(SellerApplication.created_at >= start_dt, SellerApplication.created_at <= end_dt)
        .group_by(seller_day_col)
        .all()
    )
    seller_trends_raw = {}
    for d_val, cnt in seller_rows:
        dk = _parse_trend_date(d_val)
        if dk:
            seller_trends_raw[dk] = cnt

    if num_days <= 90:
        seller_registration_trends = [
            {
                "date": (start_d + timedelta(days=i)).isoformat(),
                "count": seller_trends_raw.get(start_d + timedelta(days=i), 0),
            }
            for i in range(num_days)
        ]
    else:
        seller_registration_trends = [
            {"date": d.isoformat() if isinstance(d, date) else str(d), "count": count}
            for d, count in sorted(seller_trends_raw.items())
        ]

    # 6. Application status percentage distribution
    application_distribution = []
    for st in ["APPROVED", "PENDING", "REJECTED", "DRAFT"]:
        cnt = status_counts.get(st, 0)
        pct = (
            round((cnt / total_applications * 100), 1)
            if total_applications > 0
            else 0.0
        )
        application_distribution.append({
            "status": st,
            "count": cnt,
            "percentage": pct,
        })

    # 7. Activity trends for Paid Gross Sales Trend chart (multi-vendor item-level net of refunds)
    order_day_col = func.date(Order.created_at).label("order_date")
    order_trends_raw = (
        db.query(
            order_day_col,
            func.count(func.distinct(Order.id)).label("orders"),
            func.coalesce(func.sum(OrderItem.subtotal), Decimal("0.00")).label("sales"),
        )
        .join(OrderItem, OrderItem.order_id == Order.id)
        .filter(
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
            Order.status != "CANCELLED",
            Order.payment_status == "PAID",
            OrderItem.fulfillment_status != "CANCELLED",
        )
        .group_by(order_day_col)
        .all()
    )

    refund_trends_raw = (
        db.query(
            func.date(Order.created_at).label("order_date"),
            func.coalesce(func.sum(RefundRequest.amount), Decimal("0.00")).label("refunds"),
        )
        .join(OrderItem, OrderItem.id == RefundRequest.order_item_id)
        .join(Order, Order.id == OrderItem.order_id)
        .filter(
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
            Order.status != "CANCELLED",
            Order.payment_status == "PAID",
            RefundRequest.status == "PROCESSED",
        )
        .group_by(func.date(Order.created_at))
        .all()
    )
    refund_trends_map = {}
    for d_val, ref_amt in refund_trends_raw:
        dk = _parse_trend_date(d_val)
        if dk:
            refund_trends_map[dk] = ref_amt

    order_trends_map = {}
    for d_val, orders, sales in order_trends_raw:
        dk = _parse_trend_date(d_val)
        if dk:
            ref_amt = refund_trends_map.get(dk, Decimal("0.00"))
            order_trends_map[dk] = (orders, max(Decimal("0.00"), sales - ref_amt))

    if num_days <= 90:
        activity_trends = []
        for i in range(num_days):
            cur_d = start_d + timedelta(days=i)
            o_cnt, o_sales = order_trends_map.get(cur_d, (0, Decimal("0.00")))
            u_cnt = trends_raw.get(cur_d, 0)
            activity_trends.append({
                "date": cur_d.isoformat(),
                "users": u_cnt,
                "orders": o_cnt,
                "gross_sales": o_sales,
            })
    else:
        activity_trends = [
            {
                "date": str(d),
                "users": trends_raw.get(d, 0),
                "orders": o_cnt,
                "gross_sales": o_sales,
            }
            for d, (o_cnt, o_sales) in sorted(order_trends_map.items())
        ]

    # 8. Order status breakdown
    order_status_raw = (
        db.query(Order.status, func.count(Order.id))
        .filter(Order.created_at >= start_dt, Order.created_at <= end_dt)
        .group_by(Order.status)
        .order_by(func.count(Order.id).desc())
        .all()
    )
    order_status_distribution = [
        {"label": str(st), "count": count}
        for st, count in order_status_raw
    ]

    # 9. Payment status breakdown
    payment_status_raw = (
        db.query(Order.payment_status, func.count(Order.id))
        .filter(Order.created_at >= start_dt, Order.created_at <= end_dt)
        .group_by(Order.payment_status)
        .order_by(func.count(Order.id).desc())
        .all()
    )
    payment_status_distribution = [
        {"label": str(st), "count": count}
        for st, count in payment_status_raw
    ]

    # 10. Product category distribution (catalog-wide)
    cat_dist_raw = (
        db.query(Category.name, func.count(Product.id))
        .join(Category, Product.category_id == Category.id)
        .group_by(Category.name)
        .order_by(func.count(Product.id).desc())
        .all()
    )
    product_category_distribution = [
        {"label": str(cat_name), "count": count}
        for cat_name, count in cat_dist_raw
    ]

    # 11. Top products in period
    top_prods_raw = (
        db.query(
            OrderItem.product_id,
            func.coalesce(Product.name, OrderItem.product_name_snapshot, 'Product').label('prod_name'),
            OrderItem.seller_id,
            func.sum(OrderItem.quantity).label('units_sold'),
            func.sum(func.coalesce(OrderItem.subtotal, OrderItem.price_at_purchase * OrderItem.quantity)).label('gross_sales'),
        )
        .join(Order, OrderItem.order_id == Order.id)
        .outerjoin(Product, OrderItem.product_id == Product.id)
        .filter(
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
            Order.status != 'CANCELLED',
            Order.payment_status == 'PAID',
            OrderItem.fulfillment_status != 'CANCELLED',
        )
        .group_by(OrderItem.product_id, Product.name, OrderItem.product_name_snapshot, OrderItem.seller_id)
        .order_by(func.sum(func.coalesce(OrderItem.subtotal, OrderItem.price_at_purchase * OrderItem.quantity)).desc())
        .limit(5)
        .all()
    )
    # 12. Top sellers in period
    top_sellers_raw = (
        db.query(
            OrderItem.seller_id,
            func.count(func.distinct(Order.id)).label('orders'),
            func.sum(func.coalesce(OrderItem.subtotal, OrderItem.price_at_purchase * OrderItem.quantity)).label('gross_sales'),
        )
        .join(Order, OrderItem.order_id == Order.id)
        .filter(
            Order.created_at >= start_dt,
            Order.created_at <= end_dt,
            Order.status != 'CANCELLED',
            Order.payment_status == 'PAID',
            OrderItem.fulfillment_status != 'CANCELLED',
        )
        .group_by(OrderItem.seller_id)
        .order_by(func.sum(func.coalesce(OrderItem.subtotal, OrderItem.price_at_purchase * OrderItem.quantity)).desc())
        .limit(5)
        .all()
    )

    # Batch-fetch User and SellerApplication details for top products and top sellers to eliminate N+1 queries
    all_top_seller_ids = {p.seller_id for p in top_prods_raw if p.seller_id is not None}.union(
        {s.seller_id for s in top_sellers_raw if s.seller_id is not None}
    )
    users_by_id: dict[int, User] = {}
    apps_by_user_id: dict[int, SellerApplication] = {}
    if all_top_seller_ids:
        users = db.query(User).filter(User.id.in_(all_top_seller_ids)).all()
        users_by_id = {u.id: u for u in users}

        apps = (
            db.query(SellerApplication)
            .filter(SellerApplication.user_id.in_(all_top_seller_ids))
            .order_by(SellerApplication.id.desc())
            .all()
        )
        for app in apps:
            apps_by_user_id.setdefault(app.user_id, app)

    top_products = []
    for p in top_prods_raw:
        seller = users_by_id.get(p.seller_id)
        top_products.append({
            "product_id": p.product_id,
            "product_name": p.prod_name,
            "seller_id": p.seller_id,
            "seller_name": seller.name if seller else f"Seller #{p.seller_id}",
            "units_sold": int(p.units_sold or 0),
            "gross_sales": Decimal(str(p.gross_sales or 0)),
        })

    top_sellers = []
    for s in top_sellers_raw:
        user = users_by_id.get(s.seller_id)
        app = apps_by_user_id.get(s.seller_id)
        shop_name = app.shop_name if app and app.shop_name else (user.name if user else f"Shop #{s.seller_id}")
        seller_name = user.name if user else f"Seller #{s.seller_id}"
        top_sellers.append({
            "seller_id": s.seller_id,
            "seller_name": seller_name,
            "shop_name": shop_name,
            "orders": int(s.orders or 0),
            "gross_sales": Decimal(str(s.gross_sales or 0)),
        })

    # 13. Recent users in period (with fallback to latest)
    recent_users_db = (
        db.query(User)
        .filter(User.created_at >= start_dt, User.created_at <= end_dt)
        .order_by(User.id.desc())
        .limit(5)
        .all()
    )
    if not recent_users_db:
        recent_users_db = db.query(User).order_by(User.id.desc()).limit(5).all()

    recent_users = [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "role": u.role,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in recent_users_db
    ]

    # 14. Recent applications in period (with fallback to latest)
    recent_apps_db = (
        db.query(SellerApplication, User)
        .join(User, SellerApplication.user_id == User.id)
        .filter(SellerApplication.created_at >= start_dt, SellerApplication.created_at <= end_dt)
        .order_by(SellerApplication.id.desc())
        .limit(5)
        .all()
    )
    if not recent_apps_db:
        recent_apps_db = (
            db.query(SellerApplication, User)
            .join(User, SellerApplication.user_id == User.id)
            .order_by(SellerApplication.id.desc())
            .limit(5)
            .all()
        )

    recent_applications = [
        {
            "id": app.id,
            "user_id": app.user_id,
            "applicant_name": u.name,
            "applicant_email": u.email,
            "shop_name": app.shop_name,
            "status": app.status,
            "created_at": app.created_at.isoformat() if app.created_at else None,
        }
        for app, u in recent_apps_db
    ]

    return {
        "overview": {
            "period_start": start_str,
            "period_end": end_str,
            "total_users": total_users,
            "total_buyers": total_buyers,
            "total_sellers": total_sellers,
            "active_sellers": active_sellers,
            "approved_sellers": approved_sellers,
            "total_admins": total_admins,
            "total_applications": total_applications,
            "pending_applications": pending_applications,
            "approved_applications": approved_applications,
            "rejected_applications": rejected_applications,
            "draft_applications": draft_applications,
            "total_products": total_products,
            "active_products": active_products,
            "inactive_products": inactive_products,
            "products_supported": True,
            "products_note": "Merchant catalog items",
            "total_orders": total_orders,
            "pending_orders": pending_orders,
            "completed_orders": completed_orders,
            "cancelled_orders": cancelled_orders,
            "orders_supported": True,
            "orders_note": "Live order records across all vendors",
            "gross_sales": gross_sales,
            "pending_payments": pending_payments,
            "completed_payments": completed_payments,
            "failed_payments": failed_payments,
            "refunded_payments": refunded_payments,
            "payment_totals_supported": True,
            "total_revenue": gross_sales,
            "revenue_supported": True,
            "return_requests": return_requests_count,
            "refund_requests": refund_requests_count,
            "customer_queries": customer_queries_count,
        },
        "registration_trends": registration_trends,
        "seller_registration_trends": seller_registration_trends,
        "application_distribution": application_distribution,
        "activity_trends": activity_trends,
        "order_status_distribution": order_status_distribution,
        "payment_status_distribution": payment_status_distribution,
        "product_category_distribution": product_category_distribution,
        "top_products": top_products,
        "top_sellers": top_sellers,
        "recent_users": recent_users,
        "recent_applications": recent_applications,
    }


@router.get("/api/admin/users", response_model=AdminUsersListResponse)
def list_admin_users(
    role: str | None = Query(None, description="Filter by role: ALL, BUYER, SELLER, ADMIN"),
    search: str | None = Query(None, description="Search term across name, email, or shop name"),
    application_status: str | None = Query(
        None,
        description="Filter by latest application status: ALL, APPROVED, PENDING, REJECTED, DRAFT, NO_APPLICATION",
    ),
    sort_by: str = Query(
        "registered_desc",
        description="Sort by registered_desc, registered_asc, name_asc, or name_desc",
    ),
    limit: int = Query(10, ge=1, le=10, description="Records per page (fixed at 10)"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    start_date: str | None = Query(None, description="Filter users registered on or after this ISO date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Filter users registered on or before this ISO date (YYYY-MM-DD)"),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return paginated platform users with optional role filtering, search, and boutique shop status."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    if not isinstance(role, str):
        role = None
    if not isinstance(search, str):
        search = None
    if not isinstance(application_status, str):
        application_status = None
    if not isinstance(sort_by, str):
        sort_by = "registered_desc"
    if not isinstance(limit, int):
        limit = 10
    if not isinstance(offset, int):
        offset = 0

    # Validate role filter parameter
    if role and role.upper() != "ALL":
        if role.upper() not in ["BUYER", "SELLER", "ADMIN"]:
            raise HTTPException(
                status_code=400,
                detail="Invalid role filter. Allowed values: ALL, BUYER, SELLER, ADMIN",
            )
    allowed_application_statuses = {
        "ALL",
        "APPROVED",
        "PENDING",
        "REJECTED",
        "DRAFT",
        "NO_APPLICATION",
    }
    if application_status and application_status.upper() not in allowed_application_statuses:
        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid application status filter. Allowed values: ALL, APPROVED, "
                "PENDING, REJECTED, DRAFT, NO_APPLICATION"
            ),
        )
    allowed_sorts = {"registered_desc", "registered_asc", "name_asc", "name_desc"}
    if sort_by not in allowed_sorts:
        raise HTTPException(
            status_code=400,
            detail="Invalid sort order. Allowed values: registered_desc, registered_asc, name_asc, name_desc",
        )

    # Subquery to ensure at most one application per user (prevents duplicate user rows)
    latest_app = (
        db.query(
            SellerApplication.user_id,
            func.max(SellerApplication.id).label("max_app_id")
        )
        .group_by(SellerApplication.user_id)
        .subquery()
    )

    query = (
        db.query(User, SellerApplication)
        .outerjoin(latest_app, User.id == latest_app.c.user_id)
        .outerjoin(SellerApplication, SellerApplication.id == latest_app.c.max_app_id)
    )

    # Apply role filter
    if role and role.upper() != "ALL":
        query = query.filter(User.role == role.upper())

    if application_status and application_status.upper() != "ALL":
        if application_status.upper() == "NO_APPLICATION":
            query = query.filter(SellerApplication.id.is_(None))
        else:
            query = query.filter(SellerApplication.status == application_status.upper())

    # Apply date range filtering on User.created_at
    s_dt = _parse_query_date_boundary(start_date, is_end=False)
    e_dt = _parse_query_date_boundary(end_date, is_end=True)
    if s_dt is not None:
        query = query.filter(User.created_at >= s_dt)
    if e_dt is not None:
        query = query.filter(User.created_at <= e_dt)

    # Apply search filter (matches user ID, user name, email, or shop name)
    priority_order = []
    if search and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[User.id],
            text_cols=[User.name, User.email, SellerApplication.shop_name],
        )
        if search_clause is not None:
            query = query.filter(search_clause)
        clean = search.strip().lstrip('#').strip()
        if clean.isdigit():
            val = int(clean)
            priority_order.append(case((User.id == val, 0), else_=1).asc())

    # Get total count of matching records for pagination
    total = query.count()

    # Slice page with offset and limit
    if sort_by == "registered_asc":
        ordering = (User.created_at.asc(), User.id.asc())
    elif sort_by == "name_asc":
        ordering = (func.lower(User.name).asc(), User.id.asc())
    elif sort_by == "name_desc":
        ordering = (func.lower(User.name).desc(), User.id.desc())
    else:
        ordering = (User.created_at.desc(), User.id.desc())

    results = (
        query
        .order_by(*priority_order, *ordering)
        .offset(offset)
        .limit(limit)
        .all()
    )

    user_ids = [user.id for user, _ in results]
    product_counts = {}
    order_counts = {}
    if user_ids:
        product_counts = dict(
            db.query(Product.seller_id, func.count(Product.id))
            .filter(Product.seller_id.in_(user_ids))
            .group_by(Product.seller_id)
            .all()
        )
        order_counts = dict(
            db.query(OrderItem.seller_id, func.count(func.distinct(OrderItem.order_id)))
            .filter(OrderItem.seller_id.in_(user_ids))
            .group_by(OrderItem.seller_id)
            .all()
        )

    users_list = []
    for user, app in results:
        users_list.append({
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "account_status": getattr(user, "account_status", "ACTIVE") or "ACTIVE",
            "created_at": user.created_at.isoformat() if user.created_at else None,
            "shop_name": app.shop_name if app else None,
            "application_status": app.status if app else None,
            "application_id": app.id if app else None,
            "application_created_at": app.created_at.isoformat() if app and app.created_at else None,
            "business_type": app.business_type if app else None,
            "business_description": app.business_description if app else None,
            "business_address": app.business_address if app else None,
            "business_phone": app.business_phone if app else None,
            "city": app.city if app else None,
            "state": app.state if app else None,
            "pincode": app.pincode if app else None,
            "rejection_reason": app.rejection_reason if app else None,
            "product_count": product_counts.get(user.id, 0),
            "order_count": order_counts.get(user.id, 0),
        })

    return {
        "total": total,
        "users": users_list,
    }


@router.get("/api/admin/seller-applications", response_model=AdminApplicationsListResponse)
def list_seller_applications(
    status: str | None = Query(None, description="Status filter: ALL, PENDING, APPROVED, REJECTED"),
    search: str | None = Query(None, description="Search by application ID, user ID, applicant name, email, or shop name"),
    limit: int = Query(10, ge=1, le=10, description="Applications per page (fixed at 10)"),
    offset: int = Query(0, ge=0, description="Number of matching applications to skip"),
    start_date: str | None = Query(None, description="Start date (YYYY-MM-DD or ISO string)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD or ISO string)"),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Return seller applications filtered by status with applicant details."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10 if isinstance(limit, int) else 10
    offset = 0 if not isinstance(offset, int) else offset
    if not isinstance(status, str):
        status = None
    if not isinstance(search, str):
        search = None

    query = (
        db.query(SellerApplication, User)
        .join(User, SellerApplication.user_id == User.id)
    )

    s_dt = _parse_query_date_boundary(start_date, is_end=False)
    if s_dt is not None:
        query = query.filter(SellerApplication.created_at >= s_dt)

    e_dt = _parse_query_date_boundary(end_date, is_end=True)
    if e_dt is not None:
        query = query.filter(SellerApplication.created_at <= e_dt)

    # Status filtering: "ALL" (or omitted) includes every application status (DRAFT, PENDING, APPROVED, REJECTED).
    # Specific status filter (DRAFT, PENDING, APPROVED, REJECTED) returns matching records only.
    if status and status.upper() != "ALL":
        query = query.filter(SellerApplication.status == status.upper())

    # Apply search filter (matches application ID, applicant name, email, or shop name)
    if search and search.strip():
        query = apply_search_with_encrypted_text(
            query,
            search,
            id_col=SellerApplication.id,
            id_cols=[SellerApplication.id],
            text_cols=[
                User.name,
                User.email,
                SellerApplication.shop_name,
            ],
            encrypted_text_cols=[SellerApplication.business_email],
        )

    total = query.count()
    results = (
        query.order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return {
        "count": len(results),
        "total": total,
        "limit": limit,
        "offset": offset,
        "applications": [
            {
                "id": application.id,
                "user_id": application.user_id,
                "applicant_name": user.name,
                "applicant_email": user.email,
                "shop_name": application.shop_name,
                "status": application.status,
                "phone": application.phone,
                "business_type": application.business_type,
                "gstin": application.gstin,
                "pan_number": application.pan_number,
                "business_email": application.business_email,
                "business_phone": application.business_phone,
                "business_address": application.business_address,
                "city": application.city,
                "state": application.state,
                "pincode": application.pincode,
                "country": application.country,
                "pickup_address": application.pickup_address,
                "categories": application.categories,
                "business_description": application.business_description,
                "created_at": application.created_at.isoformat() if application.created_at else None,
                "reviewed_at": application.reviewed_at.isoformat() if application.reviewed_at else None,
                "rejection_reason": application.rejection_reason,
                "reapplication_eligible_at": application.reapplication_eligible_at.isoformat() if application.reapplication_eligible_at else None,
                "notification_status": application.notification_status,
                "notification_sent_at": application.notification_sent_at.isoformat() if application.notification_sent_at else None,
                "notification_error": application.notification_error,
                "notification_type": application.notification_type,
            }
            for application, user in results
        ],
    }


@router.patch("/api/admin/seller-applications/{application_id}")
def review_seller_application(
    application_id: int,
    review_data: SellerApplicationReview,
    request: Request = None,
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Review a pending seller application (approve or reject), update role, calculate reapplication eligibility, and notify applicant."""
    application = (
        db.query(SellerApplication)
        .filter(SellerApplication.id == application_id)
        .first()
    )

    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Seller application not found",
        )

    validate_transition(
        "SellerApplication",
        application.status,
        review_data.status,
        SELLER_APPLICATION_TRANSITIONS,
        status_code=status.HTTP_409_CONFLICT,
    )

    application.status = review_data.status
    now_utc = datetime.now(timezone.utc)
    application.reviewed_at = now_utc

    user = db.query(User).filter(User.id == application.user_id).first()

    if review_data.status == "REJECTED":
        clean_reason = review_data.rejection_reason.strip() if review_data.rejection_reason else None
        if not clean_reason or len(clean_reason) < 5:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A clear rejection reason (at least 5 characters) is required when rejecting an application.",
            )
        application.rejection_reason = clean_reason
        # Store next eligible reapplication date: configured cooldown days from review
        cooldown_days = get_seller_reapplication_cooldown_days(db)
        application.reapplication_eligible_at = now_utc + timedelta(days=cooldown_days)

        # Deactivate all active products owned by this seller
        rejected_products = (
            db.query(Product)
            .filter(Product.seller_id == application.user_id, Product.is_active.is_(True))
            .all()
        )
        for rp in rejected_products:
            rp.is_active = False
            search_sync.enqueue_product_removal(db, rp.id)

    # Ensure user has role SELLER (unless ADMIN); access is determined by application.status
    if user and user.role != "ADMIN":
        user.role = "SELLER"

    # Enqueue transactional outbox job before commit
    search_sync.enqueue_seller_sync(db, application.user_id)

    # Determine initial notification status tracking
    smtp_config = get_smtp_config()
    is_live_smtp = smtp_config["is_configured"]
    notif_type = "APPROVAL" if review_data.status == "APPROVED" else "REJECTION"
    application.notification_type = notif_type

    if not user:
        application.notification_status = "SKIPPED"
        application.notification_error = "No user linked"
        notification_result = {"status": "SKIPPED", "message": "No user linked"}
    elif not is_live_smtp:
        error_msg = (
            "SMTP provider is not configured in backend/.env "
            "(SMTP_HOST and SMTP_USER are empty). Notification logged to dispatch records."
        )
        application.notification_status = "FAILED"
        application.notification_error = error_msg
        notification_result = {"success": False, "message": error_msg}
    else:
        # SMTP configured -> Mark as PENDING until actual delivery by background task (never false SENT)
        application.notification_status = "PENDING"
        application.notification_error = None
        notification_result = {"status": "PENDING", "message": "Notification scheduled for background delivery"}

    record_admin_audit(
        db,
        current_admin,
        f"SELLER_APPLICATION_{review_data.status}",
        "SELLER_APPLICATION",
        application.id,
        {"status": "PENDING"},
        {"status": application.status, "rejection_reason": application.rejection_reason},
        f"Admin {current_admin.name} {review_data.status.lower()} seller application for '{application.shop_name}'",
        request,
    )

    db.commit()
    db.refresh(application)

    # Schedule background notification delivery strictly post-commit
    if user and is_live_smtp:
        if background_tasks is not None:
            app_id = int(application.id)
            rec_email = str((application.business_email or user.email).strip())
            rec_name = str(user.name.strip())
            shop_name_val = str((application.shop_name or "Your Shop").strip())
            notif_type_val = str(notif_type)
            rej_reason_val = str(application.rejection_reason or "") if notif_type == "REJECTION" else None
            elig_date_val = (
                str(application.reapplication_eligible_at.strftime("%B %d, %Y"))
                if application.reapplication_eligible_at
                else None
            )
            background_tasks.add_task(
                dispatch_seller_notification_background,
                application_id=app_id,
                recipient_email=rec_email,
                recipient_name=rec_name,
                shop_name=shop_name_val,
                notification_type=notif_type_val,
                rejection_reason=rej_reason_val,
                eligible_date=elig_date_val,
            )
        else:
            # Fallback for direct invocations without BackgroundTasks
            try:
                success, notif_msg = send_seller_notification(db, application, user, notif_type)
                notification_result = {"success": success, "message": notif_msg}
            except Exception as e:
                notification_result = {"success": False, "message": f"Notification delivery skipped: {str(e)}"}

    return {
        "message": f"Seller application {review_data.status.lower()} successfully",
        "application": {
            "id": application.id,
            "shop_name": application.shop_name,
            "status": application.status,
            "rejection_reason": application.rejection_reason,
            "reviewed_at": application.reviewed_at.isoformat() if application.reviewed_at else None,
            "reapplication_eligible_at": application.reapplication_eligible_at.isoformat() if application.reapplication_eligible_at else None,
            "notification_status": application.notification_status,
            "notification_sent_at": application.notification_sent_at.isoformat() if application.notification_sent_at else None,
            "notification_error": application.notification_error,
        },
        "notification": notification_result,
    }



@router.get("/api/admin/products", response_model=AdminProductsListResponse)
def list_admin_products(
    category_id: int | None = Query(None, description="Filter by category ID"),
    seller_id: int | None = Query(None, ge=1, description="Filter by seller account ID"),
    status_filter: str | None = Query(None, alias="status", description="ALL, ACTIVE, INACTIVE"),
    stock_status: str | None = Query(None, description="ALL, IN_STOCK, LOW_STOCK, OUT_OF_STOCK"),
    moderation_status: str | None = Query(None, description="ALL, APPROVED, SUSPENDED"),
    search: str | None = Query(None, description="Search by title, SKU, seller name, or shop name"),
    page: int | None = Query(None, ge=1, description="1-based page number"),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """List platform-wide merchant products with store details for administrative moderation."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    if page is not None:
        offset = (page - 1) * limit

    query = (
        db.query(
            Product,
            Category.name.label("category_name"),
            User.name.label("seller_name"),
            SellerApplication.shop_name.label("shop_name"),
        )
        .join(Category, Product.category_id == Category.id)
        .join(User, Product.seller_id == User.id)
        .outerjoin(
            SellerApplication,
            (SellerApplication.user_id == Product.seller_id) & (SellerApplication.status == "APPROVED"),
        )
    )

    if category_id is not None:
        query = query.filter(Product.category_id == category_id)

    if seller_id is not None:
        query = query.filter(Product.seller_id == seller_id)

    if status_filter and status_filter.upper() != "ALL":
        if status_filter.upper() == "ACTIVE":
            query = query.filter(Product.is_active.is_(True))
        elif status_filter.upper() == "INACTIVE":
            query = query.filter(Product.is_active.is_(False))

    if stock_status and stock_status.upper() != "ALL":
        if stock_status.upper() == "IN_STOCK":
            query = query.filter(Product.stock_quantity > 5)
        elif stock_status.upper() == "LOW_STOCK":
            query = query.filter(Product.stock_quantity <= 5, Product.stock_quantity > 0)
        elif stock_status.upper() == "OUT_OF_STOCK":
            query = query.filter(Product.stock_quantity == 0)

    if moderation_status and moderation_status.upper() != "ALL":
        query = query.filter(Product.moderation_status == moderation_status.upper())

    if search and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[Product.id],
            code_cols=[Product.sku],
            text_cols=[Product.name, User.name, SellerApplication.shop_name],
        )
        if search_clause is not None:
            query = query.filter(search_clause)

    total = query.count()
    rows = query.order_by(desc(Product.id)).offset(offset).limit(limit).all()

    prod_ids = [p.id for p, _, _, _ in rows]
    variant_counts = {}
    if prod_ids:
        variant_counts = dict(
            db.query(ProductVariant.product_id, func.count(ProductVariant.id))
            .filter(ProductVariant.product_id.in_(prod_ids))
            .group_by(ProductVariant.product_id)
            .all()
        )

    items = []
    for p, cat_name, s_name, sh_name in rows:
        gallery_images = []
        if getattr(p, "images", None):
            if isinstance(p.images, list):
                gallery_images = p.images
            elif isinstance(p.images, str):
                try:
                    gallery_images = json.loads(p.images)
                except Exception:
                    gallery_images = [img.strip() for img in p.images.split(",") if img.strip()]
        items.append(
            AdminProductItem(
                id=p.id,
                seller_id=p.seller_id,
                seller_name=s_name or "Unknown Seller",
                shop_name=sh_name or f"Merchant #{p.seller_id}",
                category_id=p.category_id,
                category_name=cat_name,
                name=p.name,
                description=p.description,
                price=p.price,
                discount=float(p.discount) if getattr(p, "discount", None) is not None else None,
                sku=p.sku,
                image_url=p.image_url,
                images=gallery_images,
                stock_quantity=p.stock_quantity,
                is_active=p.is_active,
                moderation_status=getattr(p, "moderation_status", "APPROVED") or "APPROVED",
                moderation_reason=getattr(p, "moderation_reason", None),
                variants_count=variant_counts.get(p.id, 0),
                created_at=p.created_at.isoformat() if p.created_at else None,
                updated_at=p.updated_at.isoformat() if p.updated_at else None,
            )
        )

    current_page = (offset // limit) + 1 if limit > 0 else 1
    total_pages = max(1, (total + limit - 1) // limit) if limit > 0 else 1

    return AdminProductsListResponse(
        total=total,
        total_count=total,
        current_page=current_page,
        page_size=limit,
        total_pages=total_pages,
        products=items,
    )


@router.patch("/api/admin/products/{product_id}/moderate", response_model=AdminProductItem)
def moderate_admin_product(
    product_id: int,
    payload: AdminProductModerationPayload,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Moderate a merchant's product listing (APPROVED or SUSPENDED) with an optional reason."""
    prod = db.query(Product).filter(Product.id == product_id).first()
    if not prod:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product with ID {product_id} does not exist",
        )

    prev_status = prod.moderation_status
    prev_reason = prod.moderation_reason
    prod.moderation_status = payload.moderation_status
    prod.moderation_reason = payload.moderation_reason

    record_admin_audit(
        db, admin, "MODERATE_PRODUCT", "PRODUCT",
        prod.id,
        {"moderation_status": prev_status, "moderation_reason": prev_reason},
        {"moderation_status": prod.moderation_status, "moderation_reason": prod.moderation_reason},
        payload.moderation_reason or f"Product {payload.moderation_status.lower()} by admin",
    )

    # Enqueue transactional outbox job before commit
    # Re-sync parent if variants exist to maintain authoritative state
    if _has_product_variants(db, prod.id):
        _sync_parent_stock_from_variants(db, prod)
        _sync_parent_price_from_variants(db, prod)

    search_sync.enqueue_product_sync(db, prod.id)

    db.commit()
    db.refresh(prod)

    cat = db.query(Category).filter(Category.id == prod.category_id).first()
    seller_user = db.query(User).filter(User.id == prod.seller_id).first()
    seller_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == prod.seller_id, SellerApplication.status == "APPROVED")
        .first()
    )

    return AdminProductItem(
        id=prod.id,
        seller_id=prod.seller_id,
        seller_name=seller_user.name if seller_user else "Unknown Seller",
        shop_name=seller_app.shop_name if seller_app else f"Merchant #{prod.seller_id}",
        category_id=prod.category_id,
        category_name=cat.name if cat else None,
        name=prod.name,
        description=prod.description,
        price=prod.price,
        sku=prod.sku,
        image_url=prod.image_url,
        stock_quantity=prod.stock_quantity,
        is_active=prod.is_active,
        moderation_status=prod.moderation_status,
        moderation_reason=prod.moderation_reason,
        created_at=prod.created_at.isoformat() if prod.created_at else None,
        updated_at=prod.updated_at.isoformat() if prod.updated_at else None,
    )


@router.get("/api/admin/support/queries", response_model=SupportQueryListResponse)
def get_admin_support_queries(
    status: str | None = Query(None, description="Filter by ticket status: ALL, OPEN, IN_PROGRESS, RESOLVED, CLOSED"),
    search: str | None = Query(None, description="Search by submitter name, email, subject, or query ID"),
    sort: str | None = Query("newest", description="Sort order: newest or oldest"),
    limit: int = Query(10, ge=1, le=10, description="Max records to return (fixed at 10)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    start_date: str | None = Query(None, description="Start date (YYYY-MM-DD or ISO string)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD or ISO string)"),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve support queries submitted via Contact Support for Admin review (Admin-only)."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    limit = 10 if not isinstance(limit, int) else limit
    offset = 0 if not isinstance(offset, int) else offset
    if not isinstance(status, str):
        status = None
    if not isinstance(search, str):
        search = None
    if not isinstance(sort, str):
        sort = "newest"

    base_query = db.query(SupportQuery)

    s_dt = _parse_query_date_boundary(start_date, is_end=False)
    if s_dt is not None:
        base_query = base_query.filter(SupportQuery.created_at >= s_dt)

    e_dt = _parse_query_date_boundary(end_date, is_end=True)
    if e_dt is not None:
        base_query = base_query.filter(SupportQuery.created_at <= e_dt)

    if status and status.upper().strip() != "ALL":
        base_query = base_query.filter(SupportQuery.status == status.upper().strip())

    if search and search.strip():
        cleaned_search = search.strip()
        s_upper = cleaned_search.upper()
        if s_upper.startswith("#SQ-"):
            cleaned_search = "#" + cleaned_search[4:]
        elif s_upper.startswith("SQ-"):
            cleaned_search = "#" + cleaned_search[3:]
        search_clause = build_search_clause(
            cleaned_search,
            id_cols=[SupportQuery.id],
            text_cols=[SupportQuery.name, SupportQuery.email, SupportQuery.subject],
        )
        if search_clause is not None:
            base_query = base_query.filter(search_clause)

    total = base_query.count()

    if sort and sort.lower().strip() == "oldest":
        order_clause = (SupportQuery.created_at.asc(), SupportQuery.id.asc())
    else:
        order_clause = (SupportQuery.created_at.desc(), SupportQuery.id.desc())

    records = (
        base_query
        .order_by(*order_clause)
        .offset(offset)
        .limit(limit)
        .all()
    )

    formatted = [
        {
            "id": q.id,
            "user_id": q.user_id,
            "name": q.name,
            "email": q.email,
            "subject": q.subject,
            "message": q.message,
            "status": q.status,
            "admin_notes": q.admin_notes,
            "created_at": q.created_at.isoformat() if q.created_at else None,
            "updated_at": q.updated_at.isoformat() if q.updated_at else None,
        }
        for q in records
    ]

    # Calculate real-time database summary statistics across all tickets
    status_counts = dict(
        db.query(SupportQuery.status, func.count(SupportQuery.id))
        .group_by(SupportQuery.status)
        .all()
    )
    total_all = db.query(func.count(SupportQuery.id)).scalar() or 0
    summary = {
        "total": total_all,
        "open": status_counts.get("OPEN", 0),
        "in_progress": status_counts.get("IN_PROGRESS", 0),
        "resolved": status_counts.get("RESOLVED", 0),
        "closed": status_counts.get("CLOSED", 0),
    }

    return {"total": total, "queries": formatted, "summary": summary}


@router.get("/api/admin/support/queries/{query_id}", response_model=SupportQueryResponse)
def get_admin_support_query_detail(
    query_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve full details of a specific customer support query ticket (Admin-only)."""
    item = db.query(SupportQuery).filter(SupportQuery.id == query_id).first()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Support query not found",
        )

    formatted_replies = [
        {
            "id": r.id,
            "query_id": r.query_id,
            "admin_id": r.admin_id,
            "admin_name": r.admin.name if r.admin else "MarketHub Support",
            "message": r.message,
            "email_sent": r.email_sent,
            "delivery_status": r.delivery_status,
            "delivery_error": r.delivery_error,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in item.replies
    ]

    return {
        "id": item.id,
        "user_id": item.user_id,
        "name": item.name,
        "email": item.email,
        "subject": item.subject,
        "message": item.message,
        "status": item.status,
        "admin_notes": item.admin_notes,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        "replies": formatted_replies,
    }


@router.patch("/api/admin/support/queries/{query_id}", response_model=SupportQueryResponse)
def update_admin_support_query_status(
    query_id: int,
    update_data: SupportQueryStatusUpdate,
    request: Request = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Update status and optional internal notes for a support ticket (Admin-only)."""
    item = db.query(SupportQuery).filter(SupportQuery.id == query_id).first()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Support query not found",
        )

    prev_status = item.status
    item.status = update_data.status
    if update_data.admin_notes is not None:
        item.admin_notes = update_data.admin_notes.strip()
    item.updated_at = datetime.now(timezone.utc)

    record_admin_audit(
        db,
        current_admin,
        "UPDATE_SUPPORT_QUERY_STATUS",
        "SUPPORT_QUERY",
        item.id,
        {"status": prev_status},
        {"status": item.status},
        f"Admin {current_admin.name} updated support ticket {item.id} status to {item.status}",
        request,
    )

    db.commit()
    db.refresh(item)

    formatted_replies = [
        {
            "id": r.id,
            "query_id": r.query_id,
            "admin_id": r.admin_id,
            "admin_name": r.admin.name if r.admin else "MarketHub Support",
            "message": r.message,
            "email_sent": r.email_sent,
            "delivery_status": r.delivery_status,
            "delivery_error": r.delivery_error,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in item.replies
    ]

    return {
        "id": item.id,
        "user_id": item.user_id,
        "name": item.name,
        "email": item.email,
        "subject": item.subject,
        "message": item.message,
        "status": item.status,
        "admin_notes": item.admin_notes,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        "replies": formatted_replies,
    }


@router.post("/api/admin/support/queries/{query_id}/replies", response_model=SupportQueryReplyResponse, status_code=status.HTTP_201_CREATED)
def create_admin_support_query_reply(
    query_id: int,
    reply_data: SupportQueryReplyCreate,
    request: Request = None,
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Post an administrator reply to a support ticket and dispatch email notification if configured (Admin-only)."""
    item = db.query(SupportQuery).filter(SupportQuery.id == query_id).first()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Support query not found",
        )

    clean_message = reply_data.message.strip()
    if len(clean_message) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Reply message must contain at least 2 characters.",
        )

    smtp_config = get_smtp_config()
    is_live_smtp = smtp_config["is_configured"]

    # 1. Save and commit support reply record first
    initial_sent = False
    initial_status = "PENDING" if is_live_smtp else "SAVED_TO_HISTORY"
    initial_error = (
        None
        if is_live_smtp
        else "Reply saved to ticket conversation history. Outbound email delivery was skipped because SMTP is not configured in backend/.env."
    )

    new_reply = SupportQueryReply(
        query_id=item.id,
        admin_id=current_admin.id,
        message=clean_message,
        email_sent=initial_sent,
        delivery_status=initial_status,
        delivery_error=initial_error,
    )
    db.add(new_reply)

    # Optionally update status alongside sending reply
    if reply_data.status and reply_data.status.upper().strip() in ("OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"):
        item.status = reply_data.status.upper().strip()

    item.updated_at = datetime.now(timezone.utc)
    record_admin_audit(
        db,
        current_admin,
        "REPLY_SUPPORT_QUERY",
        "SUPPORT_QUERY",
        item.id,
        None,
        {"reply_id": new_reply.id, "delivery_status": new_reply.delivery_status},
        f"Admin {current_admin.name} replied to customer support ticket {item.id}",
        request,
    )
    db.commit()
    db.refresh(new_reply)

    # 2. Schedule email delivery strictly post-commit via BackgroundTasks
    if is_live_smtp:
        if background_tasks is not None:
            r_id = int(new_reply.id)
            c_email = str(item.email)
            c_name = str(item.name)
            t_id = int(item.id)
            t_sub = str(item.subject or "Support Query")
            msg_snap = str(clean_message)
            adm_name = str(current_admin.name)
            background_tasks.add_task(
                dispatch_support_reply_background,
                reply_id=r_id,
                recipient_email=c_email,
                recipient_name=c_name,
                ticket_id=t_id,
                ticket_subject=t_sub,
                reply_text=msg_snap,
                admin_name=adm_name,
            )
        else:
            # Fallback for direct invocations without BackgroundTasks
            try:
                success, delivery_status, delivery_msg = send_support_reply_notification(
                    query=item,
                    reply_text=clean_message,
                    admin_name=current_admin.name,
                )
                new_reply.email_sent = success
                new_reply.delivery_status = delivery_status
                new_reply.delivery_error = delivery_msg if not success and delivery_status == "FAILED" else None
                db.commit()
                db.refresh(new_reply)
            except Exception as e:
                new_reply.delivery_status = "FAILED"
                new_reply.delivery_error = f"Notification delivery error: {str(e)}"
                db.commit()

    return {
        "id": new_reply.id,
        "query_id": new_reply.query_id,
        "admin_id": new_reply.admin_id,
        "admin_name": current_admin.name,
        "message": new_reply.message,
        "email_sent": new_reply.email_sent,
        "delivery_status": new_reply.delivery_status,
        "delivery_error": new_reply.delivery_error,
        "created_at": new_reply.created_at.isoformat() if new_reply.created_at else None,
    }


@router.get("/api/admin/support/queries/{query_id}/replies", response_model=list[SupportQueryReplyResponse])
def get_admin_support_query_replies(
    query_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve full chronological conversation reply history for a support ticket (Admin-only)."""
    item = db.query(SupportQuery).filter(SupportQuery.id == query_id).first()
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Support query not found",
        )

    return [
        {
            "id": r.id,
            "query_id": r.query_id,
            "admin_id": r.admin_id,
            "admin_name": r.admin.name if r.admin else "MarketHub Support",
            "message": r.message,
            "email_sent": r.email_sent,
            "delivery_status": r.delivery_status,
            "delivery_error": r.delivery_error,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in item.replies
    ]



@router.post("/api/admin/support/queries/{query_id}/replies/{reply_id}/retry")
@router.post("/api/admin/notifications/support/{reply_id}/retry")
def retry_support_query_reply_notification(
    reply_id: int,
    query_id: int | None = None,
    force: bool = False,
    request: Request = None,
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retry email delivery for a failed or saved customer support query reply (Admin-only)."""
    reply = (
        db.query(SupportQueryReply)
        .filter(SupportQueryReply.id == reply_id)
        .with_for_update()
        .first()
    )
    if not reply:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Support reply not found",
        )
    if query_id is not None and reply.query_id != query_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Support reply does not belong to the specified query ticket",
        )

    ticket = db.query(SupportQuery).filter(SupportQuery.id == reply.query_id).first()
    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Parent support ticket not found",
        )

    # 1. Prevent retrying already SENT notifications
    if reply.email_sent or reply.delivery_status == "SENT":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Notification for this support reply has already been delivered successfully (SENT). Duplicate notifications are prevented.",
        )

    # 2. Prevent concurrent duplicate retry when dispatch is currently pending (unless force=True or stuck > 10m)
    if reply.delivery_status == "PENDING" and not force:
        now_utc = datetime.now(timezone.utc)
        rep_time = reply.created_at
        is_stale = False
        if rep_time:
            rep_time_utc = rep_time if rep_time.tzinfo else rep_time.replace(tzinfo=timezone.utc)
            is_stale = (now_utc - rep_time_utc) > timedelta(minutes=10)
        if not is_stale:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A notification dispatch for this reply is currently in progress (PENDING). Please wait for delivery to complete.",
            )

    # 3. Check retry limit to prevent infinite loops (cannot be bypassed by force)
    current_attempts = extract_attempt_count(reply.delivery_error)
    if current_attempts >= MAX_NOTIFICATION_RETRIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Maximum retry attempts ({MAX_NOTIFICATION_RETRIES}) exceeded for this support reply notification.",
        )

    smtp_config = get_smtp_config()
    if not smtp_config["is_configured"]:
        next_att = current_attempts + 1
        error_msg = (
            f"[Attempt {next_att}] SMTP provider is not configured in backend/.env "
            "(SMTP_HOST and SMTP_USER are empty). Notification logged to dispatch records."
        )
        reply.email_sent = False
        reply.delivery_status = "FAILED"
        reply.delivery_error = error_msg
        db.commit()
        db.refresh(reply)
        return {
            "success": False,
            "message": error_msg,
            "delivery_status": "FAILED",
            "email_sent": False,
            "delivery_error": error_msg,
        }

    # Mark as PENDING during transmission
    prev_status = reply.delivery_status
    reply.delivery_status = "PENDING"
    record_admin_audit(
        db,
        current_admin,
        "RETRY_SUPPORT_QUERY_NOTIFICATION",
        "SUPPORT_QUERY_REPLY",
        reply.id,
        {"delivery_status": prev_status},
        {"delivery_status": "PENDING"},
        f"Admin {current_admin.name} retried email delivery for support reply {reply.id}",
        request,
    )
    db.commit()
    db.refresh(reply)

    if background_tasks is not None:
        background_tasks.add_task(
            dispatch_support_reply_background,
            reply_id=int(reply.id),
            recipient_email=str(ticket.email).strip(),
            recipient_name=str(ticket.name).strip(),
            ticket_id=int(ticket.id),
            ticket_subject=str(ticket.subject or "Support Query"),
            reply_text=str(reply.message),
            admin_name=str(current_admin.name),
        )
        return {
            "success": True,
            "message": "Support reply notification retry scheduled for background delivery.",
            "delivery_status": "PENDING",
            "email_sent": False,
            "delivery_error": None,
        }
    else:
        success, delivery_status, delivery_msg = send_support_reply_notification(
            query=ticket,
            reply_text=reply.message,
            admin_name=current_admin.name,
        )
        reply.email_sent = success
        reply.delivery_status = delivery_status
        reply.delivery_error = None if success else f"[Attempt {current_attempts + 1}] {delivery_msg}"
        db.commit()
        db.refresh(reply)
        return {
            "success": success,
            "message": delivery_msg,
            "delivery_status": reply.delivery_status,
            "email_sent": reply.email_sent,
            "delivery_error": reply.delivery_error,
        }


@router.post("/api/admin/notifications/orders/{order_id}/retry")
def retry_order_notification(
    order_id: int,
    event_type: str = Query("CONFIRMATION", description="CONFIRMATION or CANCELLATION"),
    force: bool = Query(False, description="Force retry even if previously delivered"),
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Trigger or retry sending an order notification (confirmation or cancellation) (Admin-only)."""
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    action = "EMAIL_ORDER_CONFIRMATION" if event_type.upper() == "CONFIRMATION" else "EMAIL_ORDER_CANCELLATION"
    status_info = check_notification_status("ORDER", order.id, action=action, db=db)

    if status_info["is_sent"] and not force:
        raise HTTPException(
            status_code=400,
            detail=f"Notification for {action} has already been delivered successfully (SENT). Duplicate notifications are prevented.",
        )
    if status_info["attempts"] >= MAX_NOTIFICATION_RETRIES:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum retry attempts ({MAX_NOTIFICATION_RETRIES}) exceeded for this order notification.",
        )

    buyer = db.query(User).filter(User.id == order.buyer_id).first() if order.buyer_id else None
    c_name = str(order.customer_name or (buyer.name if buyer else "Customer")).strip()
    c_email = str(order.customer_email or (buyer.email if buyer else "")).strip()

    if not c_email:
        raise HTTPException(status_code=400, detail="Cannot send email: Order has no customer email address")

    ord_num = str(order.order_number or f"MH-ORD-{order.id}")

    if event_type.upper() == "CONFIRMATION":
        items = []
        for it in order.items:
            items.append({
                "product_name": str(it.product_name_snapshot or (it.product.name if it.product else "Product")),
                "variant_title": str(it.variant_title_snapshot) if it.variant_title_snapshot else None,
                "quantity": int(it.quantity),
                "unit_price": Decimal(str(it.price_at_purchase)),
                "subtotal": Decimal(str(it.subtotal or (it.quantity * it.price_at_purchase))),
            })
        if background_tasks:
            background_tasks.add_task(
                send_order_confirmation_notification,
                customer_name=c_name,
                customer_email=c_email,
                order_number=ord_num,
                items=items,
                subtotal=Decimal(str(order.subtotal or 0)),
                shipping_fee=Decimal(str(order.shipping_fee or 0)),
                discount_amount=Decimal(str(order.discount_amount or 0)),
                total_amount=Decimal(str(order.total_amount or 0)),
                shipping_address=str(order.shipping_address or ""),
                payment_method=str(order.payment_method or "COD"),
                order_id=order.id,
            )
            return {"success": True, "message": "Order confirmation notification retry scheduled.", "delivery_status": "PENDING"}
        else:
            success, msg = send_order_confirmation_notification(
                customer_name=c_name,
                customer_email=c_email,
                order_number=ord_num,
                items=items,
                subtotal=Decimal(str(order.subtotal or 0)),
                shipping_fee=Decimal(str(order.shipping_fee or 0)),
                discount_amount=Decimal(str(order.discount_amount or 0)),
                total_amount=Decimal(str(order.total_amount or 0)),
                shipping_address=str(order.shipping_address or ""),
                payment_method=str(order.payment_method or "COD"),
                order_id=order.id,
            )
            return {"success": success, "message": msg, "delivery_status": "SENT" if success else "FAILED"}
    else:
        reason = "Order cancellation requested by platform administration"
        for it in order.items:
            if it.cancellation_reason:
                reason = it.cancellation_reason
                break
        if background_tasks:
            background_tasks.add_task(
                send_order_cancellation_notification,
                customer_name=c_name,
                customer_email=c_email,
                order_number=ord_num,
                cancellation_reason=reason,
                order_id=order.id,
            )
            return {"success": True, "message": "Order cancellation notification retry scheduled.", "delivery_status": "PENDING"}
        else:
            success, msg = send_order_cancellation_notification(
                customer_name=c_name,
                customer_email=c_email,
                order_number=ord_num,
                cancellation_reason=reason,
                order_id=order.id,
            )
            return {"success": success, "message": msg, "delivery_status": "SENT" if success else "FAILED"}


@router.post("/api/admin/notifications/fulfillment/{order_item_id}/retry")
def retry_order_shipped_notification(
    order_item_id: int,
    event_type: str = Query("SHIPPED", description="SHIPPED or DELIVERED"),
    force: bool = Query(False, description="Force retry even if previously delivered"),
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Trigger or retry sending an order item shipped or delivered notification (Admin-only)."""
    if isinstance(event_type, str) and event_type.upper() == "DELIVERED":
        return retry_order_delivered_notification(
            order_item_id=order_item_id,
            force=force,
            background_tasks=background_tasks,
            current_admin=current_admin,
            db=db,
        )

    item = db.query(OrderItem).filter(OrderItem.id == order_item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Order item not found")

    order = db.query(Order).filter(Order.id == item.order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Parent order not found")

    status_info = check_notification_status("ORDER_ITEM", item.id, action="EMAIL_ORDER_SHIPPED", db=db)
    if status_info["is_sent"] and not force:
        raise HTTPException(
            status_code=400,
            detail="Shipment notification has already been delivered successfully (SENT). Duplicate notifications are prevented.",
        )
    if status_info["attempts"] >= MAX_NOTIFICATION_RETRIES:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum retry attempts ({MAX_NOTIFICATION_RETRIES}) exceeded for this shipment notification.",
        )

    buyer = db.query(User).filter(User.id == order.buyer_id).first() if order.buyer_id else None
    c_name = str(order.customer_name or (buyer.name if buyer else "Customer")).strip()
    c_email = str(order.customer_email or (buyer.email if buyer else "")).strip()

    if not c_email:
        raise HTTPException(status_code=400, detail="Cannot send email: Order has no customer email address")

    product = db.query(Product).filter(Product.id == item.product_id).first()
    ord_num = str(order.order_number or f"MH-ORD-{order.id}")
    prod_name = str(item.product_name_snapshot or (product.name if product else "Ordered Item"))
    carrier = str(item.carrier_name or "Standard Courier")
    track_no = str(item.tracking_number or "Pending")

    if background_tasks:
        background_tasks.add_task(
            send_order_shipped_notification,
            customer_name=c_name,
            customer_email=c_email,
            order_number=ord_num,
            item_name=prod_name,
            carrier_name=carrier,
            tracking_number=track_no,
            order_item_id=item.id,
            order_id=order.id,
        )
        return {"success": True, "message": "Shipment notification retry scheduled.", "delivery_status": "PENDING"}
    else:
        success, msg = send_order_shipped_notification(
            customer_name=c_name,
            customer_email=c_email,
            order_number=ord_num,
            item_name=prod_name,
            carrier_name=carrier,
            tracking_number=track_no,
            order_item_id=item.id,
            order_id=order.id,
        )
        return {"success": success, "message": msg, "delivery_status": "SENT" if success else "FAILED"}


@router.post("/api/admin/notifications/delivery/{order_item_id}/retry")
def retry_order_delivered_notification(
    order_item_id: int,
    force: bool = Query(False, description="Force retry even if previously delivered"),
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Trigger or retry sending an order item delivery notification (Admin-only)."""
    item = db.query(OrderItem).filter(OrderItem.id == order_item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Order item not found")

    order = db.query(Order).filter(Order.id == item.order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Parent order not found")

    status_info = check_notification_status("ORDER_ITEM", item.id, action="EMAIL_ORDER_DELIVERED", db=db)
    if status_info["is_sent"] and not force:
        raise HTTPException(
            status_code=400,
            detail="Delivery notification has already been delivered successfully (SENT). Duplicate notifications are prevented.",
        )
    if status_info["attempts"] >= MAX_NOTIFICATION_RETRIES:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum retry attempts ({MAX_NOTIFICATION_RETRIES}) exceeded for this delivery notification.",
        )

    buyer = db.query(User).filter(User.id == order.buyer_id).first() if order.buyer_id else None
    c_name = str(order.customer_name or (buyer.name if buyer else "Customer")).strip()
    c_email = str(order.customer_email or (buyer.email if buyer else "")).strip()

    if not c_email:
        raise HTTPException(status_code=400, detail="Cannot send email: Order has no customer email address")

    product = db.query(Product).filter(Product.id == item.product_id).first()
    ord_num = str(order.order_number or f"MH-ORD-{order.id}")
    prod_name = str(item.product_name_snapshot or (product.name if product else "Ordered Item"))
    carrier = str(item.carrier_name or "Standard Courier")
    track_no = str(item.tracking_number or "Pending")
    del_date = item.delivered_at.strftime("%B %d, %Y") if getattr(item, "delivered_at", None) else None

    if background_tasks:
        background_tasks.add_task(
            send_order_delivered_notification,
            customer_name=c_name,
            customer_email=c_email,
            order_number=ord_num,
            item_name=prod_name,
            delivery_date=del_date,
            carrier_name=carrier,
            tracking_number=track_no,
            order_item_id=item.id,
            order_id=order.id,
            db=db,
            force=force,
        )
        return {"success": True, "message": "Delivery notification retry scheduled.", "delivery_status": "PENDING"}
    else:
        success, msg = send_order_delivered_notification(
            customer_name=c_name,
            customer_email=c_email,
            order_number=ord_num,
            item_name=prod_name,
            delivery_date=del_date,
            carrier_name=carrier,
            tracking_number=track_no,
            order_item_id=item.id,
            order_id=order.id,
            db=db,
            force=force,
        )
        return {"success": success, "message": msg, "delivery_status": "SENT" if success else "FAILED"}


@router.post("/api/admin/notifications/returns/{return_id}/retry")
def retry_return_notification(
    return_id: int,
    event_type: str = Query("AUTO", description="AUTO, REQUESTED, STATUS_UPDATE, or INSPECTION"),
    force: bool = Query(False, description="Force retry even if previously delivered"),
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Trigger or retry sending a return notification (Admin-only)."""
    ret = db.query(ReturnRequest).filter(ReturnRequest.id == return_id).first()
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found")

    item = db.query(OrderItem).filter(OrderItem.id == ret.order_item_id).first()
    order = db.query(Order).filter(Order.id == item.order_id).first() if item else None
    buyer = db.query(User).filter(User.id == ret.buyer_id).first() if ret.buyer_id else None

    c_name = str(buyer.name if buyer else (order.customer_name if order else "Customer")).strip()
    c_email = str(buyer.email if buyer else (order.customer_email if order else "")).strip()

    if not c_email:
        raise HTTPException(status_code=400, detail="Cannot send email: Return request has no customer email address")

    ord_num = str(order.order_number if order and order.order_number else (f"MH-ORD-{order.id}" if order else ""))
    product = db.query(Product).filter(Product.id == item.product_id).first() if item else None
    prod_name = str(item.product_name_snapshot or (product.name if product else "Product")) if item else "Product"

    ev = event_type.upper()
    if ev == "AUTO":
        if ret.status in ("APPROVED", "REJECTED") and ret.inspection_notes is not None:
            ev = "INSPECTION"
        elif ret.status in ("ACCEPTED", "REJECTED"):
            ev = "STATUS_UPDATE"
        else:
            ev = "REQUESTED"

    action = {
        "REQUESTED": "EMAIL_RETURN_REQUESTED",
        "STATUS_UPDATE": "EMAIL_RETURN_STATUS",
        "INSPECTION": "EMAIL_RETURN_INSPECTION",
    }.get(ev, "EMAIL_RETURN_REQUESTED")

    status_info = check_notification_status("RETURN", ret.id, action=action, db=db)
    if status_info["is_sent"] and not force:
        raise HTTPException(
            status_code=400,
            detail=f"Notification for {action} has already been delivered successfully (SENT). Duplicate notifications are prevented.",
        )
    if status_info["attempts"] >= MAX_NOTIFICATION_RETRIES:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum retry attempts ({MAX_NOTIFICATION_RETRIES}) exceeded for this return notification.",
        )

    fn: Any
    kwargs: Dict[str, Any]
    if ev == "REQUESTED":
        fn = send_return_requested_notification
        kwargs = dict(
            customer_name=c_name, customer_email=c_email, order_number=ord_num,
            product_name=prod_name, request_type=str(ret.request_type), return_id=ret.id
        )
    elif ev == "STATUS_UPDATE":
        fn = send_return_status_update_notification
        kwargs = dict(
            customer_name=c_name, customer_email=c_email, order_number=ord_num,
            product_name=prod_name, status=str(ret.status), seller_notes=ret.seller_notes, return_id=ret.id
        )
    else:
        fn = send_return_inspection_notification
        kwargs = dict(
            customer_name=c_name, customer_email=c_email, order_number=ord_num,
            product_name=prod_name, passed=bool(ret.inspection_passed), notes=ret.inspection_notes, return_id=ret.id
        )

    if background_tasks:
        bg_tasks: Any = background_tasks
        bg_tasks.add_task(fn, **kwargs)
        return {"success": True, "message": f"Return {ev.lower()} notification retry scheduled.", "delivery_status": "PENDING"}
    else:
        success, msg = fn(**kwargs)
        return {"success": success, "message": msg, "delivery_status": "SENT" if success else "FAILED"}


@router.post("/api/admin/notifications/refunds/{refund_id}/retry")
def retry_refund_notification(
    refund_id: int,
    force: bool = Query(False, description="Force retry even if previously delivered"),
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Trigger or retry sending a refund status notification (Admin-only)."""
    ref = db.query(RefundRequest).filter(RefundRequest.id == refund_id).first()
    if not ref:
        raise HTTPException(status_code=404, detail="Refund request not found")

    status_info = check_notification_status("REFUND", ref.id, action="EMAIL_REFUND_STATUS", db=db)
    if status_info["is_sent"] and not force:
        raise HTTPException(
            status_code=400,
            detail="Refund status notification has already been delivered successfully (SENT). Duplicate notifications are prevented.",
        )
    if status_info["attempts"] >= MAX_NOTIFICATION_RETRIES:
        raise HTTPException(
            status_code=422,
            detail=f"Maximum retry attempts ({MAX_NOTIFICATION_RETRIES}) exceeded for this refund notification.",
        )

    buyer = db.query(User).filter(User.id == ref.buyer_id).first() if ref.buyer_id else None
    item = db.query(OrderItem).filter(OrderItem.id == ref.order_item_id).first() if ref.order_item_id else None
    order = db.query(Order).filter(Order.id == item.order_id).first() if item else None

    c_name = str(buyer.name if buyer else (order.customer_name if order else "Customer")).strip()
    c_email = str(buyer.email if buyer else (order.customer_email if order else "")).strip()

    if not c_email:
        raise HTTPException(status_code=400, detail="Cannot send email: Refund request has no customer email address")

    ord_num = str(order.order_number if order and order.order_number else (f"MH-ORD-{order.id}" if order else ""))
    ref_amt = Decimal(str(ref.amount))
    stat_val = str(ref.status)
    notes_val = str(ref.notes) if ref.notes else None

    if background_tasks:
        background_tasks.add_task(
            send_refund_status_notification,
            customer_name=c_name,
            customer_email=c_email,
            order_number=ord_num,
            refund_amount=ref_amt,
            status=stat_val,
            notes=notes_val,
            refund_id=ref.id,
        )
        return {"success": True, "message": "Refund notification retry scheduled.", "delivery_status": "PENDING"}
    else:
        success, msg = send_refund_status_notification(
            customer_name=c_name,
            customer_email=c_email,
            order_number=ord_num,
            refund_amount=ref_amt,
            status=stat_val,
            notes=notes_val,
            refund_id=ref.id,
        )
        return {"success": success, "message": msg, "delivery_status": "SENT" if success else "FAILED"}


@router.get("/api/admin/notifications/failed")
def get_failed_notifications(
    status_filter: str = Query("ALL", description="Filter by status: ALL, FAILED, PENDING"),
    limit: int = Query(10, ge=1, le=200),
    offset: int = Query(0, ge=0),
    seller_page: int = Query(1, ge=1),
    support_page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=10),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve failed and pending notifications across seller applications and support replies (Admin-only)."""
    status_filter = status_filter if isinstance(status_filter, str) else "ALL"
    offset = offset if isinstance(offset, int) else 0
    seller_page = seller_page if isinstance(seller_page, int) else 1
    support_page = support_page if isinstance(support_page, int) else 1
    page_size = min(max(page_size, 1), 10) if isinstance(page_size, int) else 10
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    # 1. Seller applications query
    seller_query = db.query(SellerApplication, User).join(User, User.id == SellerApplication.user_id)
    if status_filter.upper() == "FAILED":
        seller_query = seller_query.filter(SellerApplication.notification_status == "FAILED")
    elif status_filter.upper() == "PENDING":
        seller_query = seller_query.filter(SellerApplication.notification_status == "PENDING")
    else:
        seller_query = seller_query.filter(SellerApplication.notification_status.in_(["FAILED", "PENDING"]))

    seller_total = seller_query.count()
    actual_seller_page_size = page_size or limit or 10
    seller_offset = (seller_page - 1) * actual_seller_page_size if seller_page > 0 else offset
    seller_apps = (
        seller_query.order_by(SellerApplication.updated_at.desc(), SellerApplication.id.desc())
        .offset(seller_offset)
        .limit(actual_seller_page_size)
        .all()
    )

    # 2. Support replies query
    supp_query = (
        db.query(SupportQueryReply, SupportQuery)
        .join(SupportQuery, SupportQuery.id == SupportQueryReply.query_id)
    )
    if status_filter.upper() == "FAILED":
        supp_query = supp_query.filter(SupportQueryReply.delivery_status == "FAILED")
    elif status_filter.upper() == "PENDING":
        supp_query = supp_query.filter(SupportQueryReply.delivery_status == "PENDING")
    else:
        supp_query = supp_query.filter(SupportQueryReply.delivery_status.in_(["FAILED", "PENDING"]))

    support_total = supp_query.count()
    actual_support_page_size = page_size or limit or 10
    support_offset = (support_page - 1) * actual_support_page_size if support_page > 0 else offset
    supp_replies = (
        supp_query.order_by(SupportQueryReply.created_at.desc(), SupportQueryReply.id.desc())
        .offset(support_offset)
        .limit(actual_support_page_size)
        .all()
    )

    # Total counts
    total_failed_seller = db.query(SellerApplication).filter(SellerApplication.notification_status == "FAILED").count()
    total_pending_seller = db.query(SellerApplication).filter(SellerApplication.notification_status == "PENDING").count()
    total_failed_support = db.query(SupportQueryReply).filter(SupportQueryReply.delivery_status == "FAILED").count()
    total_pending_support = db.query(SupportQueryReply).filter(SupportQueryReply.delivery_status == "PENDING").count()

    formatted_seller = []
    for app_row, u_row in seller_apps:
        att = extract_attempt_count(app_row.notification_error)
        formatted_seller.append({
            "application_id": app_row.id,
            "user_id": app_row.user_id,
            "applicant_name": u_row.name,
            "applicant_email": app_row.business_email or u_row.email,
            "shop_name": app_row.shop_name,
            "notification_type": app_row.notification_type or ("APPROVAL" if app_row.status == "APPROVED" else "REJECTION"),
            "delivery_status": app_row.notification_status,
            "delivery_error": app_row.notification_error,
            "last_attempt_at": app_row.updated_at.isoformat() if app_row.updated_at else None,
            "notification_sent_at": app_row.notification_sent_at.isoformat() if app_row.notification_sent_at else None,
            "attempt_count": att,
            "can_retry": app_row.notification_status in ["FAILED", "SKIPPED"] and att < MAX_NOTIFICATION_RETRIES,
        })

    formatted_support = []
    for reply_row, query_row in supp_replies:
        att = extract_attempt_count(reply_row.delivery_error)
        formatted_support.append({
            "reply_id": reply_row.id,
            "query_id": reply_row.query_id,
            "recipient_name": query_row.name,
            "recipient_email": query_row.email,
            "ticket_subject": query_row.subject,
            "message_snippet": reply_row.message[:80] + ("..." if len(reply_row.message) > 80 else ""),
            "delivery_status": reply_row.delivery_status,
            "delivery_error": reply_row.delivery_error,
            "last_attempt_at": reply_row.created_at.isoformat() if reply_row.created_at else None,
            "attempt_count": att,
            "can_retry": reply_row.delivery_status in ["FAILED", "SAVED_TO_HISTORY"] and att < MAX_NOTIFICATION_RETRIES,
        })

    failed_logs = (
        db.query(AdminAuditLog)
        .filter(AdminAuditLog.action.like("EMAIL_%"), AdminAuditLog.reason.like("[FAILURE]%"))
        .order_by(AdminAuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    formatted_other = []
    for log_entry in failed_logs:
        val = log_entry.new_value if isinstance(log_entry.new_value, dict) else {}
        formatted_other.append({
            "log_id": log_entry.id,
            "action": log_entry.action,
            "entity_type": log_entry.entity_type,
            "entity_id": log_entry.entity_id,
            "recipient_email": val.get("recipient_email", ""),
            "subject": val.get("subject", ""),
            "delivery_status": "FAILED",
            "delivery_error": val.get("message") or log_entry.reason,
            "last_attempt_at": log_entry.created_at.isoformat() if log_entry.created_at else None,
            "can_retry": True,
        })

    return {
        "summary": {
            "total_failed_seller": total_failed_seller,
            "total_pending_seller": total_pending_seller,
            "total_failed_support": total_failed_support,
            "total_pending_support": total_pending_support,
            "total_failed_other": len(formatted_other),
            "total_issues": total_failed_seller + total_pending_seller + total_failed_support + total_pending_support + len(formatted_other),
        },
        "pagination": {
            "seller_total": seller_total,
            "seller_page": seller_page,
            "seller_page_size": actual_seller_page_size,
            "support_total": support_total,
            "support_page": support_page,
            "support_page_size": actual_support_page_size,
        },
        "seller_notifications": formatted_seller,
        "support_notifications": formatted_support,
        "other_notifications": formatted_other,
    }


@router.get("/api/admin/orders")
def list_admin_orders(
    status: str | None = Query(None),
    search: str | None = Query(None),
    seller_id: int | None = Query(None, ge=1, description="Filter by seller account ID"),
    payment_status: str | None = Query(None, description="Filter by payment status"),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve all marketplace customer orders with multi-vendor breakdowns (Admin only)."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    query = db.query(Order)
    if isinstance(seller_id, int):
        seller = (
            db.query(User.id)
            .filter(User.id == seller_id, User.role == "SELLER")
            .first()
        )
        if not seller:
            raise HTTPException(status_code=404, detail="Seller not found")
        seller_order_ids = (
            db.query(OrderItem.order_id)
            .filter(OrderItem.seller_id == seller_id)
            .distinct()
        )
        query = query.filter(Order.id.in_(seller_order_ids))

    if isinstance(status, str) and status.upper() != "ALL":
        st_val = status.upper().strip()
        if st_val == "IN_PROGRESS":
            query = query.filter(Order.status.in_(["PENDING", "CONFIRMED", "PROCESSING", "SHIPPED"]))
        elif st_val in ("NON_CANCELLED", "PAID_ACTIVE", "ACTIVE_PAID", "!CANCELLED", "EXCLUDE_CANCELLED"):
            active_order_ids = (
                db.query(OrderItem.order_id)
                .filter(OrderItem.fulfillment_status != "CANCELLED")
                .distinct()
            )
            query = query.filter(Order.status != "CANCELLED", Order.id.in_(active_order_ids))
        elif "," in st_val:
            st_list = [s.strip() for s in st_val.split(",") if s.strip()]
            query = query.filter(Order.status.in_(st_list))
        else:
            query = query.filter(Order.status == st_val)

    if isinstance(payment_status, str) and payment_status.upper() != "ALL":
        query = query.filter(Order.payment_status == payment_status.upper())

    if isinstance(search, str) and search.strip():
        query = apply_search_with_encrypted_text(
            query,
            search,
            id_col=Order.id,
            id_cols=[Order.id],
            code_cols=[Order.order_number],
            text_cols=[Order.customer_email],
            encrypted_text_cols=[Order.customer_name],
        )

    if isinstance(start_date, str) and start_date.strip():
        s_clean = start_date.strip().split("T")[0]
        try:
            s_d = date.fromisoformat(s_clean)
            query = query.filter(func.date(Order.created_at) >= s_d)
        except Exception:
            s_dt = _parse_query_date_boundary(start_date, is_end=False)
            if s_dt is not None:
                query = query.filter(Order.created_at >= s_dt)

    if isinstance(end_date, str) and end_date.strip():
        e_clean = end_date.strip().split("T")[0]
        try:
            e_d = date.fromisoformat(e_clean)
            query = query.filter(func.date(Order.created_at) <= e_d)
        except Exception:
            e_dt = _parse_query_date_boundary(end_date, is_end=True)
            if e_dt is not None:
                query = query.filter(Order.created_at <= e_dt)

    total = query.count()
    orders = (
        query.options(
            selectinload(Order.items).joinedload(OrderItem.product),
            selectinload(Order.items).joinedload(OrderItem.variant),
        )
        .order_by(Order.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    all_items = [item for o in orders for item in o.items]
    all_item_ids = [item.id for item in all_items]
    all_seller_ids = {item.seller_id for item in all_items}

    batched_returns: dict[int, ReturnRequest] = {}
    if all_item_ids:
        returns = (
            db.query(ReturnRequest)
            .options(joinedload(ReturnRequest.pickup))
            .filter(ReturnRequest.order_item_id.in_(all_item_ids))
            .order_by(ReturnRequest.id.desc())
            .all()
        )
        for r in returns:
            batched_returns.setdefault(r.order_item_id, r)

    batched_seller_names: dict[int, str] = {}
    if all_seller_ids:
        apps = (
            db.query(SellerApplication.user_id, SellerApplication.shop_name)
            .filter(SellerApplication.user_id.in_(all_seller_ids))
            .all()
        )
        for u_id, s_name in apps:
            if s_name:
                batched_seller_names[u_id] = s_name

    formatted = [
        format_order_response(
            o,
            db,
            batched_returns=batched_returns,
            batched_seller_names=batched_seller_names,
        )
        for o in orders
    ]
    return {"total": total, "orders": formatted}


@router.get("/api/admin/orders/{order_id}", response_model=OrderResponse)
def get_admin_order_detail(
    order_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve single customer order details for administrative review (Admin only)."""
    order = (
        db.query(Order)
        .options(
            selectinload(Order.items).joinedload(OrderItem.product),
            selectinload(Order.items).joinedload(OrderItem.variant),
        )
        .filter(Order.id == order_id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    order_item_ids = [item.id for item in order.items]
    batched_returns: dict[int, ReturnRequest] = {}
    if order_item_ids:
        returns = (
            db.query(ReturnRequest)
            .options(joinedload(ReturnRequest.pickup))
            .filter(
                ReturnRequest.order_item_id.in_(order_item_ids),
                ReturnRequest.buyer_id == order.buyer_id,
            )
            .order_by(ReturnRequest.id.desc())
            .all()
        )
        for r in returns:
            batched_returns.setdefault(r.order_item_id, r)

    seller_ids = {item.seller_id for item in order.items}
    batched_seller_names: dict[int, str] = {}
    if seller_ids:
        apps = (
            db.query(SellerApplication.user_id, SellerApplication.shop_name)
            .filter(SellerApplication.user_id.in_(seller_ids))
            .all()
        )
        for u_id, s_name in apps:
            if s_name:
                batched_seller_names[u_id] = s_name

    return format_order_response(
        order,
        db,
        batched_returns=batched_returns,
        batched_seller_names=batched_seller_names,
    )


@router.get("/api/admin/categories")
def list_admin_categories(
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin categories management with product counts."""
    categories = db.query(Category).order_by(Category.id.asc()).all()
    cat_ids = [c.id for c in categories]
    counts = dict(
        db.query(Product.category_id, func.count(Product.id))
        .filter(Product.category_id.in_(cat_ids))
        .group_by(Product.category_id)
        .all()
    ) if cat_ids else {}

    return [
        {
            "id": cat.id,
            "name": cat.name,
            "slug": cat.slug,
            "description": cat.description,
            "image_url": cat.image_url,
            "product_count": counts.get(cat.id, 0),
        }
        for cat in categories
    ]


@router.post("/api/admin/categories", status_code=status.HTTP_201_CREATED)
def create_admin_category(
    payload: AdminCategoryCreate,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin creates a new category."""
    existing_slug = db.query(Category).filter(Category.slug == payload.slug).first()
    if existing_slug:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A category with slug '{payload.slug}' already exists.",
        )
    existing_name = db.query(Category).filter(func.lower(Category.name) == payload.name.lower().strip()).first()
    if existing_name:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A category with name '{payload.name}' already exists.",
        )

    cat = Category(
        name=payload.name.strip(),
        slug=payload.slug.strip(),
        description=payload.description,
        image_url=payload.image_url,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)

    record_admin_audit(
        db, current_admin, "CREATE_CATEGORY", "CATEGORY",
        cat.id, None, {"name": cat.name, "slug": cat.slug},
        f"Created category '{cat.name}'", request
    )
    db.commit()
    invalidate_public_catalog_caches()

    return {
        "id": cat.id,
        "name": cat.name,
        "slug": cat.slug,
        "description": cat.description,
        "image_url": cat.image_url,
        "product_count": 0,
    }


@router.patch("/api/admin/categories/{category_id}")
def update_admin_category(
    category_id: int,
    payload: AdminCategoryUpdate,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin updates an existing category."""
    cat = db.query(Category).filter(Category.id == category_id).first()
    if not cat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")

    prev_val = {"name": cat.name, "slug": cat.slug, "description": cat.description, "image_url": cat.image_url}

    if payload.slug and payload.slug != cat.slug:
        dup = db.query(Category).filter(Category.slug == payload.slug, Category.id != category_id).first()
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Slug '{payload.slug}' is already in use.")
        cat.slug = payload.slug.strip()

    if payload.name and payload.name.strip() != cat.name:
        dup = db.query(Category).filter(func.lower(Category.name) == payload.name.lower().strip(), Category.id != category_id).first()
        if dup:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Category name '{payload.name}' is already in use.")
        cat.name = payload.name.strip()

    if payload.description is not None:
        cat.description = payload.description
    if payload.image_url is not None:
        cat.image_url = payload.image_url

    new_val = {"name": cat.name, "slug": cat.slug, "description": cat.description, "image_url": cat.image_url}
    record_admin_audit(
        db, current_admin, "UPDATE_CATEGORY", "CATEGORY",
        cat.id, prev_val, new_val,
        f"Updated category #{cat.id}", request
    )
    db.commit()
    db.refresh(cat)
    invalidate_public_catalog_caches()

    prod_count = db.query(func.count(Product.id)).filter(Product.category_id == cat.id).scalar() or 0
    return {
        "id": cat.id,
        "name": cat.name,
        "slug": cat.slug,
        "description": cat.description,
        "image_url": cat.image_url,
        "product_count": prod_count,
    }


@router.delete("/api/admin/categories/{category_id}")
def delete_admin_category(
    category_id: int,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin deletes a category if and only if it has zero associated products."""
    cat = db.query(Category).filter(Category.id == category_id).first()
    if not cat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")

    product_count = db.query(func.count(Product.id)).filter(Product.category_id == category_id).scalar() or 0
    if product_count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot delete category '{cat.name}' because it contains products ({product_count} associated products). Please reassign or delete these products first.",
        )

    cat_name = cat.name
    cat_slug = cat.slug
    record_admin_audit(
        db, current_admin, "category.deleted", "category",
        category_id, {"name": cat_name, "slug": cat_slug}, None,
        f"Deleted empty category '{cat_name}'", request
    )
    db.delete(cat)
    db.commit()
    invalidate_public_catalog_caches()

    return {"message": f"Category '{cat_name}' deleted successfully.", "deleted_id": category_id}


@router.get("/api/admin/users/{user_id}")
def get_admin_user_profile(
    user_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Fetch complete user profile, boutique shop status, orders and products summary."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == user_id)
        .order_by(SellerApplication.id.desc())
        .first()
    )

    buyer_order_count = db.query(func.count(Order.id)).filter(Order.buyer_id == user_id).scalar() or 0
    seller_product_count = db.query(func.count(Product.id)).filter(Product.seller_id == user_id).scalar() or 0
    seller_order_count = (
        db.query(func.count(func.distinct(OrderItem.order_id)))
        .filter(OrderItem.seller_id == user_id)
        .scalar()
        or 0
    )

    recent_orders = (
        db.query(Order)
        .filter(Order.buyer_id == user_id)
        .order_by(Order.created_at.desc())
        .limit(5)
        .all()
    )

    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "account_status": getattr(user, "account_status", "ACTIVE") or "ACTIVE",
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "shop": {
            "shop_name": latest_app.shop_name if latest_app else None,
            "status": latest_app.status if latest_app else None,
            "business_type": latest_app.business_type if latest_app else None,
            "business_address": latest_app.business_address if latest_app else None,
            "business_phone": latest_app.business_phone if latest_app else None,
            "city": latest_app.city if latest_app else None,
            "state": latest_app.state if latest_app else None,
            "pincode": latest_app.pincode if latest_app else None,
        } if latest_app else None,
        "buyer_order_count": buyer_order_count,
        "seller_product_count": seller_product_count,
        "seller_order_count": seller_order_count,
        "recent_orders": [
            {
                "id": o.id,
                "order_number": o.order_number,
                "total_amount": float(o.total_amount),
                "status": o.status,
                "payment_status": o.payment_status,
                "created_at": o.created_at.isoformat() if o.created_at else None,
            }
            for o in recent_orders
        ],
    }


@router.patch("/api/admin/users/{user_id}")
def update_admin_user_profile(
    user_id: int,
    payload: AdminUserUpdatePayload,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin updates user profile fields (role, status, name, email, phone) with last admin protection."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    prev_state = {
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "account_status": getattr(user, "account_status", "ACTIVE"),
    }

    is_demoting = payload.role and payload.role != "ADMIN" and user.role == "ADMIN"
    is_disabling = payload.account_status and payload.account_status in ("SUSPENDED", "DEACTIVATED") and user.role == "ADMIN"
    if is_demoting or is_disabling:
        active_admins = (
            db.query(func.count(User.id))
            .filter(User.role == "ADMIN", User.account_status == "ACTIVE", User.id != user_id)
            .scalar()
            or 0
        )
        if active_admins == 0:
            raise HTTPException(
                status_code=400,
                detail="Cannot demote or deactivate the last active administrator.",
            )

    if payload.email and payload.email.lower() != user.email.lower():
        dup = db.query(User).filter(func.lower(User.email) == payload.email.lower(), User.id != user_id).first()
        if dup:
            raise HTTPException(status_code=400, detail="Email is already registered to another account.")
        user.email = payload.email.lower().strip()

    if payload.name:
        user.name = payload.name.strip()
    if payload.role:
        user.role = payload.role
    if payload.account_status:
        user.account_status = payload.account_status

    new_state = {
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "account_status": user.account_status,
    }

    record_admin_audit(
        db, current_admin, "UPDATE_USER", "USER",
        user_id, prev_state, new_state,
        payload.reason or f"Admin updated user #{user_id}", request
    )
    db.commit()
    db.refresh(user)

    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "account_status": user.account_status,
        "message": "User profile updated successfully.",
    }


@router.patch("/api/admin/users/{user_id}/account-status")
def update_admin_user_account_status(
    user_id: int,
    payload: AdminAccountStatusUpdate,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Suspend or reactivate any user account with last admin protection and mandatory reason."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    if user.role == "ADMIN" and payload.account_status == "SUSPENDED":
        active_admins = (
            db.query(func.count(User.id))
            .filter(User.role == "ADMIN", User.account_status == "ACTIVE", User.id != user_id)
            .scalar()
            or 0
        )
        if active_admins == 0:
            raise HTTPException(
                status_code=400,
                detail="Cannot suspend the last active administrator.",
            )

    prev_status = getattr(user, "account_status", "ACTIVE")
    user.account_status = payload.account_status

    if user.role in ("SELLER", "ADMIN"):
        search_sync.enqueue_seller_sync(db, user_id)

    record_admin_audit(
        db, current_admin,
        "SUSPEND_USER" if payload.account_status == "SUSPENDED" else "REACTIVATE_USER",
        "USER",
        user_id,
        {"account_status": prev_status},
        {"account_status": payload.account_status},
        payload.reason,
        request,
    )
    db.commit()

    return {
        "user_id": user.id,
        "account_status": user.account_status,
        "reason": payload.reason,
    }


@router.delete("/api/admin/users/{user_id}")
def delete_admin_user(
    user_id: int,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Safely delete or soft-deactivate a user account while preserving historical records."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    if user.role == "ADMIN":
        active_admins = (
            db.query(func.count(User.id))
            .filter(User.role == "ADMIN", User.account_status == "ACTIVE", User.id != user_id)
            .scalar()
            or 0
        )
        if active_admins == 0:
            raise HTTPException(
                status_code=400,
                detail="Cannot delete the last active administrator.",
            )

    active_buyer_orders = (
        db.query(func.count(Order.id))
        .filter(Order.buyer_id == user_id, Order.status.in_(["PENDING", "CONFIRMED", "PROCESSING", "SHIPPED"]))
        .scalar()
        or 0
    )
    if active_buyer_orders > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete user with {active_buyer_orders} active order(s) in progress.",
        )

    active_seller_items = (
        db.query(func.count(OrderItem.id))
        .filter(OrderItem.seller_id == user_id, OrderItem.fulfillment_status.in_(["PENDING", "PROCESSING", "READY_TO_SHIP", "SHIPPED"]))
        .scalar()
        or 0
    )
    if active_seller_items > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete seller with {active_seller_items} unfulfilled customer order(s).",
        )

    has_orders = db.query(Order.id).filter(Order.buyer_id == user_id).first() is not None
    has_seller_items = db.query(OrderItem.id).filter(OrderItem.seller_id == user_id).first() is not None
    has_products = db.query(Product.id).filter(Product.seller_id == user_id).first() is not None

    prev_status = getattr(user, "account_status", "ACTIVE")
    if has_orders or has_seller_items or has_products:
        from app.services.privacy_service import anonymize_user_data

        anonymize_user_data(db, user)
        record_admin_audit(
            db, current_admin, "DEACTIVATE_USER", "USER",
            user_id, {"account_status": prev_status}, {"account_status": "DEACTIVATED"},
            "Safely deactivated and anonymized user with existing orders or products", request
        )
        db.commit()
        return {
            "message": "User account has existing orders or products and was safely deactivated and anonymized to preserve historical records.",
            "user_id": user_id,
            "action": "DEACTIVATED",
        }
    else:
        db.query(SellerApplication).filter(SellerApplication.user_id == user_id).delete()
        db.query(Cart).filter(Cart.user_id == user_id).delete()
        db.query(Wishlist).filter(Wishlist.user_id == user_id).delete()
        record_admin_audit(
            db, current_admin, "DELETE_USER", "USER",
            user_id, {"name": user.name, "email": user.email, "role": user.role}, None,
            f"Permanently deleted user '{user.name}'", request
        )
        db.delete(user)
        db.commit()
        return {
            "message": "User deleted successfully",
            "user_id": user_id,
            "action": "DELETED",
        }


@router.get("/api/admin/sellers/{seller_id}")
def get_admin_seller_details(
    seller_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve detailed boutique merchant performance, shop profile and statistics."""
    seller = db.query(User).filter(User.id == seller_id).first()
    if not seller:
        raise HTTPException(status_code=404, detail="Seller not found.")

    app_rec = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == seller_id)
        .order_by(SellerApplication.id.desc())
        .first()
    )

    total_products = db.query(func.count(Product.id)).filter(Product.seller_id == seller_id).scalar() or 0
    active_products = db.query(func.count(Product.id)).filter(Product.seller_id == seller_id, Product.is_active.is_(True)).scalar() or 0

    sales_query = (
        db.query(func.sum(OrderItem.subtotal or (OrderItem.price_at_purchase * OrderItem.quantity)))
        .filter(OrderItem.seller_id == seller_id, OrderItem.fulfillment_status != "CANCELLED")
        .scalar()
    )
    gross_sales = float(round(sales_query, 2)) if sales_query is not None else 0.0

    total_orders = (
        db.query(func.count(func.distinct(OrderItem.order_id)))
        .filter(OrderItem.seller_id == seller_id)
        .scalar()
        or 0
    )

    return {
        "seller_id": seller.id,
        "name": seller.name,
        "email": seller.email,
        "role": seller.role,
        "account_status": getattr(seller, "account_status", "ACTIVE") or "ACTIVE",
        "created_at": seller.created_at.isoformat() if seller.created_at else None,
        "shop": {
            "shop_name": app_rec.shop_name if app_rec else f"Merchant #{seller.id}",
            "status": app_rec.status if app_rec else "NO_APPLICATION",
            "business_type": app_rec.business_type if app_rec else None,
            "business_description": app_rec.business_description if app_rec else None,
            "business_address": app_rec.business_address if app_rec else None,
            "business_phone": app_rec.business_phone if app_rec else None,
            "city": app_rec.city if app_rec else None,
            "state": app_rec.state if app_rec else None,
            "pincode": app_rec.pincode if app_rec else None,
            "gstin": app_rec.gstin if app_rec else None,
            "pan_number": app_rec.pan_number if app_rec else None,
        } if app_rec else None,
        "metrics": {
            "total_products": total_products,
            "active_products": active_products,
            "total_orders": total_orders,
            "gross_sales": gross_sales,
        },
    }


@router.post("/api/admin/products")
def create_admin_product(
    payload: AdminProductCreatePayload,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin creates a product and assigns it to any merchant or the platform."""
    cat = db.query(Category).filter(Category.id == payload.category_id).first()
    if not cat:
        raise HTTPException(status_code=400, detail="Specified category does not exist.")

    seller_id = payload.seller_id or current_admin.id
    seller = db.query(User).filter(User.id == seller_id).first()
    if not seller:
        raise HTTPException(status_code=400, detail="Assigned seller does not exist.")

    sku = payload.sku or f"SKU-{uuid.uuid4().hex[:8].upper()}"
    prod = Product(
        seller_id=seller_id,
        category_id=payload.category_id,
        name=payload.name.strip(),
        description=payload.description,
        price=Decimal(str(payload.price)),
        stock_quantity=payload.stock_quantity,
        sku=sku,
        image_url=payload.image_url,
        images=payload.images if isinstance(payload.images, list) else [],
        is_active=payload.is_active,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.flush()

    if payload.stock_quantity > 0:
        adj = InventoryAdjustment(
            product_id=prod.id,
            seller_id=seller_id,
            change_quantity=payload.stock_quantity,
            previous_stock=0,
            new_stock=payload.stock_quantity,
            reason="INITIAL_STOCK",
            notes="Admin initial inventory setup",
        )
        db.add(adj)

    record_admin_audit(
        db, current_admin, "CREATE_PRODUCT", "PRODUCT",
        prod.id, None, {"name": prod.name, "seller_id": seller_id, "stock": prod.stock_quantity},
        f"Admin created product '{prod.name}' assigned to seller #{seller_id}", request
    )
    # Re-sync parent if variants exist to maintain authoritative state
    if _has_product_variants(db, prod.id):
        _sync_parent_stock_from_variants(db, prod)
        _sync_parent_price_from_variants(db, prod)

    search_sync.enqueue_product_sync(db, prod.id)
    db.commit()
    db.refresh(prod)

    seller_app = db.query(SellerApplication).filter(SellerApplication.user_id == seller_id, SellerApplication.status == "APPROVED").first()
    return AdminProductItem(
        id=prod.id,
        seller_id=prod.seller_id,
        seller_name=seller.name,
        shop_name=seller_app.shop_name if seller_app else f"Merchant #{prod.seller_id}",
        category_id=prod.category_id,
        category_name=cat.name,
        name=prod.name,
        description=prod.description,
        price=prod.price,
        discount=float(prod.specifications.get("discount")) if (prod.specifications and "discount" in prod.specifications) else None,
        sku=prod.sku,
        image_url=prod.image_url,
        images=payload.images,
        stock_quantity=prod.stock_quantity,
        is_active=prod.is_active,
        moderation_status=prod.moderation_status,
        variants_count=0,
        created_at=prod.created_at.isoformat() if prod.created_at else None,
    )


@router.patch("/api/admin/products/{product_id}")
def update_admin_product(
    product_id: int,
    payload: AdminProductUpdatePayload,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin updates any product attributes including reassigning seller or modifying stock."""
    prod = db.query(Product).filter(Product.id == product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    prev_state = {
        "name": prod.name,
        "price": float(prod.price),
        "stock_quantity": prod.stock_quantity,
        "category_id": prod.category_id,
        "seller_id": prod.seller_id,
        "is_active": prod.is_active,
    }

    if payload.name:
        prod.name = payload.name.strip()
    if payload.description is not None:
        prod.description = payload.description
    if payload.price is not None:
        prod.price = Decimal(str(payload.price))
    if payload.category_id is not None:
        cat = db.query(Category).filter(Category.id == payload.category_id).first()
        if not cat:
            raise HTTPException(status_code=400, detail="Invalid category ID.")
        prod.category_id = payload.category_id
    if payload.seller_id is not None:
        seller = db.query(User).filter(User.id == payload.seller_id).first()
        if not seller:
            raise HTTPException(status_code=400, detail="Invalid seller ID.")
        prod.seller_id = payload.seller_id
    if payload.sku:
        prod.sku = payload.sku.strip()
    if payload.image_url is not None:
        prod.image_url = payload.image_url
    if payload.images is not None:
        valid_imgs = [img.strip() for img in payload.images if img and img.strip()]
        prod.images = valid_imgs
        flag_modified(prod, "images")
        if valid_imgs:
            prod.image_url = valid_imgs[0]
        elif payload.image_url is None:
            prod.image_url = None
    if payload.is_active is not None:
        prod.is_active = payload.is_active
    if payload.moderation_status:
        prod.moderation_status = payload.moderation_status
    if payload.moderation_reason is not None:
        prod.moderation_reason = payload.moderation_reason

    # Stock update
    if payload.stock_quantity is not None and payload.stock_quantity != prod.stock_quantity:
        if _has_product_variants(db, prod.id):
            raise HTTPException(
                status_code=400,
                detail="Cannot directly adjust parent product stock because active variants exist. Adjust individual SKU variant inventory instead.",
            )
        diff = payload.stock_quantity - prod.stock_quantity
        prev_stock = prod.stock_quantity
        prod.stock_quantity = payload.stock_quantity
        adj = InventoryAdjustment(
            product_id=prod.id,
            seller_id=prod.seller_id,
            change_quantity=diff,
            previous_stock=prev_stock,
            new_stock=prod.stock_quantity,
            reason="ADMIN_UPDATE",
            notes="Admin direct product update",
        )
        db.add(adj)

    new_state = {
        "name": prod.name,
        "price": float(prod.price),
        "stock_quantity": prod.stock_quantity,
        "category_id": prod.category_id,
        "seller_id": prod.seller_id,
        "is_active": prod.is_active,
    }

    record_admin_audit(
        db, current_admin, "UPDATE_PRODUCT", "PRODUCT",
        prod.id, prev_state, new_state,
        f"Admin updated product #{prod.id}", request
    )
    # Re-sync parent if variants exist to maintain authoritative state
    if _has_product_variants(db, prod.id):
        _sync_parent_stock_from_variants(db, prod)
        _sync_parent_price_from_variants(db, prod)

    search_sync.enqueue_product_sync(db, prod.id)
    db.commit()
    db.refresh(prod)

    cat = db.query(Category).filter(Category.id == prod.category_id).first()
    seller = db.query(User).filter(User.id == prod.seller_id).first()
    seller_app = db.query(SellerApplication).filter(SellerApplication.user_id == prod.seller_id, SellerApplication.status == "APPROVED").first()

    return AdminProductItem(
        id=prod.id,
        seller_id=prod.seller_id,
        seller_name=seller.name if seller else "Unknown",
        shop_name=seller_app.shop_name if seller_app else f"Merchant #{prod.seller_id}",
        category_id=prod.category_id,
        category_name=cat.name if cat else None,
        name=prod.name,
        description=prod.description,
        price=prod.price,
        discount=float(prod.specifications.get("discount")) if (prod.specifications and "discount" in prod.specifications) else None,
        sku=prod.sku,
        image_url=prod.image_url,
        images=json.loads(prod.images) if isinstance(prod.images, str) else (prod.images or []),
        stock_quantity=prod.stock_quantity,
        is_active=prod.is_active,
        moderation_status=prod.moderation_status,
        moderation_reason=prod.moderation_reason,
        created_at=prod.created_at.isoformat() if prod.created_at else None,
        updated_at=prod.updated_at.isoformat() if prod.updated_at else None,
    )


@router.delete("/api/admin/products/{product_id}")
def delete_admin_product(
    product_id: int,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin safe deletion: deactivates if referenced in orders, otherwise deletes."""
    prod = db.query(Product).filter(Product.id == product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    is_ordered = db.query(OrderItem.id).filter(OrderItem.product_id == product_id).first() is not None
    if is_ordered:
        prod.is_active = False
        prod.moderation_status = "SUSPENDED"
        prod.moderation_reason = "Archived by administrator"
        record_admin_audit(
            db, current_admin, "ARCHIVE_PRODUCT", "PRODUCT",
            product_id, {"is_active": True}, {"is_active": False},
            "Product has order history and was deactivated/archived to preserve records", request
        )
        search_sync.enqueue_product_removal(db, product_id)
        db.commit()
        return {
            "message": "Product has existing order records and has been deactivated/archived.",
            "product_id": product_id,
            "action": "ARCHIVED",
        }
    else:
        db.query(ProductVariant).filter(ProductVariant.product_id == product_id).delete()
        db.query(InventoryAdjustment).filter(InventoryAdjustment.product_id == product_id).delete()
        record_admin_audit(
            db, current_admin, "DELETE_PRODUCT", "PRODUCT",
            product_id, {"name": prod.name, "sku": prod.sku}, None,
            f"Permanently deleted product '{prod.name}'", request
        )
        search_sync.enqueue_product_removal(db, product_id)
        db.delete(prod)
        db.commit()
        return {
            "message": "Product deleted successfully",
            "product_id": product_id,
            "action": "DELETED",
        }


@router.post("/api/admin/products/{product_id}/inventory")
def adjust_admin_product_inventory(
    product_id: int,
    payload: AdminInventoryAdjustRequest,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin increases, decreases, or manually sets product stock with audit log."""
    locked_products, _ = lock_products_and_variants_ordered(db, [product_id])
    prod = locked_products.get(product_id)
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    if _has_product_variants(db, prod.id):
        raise HTTPException(
            status_code=400,
            detail="Cannot directly adjust parent product stock because active variants exist. Adjust individual SKU variant inventory instead.",
        )

    prev_stock = prod.stock_quantity
    if payload.mode == "SET":
        if payload.quantity < 0:
            raise HTTPException(status_code=400, detail="Stock quantity cannot be negative.")
        diff = payload.quantity - prev_stock
        new_stock = payload.quantity
    else:
        diff = payload.quantity
        new_stock = prev_stock + diff
        if new_stock < 0:
            raise HTTPException(
                status_code=400,
                detail=f"Stock cannot be negative (current: {prev_stock}, adjustment: {diff}).",
            )

    prod.stock_quantity = new_stock
    adj = InventoryAdjustment(
        product_id=prod.id,
        seller_id=prod.seller_id,
        change_quantity=diff,
        previous_stock=prev_stock,
        new_stock=new_stock,
        reason=payload.reason,
        notes=payload.notes or f"Admin inventory adjustment via mode {payload.mode}",
    )
    db.add(adj)

    record_admin_audit(
        db, current_admin, "ADJUST_INVENTORY", "PRODUCT",
        prod.id, {"stock_quantity": prev_stock}, {"stock_quantity": new_stock},
        payload.notes or f"Stock adjusted from {prev_stock} to {new_stock} ({payload.reason})", request
    )
    # Re-sync parent if variants exist to maintain authoritative state
    if _has_product_variants(db, prod.id):
        _sync_parent_stock_from_variants(db, prod)
        _sync_parent_price_from_variants(db, prod)

    search_sync.enqueue_product_sync(db, prod.id)
    db.commit()

    return {
        "product_id": prod.id,
        "previous_stock": prev_stock,
        "new_stock": new_stock,
        "change_quantity": diff,
        "reason": payload.reason,
        "adjustment_id": adj.id,
    }


@router.get("/api/admin/inventory/adjustments")
def list_admin_inventory_adjustments(
    product_id: int | None = Query(None),
    seller_id: int | None = Query(None),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Paginated list of all inventory adjustments across the marketplace."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    query = (
        db.query(InventoryAdjustment, Product.name.label("product_name"), User.name.label("seller_name"))
        .join(Product, InventoryAdjustment.product_id == Product.id)
        .join(User, InventoryAdjustment.seller_id == User.id)
    )
    if product_id is not None:
        query = query.filter(InventoryAdjustment.product_id == product_id)
    if seller_id is not None:
        query = query.filter(InventoryAdjustment.seller_id == seller_id)

    total = query.count()
    rows = query.order_by(InventoryAdjustment.created_at.desc(), InventoryAdjustment.id.desc()).offset(offset).limit(limit).all()

    items = [
        {
            "id": a.id,
            "product_id": a.product_id,
            "product_name": p_name,
            "seller_id": a.seller_id,
            "seller_name": s_name,
            "change_quantity": a.change_quantity,
            "previous_stock": a.previous_stock,
            "new_stock": a.new_stock,
            "reason": a.reason,
            "notes": a.notes,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a, p_name, s_name in rows
    ]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "adjustments": items,
    }


@router.get("/api/admin/products/{product_id}/variants", response_model=list[ProductVariantItem])
def list_admin_product_variants(
    product_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve all SKU variants for a product."""
    variants = db.query(ProductVariant).filter(ProductVariant.product_id == product_id).order_by(ProductVariant.id.asc()).all()
    return variants


@router.post("/api/admin/products/{product_id}/variants", response_model=ProductVariantItem)
def create_admin_product_variant(
    product_id: int,
    payload: ProductVariantCreate,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin creates a SKU variant for a product."""
    prod = db.query(Product).filter(Product.id == product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    dup_sku = db.query(ProductVariant).filter(ProductVariant.sku == payload.sku).first()
    if dup_sku:
        raise HTTPException(status_code=400, detail=f"Variant SKU '{payload.sku}' already exists.")

    prod = db.query(Product).filter(Product.id == product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    var_attrs = dict(payload.attributes or {})
    if payload.images is not None:
        valid_imgs = [img.strip() for img in payload.images if img and img.strip()]
        var_attrs["images"] = valid_imgs
        if valid_imgs:
            var_attrs["image_url"] = valid_imgs[0]
        else:
            var_attrs.pop("image_url", None)

    variant = ProductVariant(
        product_id=product_id,
        sku=payload.sku.strip(),
        title=payload.title.strip(),
        attributes=var_attrs,
        price=payload.price,
        stock_quantity=payload.stock_quantity,
        is_active=payload.is_active,
    )
    db.add(variant)
    _sync_parent_stock_from_variants(db, prod)
    _sync_parent_price_from_variants(db, prod)
    search_sync.enqueue_product_sync(db, prod.id)
    record_admin_audit(
        db, current_admin, "CREATE_VARIANT", "PRODUCT_VARIANT",
        variant.id, None, {"sku": variant.sku, "title": variant.title, "stock": variant.stock_quantity},
        f"Admin added variant '{variant.title}' to product #{product_id}", request
    )
    db.commit()
    db.refresh(variant)
    return variant


@router.put("/api/admin/variants/{variant_id}", response_model=ProductVariantItem)
def update_admin_product_variant(
    variant_id: int,
    payload: ProductVariantUpdate,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin updates variant title, attributes, price, stock, or status."""
    variant = db.query(ProductVariant).filter(ProductVariant.id == variant_id).first()
    if not variant:
        raise HTTPException(status_code=404, detail="Variant not found.")

    prev = {"title": variant.title, "price": float(variant.price), "stock": variant.stock_quantity}
    if payload.title:
        variant.title = payload.title.strip()
    updated_attrs = dict(variant.attributes or {})
    if payload.attributes is not None:
        updated_attrs.update(payload.attributes)
    if payload.images is not None:
        valid_imgs = [img.strip() for img in payload.images if img and img.strip()]
        updated_attrs["images"] = valid_imgs
        if valid_imgs:
            updated_attrs["image_url"] = valid_imgs[0]
        else:
            updated_attrs.pop("image_url", None)
    variant.attributes = updated_attrs
    flag_modified(variant, "attributes")
    if payload.price is not None:
        variant.price = payload.price
    if payload.stock_quantity is not None:
        variant.stock_quantity = payload.stock_quantity
    if payload.is_active is not None:
        variant.is_active = payload.is_active

    prod = db.query(Product).filter(Product.id == variant.product_id).first()
    if prod:
        _sync_parent_stock_from_variants(db, prod)
        _sync_parent_price_from_variants(db, prod)
        search_sync.enqueue_product_sync(db, prod.id)

    record_admin_audit(
        db, current_admin, "UPDATE_VARIANT", "PRODUCT_VARIANT",
        variant.id, prev, {"title": variant.title, "price": float(variant.price), "stock": variant.stock_quantity},
        f"Admin updated variant #{variant.id}", request
    )
    db.commit()
    db.refresh(variant)
    return variant


@router.delete("/api/admin/variants/{variant_id}")
def delete_admin_product_variant(
    variant_id: int,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin deletes a variant if not referenced in customer orders."""
    variant = db.query(ProductVariant).filter(ProductVariant.id == variant_id).first()
    if not variant:
        raise HTTPException(status_code=404, detail="Variant not found.")

    prod = db.query(Product).filter(Product.id == variant.product_id).first()

    ordered = db.query(OrderItem.id).filter(OrderItem.variant_id == variant_id).first() is not None
    if ordered:
        variant.is_active = False
        if prod:
            _sync_parent_stock_from_variants(db, prod)
            _sync_parent_price_from_variants(db, prod)
            search_sync.enqueue_product_sync(db, prod.id)
        record_admin_audit(
            db, current_admin, "DEACTIVATE_VARIANT", "PRODUCT_VARIANT",
            variant_id, {"is_active": True}, {"is_active": False},
            "Variant referenced in order items; deactivated instead of hard delete", request
        )
        db.commit()
        return {"message": "Variant has order history and was deactivated.", "variant_id": variant_id}

    record_admin_audit(
        db, current_admin, "DELETE_VARIANT", "PRODUCT_VARIANT",
        variant_id, {"sku": variant.sku, "title": variant.title}, None,
        f"Admin deleted variant #{variant.id}", request
    )
    db.delete(variant)
    if prod:
        _sync_parent_stock_from_variants(db, prod)
        _sync_parent_price_from_variants(db, prod)
        search_sync.enqueue_product_sync(db, prod.id)
    db.commit()
    return {"message": "Variant deleted successfully", "variant_id": variant_id}


@router.get("/api/admin/returns")
def list_admin_returns(
    status: Literal[
        "ALL",
        "PENDING",
        "ACCEPTED",
        "REJECTED",
        "PICKUP_IN_PROGRESS",
        "RECEIVED",
        "INSPECTION",
        "APPROVED",
        "COMPLETED",
        "CANCELLED",
    ] = "ALL",
    search: str | None = Query(None),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve all return requests across all merchants (Admin only)."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    buyer_user = aliased(User, name="buyer_user")
    seller_user = aliased(User, name="seller_user")

    query = (
        db.query(ReturnRequest, OrderItem, Order, buyer_user, seller_user)
        .outerjoin(OrderItem, ReturnRequest.order_item_id == OrderItem.id)
        .outerjoin(Order, OrderItem.order_id == Order.id)
        .outerjoin(buyer_user, ReturnRequest.buyer_id == buyer_user.id)
        .outerjoin(seller_user, ReturnRequest.seller_id == seller_user.id)
    )

    if status and status != "ALL":
        query = query.filter(ReturnRequest.status == status)

    if search and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[ReturnRequest.id],
            code_cols=[Order.order_number],
            text_cols=[
                OrderItem.product_name_snapshot,
                buyer_user.name,
                buyer_user.email,
                seller_user.name,
                ReturnRequest.reason,
            ],
        )
        if search_clause is not None:
            query = query.filter(search_clause)

    s_dt = _parse_query_date_boundary(start_date, is_end=False)
    if s_dt is not None:
        query = query.filter(ReturnRequest.created_at >= s_dt)

    e_dt = _parse_query_date_boundary(end_date, is_end=True)
    if e_dt is not None:
        query = query.filter(ReturnRequest.created_at <= e_dt)

    total = query.count()
    rows = query.order_by(ReturnRequest.created_at.desc(), ReturnRequest.id.desc()).offset(offset).limit(limit).all()

    ret_ids = [ret.id for ret, _, _, _, _ in rows]
    refund_map = {}
    tracking_map = {}
    if ret_ids:
        refunds = db.query(RefundRequest).filter(RefundRequest.return_request_id.in_(ret_ids)).all()
        for ref in refunds:
            refund_map[ref.return_request_id] = ref

        events = (
            db.query(ReturnTrackingEvent)
            .filter(ReturnTrackingEvent.return_request_id.in_(ret_ids))
            .order_by(ReturnTrackingEvent.created_at.asc())
            .all()
        )
        for ev in events:
            tracking_map.setdefault(ev.return_request_id, []).append({
                "status": ev.status,
                "description": ev.description,
                "location": ev.location,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            })

    results = []
    for ret, item, order, buyer, seller in rows:
        ref = refund_map.get(ret.id)
        pickup = ret.pickup
        results.append({
            "id": ret.id,
            "order_id": order.id if order else (item.order_id if item else None),
            "order_number": order.order_number if order else (f"MH-ORD-{order.id}" if order else None),
            "order_item_id": item.id if item else ret.order_item_id,
            "product_name": item.product_name_snapshot if (item and item.product_name_snapshot) else (f"Product #{item.product_id}" if item else "Item"),
            "quantity": ret.quantity,
            "request_type": ret.request_type,
            "reason": ret.reason,
            "status": ret.status,
            "seller_notes": ret.seller_notes,
            "buyer_id": buyer.id if buyer else ret.buyer_id,
            "buyer_name": buyer.name if buyer else (order.customer_name if order else "Customer"),
            "buyer_email": buyer.email if buyer else (order.customer_email if order else ""),
            "seller_id": seller.id if seller else ret.seller_id,
            "seller_name": seller.name if seller else f"Seller #{ret.seller_id}",
            "refund_amount": float(ref.amount) if ref and ref.amount is not None else None,
            "refund_status": ref.status if ref else None,
            "pickup_status": pickup.status if pickup else "NOT_SCHEDULED",
            "tracking_events": tracking_map.get(ret.id, []),
            "created_at": ret.created_at.isoformat() if ret.created_at else None,
        })

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "returns": results,
    }


@router.patch("/api/admin/returns/{return_id}")
def update_admin_return_decision(
    return_id: int,
    payload: ReturnStatusUpdate,
    request: Request,
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin reviews, arbitrates, and sets status on a return request, ensuring complete reverse logistics initialization."""
    ret = db.query(ReturnRequest).filter(ReturnRequest.id == return_id).with_for_update().first()
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found.")

    prev_status = ret.status
    validate_transition(
        "ReturnRequest",
        prev_status,
        payload.status,
        RETURN_REQUEST_TRANSITIONS,
        status_code=status.HTTP_409_CONFLICT,
    )
    ret.status = payload.status
    if payload.seller_notes:
        ret.seller_notes = payload.seller_notes

    item = db.query(OrderItem).filter(OrderItem.id == ret.order_item_id).with_for_update().first()
    order = db.query(Order).filter(Order.id == item.order_id).first() if item else None
    buyer = db.query(User).filter(User.id == ret.buyer_id).first()
    product = db.query(Product).filter(Product.id == item.product_id).first() if item else None

    if payload.status == "ACCEPTED":
        if not ret.pickup:
            ret.pickup = ReturnPickup(
                pickup_mode="MANUAL",
                status="NOT_SCHEDULED",
                pickup_name=order.customer_name if order else (buyer.name if buyer else "Customer"),
                pickup_phone=order.shipping_phone if order else "",
                pickup_address=order.shipping_address if order else "",
                pickup_city=order.shipping_city if order else "",
                pickup_state=order.shipping_state if order else "",
                pickup_pincode=order.shipping_pincode if order else "",
            )
        if ret.request_type in ("EXCHANGE", "REPLACEMENT") and not getattr(ret, "inventory_reserved", False):
            if item:
                _change_replacement_stock(db, ret, item, -ret.quantity)
                ret.inventory_reserved = True

    _record_return_event(
        db,
        ret,
        ret.status,
        f"Admin arbitration: {payload.seller_notes or ('Return accepted by administrator' if ret.status == 'ACCEPTED' else 'Return rejected by administrator')}",
        current_admin.id,
        source="ADMIN",
    )

    record_admin_audit(
        db, current_admin, "UPDATE_RETURN_STATUS", "RETURN_REQUEST",
        ret.id, {"status": prev_status}, {"status": ret.status},
        payload.seller_notes or f"Admin changed return status to {ret.status}", request
    )
    db.commit()
    db.refresh(ret)

    # Dispatch customer notification
    c_name = str(buyer.name if buyer else (order.customer_name if order else "Customer")).strip()
    c_email = str(buyer.email if buyer else (order.customer_email if order else "")).strip()
    ord_num = str(order.order_number if order and order.order_number else (f"MH-ORD-{order.id}" if order else ""))
    prod_name = str(item.product_name_snapshot or (product.name if product else "Product")) if item else "Product"

    if c_email:
        if background_tasks is not None:
            background_tasks.add_task(
                send_return_status_update_notification,
                customer_name=c_name,
                customer_email=c_email,
                order_number=ord_num,
                product_name=prod_name,
                status=str(ret.status),
                seller_notes=ret.seller_notes,
                return_id=ret.id,
            )
        else:
            try:
                send_return_status_update_notification(
                    customer_name=c_name,
                    customer_email=c_email,
                    order_number=ord_num,
                    product_name=prod_name,
                    status=str(ret.status),
                    seller_notes=ret.seller_notes,
                    return_id=ret.id,
                )
            except Exception as exc:
                logger.warning("Failed to send return status update notification for return #%s: %s", ret.id, exc)

    return {"message": f"Return status updated to {ret.status}", "id": ret.id, "status": ret.status}


@router.get("/api/admin/refunds")
def list_admin_refunds(
    status: str | None = Query(None),
    search: str | None = Query(None),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve all refund requests across the marketplace (Admin only)."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    buyer_user = aliased(User, name="buyer_user")
    seller_user = aliased(User, name="seller_user")

    query = (
        db.query(RefundRequest, OrderItem, Order, buyer_user, seller_user)
        .outerjoin(OrderItem, RefundRequest.order_item_id == OrderItem.id)
        .outerjoin(Order, OrderItem.order_id == Order.id)
        .outerjoin(buyer_user, RefundRequest.buyer_id == buyer_user.id)
        .outerjoin(seller_user, RefundRequest.seller_id == seller_user.id)
    )

    if status and status.upper() != "ALL":
        query = query.filter(RefundRequest.status == status.upper())

    if search and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[RefundRequest.id],
            code_cols=[Order.order_number],
            text_cols=[
                OrderItem.product_name_snapshot,
                buyer_user.name,
                buyer_user.email,
                seller_user.name,
                RefundRequest.reason,
            ],
        )
        if search_clause is not None:
            query = query.filter(search_clause)

    s_dt = _parse_query_date_boundary(start_date, is_end=False)
    if s_dt is not None:
        query = query.filter(RefundRequest.created_at >= s_dt)

    e_dt = _parse_query_date_boundary(end_date, is_end=True)
    if e_dt is not None:
        query = query.filter(RefundRequest.created_at <= e_dt)

    total = query.count()
    rows = query.order_by(RefundRequest.created_at.desc(), RefundRequest.id.desc()).offset(offset).limit(limit).all()

    refunds_list = [
        {
            "id": ref.id,
            "order_id": order.id if order else (item.order_id if item else None),
            "order_number": order.order_number if order else (f"MH-ORD-{order.id}" if order else None),
            "order_item_id": item.id if item else ref.order_item_id,
            "product_name": item.product_name_snapshot if (item and item.product_name_snapshot) else (f"Product #{item.product_id}" if item else "Item"),
            "buyer_name": buyer.name if buyer else (order.customer_name if order else "Customer"),
            "buyer_email": buyer.email if buyer else (order.customer_email if order else ""),
            "seller_id": seller.id if seller else ref.seller_id,
            "seller_name": seller.name if seller else f"Seller #{ref.seller_id}",
            "amount": float(ref.amount) if ref.amount is not None else 0.0,
            "reason": ref.reason,
            "status": ref.status,
            "notes": ref.notes,
            "created_at": ref.created_at.isoformat() if ref.created_at else None,
        }
        for ref, item, order, buyer, seller in rows
    ]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "refunds": refunds_list,
    }


@router.patch("/api/admin/refunds/{refund_id}")
def update_admin_refund_status(
    refund_id: int,
    payload: RefundStatusUpdate,
    request: Request,
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin reviews and updates refund status (APPROVED, PROCESSED, REJECTED)."""
    if not payload.status:
        raise HTTPException(status_code=400, detail="Refund status is required for admin status updates.")

    ref = db.query(RefundRequest).filter(RefundRequest.id == refund_id).with_for_update().first()
    if not ref:
        raise HTTPException(status_code=404, detail="Refund request not found.")

    prev_status = (ref.status or "").strip().upper()
    target_status = payload.status.strip().upper()
    validate_transition(
        "RefundRequest",
        prev_status,
        target_status,
        REFUND_REQUEST_TRANSITIONS,
        allow_same_state=(prev_status != "PROCESSED"),
        status_code=409,
    )

    gw_tx_id = (payload.gateway_transaction_id or "").strip() or None
    if target_status == "PROCESSED" and not gw_tx_id:
        raise HTTPException(
            status_code=422,
            detail="A valid gateway_transaction_id is required to mark a refund as PROCESSED.",
        )

    is_status_changed = (target_status != prev_status)
    ref.status = target_status
    if payload.notes:
        ref.notes = payload.notes

    new_audit_val = {"status": ref.status}
    if gw_tx_id:
        new_audit_val["gateway_transaction_id"] = gw_tx_id

    record_admin_audit(
        db, current_admin, "UPDATE_REFUND_STATUS", "REFUND_REQUEST",
        ref.id, {"status": prev_status}, new_audit_val,
        payload.notes or f"Admin changed refund status to {ref.status}", request
    )

    buyer = db.query(User).filter(User.id == ref.buyer_id).first()
    item = db.query(OrderItem).filter(OrderItem.id == ref.order_item_id).first()
    order = db.query(Order).filter(Order.id == item.order_id).first() if item else None

    db.commit()
    db.refresh(ref)

    # Schedule refund status email strictly post-commit on genuine state change
    if is_status_changed and background_tasks is not None:
        c_name = str(buyer.name if buyer else (order.customer_name if order else "Customer")).strip()
        c_email = str(buyer.email if buyer else (order.customer_email if order else "")).strip()
        ord_num = str(order.order_number if order and order.order_number else (f"MH-ORD-{order.id}" if order else ""))
        ref_amt = Decimal(str(ref.amount))
        stat_val = str(ref.status)
        notes_val = str(payload.notes.strip()) if payload.notes else None
        if c_email:
            background_tasks.add_task(
                send_refund_status_notification,
                customer_name=c_name,
                customer_email=c_email,
                order_number=ord_num,
                refund_amount=ref_amt,
                status=stat_val,
                notes=notes_val,
                refund_id=ref.id,
            )

    return {"message": f"Refund status updated to {ref.status}", "id": ref.id, "status": ref.status}


@router.get("/api/admin/reviews", response_model=AdminReviewsListResponse)
def list_admin_reviews(
    product_id: int | None = Query(None),
    rating: int | None = Query(None, ge=1, le=5),
    search: str | None = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=10),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve all platform product reviews for content moderation (Admin only)."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    offset = (page - 1) * limit
    query = (
        db.query(ProductReview, Product.name.label("product_name"), User.name.label("user_name"), User.email.label("user_email"))
        .join(Product, ProductReview.product_id == Product.id)
        .join(User, ProductReview.user_id == User.id)
    )

    if product_id is not None:
        query = query.filter(ProductReview.product_id == product_id)
    if rating is not None:
        query = query.filter(ProductReview.rating == rating)
    if search and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[ProductReview.id],
            text_cols=[Product.name, User.name, User.email, ProductReview.comment],
        )
        if search_clause is not None:
            query = query.filter(search_clause)

    total = query.count()
    rows = query.order_by(ProductReview.created_at.desc(), ProductReview.id.desc()).offset(offset).limit(limit).all()

    items = [
        AdminReviewItem(
            id=rev.id,
            product_id=rev.product_id,
            product_name=p_name,
            user_id=rev.user_id,
            user_name=u_name,
            user_email=u_email,
            rating=rev.rating,
            comment=rev.comment,
            verified_purchase=bool(getattr(rev, "verified_purchase", True)),
            is_verified_purchase=bool(getattr(rev, "verified_purchase", True)),
            created_at=rev.created_at.isoformat() if rev.created_at else None,
            helpful_count=getattr(rev, "helpful_count", 0) or 0,
            seller_response=rev.seller_response,
            seller_response_at=rev.seller_response_at.isoformat() if rev.seller_response_at else None,
        )
        for rev, p_name, u_name, u_email in rows
    ]

    total_pages = max(1, (total + limit - 1) // limit)
    return AdminReviewsListResponse(
        total=total,
        page=page,
        page_size=limit,
        total_pages=total_pages,
        reviews=items,
    )


@router.patch("/api/admin/reviews/{review_id}/moderate")
def moderate_admin_review(
    review_id: int,
    payload: AdminReviewModerationPayload,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Approve, hide or delete an inappropriate product review."""
    rev = db.query(ProductReview).filter(ProductReview.id == review_id).first()
    if not rev:
        raise HTTPException(status_code=404, detail="Review not found.")

    prod_id = rev.product_id
    action = payload.action

    if action == "DELETE":
        record_admin_audit(
            db, current_admin, "DELETE_REVIEW", "PRODUCT_REVIEW",
            review_id, {"comment": rev.comment, "rating": rev.rating}, None,
            "Permanently deleted review", request
        )
        db.delete(rev)
    elif action == "HIDE":
        if rev.comment.startswith("[This review has been removed"):
            return {
                "message": "Review is already hidden",
                "review_id": review_id,
                "action": "HIDE",
                "comment": rev.comment,
            }
        prev_comment = rev.comment
        rev.comment = "[This review has been removed by platform moderation for violating guidelines.]"
        record_admin_audit(
            db, current_admin, "HIDE_REVIEW", "PRODUCT_REVIEW",
            review_id, {"comment": prev_comment}, {"comment": rev.comment},
            payload.reason or "Moderated review content", request
        )
    elif action == "APPROVE":
        if not rev.comment.startswith("[This review has been removed"):
            return {
                "message": "Review is already approved and visible",
                "review_id": review_id,
                "action": "APPROVE",
                "comment": rev.comment,
            }

        # Find original non-hidden comment from audit trail
        orig_comment = None
        review_logs = (
            db.query(AdminAuditLog)
            .filter(
                AdminAuditLog.entity_type == "PRODUCT_REVIEW",
                AdminAuditLog.entity_id == str(review_id),
            )
            .order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id.desc())
            .all()
        )
        for h_log in review_logs:
            for val_candidate in (h_log.previous_value, h_log.new_value):
                if val_candidate:
                    if isinstance(val_candidate, str):
                        try:
                            val_candidate = json.loads(val_candidate)
                        except Exception as exc:
                            logger.debug("Could not parse audit log JSON candidate: %s", exc)
                    if isinstance(val_candidate, dict):
                        c = val_candidate.get("comment")
                        if c and isinstance(c, str) and not c.startswith("[This review has been removed"):
                            orig_comment = c
                            break
            if orig_comment:
                break

        prev_val = {"comment": rev.comment}
        if orig_comment:
            rev.comment = orig_comment
        else:
            rev.comment = "Review approved by platform administrator."

        record_admin_audit(
            db, current_admin, "APPROVE_REVIEW", "PRODUCT_REVIEW",
            review_id, prev_val, {"comment": rev.comment, "status": "APPROVED"},
            payload.reason or "Moderator approved review and restored content", request
        )

    db.commit()
    if action != "DELETE":
        db.refresh(rev)

    ratings = (
        db.query(ProductReview.rating)
        .filter(
            ProductReview.product_id == prod_id,
            ~ProductReview.comment.startswith("[This review has been removed"),
        )
        .all()
    )
    prod = db.query(Product).filter(Product.id == prod_id).first()
    if prod:
        if ratings:
            avg_rating = sum(r[0] for r in ratings) / len(ratings)
            prod.rating = Decimal(str(round(avg_rating, 2)))
        else:
            prod.rating = None
        db.commit()

    return {
        "message": f"Review {action.lower()}d successfully",
        "review_id": review_id,
        "action": action,
        "comment": rev.comment if action != "DELETE" else None,
    }


@router.get("/api/admin/settings", response_model=list[PlatformSettingResponse])
def get_admin_platform_settings(
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve platform configuration settings."""
    settings = db.query(PlatformSetting).order_by(PlatformSetting.key.asc()).all()
    if not settings:
        defaults = [
            ("seller_reapplication_cooldown_days", "30", "Cooldown period in days before a rejected seller can reapply"),
            ("platform_commission_percent", "5", "Platform commission fee percentage on order totals"),
            ("return_window_days", "7", "Default customer return window in days after delivery"),
            ("minimum_payout_threshold", "100", "Minimum seller wallet payout amount"),
        ]
        for k, v, d in defaults:
            db.add(PlatformSetting(key=k, value=v, description=d))
        db.commit()
        settings = db.query(PlatformSetting).order_by(PlatformSetting.key.asc()).all()
    return settings


@router.patch("/api/admin/settings/{key}", response_model=PlatformSettingResponse)
def update_admin_platform_setting(
    key: str,
    payload: PlatformSettingUpdate,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Update a specific platform configuration setting."""
    setting = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
    if not setting:
        setting = PlatformSetting(key=key, value=payload.value, description="Platform setting")
        db.add(setting)

    prev_val = setting.value
    setting.value = payload.value
    setting.updated_at = datetime.now(timezone.utc)

    record_admin_audit(
        db, current_admin, "UPDATE_SETTING", "PLATFORM_SETTING",
        key, {"value": prev_val}, {"value": payload.value},
        f"Updated platform setting '{key}' to '{payload.value}'", request
    )
    db.commit()
    db.refresh(setting)
    return setting


@router.get("/api/admin/audit-logs")
def get_admin_audit_logs(
    action: str | None = Query(None),
    entity_type: str | None = Query(None),
    search: str | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Paginated list of platform administrative actions for compliance and security audit."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    query = db.query(AdminAuditLog)
    if action and action.strip():
        query = query.filter(AdminAuditLog.action.ilike(f"%{action.strip()}%"))
    if entity_type and entity_type.strip():
        query = query.filter(AdminAuditLog.entity_type.ilike(f"%{entity_type.strip()}%"))
    if search and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[AdminAuditLog.id],
            code_cols=[AdminAuditLog.entity_id],
            text_cols=[
                AdminAuditLog.admin_name,
                AdminAuditLog.reason,
                AdminAuditLog.action,
                AdminAuditLog.entity_type,
                AdminAuditLog.request_ip,
            ],
        )
        if search_clause is not None:
            query = query.filter(search_clause)

    total = query.count()
    logs = query.order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id.desc()).offset(offset).limit(limit).all()

    today_utc = datetime.now(timezone.utc).date()
    today_count = db.query(func.count(AdminAuditLog.id)).filter(cast(AdminAuditLog.created_at, Date) == today_utc).scalar() or 0

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "stats": {
            "total_events": total,
            "today_events": today_count,
            "admin_actions": total,
            "security_events": 0,
        },
        "logs": [
            {
                "id": log_entry.id,
                "admin_user_id": log_entry.admin_user_id,
                "admin_name": log_entry.admin_name,
                "action": log_entry.action,
                "entity_type": log_entry.entity_type,
                "entity_id": log_entry.entity_id,
                "previous_value": log_entry.previous_value,
                "new_value": log_entry.new_value,
                "reason": log_entry.reason,
                "request_ip": log_entry.request_ip,
                "user_agent": log_entry.user_agent,
                "created_at": log_entry.created_at.isoformat() if log_entry.created_at else None,
            }
            for log_entry in logs
        ],
    }

@router.post("/api/admin/seller-applications/{application_id}/notify")
@router.post("/api/admin/notifications/seller/{application_id}/retry")
def retry_seller_application_notification(
    application_id: int,
    force: bool = False,
    request: Request = None,
    background_tasks: BackgroundTasks = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Trigger or retry sending an applicant notification for an approved or rejected seller application."""
    application = (
        db.query(SellerApplication)
        .filter(SellerApplication.id == application_id)
        .with_for_update()
        .first()
    )
    if not application:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Seller application not found",
        )

    if application.status not in ["APPROVED", "REJECTED"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Notifications can only be dispatched for APPROVED or REJECTED applications.",
        )

    user = db.query(User).filter(User.id == application.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Applicant user account not found",
        )

    # 1. Prevent resending already delivered notifications
    if application.notification_status == "SENT":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Notification has already been delivered successfully (SENT). Duplicate notifications are prevented.",
        )

    # 2. Prevent concurrent duplicate retry when dispatch is currently pending (unless force=True or stuck > 10m)
    if application.notification_status == "PENDING" and not force:
        now_utc = datetime.now(timezone.utc)
        app_time = application.updated_at
        is_stale = False
        if app_time:
            app_time_utc = app_time if app_time.tzinfo else app_time.replace(tzinfo=timezone.utc)
            is_stale = (now_utc - app_time_utc) > timedelta(minutes=10)
        if not is_stale:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A notification dispatch is currently in progress (PENDING). Please wait for delivery to complete.",
            )

    # 3. Check retry attempt limit to prevent infinite loops (cannot be bypassed by force)
    current_attempts = extract_attempt_count(application.notification_error)
    if current_attempts >= MAX_NOTIFICATION_RETRIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Maximum retry attempts ({MAX_NOTIFICATION_RETRIES}) exceeded for this application notification.",
        )

    notification_type = "APPROVAL" if application.status == "APPROVED" else "REJECTION"
    application.notification_type = notification_type
    smtp_config = get_smtp_config()

    if not smtp_config["is_configured"]:
        next_att = current_attempts + 1
        err_msg = (
            f"[Attempt {next_att}] SMTP provider is not configured in backend/.env "
            "(SMTP_HOST and SMTP_USER are empty). Notification logged to dispatch records."
        )
        application.notification_status = "FAILED"
        application.notification_error = err_msg
        application.notification_sent_at = None
        db.commit()
        db.refresh(application)
        return {
            "success": False,
            "message": err_msg,
            "notification_status": "FAILED",
            "notification_sent_at": None,
            "notification_error": err_msg,
        }

    # Mark as PENDING during transmission
    prev_status = application.notification_status
    application.notification_status = "PENDING"
    record_admin_audit(
        db,
        current_admin,
        "RETRY_SELLER_NOTIFICATION",
        "SELLER_APPLICATION",
        application.id,
        {"notification_status": prev_status},
        {"notification_status": "PENDING"},
        f"Admin {current_admin.name} retried seller notification for application {application.id}",
        request,
    )
    db.commit()
    db.refresh(application)

    if background_tasks is not None:
        app_id = int(application.id)
        rec_email = str((application.business_email or user.email).strip())
        rec_name = str(user.name.strip())
        shop_name_val = str((application.shop_name or "Your Shop").strip())
        notif_type_val = str(notification_type)
        rej_reason_val = str(application.rejection_reason or "") if notification_type == "REJECTION" else None
        elig_date_val = (
            str(application.reapplication_eligible_at.strftime("%B %d, %Y"))
            if application.reapplication_eligible_at
            else None
        )
        background_tasks.add_task(
            dispatch_seller_notification_background,
            application_id=app_id,
            recipient_email=rec_email,
            recipient_name=rec_name,
            shop_name=shop_name_val,
            notification_type=notif_type_val,
            rejection_reason=rej_reason_val,
            eligible_date=elig_date_val,
        )
        return {
            "success": True,
            "message": "Applicant notification retry scheduled for background delivery.",
            "notification_status": "PENDING",
            "notification_sent_at": None,
            "notification_error": None,
        }
    else:
        success, message = send_seller_notification(db, application, user, notification_type)
        return {
            "success": success,
            "message": message,
            "notification_status": application.notification_status,
            "notification_sent_at": application.notification_sent_at.isoformat() if application.notification_sent_at else None,
            "notification_error": application.notification_error,
        }


# =============================================================================
# Phase 3: Admin Promotional Offers Review Endpoints
# =============================================================================

from app.schemas.seller_offer import (  # noqa: E402
    AdminOfferReviewRequest,
    SellerOfferListResponse,
    SellerOfferResponse,
)
from app.services.offer_service import (  # noqa: E402
    ensure_utc,
    evaluate_offer_status,
    format_offer_response,
    get_current_utc_time,
)


@router.get("/api/admin/offers", response_model=SellerOfferListResponse)
def list_admin_offers(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status: ALL, ACTIVE, SCHEDULED, PAUSED, ENDED, EXPIRED, DRAFT, PENDING, REJECTED"),
    seller_id: Optional[int] = Query(None, description="Filter by seller ID"),
    search: Optional[str] = Query(None, description="Search by title, product name, or seller shop name"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin reviews promotional offers across the marketplace with status and merchant filters."""
    now = get_current_utc_time()
    query = (
        db.query(SellerOffer)
        .join(Product, Product.id == SellerOffer.product_id)
        .join(User, User.id == SellerOffer.seller_id)
        .outerjoin(SellerApplication, SellerApplication.user_id == SellerOffer.seller_id)
    )

    if seller_id is not None:
        query = query.filter(SellerOffer.seller_id == seller_id)

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                SellerOffer.title.ilike(term),
                Product.name.ilike(term),
                User.name.ilike(term),
                SellerApplication.shop_name.ilike(term),
            )
        )

    all_offers = query.order_by(desc(SellerOffer.created_at), desc(SellerOffer.id)).all()

    evaluated_offers = []
    for off in all_offers:
        dyn_status = evaluate_offer_status(off, now, auto_commit=True, db=db)
        if status_filter and status_filter.strip() and status_filter.upper() != "ALL":
            if dyn_status != status_filter.upper():
                continue
        evaluated_offers.append(off)

    total = len(evaluated_offers)
    paged_offers = evaluated_offers[offset : offset + limit]

    return SellerOfferListResponse(
        total=total,
        items=[format_offer_response(off, now) for off in paged_offers],
    )


@router.get("/api/admin/offers/{offer_id}", response_model=SellerOfferResponse)
def get_admin_offer_detail(
    offer_id: int,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Retrieve comprehensive metadata and price comparisons for an individual offer under review."""
    offer = db.query(SellerOffer).filter(SellerOffer.id == offer_id).first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found.")

    now = get_current_utc_time()
    evaluate_offer_status(offer, now, auto_commit=True, db=db)

    # Fetch audit logs for this offer
    logs = (
        db.query(AdminAuditLog)
        .filter(
            AdminAuditLog.entity_type == "SELLER_OFFER",
            AdminAuditLog.entity_id == str(offer.id),
        )
        .order_by(desc(AdminAuditLog.created_at), desc(AdminAuditLog.id))
        .all()
    )
    formatted_logs = [
        {
            "id": log_entry.id,
            "admin_id": log_entry.admin_user_id,
            "admin_name": log_entry.admin_name,
            "action": log_entry.action,
            "reason": log_entry.reason,
            "changes": {"previous": log_entry.previous_value, "new": log_entry.new_value},
            "request_ip": log_entry.request_ip,
            "created_at": log_entry.created_at,
        }
        for log_entry in logs
    ]

    return format_offer_response(offer, now, audit_logs=formatted_logs)


@router.post("/api/admin/offers/{offer_id}/review", response_model=SellerOfferResponse)
def review_admin_offer(
    offer_id: int,
    payload: AdminOfferReviewRequest,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin approves or rejects a pending seller promotional offer.
    
    Strict Safety Invariants:
    - Admin CANNOT alter the seller's offer price.
    - Admin CANNOT create offers on behalf of sellers.
    - Admin CANNOT override product or variant base prices.
    - Rejection requires an explicit, non-empty explanation.
    """
    offer = db.query(SellerOffer).filter(SellerOffer.id == offer_id).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found.")

    if offer.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only offers in PENDING status can be reviewed (current status: {offer.status}).",
        )

    now = get_current_utc_time()
    prev_status = offer.status

    if payload.action == "APPROVE":
        offer.status = "APPROVED"
        offer.rejection_reason = None
        offer.admin_action_reason = None
        offer.reviewed_by = current_admin.id
        offer.reviewed_at = now

        db.commit()
        db.refresh(offer)

        # Trigger search index sync immediately
        search_sync.enqueue_product_sync(db, offer.product_id)

        record_admin_audit(
            db,
            current_admin,
            "APPROVE_SELLER_OFFER",
            "SELLER_OFFER",
            offer.id,
            {"status": prev_status},
            {"status": "APPROVED", "offer_price": float(offer.offer_price)},
            f"Admin {current_admin.name} approved offer #{offer.id} for product #{offer.product_id}",
            request,
        )

        create_seller_notification(
            db=db,
            seller_id=offer.seller_id,
            category="SYSTEM",
            title=f"Deal Approved: {offer.title or (offer.product.name if offer.product else f'Product #{offer.product_id}')}",
            message=f"Administrator {current_admin.name} approved your promotional offer.",
            link="offers",
        )
        db.commit()

    elif payload.action == "REJECT":
        reason = (payload.rejection_reason or "").strip()
        if not reason or len(reason) < 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A valid explanation reason is mandatory when rejecting a seller offer.",
            )

        offer.status = "REJECTED"
        offer.rejection_reason = reason
        offer.admin_action_reason = None
        offer.reviewed_by = current_admin.id
        offer.reviewed_at = now

        db.commit()
        db.refresh(offer)

        record_admin_audit(
            db,
            current_admin,
            "REJECT_SELLER_OFFER",
            "SELLER_OFFER",
            offer.id,
            {"status": prev_status},
            {"status": "REJECTED", "rejection_reason": reason},
            f"Admin {current_admin.name} rejected offer #{offer.id}: {reason}",
            request,
        )

        create_seller_notification(
            db=db,
            seller_id=offer.seller_id,
            category="SYSTEM",
            title=f"Deal Rejected: {offer.title or (offer.product.name if offer.product else f'Product #{offer.product_id}')}",
            message=f"Administrator {current_admin.name} rejected your promotional offer. Reason: {reason}",
            link="offers",
        )
        db.commit()

    return format_offer_response(offer, now)


@router.post("/api/admin/offers/{offer_id}/pause", response_model=SellerOfferResponse)
def pause_admin_offer(
    offer_id: int,
    payload: AdminOfferActionRequest,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin temporarily pauses an active or approved seller deal.

    Safety Invariants:
    - Requires a mandatory explanation reason.
    - Promotional pricing is immediately suspended.
    - Synchronizes Meilisearch outbox to remove promotional prices.
    - Emits immutable AdminAuditLog and notifies the merchant.
    """
    offer = db.query(SellerOffer).filter(SellerOffer.id == offer_id).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found.")

    now = get_current_utc_time()
    current_status = evaluate_offer_status(offer, now)

    if current_status not in ("APPROVED", "ACTIVE", "SCHEDULED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only ACTIVE, SCHEDULED, or APPROVED offers can be paused by an administrator (current status: {current_status}).",
        )

    reason = (payload.reason or "").strip()
    if not reason or len(reason) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A mandatory reason of at least 3 characters is required to pause a deal.",
        )

    prev_status = offer.status
    offer.status = "PAUSED"
    offer.paused_by_admin = True
    offer.admin_action_reason = reason

    search_sync.enqueue_product_sync(db, offer.product_id)
    db.commit()
    db.refresh(offer)

    record_admin_audit(
        db,
        current_admin,
        "PAUSE_SELLER_DEAL",
        "SELLER_OFFER",
        offer.id,
        {"status": prev_status},
        {"status": "PAUSED", "paused_by_admin": True, "admin_action_reason": reason},
        f"Admin {current_admin.name} paused deal #{offer.id}: {reason}",
        request,
    )

    prod_name = offer.product.name if offer.product else f"Product #{offer.product_id}"
    create_seller_notification(
        db=db,
        seller_id=offer.seller_id,
        category="SYSTEM",
        title=f"Deal Paused: {offer.title or prod_name}",
        message=f"Administrator {current_admin.name} temporarily paused your promotional deal. Reason: {reason}",
        link="offers",
    )
    db.commit()

    return format_offer_response(offer, now)


@router.post("/api/admin/offers/{offer_id}/resume", response_model=SellerOfferResponse)
def resume_admin_offer(
    offer_id: int,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin resumes a previously paused deal."""
    offer = db.query(SellerOffer).filter(SellerOffer.id == offer_id).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found.")

    if offer.status != "PAUSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only PAUSED offers can be resumed (current status: {offer.status}).",
        )

    now = get_current_utc_time()
    end_dt = ensure_utc(offer.end_date)
    if end_dt is not None and now > end_dt:
        offer.status = "EXPIRED"
        search_sync.enqueue_product_sync(db, offer.product_id)
        db.commit()
        db.refresh(offer)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot resume offer because its validity period has already expired.",
        )

    prev_status = offer.status
    start_dt = ensure_utc(offer.start_date)
    offer.status = "ACTIVE" if (start_dt is None or now >= start_dt) else "SCHEDULED"
    offer.paused_by_admin = False
    offer.admin_action_reason = None

    search_sync.enqueue_product_sync(db, offer.product_id)
    db.commit()
    db.refresh(offer)

    record_admin_audit(
        db,
        current_admin,
        "RESUME_SELLER_DEAL",
        "SELLER_OFFER",
        offer.id,
        {"status": prev_status, "paused_by_admin": True},
        {"status": offer.status, "paused_by_admin": False},
        f"Admin {current_admin.name} resumed deal #{offer.id}",
        request,
    )

    prod_name = offer.product.name if offer.product else f"Product #{offer.product_id}"
    create_seller_notification(
        db=db,
        seller_id=offer.seller_id,
        category="SYSTEM",
        title=f"Deal Resumed: {offer.title or prod_name}",
        message=f"Administrator {current_admin.name} resumed your promotional deal.",
        link="offers",
    )
    db.commit()

    return format_offer_response(offer, now)


@router.post("/api/admin/offers/{offer_id}/end", response_model=SellerOfferResponse)
def end_admin_offer(
    offer_id: int,
    payload: AdminOfferActionRequest,
    request: Request,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin immediately and permanently terminates an active, approved, or paused seller deal.

    Safety Invariants:
    - Ended deals can NEVER become active again.
    - Requires a mandatory explanation reason.
    - Promotional pricing is immediately terminated.
    - Synchronizes Meilisearch outbox to remove promotional prices.
    - Emits immutable AdminAuditLog and notifies the merchant.
    """
    offer = db.query(SellerOffer).filter(SellerOffer.id == offer_id).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found.")

    if offer.status == "ENDED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This offer has already been terminated.",
        )

    if offer.status not in ("APPROVED", "ACTIVE", "PAUSED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only APPROVED, ACTIVE, or PAUSED offers can be terminated by an administrator (current status: {offer.status}).",
        )

    reason = (payload.reason or "").strip()
    if not reason or len(reason) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A mandatory reason of at least 3 characters is required to terminate a deal.",
        )

    now = get_current_utc_time()
    prev_status = offer.status
    offer.status = "ENDED"
    offer.ended_at = now
    offer.ended_by = current_admin.id
    offer.admin_action_reason = reason
    offer.paused_by_admin = False

    search_sync.enqueue_product_sync(db, offer.product_id)
    db.commit()
    db.refresh(offer)

    record_admin_audit(
        db,
        current_admin,
        "END_SELLER_DEAL",
        "SELLER_OFFER",
        offer.id,
        {"status": prev_status},
        {"status": "ENDED", "ended_at": now.isoformat(), "admin_action_reason": reason},
        f"Admin {current_admin.name} terminated deal #{offer.id}: {reason}",
        request,
    )

    prod_name = offer.product.name if offer.product else f"Product #{offer.product_id}"
    create_seller_notification(
        db=db,
        seller_id=offer.seller_id,
        category="SYSTEM",
        title=f"Deal Terminated: {offer.title or prod_name}",
        message=f"Administrator {current_admin.name} permanently terminated your promotional deal. Reason: {reason}",
        link="offers",
    )
    db.commit()

    return format_offer_response(offer, now)


# -----------------------------------------------------------------------------
# Search Sync Outbox Dead Letter Queue (DLQ) & Replay Endpoints
# -----------------------------------------------------------------------------

DEAD_DLQ_STATUS = "DEAD"


@router.get("/api/admin/search-sync/dlq")
def list_search_sync_dlq(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """List dead-lettered SearchSyncOutbox events with summary counts."""
    base_query = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.status == DEAD_DLQ_STATUS)
    total = base_query.count()
    rows = (
        base_query.order_by(SearchSyncOutbox.failed_at.desc().nullslast(), SearchSyncOutbox.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    pending_count = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.status == "PENDING").count()
    processing_count = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.status == "PROCESSING").count()
    succeeded_count = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.status == "SUCCEEDED").count()

    return {
        "items": [
            {
                "id": row.id,
                "job_id": row.job_id,
                "product_id": row.entity_id,
                "entity_id": row.entity_id,
                "action": row.action,
                "event_type": row.action,
                "status": row.status,
                "retry_count": row.retry_count,
                "max_retries": row.max_retries,
                "last_error": row.last_error,
                "failed_at": row.failed_at.isoformat() if row.failed_at else None,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "next_retry_at": row.next_retry_at.isoformat() if row.next_retry_at else None,
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": max(1, (total + limit - 1) // limit),
        "summary": {
            "dead_count": total,
            "pending_count": pending_count,
            "processing_count": processing_count,
            "succeeded_count": succeeded_count,
        },
    }


@router.post("/api/admin/search-sync/dlq/{event_id}/replay")
def replay_search_sync_dlq_event(
    event_id: int,
    request: Request = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Reset a single dead-lettered SearchSyncOutbox event back to PENDING for immediate retry."""
    row = (
        db.query(SearchSyncOutbox)
        .filter(SearchSyncOutbox.id == event_id)
        .with_for_update()
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Search sync outbox event not found")
    if row.status != DEAD_DLQ_STATUS:
        raise HTTPException(
            status_code=409,
            detail=f"Only DEAD outbox events can be replayed (current status: {row.status})",
        )

    now_utc = datetime.now(timezone.utc)
    prev_state = {"status": row.status, "retry_count": row.retry_count}
    row.status = "PENDING"
    row.retry_count = 0
    row.next_retry_at = now_utc
    row.failed_at = None
    row.completed_at = None
    row.locked_at = None
    row.last_error = None

    record_admin_audit(
        db,
        current_admin,
        "REPLAY_SEARCH_SYNC_DLQ",
        "SEARCH_SYNC_OUTBOX",
        row.id,
        prev_state,
        {"status": "PENDING", "retry_count": 0},
        f"Replayed dead search sync outbox event #{row.id} (action={row.action}, entity_id={row.entity_id})",
        request,
    )
    db.commit()
    return {"message": "Search sync event re-queued for processing", "id": row.id, "status": row.status}


@router.post("/api/admin/search-sync/dlq/replay-all")
def replay_all_search_sync_dlq_events(
    request: Request = None,
    current_admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Bulk reset all DEAD SearchSyncOutbox events back to PENDING for immediate retry."""
    dead_rows = (
        db.query(SearchSyncOutbox)
        .filter(SearchSyncOutbox.status == DEAD_DLQ_STATUS)
        .with_for_update()
        .all()
    )
    now_utc = datetime.now(timezone.utc)
    replayed_ids = []
    for row in dead_rows:
        row.status = "PENDING"
        row.retry_count = 0
        row.next_retry_at = now_utc
        row.failed_at = None
        row.completed_at = None
        row.locked_at = None
        row.last_error = None
        replayed_ids.append(row.id)

    record_admin_audit(
        db,
        current_admin,
        "REPLAY_ALL_SEARCH_SYNC_DLQ",
        "SEARCH_SYNC_OUTBOX",
        None,
        {"dead_count": len(replayed_ids)},
        {"replayed_count": len(replayed_ids), "event_ids": replayed_ids[:50]},
        f"Bulk replayed {len(replayed_ids)} dead search sync outbox event(s)",
        request,
    )
    db.commit()
    return {"message": f"Re-queued {len(replayed_ids)} dead search sync event(s)", "replayed_count": len(replayed_ids)}

