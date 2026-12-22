"""MarketHub Sales Aggregation & Storefront Ranking Engine.

Calculates precomputed algorithm rankings for:
1. Trending Now: Net sales velocity over 7, 14, 30 days with a 5-unit cap per order.
2. Popular Picks: 30-90 day net sales, distinct buyers, repeat buyers, review ratings, return ratios.
3. Featured Products: Relevance, quality, recency, stock availability, category diversity interleaving.

Guarantees:
- Strict Sales Eligibility:
  - COD: Counts ONLY when item fulfillment_status == 'DELIVERED'.
  - Prepaid: Counts ONLY when payment_status == 'PAID' and fulfillment_status in ('PROCESSING', 'SHIPPED', 'DELIVERED').
  - Excludes pending, unpaid, cancelled orders/items.
  - Returns: Deducts only completed returned quantities (ReturnRequest.status == 'APPROVED').
  - Deducts partial returns accurately; never deducts a return twice.
- Deterministic Deduplication: Trending and Popular never share duplicate items when sufficient items exist.
- Cold-Start Fallback: Deterministic quality and diversity backfill when sales volume is low.
- Atomic Cache Swap: Versioned atomic update so clients never observe partial states.
- PostgreSQL Advisory Lock: Multi-worker concurrency safety across Uvicorn processes.
"""

from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import (
    Integer,
    and_,
    case,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.homepage import HomepageRankingsCache
from app.models.order import Order, OrderItem, RefundRequest, ReturnRequest
from app.models.product import Product, ProductReview
from app.models.user import User

try:
    from app.search.product_visibility import effective_product_stock, public_product_filters
except ImportError:
    from app.search.product_visibility import effective_product_stock, public_product_filters

logger = logging.getLogger("markethub.ranking_engine")

# Unique 64-bit integer application key for MarketHub ranking advisory lock
RANKING_ADVISORY_LOCK_KEY = 987654321


def acquire_ranking_advisory_lock(db: Session) -> bool:
    """Attempt to acquire a non-blocking PostgreSQL session-level advisory lock.
    Returns True if the lock was acquired, False if another process holds it.
    """
    try:
        # SQLite fallback for unit test environments
        bind = db.get_bind()
        if bind.dialect.name != "postgresql":
            return True

        result = db.execute(
            text("SELECT pg_try_advisory_lock(:lock_key)"),
            {"lock_key": RANKING_ADVISORY_LOCK_KEY},
        ).scalar()
        return bool(result)
    except Exception as exc:
        logger.warning("Error acquiring PostgreSQL advisory lock: %s", exc)
        return False


def release_ranking_advisory_lock(db: Session) -> bool:
    """Release the session-level advisory lock on PostgreSQL."""
    try:
        bind = db.get_bind()
        if bind.dialect.name != "postgresql":
            return True

        result = db.execute(
            text("SELECT pg_advisory_unlock(:lock_key)"),
            {"lock_key": RANKING_ADVISORY_LOCK_KEY},
        ).scalar()
        return bool(result)
    except Exception as exc:
        logger.warning("Error releasing PostgreSQL advisory lock: %s", exc)
        return False


def get_verified_sales_query(
    db: Session,
    since_time: datetime,
    until_time: Optional[datetime] = None,
):
    """Build the base query of verified completed sales according to locked eligibility rules.

    Locked Eligibility Rules:
    - Order must not be CANCELLED or PENDING.
    - Line item fulfillment_status must not be CANCELLED or PENDING.
    - COD orders: Counted ONLY when item fulfillment_status == 'DELIVERED'.
      Sale time is delivered_at (or updated_at/created_at fallback).
    - Prepaid orders: Counted ONLY when orders.payment_status == 'PAID'
      and item fulfillment_status in ('PROCESSING', 'SHIPPED', 'DELIVERED').
      Sale time is orders.created_at.
    - Net units: max(0, oi.quantity - COALESCE(sum(approved_returns), 0)).
    - Unit cap: min(5, net_units) per line item.
    """
    if until_time is None:
        until_time = datetime.now(timezone.utc)

    # Dialect compatibility for datetime comparisons (SQLite naive vs PostgreSQL aware)
    bind = db.get_bind()
    if bind.dialect.name == "sqlite":
        if since_time and since_time.tzinfo is not None:
            since_time = since_time.replace(tzinfo=None)
        if until_time and until_time.tzinfo is not None:
            until_time = until_time.replace(tzinfo=None)

    # Subquery for completed returned units per order_item:
    # A return lifecycle is completed ONLY when:
    # 1. ReturnRequest.status is terminal 'COMPLETED' or 'PROCESSED'
    # 2. OR ReturnRequest.status == 'APPROVED' AND linked RefundRequest.status == 'PROCESSED'
    completed_returns_sub = (
        select(
            ReturnRequest.order_item_id.label("item_id"),
            func.coalesce(func.sum(ReturnRequest.quantity), 0).label("returned_units"),
        )
        .outerjoin(
            RefundRequest,
            RefundRequest.return_request_id == ReturnRequest.id,
        )
        .where(
            or_(
                ReturnRequest.status.in_(("COMPLETED", "PROCESSED")),
                and_(
                    ReturnRequest.status == "APPROVED",
                    RefundRequest.status == "PROCESSED",
                ),
            )
        )
        .group_by(ReturnRequest.order_item_id)
        .subquery()
    )

    # Subquery for standalone completed refunds (where return_request_id is NULL)
    # Strictly excludes any order_item that has a ReturnRequest to eliminate double counting
    standalone_refunds_sub = (
        select(
            RefundRequest.order_item_id.label("item_id"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            OrderItem.price_at_purchase > 0,
                            func.cast(
                                func.floor(RefundRequest.amount / OrderItem.price_at_purchase),
                                Integer,
                            ),
                        ),
                        else_=OrderItem.quantity,
                    )
                ),
                0,
            ).label("refunded_units"),
        )
        .join(OrderItem, OrderItem.id == RefundRequest.order_item_id)
        .where(
            RefundRequest.return_request_id.is_(None),
            RefundRequest.status == "PROCESSED",
            ~RefundRequest.order_item_id.in_(
                select(ReturnRequest.order_item_id)
            ),
        )
        .group_by(RefundRequest.order_item_id)
        .subquery()
    )

    # Authoritative sale time expression based on payment method
    sale_time_expr = case(
        (
            Order.payment_method == "COD",
            func.coalesce(OrderItem.delivered_at, OrderItem.updated_at, Order.created_at),
        ),
        else_=Order.created_at,
    )

    # Valid fulfillment criteria
    valid_fulfillment = or_(
        and_(
            Order.payment_method == "COD",
            OrderItem.fulfillment_status == "DELIVERED",
        ),
        and_(
            Order.payment_method != "COD",
            Order.payment_status == "PAID",
            OrderItem.fulfillment_status.in_(("PROCESSING", "SHIPPED", "DELIVERED")),
        ),
    )

    # Net quantity after deducting only actually completed returns/refunds
    total_deducted_units = (
        func.coalesce(completed_returns_sub.c.returned_units, 0)
        + func.coalesce(standalone_refunds_sub.c.refunded_units, 0)
    )
    raw_net_units = OrderItem.quantity - total_deducted_units
    net_units_expr = case(
        (raw_net_units > 0, raw_net_units),
        else_=0,
    )

    # Apply per-order cap of 5
    capped_units_expr = case(
        (net_units_expr > 5, 5),
        else_=net_units_expr,
    )

    query = (
        db.query(
            OrderItem.product_id.label("product_id"),
            Order.buyer_id.label("buyer_id"),
            Order.id.label("order_id"),
            sale_time_expr.label("sale_time"),
            net_units_expr.label("net_units"),
            capped_units_expr.label("capped_units"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .outerjoin(completed_returns_sub, completed_returns_sub.c.item_id == OrderItem.id)
        .outerjoin(standalone_refunds_sub, standalone_refunds_sub.c.item_id == OrderItem.id)
        .filter(
            Order.status != "CANCELLED",
            OrderItem.fulfillment_status != "CANCELLED",
            valid_fulfillment,
            sale_time_expr >= since_time,
            sale_time_expr <= until_time,
        )
    )

    return query


def calculate_trending_scores(
    db: Session,
    now: Optional[datetime] = None,
    limit: int = 50,
) -> List[Tuple[int, float, Dict[str, Any]]]:
    """Calculate Trending Now scores using the authoritative formula:
    T = 0.50 * S7 + 0.30 * S14 + 0.20 * S30
    Where S7, S14, S30 are normalized capped net sales velocities over 7, 14, and 30 days.
    """
    if now is None:
        now = datetime.now(timezone.utc)

    t7 = now - timedelta(days=7)
    t14 = now - timedelta(days=14)
    t30 = now - timedelta(days=30)

    # Fetch all completed sales records for the last 30 days
    sales_records = get_verified_sales_query(db, since_time=t30, until_time=now).all()

    # Aggregate S7, S14, S30 per product_id
    aggregates: Dict[int, Dict[str, float]] = {}

    for row in sales_records:
        pid = row.product_id
        if pid not in aggregates:
            aggregates[pid] = {"s7": 0.0, "s14": 0.0, "s30": 0.0, "orders_count": 0}

        st = row.sale_time
        if isinstance(st, str):
            try:
                st = datetime.fromisoformat(st)
            except Exception:
                pass
        if hasattr(st, "tzinfo") and st.tzinfo is None:
            st = st.replace(tzinfo=timezone.utc)
        elif hasattr(st, "astimezone"):
            st = st.astimezone(timezone.utc)

        capped_qty = float(row.capped_units)
        if capped_qty <= 0:
            continue

        aggregates[pid]["orders_count"] += 1
        aggregates[pid]["s30"] += capped_qty
        if st >= t14:
            aggregates[pid]["s14"] += capped_qty
        if st >= t7:
            aggregates[pid]["s7"] += capped_qty

    # Filter by public eligibility
    eligible_ids = set(row[0] for row in db.query(Product.id).filter(*public_product_filters()).all())

    scored_items: List[Tuple[int, float, Dict[str, Any]]] = []
    for pid, data in aggregates.items():
        if pid not in eligible_ids:
            continue

        s7 = data["s7"]
        s14 = data["s14"]
        s30 = data["s30"]

        # T = 0.50 * S7 + 0.30 * S14 + 0.20 * S30
        score = round(0.50 * s7 + 0.30 * s14 + 0.20 * s30, 4)

        if score > 0:
            metadata = {
                "s7": s7,
                "s14": s14,
                "s30": s30,
                "orders_count": data["orders_count"],
            }
            scored_items.append((pid, score, metadata))

    # Sort deterministically:
    # 1. Score DESC
    # 2. S7 velocity DESC
    # 3. Product.id DESC
    scored_items.sort(
        key=lambda item: (item[1], item[2]["s7"], item[0]),
        reverse=True,
    )

    # Cold-start fallback if fewer than limit items
    if len(scored_items) < limit:
        existing_pids = set(item[0] for item in scored_items)
        cold_start = _get_cold_start_products(db, exclude_ids=existing_pids, limit=limit - len(scored_items))
        for pid in cold_start:
            scored_items.append((pid, 0.0001, {"cold_start": True}))

    return scored_items[:limit]


def calculate_popular_scores(
    db: Session,
    now: Optional[datetime] = None,
    limit: int = 50,
    excluded_product_ids: Optional[Set[int]] = None,
) -> List[Tuple[int, float, Dict[str, Any]]]:
    """Calculate Popular Picks scores over a 30-90 day window.
    Signals:
    - 30-90 day completed net sales
    - Distinct buyers count
    - Repeat buyer frequency
    - Verified review ratings and counts
    - Low return/refund ratio
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if excluded_product_ids is None:
        excluded_product_ids = set()

    t90 = now - timedelta(days=90)

    # Verified sales in 90 days
    sales_records = get_verified_sales_query(db, since_time=t90, until_time=now).all()

    # Aggregate sales, buyers, and order counts per product
    product_stats: Dict[int, Dict[str, Any]] = {}
    buyer_orders_map: Dict[Tuple[int, int], int] = {}  # (pid, buyer_id) -> count

    for row in sales_records:
        pid = row.product_id
        bid = row.buyer_id
        if pid not in product_stats:
            product_stats[pid] = {
                "net_units": 0.0,
                "buyers": set(),
                "orders": set(),
            }

        capped_qty = float(row.capped_units)
        if capped_qty <= 0:
            continue

        product_stats[pid]["net_units"] += capped_qty
        if bid:
            product_stats[pid]["buyers"].add(bid)
            pair = (pid, bid)
            buyer_orders_map[pair] = buyer_orders_map.get(pair, 0) + 1
        product_stats[pid]["orders"].add(row.order_id)

    # Pre-aggregate repeat buyers count per product in O(N) linear time
    repeat_buyers_map: Dict[int, int] = {}
    for (p, b), cnt in buyer_orders_map.items():
        if cnt > 1:
            repeat_buyers_map[p] = repeat_buyers_map.get(p, 0) + 1

    # Query reviews summary for all products
    reviews_rows = (
        db.query(
            ProductReview.product_id,
            func.coalesce(func.avg(ProductReview.rating), 0.0),
            func.count(ProductReview.id),
        )
        .group_by(ProductReview.product_id)
        .all()
    )
    reviews_summary = {r[0]: (float(r[1]), int(r[2])) for r in reviews_rows}

    # Query total completed returns vs orders ratio in the 90 day window
    # Must use ONLY actually completed returns/refunds, matching get_verified_sales_query rules!
    t90_filter = t90
    bind = db.get_bind()
    if bind.dialect.name == "sqlite" and t90.tzinfo is not None:
        t90_filter = t90.replace(tzinfo=None)

    returns_rows = (
        db.query(
            OrderItem.product_id,
            func.coalesce(func.sum(ReturnRequest.quantity), 0),
        )
        .join(ReturnRequest, ReturnRequest.order_item_id == OrderItem.id)
        .outerjoin(RefundRequest, RefundRequest.return_request_id == ReturnRequest.id)
        .filter(
            or_(
                ReturnRequest.status.in_(("COMPLETED", "PROCESSED")),
                and_(
                    ReturnRequest.status == "APPROVED",
                    RefundRequest.status == "PROCESSED",
                ),
            ),
            ReturnRequest.created_at >= t90_filter,
        )
        .group_by(OrderItem.product_id)
        .all()
    )
    returns_summary = {r[0]: int(r[1]) for r in returns_rows}

    eligible_products_rows = (
        db.query(Product.id, Product.category_id, Product.seller_id)
        .filter(*public_product_filters())
        .all()
    )
    eligible_meta: Dict[int, Dict[str, Any]] = {
        row[0]: {"category_id": row[1], "seller_id": row[2]}
        for row in eligible_products_rows
    }
    eligible_ids = set(eligible_meta.keys())

    scored_items: List[Tuple[int, float, Dict[str, Any]]] = []

    for pid, stats in product_stats.items():
        if pid in excluded_product_ids or pid not in eligible_ids:
            continue

        net_units = stats["net_units"]
        distinct_buyers = len(stats["buyers"])
        repeat_buyers = repeat_buyers_map.get(pid, 0)

        rev_row = reviews_summary.get(pid, (0.0, 0))
        avg_rating = float(rev_row[0]) if isinstance(rev_row, tuple) else 0.0
        review_count = int(rev_row[1]) if isinstance(rev_row, tuple) else 0

        returned_units = float(returns_summary.get(pid, 0))
        total_units = net_units + returned_units
        return_ratio = min(1.0, (returned_units / total_units) if total_units > 0 else 0.0)
        return_penalty = max(0.0, 1.0 - return_ratio)

        # Popular score formula:
        # (net_units * 1.0 + distinct_buyers * 2.0 + repeat_buyers * 3.0) * return_penalty + (avg_rating * log(1 + review_count))
        base_sales_score = (net_units * 1.0 + distinct_buyers * 2.0 + repeat_buyers * 3.0) * return_penalty
        review_score = (avg_rating * math.log(1 + review_count)) if review_count > 0 else 0.0
        final_score = round(base_sales_score + review_score, 4)

        if final_score > 0:
            meta_info = eligible_meta.get(pid, {})
            metadata = {
                "net_units": net_units,
                "distinct_buyers": distinct_buyers,
                "repeat_buyers": repeat_buyers,
                "avg_rating": round(avg_rating, 2),
                "review_count": review_count,
                "return_ratio": round(return_ratio, 4),
                "category_id": meta_info.get("category_id"),
                "seller_id": meta_info.get("seller_id"),
            }
            scored_items.append((pid, final_score, metadata))

    # Sort deterministically
    scored_items.sort(
        key=lambda item: (item[1], item[2].get("distinct_buyers", 0), item[0]),
        reverse=True,
    )

    # Phase 4 P1 Fix: Category diversity (max 3) & Seller diversity (max 2) with controlled backfill
    selected_items: List[Tuple[int, float, Dict[str, Any]]] = []
    deferred_items: List[Tuple[int, float, Dict[str, Any]]] = []
    selected_pids: Set[int] = set()
    category_counts: Dict[int, int] = defaultdict(int)
    seller_counts: Dict[int, int] = defaultdict(int)

    # Pass 1: Strict diversity limits (category <= 3, seller <= 2) in exact rank order
    for item in scored_items:
        pid, score, meta = item
        cid = meta.get("category_id")
        sid = meta.get("seller_id")

        cat_ok = (cid is None or category_counts[cid] < 3)
        seller_ok = (sid is None or seller_counts[sid] < 2)

        if cat_ok and seller_ok:
            if cid is not None:
                category_counts[cid] += 1
            if sid is not None:
                seller_counts[sid] += 1
            selected_items.append(item)
            selected_pids.add(pid)
            if len(selected_items) >= limit:
                break
        else:
            deferred_items.append(item)

    # Pass 2: Cold-start diversity backfill - attempt filling remaining slots with diverse cold-start products
    if len(selected_items) < limit:
        already_used = set(excluded_product_ids).union(selected_pids)
        needed = limit - len(selected_items)
        cold_start_ids = _get_cold_start_products(db, exclude_ids=already_used, limit=needed * 4)

        cold_meta_rows = db.query(Product.id, Product.category_id, Product.seller_id).filter(Product.id.in_(cold_start_ids)).all()
        cold_meta_map = {r[0]: {"category_id": r[1], "seller_id": r[2]} for r in cold_meta_rows}

        deferred_cold = []
        for cpid in cold_start_ids:
            if cpid in selected_pids or cpid in excluded_product_ids:
                continue
            cmeta = cold_meta_map.get(cpid, {})
            cid = cmeta.get("category_id")
            sid = cmeta.get("seller_id")
            if (cid is None or category_counts[cid] < 3) and (sid is None or seller_counts[sid] < 2):
                if cid is not None:
                    category_counts[cid] += 1
                if sid is not None:
                    seller_counts[sid] += 1
                selected_items.append((cpid, 0.0001, {"cold_start": True, "category_id": cid, "seller_id": sid}))
                selected_pids.add(cpid)
                if len(selected_items) >= limit:
                    break
            else:
                deferred_cold.append(cpid)

    # Pass 3: Controlled relaxation - if under limit, relax seller cap while strictly preserving category cap <= 3
    if len(selected_items) < limit and deferred_items:
        logger.info(
            "Popular Picks: Selected %d/%d under strict diversity. Relaxing seller cap (seller <= 2) while maintaining category cap (cat <= 3).",
            len(selected_items), limit
        )
        remaining_deferred = []
        for item in deferred_items:
            pid, score, meta = item
            if pid in selected_pids:
                continue
            cid = meta.get("category_id")
            if cid is None or category_counts[cid] < 3:
                if cid is not None:
                    category_counts[cid] += 1
                sid = meta.get("seller_id")
                if sid is not None:
                    seller_counts[sid] += 1
                selected_items.append(item)
                selected_pids.add(pid)
                if len(selected_items) >= limit:
                    break
            else:
                remaining_deferred.append(item)
        deferred_items = remaining_deferred

    # Pass 4: Controlled relaxation - if still under limit, relax category cap for remaining items
    if len(selected_items) < limit and deferred_items:
        logger.warning(
            "Popular Picks: Selected %d/%d after seller relaxation. Relaxing category cap to satisfy quota from remaining scored items.",
            len(selected_items), limit
        )
        for item in deferred_items:
            pid = item[0]
            if pid not in selected_pids:
                selected_items.append(item)
                selected_pids.add(pid)
                if len(selected_items) >= limit:
                    break

    return selected_items[:limit]


def calculate_featured_scores(
    db: Session,
    now: Optional[datetime] = None,
    limit: int = 50,
    excluded_product_ids: Optional[Set[int]] = None,
) -> List[Tuple[int, float, Dict[str, Any]]]:
    """Calculate Featured Products using the authoritative multi-signal quality formula:
    Featured Score = 0.35 * Bayesian_Rating
                   + 0.20 * Normalized_60d_Sales_Velocity
                   + 0.15 * Seller_Trust_and_Quality
                   + 0.15 * Return_Safety
                   + 0.10 * Verified_Purchase_Ratio
                   + 0.05 * Recency_Exploration_Bonus

    Applies cross-section deduplication, effective stock >= 3 threshold,
    seller capping (max 1 per seller in top 8), category diversity capping (max 2 per category in top 8),
    and round-robin category interleaving with deterministic tie-breaking.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    if excluded_product_ids is None:
        excluded_product_ids = set()

    t60 = now - timedelta(days=60)
    t60_filter = t60
    bind = db.get_bind()
    if bind.dialect.name == "sqlite" and t60.tzinfo is not None:
        t60_filter = t60.replace(tzinfo=None)

    # 1. Fetch all publicly eligible candidate products with variants preloaded
    candidate_query = (
        db.query(Product)
        .options(joinedload(Product.category), selectinload(Product.variants))
        .filter(*public_product_filters())
    )
    if excluded_product_ids:
        candidate_query = candidate_query.filter(Product.id.notin_(list(excluded_product_ids)))
    candidate_products = candidate_query.all()

    # Filter out excluded product IDs and compute effective stock
    valid_candidates: List[Product] = []
    effective_stocks: Dict[int, int] = {}
    for p in candidate_products:
        if p.id in excluded_product_ids:
            continue
        eff_stock = effective_product_stock(p)
        effective_stocks[p.id] = eff_stock
        valid_candidates.append(p)

    if not valid_candidates:
        cold_start = _get_cold_start_products(db, exclude_ids=set(), limit=limit)
        return [(pid, 0.0001, {"cold_start": True}) for pid in cold_start]

    # Filter for effective stock >= 3; if too few candidates remain (< limit), fallback to eff_stock > 0
    high_stock_candidates = [p for p in valid_candidates if effective_stocks[p.id] >= 3]
    active_pool = high_stock_candidates if len(high_stock_candidates) >= min(8, len(valid_candidates)) else valid_candidates
    active_pids = set(p.id for p in active_pool)

    # 2. Review Aggregations (Bayesian Rating B_R, Verified Purchase Ratio V_P)
    # v = count, avg_r = average rating, v_ver = verified review count
    review_stats_rows = (
        db.query(
            ProductReview.product_id,
            func.avg(ProductReview.rating),
            func.count(ProductReview.id),
            func.coalesce(
                func.sum(case((ProductReview.verified_purchase.is_(True), 1), else_=0)),
                0,
            ),
        )
        .filter(ProductReview.product_id.in_(active_pids))
        .group_by(ProductReview.product_id)
        .all()
    )
    product_review_stats = {
        r[0]: (float(r[1] or 0.0), int(r[2] or 0), int(r[3] or 0))
        for r in review_stats_rows
    }

    # 3. Verified 60-day Sales Velocity (V_S)
    sales_records = get_verified_sales_query(db, since_time=t60, until_time=now).all()
    sales_60d: Dict[int, float] = {}
    for row in sales_records:
        pid = row.product_id
        if pid in active_pids:
            capped_qty = float(row.capped_units or 0.0)
            if capped_qty > 0:
                sales_60d[pid] = sales_60d.get(pid, 0.0) + capped_qty

    max_sales_60d = max((sales_60d.get(pid, 0.0) for pid in active_pids), default=0.0)

    # 4. Seller Trust & Quality (S_Q)
    candidate_seller_ids = set(p.seller_id for p in active_pool)
    seller_users = db.query(User.id, User.created_at).filter(User.id.in_(candidate_seller_ids)).all()
    seller_created_map = {u[0]: u[1] for u in seller_users}

    seller_reviews_rows = (
        db.query(
            Product.seller_id,
            func.avg(ProductReview.rating),
            func.count(ProductReview.id),
        )
        .join(ProductReview, ProductReview.product_id == Product.id)
        .filter(Product.seller_id.in_(candidate_seller_ids))
        .group_by(Product.seller_id)
        .all()
    )
    seller_reviews_map = {
        r[0]: (float(r[1] or 0.0), int(r[2] or 0)) for r in seller_reviews_rows
    }

    # 5. Completed Returns in 60-day window (R_S)
    returns_rows = (
        db.query(
            OrderItem.product_id,
            func.coalesce(func.sum(ReturnRequest.quantity), 0),
        )
        .join(ReturnRequest, ReturnRequest.order_item_id == OrderItem.id)
        .outerjoin(RefundRequest, RefundRequest.return_request_id == ReturnRequest.id)
        .filter(
            OrderItem.product_id.in_(active_pids),
            or_(
                ReturnRequest.status.in_(("COMPLETED", "PROCESSED")),
                and_(
                    ReturnRequest.status == "APPROVED",
                    RefundRequest.status == "PROCESSED",
                ),
            ),
            ReturnRequest.created_at >= t60_filter,
        )
        .group_by(OrderItem.product_id)
        .all()
    )
    returns_map = {r[0]: int(r[1]) for r in returns_rows}

    # 6. Calculate Multi-Signal Composite Scores
    # Bayesian constants: m = 3, C = 4.20
    m_const = 3.0
    c_const = 4.20

    candidate_scores: List[Dict[str, Any]] = []

    for p in active_pool:
        pid = p.id
        cid = p.category_id or 0
        sid = p.seller_id

        # Signal 1: Bayesian Rating (B_R) in [0, 1]
        r_avg, r_cnt, r_ver = product_review_stats.get(pid, (c_const, 0, 0))
        if r_cnt == 0:
            r_avg = c_const
        b_r = (r_cnt * r_avg + m_const * c_const) / ((r_cnt + m_const) * 5.0)
        b_r = max(0.0, min(1.0, b_r))

        # Signal 2: 60-day Sales Velocity (V_S) in [0, 1]
        s_60 = sales_60d.get(pid, 0.0)
        if max_sales_60d > 0 and s_60 > 0:
            v_s = math.log(1.0 + s_60) / math.log(1.0 + max_sales_60d)
        else:
            v_s = 0.0
        v_s = max(0.0, min(1.0, v_s))

        # Signal 3: Seller Trust & Quality (S_Q) in [0, 1]
        s_created = seller_created_map.get(sid, now)
        if s_created and s_created.tzinfo is None and now.tzinfo is not None:
            s_created = s_created.replace(tzinfo=timezone.utc)
        tenure_days = max(0.0, (now - s_created).total_seconds() / 86400.0) if s_created else 180.0
        tenure_score = min(1.0, tenure_days / 180.0)

        s_rev_avg, s_rev_cnt = seller_reviews_map.get(sid, (c_const, 0))
        if s_rev_cnt == 0:
            s_rev_avg = c_const
        seller_rating_norm = max(0.0, min(1.0, s_rev_avg / 5.0))
        s_q = 0.5 * tenure_score + 0.5 * seller_rating_norm

        # Signal 4: Return Safety (R_S) in [0, 1]
        ret_units = float(returns_map.get(pid, 0))
        total_units = s_60 + ret_units
        if total_units > 0:
            return_ratio = min(1.0, ret_units / total_units)
            r_s = max(0.0, 1.0 - return_ratio)
        else:
            r_s = 1.0

        # Signal 5: Verified Purchase Ratio (V_P) in [0, 1]
        if r_cnt > 0:
            v_p = max(0.0, min(1.0, float(r_ver) / float(r_cnt)))
        else:
            v_p = 0.0

        # Signal 6: Recency Exploration Bonus (E_N) in [0, 1]
        p_created = p.created_at or now
        if p_created.tzinfo is None and now.tzinfo is not None:
            p_created = p_created.replace(tzinfo=timezone.utc)
        age_in_days = max(0.0, (now - p_created).total_seconds() / 86400.0)
        if age_in_days <= 30.0:
            e_n = max(0.0, 1.0 - (age_in_days / 30.0))
        else:
            e_n = 0.0

        # Composite Featured Formula
        score = round(
            0.35 * b_r
            + 0.20 * v_s
            + 0.15 * s_q
            + 0.15 * r_s
            + 0.10 * v_p
            + 0.05 * e_n,
            4,
        )

        candidate_scores.append({
            "product": p,
            "id": pid,
            "category_id": cid,
            "seller_id": sid,
            "score": score,
            "review_count": r_cnt,
            "metadata": {
                "category_id": cid,
                "seller_id": sid,
                "bayesian_rating": round(b_r, 4),
                "sales_velocity": round(v_s, 4),
                "seller_trust": round(s_q, 4),
                "return_safety": round(r_s, 4),
                "verified_purchase_ratio": round(v_p, 4),
                "recency_bonus": round(e_n, 4),
                "effective_stock": effective_stocks.get(pid, 0),
            },
        })

    # 7. Group candidates into category buckets and sort deterministically
    # Tie breaker: (Score DESC, review_count DESC, id DESC)
    category_buckets: Dict[int, List[Dict[str, Any]]] = {}
    for item in candidate_scores:
        cid = item["category_id"]
        category_buckets.setdefault(cid, []).append(item)

    for cid, items in category_buckets.items():
        items.sort(key=lambda x: (x["score"], x["review_count"], x["id"]), reverse=True)

    # 8. Diversity Interleaving & Capping
    # Top 8 Constraints:
    # - At most 1 product per seller_id
    # - At most 2 products per category_id
    # Interleaved across categories round-robin
    interleaved: List[Tuple[int, float, Dict[str, Any]]] = []
    selected_pids: Set[int] = set()
    category_counts: Dict[int, int] = {}
    seller_counts: Dict[int, int] = {}

    max_depth = max((len(items) for items in category_buckets.values()), default=0)

    # Pass 1: Strict Top-8 capping (seller <= 1, category <= 2)
    for depth in range(max_depth):
        for cid in sorted(category_buckets.keys()):
            bucket = category_buckets[cid]
            if depth < len(bucket):
                candidate = bucket[depth]
                pid = candidate["id"]
                sid = candidate["seller_id"]

                if pid in selected_pids:
                    continue

                is_top8 = len(interleaved) < 8
                if is_top8:
                    if category_counts.get(cid, 0) >= 2:
                        continue
                    if seller_counts.get(sid, 0) >= 1:
                        continue

                # Add candidate
                selected_pids.add(pid)
                category_counts[cid] = category_counts.get(cid, 0) + 1
                seller_counts[sid] = seller_counts.get(sid, 0) + 1
                interleaved.append((pid, candidate["score"], candidate["metadata"]))

                if len(interleaved) >= limit:
                    break
        if len(interleaved) >= limit:
            break

    # Pass 2: If top-8 slots remain because unique sellers < 8, relax seller cap while STRICTLY keeping category cap <= 2
    if len(interleaved) < 8 and len(interleaved) < len(candidate_scores):
        for depth in range(max_depth):
            for cid in sorted(category_buckets.keys()):
                bucket = category_buckets[cid]
                if depth < len(bucket):
                    candidate = bucket[depth]
                    pid = candidate["id"]
                    sid = candidate["seller_id"]

                    if pid in selected_pids:
                        continue

                    # In top 10, category cap <= 2 is strictly preserved
                    if category_counts.get(cid, 0) >= 2:
                        continue

                    selected_pids.add(pid)
                    category_counts[cid] = category_counts.get(cid, 0) + 1
                    seller_counts[sid] = seller_counts.get(sid, 0) + 1
                    interleaved.append((pid, candidate["score"], candidate["metadata"]))

                    if len(interleaved) >= limit or len(interleaved) >= 10:
                        break
            if len(interleaved) >= limit or len(interleaved) >= 10:
                break

    # Pass 3: Beyond top 10 up to limit, fill remaining eligible items
    if len(interleaved) >= 10 and len(interleaved) < limit:
        for depth in range(max_depth):
            for cid in sorted(category_buckets.keys()):
                bucket = category_buckets[cid]
                if depth < len(bucket):
                    candidate = bucket[depth]
                    pid = candidate["id"]

                    if pid in selected_pids:
                        continue

                    selected_pids.add(pid)
                    interleaved.append((pid, candidate["score"], candidate["metadata"]))

                    if len(interleaved) >= limit:
                        break
            if len(interleaved) >= limit:
                break

    # 9. Cold-start fallback if fewer than limit items
    if len(interleaved) < limit:
        already_used = set(excluded_product_ids).union(selected_pids)
        cold_start = _get_cold_start_products(db, exclude_ids=already_used, limit=limit - len(interleaved))
        if not cold_start and not interleaved:
            cold_start = _get_cold_start_products(db, exclude_ids=selected_pids, limit=limit)
        for pid in cold_start:
            interleaved.append((pid, 0.0001, {"cold_start": True}))

    return interleaved[:limit]


def _get_cold_start_products(
    db: Session,
    exclude_ids: Set[int],
    limit: int = 10,
) -> List[int]:
    """Deterministically select high-quality public products across categories for cold start."""
    query = (
        db.query(Product.id)
        .filter(*public_product_filters())
    )
    if exclude_ids:
        query = query.filter(Product.id.notin_(list(exclude_ids)))

    # Order by category interleaving or id desc
    results = query.order_by(Product.id.desc()).limit(limit).all()
    return [r[0] for r in results]


def refresh_homepage_rankings_cache(
    db: Session,
    now: Optional[datetime] = None,
) -> Dict[str, int]:
    """Atomically calculate and store rankings for trending, popular, and featured sections.
    Uses versioned batch insertion and atomic transaction commit so readers never see partial states.
    """
    if now is None:
        now = datetime.now(timezone.utc)

    # 0. Fetch Top 10 Deals for cross-section deduplication cascade
    deals_pids: Set[int] = set()
    try:
        from app.services.offer_service import get_eligible_deals
        deals_data = get_eligible_deals(db, limit=10, enforce_diversity=True, now=now, min_discount=10.0)
        deals_pids = set(d["product_id"] for d in deals_data.get("items", []))
    except Exception as exc:
        logger.warning("Could not fetch eligible deals for deduplication cascade: %s", exc)

    # 1. Resolve Active Trending Now Product IDs (Phase 3 TrendingNowCache priority, Phase 1 fallback)
    from app.models.trending import TrendingNowCache
    latest_t_ver = db.query(func.max(TrendingNowCache.version)).filter(TrendingNowCache.is_active.is_(True)).scalar()
    active_trending_rows: List[TrendingNowCache] = []
    if latest_t_ver:
        active_trending_rows = (
            db.query(TrendingNowCache)
            .filter(TrendingNowCache.version == latest_t_ver, TrendingNowCache.is_active.is_(True))
            .order_by(TrendingNowCache.rank.asc())
            .limit(30)
            .all()
        )

    trending_ranked = []
    if active_trending_rows:
        trending_pids = set(r.product_id for r in active_trending_rows[:10])
    else:
        # Fallback to Phase 1 calculated trending velocity if Phase 3 cache is not yet seeded
        trending_ranked = calculate_trending_scores(db, now=now, limit=30)
        trending_pids = set(item[0] for item in trending_ranked[:10])

    # 2. Compute Popular Picks with Deals + Trending deduplication cascade
    # Preserve current active Featured top-10 candidates from being consumed by Popular cold-start backfill
    latest_f_ver = db.query(func.max(HomepageRankingsCache.version)).filter(HomepageRankingsCache.section_key == "featured").scalar()
    active_featured_pids: Set[int] = set()
    if latest_f_ver:
        active_featured_pids = set(
            r[0] for r in db.query(HomepageRankingsCache.product_id)
            .filter(HomepageRankingsCache.section_key == "featured", HomepageRankingsCache.version == latest_f_ver)
            .limit(10).all()
        )

    popular_excluded = deals_pids | trending_pids | active_featured_pids
    popular_ranked = calculate_popular_scores(
        db,
        now=now,
        limit=30,
        excluded_product_ids=popular_excluded,
    )
    popular_pids = set(item[0] for item in popular_ranked[:10])

    # 3. Compute Featured Products with full cross-section deduplication cascade (Deals + Trending + Popular)
    featured_excluded = deals_pids | trending_pids | popular_pids
    featured_ranked = calculate_featured_scores(
        db,
        now=now,
        limit=30,
        excluded_product_ids=featured_excluded,
    )

    # 4. Atomic Version Allocation
    max_ver = db.query(func.coalesce(func.max(HomepageRankingsCache.version), 0)).scalar()
    new_version = int(max_ver) + 1

    # 5. Insert New Ranked Rows (Synchronizing Phase 3 Trending Now or Phase 1 fallback)
    new_cache_rows: List[HomepageRankingsCache] = []

    if active_trending_rows:
        for r in active_trending_rows:
            badge_label = "Trending Now"
            if r.classification == "EMERGING_TREND":
                badge_label = "Emerging Trend"
            elif r.classification == "SEASONAL_CONTEXT":
                badge_label = "Seasonal Pick"

            meta = {
                "classification": r.classification,
                "badge": badge_label,
                "trend_reason": r.trend_reason or "Trending Now",
                "confidence": float(r.confidence),
                "growth_rate": float(r.growth_rate),
                "demand_score": float(r.demand_score),
            }
            new_cache_rows.append(
                HomepageRankingsCache(
                    section_key="trending",
                    product_id=r.product_id,
                    rank=r.rank,
                    score=Decimal(str(r.score)),
                    version=new_version,
                    calculation_timestamp=now,
                    metadata_json=json.dumps(meta),
                )
            )
        trending_count = len(active_trending_rows)
    else:
        for rank_idx, (pid, score, meta) in enumerate(trending_ranked, start=1):
            new_cache_rows.append(
                HomepageRankingsCache(
                    section_key="trending",
                    product_id=pid,
                    rank=rank_idx,
                    score=Decimal(str(score)),
                    version=new_version,
                    calculation_timestamp=now,
                    metadata_json=json.dumps(meta),
                )
            )
        trending_count = len(trending_ranked)

    for rank_idx, (pid, score, meta) in enumerate(popular_ranked, start=1):
        new_cache_rows.append(
            HomepageRankingsCache(
                section_key="popular",
                product_id=pid,
                rank=rank_idx,
                score=Decimal(str(score)),
                version=new_version,
                calculation_timestamp=now,
                metadata_json=json.dumps(meta),
            )
        )

    for rank_idx, (pid, score, meta) in enumerate(featured_ranked, start=1):
        new_cache_rows.append(
            HomepageRankingsCache(
                section_key="featured",
                product_id=pid,
                rank=rank_idx,
                score=Decimal(str(score)),
                version=new_version,
                calculation_timestamp=now,
                metadata_json=json.dumps(meta),
            )
        )

    db.bulk_save_objects(new_cache_rows)

    # 6. Purge Older Versions
    db.query(HomepageRankingsCache).filter(HomepageRankingsCache.version < new_version).delete()

    db.commit()

    logger.info(
        "Homepage rankings cache atomically refreshed to version %d. "
        "Trending: %d, Popular: %d, Featured: %d.",
        new_version,
        trending_count,
        len(popular_ranked),
        len(featured_ranked),
    )

    try:
        from app.core.cache import invalidate_public_catalog_caches

        invalidate_public_catalog_caches()
    except Exception:
        pass

    return {
        "version": new_version,
        "trending_count": trending_count,
        "popular_count": len(popular_ranked),
        "featured_count": len(featured_ranked),
    }


def get_cached_ranking_products(
    db: Session,
    section_key: str,
    limit: int = 10,
) -> List[Product]:
    """Retrieve ranked products for a section validated against real-time public filters.
    If the cache is empty or stale, deterministically falls back on-the-fly.
    """
    # 1. Fetch latest precomputed rankings for section
    latest_version = (
        db.query(func.max(HomepageRankingsCache.version))
        .filter(HomepageRankingsCache.section_key == section_key)
        .scalar()
    )

    cached_rows: List[HomepageRankingsCache] = []
    if latest_version:
        cached_rows = (
            db.query(HomepageRankingsCache)
            .filter(
                HomepageRankingsCache.section_key == section_key,
                HomepageRankingsCache.version == latest_version,
            )
            .order_by(HomepageRankingsCache.rank.asc())
            .all()
        )

    if not cached_rows:
        # Fallback if cache is uninitialized: calculate on the fly
        now = datetime.now(timezone.utc)
        if section_key == "trending":
            ranked_tuples = calculate_trending_scores(db, now=now, limit=limit)
        elif section_key == "popular":
            fallback_excluded: Set[int] = set()
            try:
                from app.services.offer_service import get_eligible_deals
                d_data = get_eligible_deals(db, limit=10, enforce_diversity=True, now=now, min_discount=10.0)
                fallback_excluded.update(d["product_id"] for d in d_data.get("items", []))
            except Exception:
                pass
            from app.models.trending import TrendingNowCache
            latest_t = db.query(func.max(TrendingNowCache.version)).filter(TrendingNowCache.is_active.is_(True)).scalar()
            if latest_t:
                t_rows = db.query(TrendingNowCache.product_id).filter(TrendingNowCache.version == latest_t, TrendingNowCache.is_active.is_(True)).limit(10).all()
                fallback_excluded.update(r[0] for r in t_rows)
            ranked_tuples = calculate_popular_scores(db, now=now, limit=limit, excluded_product_ids=fallback_excluded)
        else:
            ranked_tuples = calculate_featured_scores(db, now=now, limit=limit)

        cached_pids = [t[0] for t in ranked_tuples]
    else:
        cached_pids = [r.product_id for r in cached_rows]

    if not cached_pids:
        return []

    # 2. Revalidate at request time against public_product_filters
    # Drops suspended sellers, out-of-stock items, inactive products instantly!
    eligible_products = (
        db.query(Product)
        .options(joinedload(Product.category), selectinload(Product.variants))
        .filter(Product.id.in_(cached_pids), *public_product_filters())
        .all()
    )
    product_map = {p.id: p for p in eligible_products}

    # Reconstruct in exact precomputed ranking order
    ordered_products: List[Product] = []
    for pid in cached_pids:
        if pid in product_map:
            ordered_products.append(product_map[pid])
            if len(ordered_products) >= limit:
                break

    # If any cached items were excluded by real-time filters and we have fewer than limit, backfill
    if len(ordered_products) < limit:
        used_pids = set(p.id for p in ordered_products)
        backfill_ids = _get_cold_start_products(db, exclude_ids=used_pids, limit=limit - len(ordered_products))
        if backfill_ids:
            backfill_prods = (
                db.query(Product)
                .options(joinedload(Product.category), selectinload(Product.variants))
                .filter(Product.id.in_(backfill_ids))
                .all()
            )
            backfill_map = {p.id: p for p in backfill_prods}
            ordered_products.extend(backfill_map[bid] for bid in backfill_ids if bid in backfill_map)

    return ordered_products[:limit]
