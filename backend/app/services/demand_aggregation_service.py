"""MarketHub Internal Demand Aggregation Service (Phase 3).

Aggregates historical market-level demand signals from product telemetry,
search interactions, and verified transaction ledgers over rolling windows
(24h, 7d, 30d and previous equivalent comparison periods).
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session

from app.models.demand_telemetry import ProductDemandEvent, SearchDemandEvent
from app.models.order import Order, OrderItem, RefundRequest, ReturnRequest
from app.models.product import Category, Product
from app.services.ranking_service import get_verified_sales_query
from app.search.product_visibility import public_product_filters

logger = logging.getLogger(__name__)


@dataclass
class ProductDemandMetrics:
    """Consolidated demand metrics for a single product across rolling windows."""
    product_id: int

    # 24-Hour Window
    views_24h: int = 0
    impressions_24h: int = 0
    clicks_24h: int = 0
    cart_adds_24h: int = 0
    cart_removes_24h: int = 0
    wishlist_adds_24h: int = 0
    wishlist_removes_24h: int = 0
    verified_orders_24h: int = 0
    verified_units_24h: float = 0.0

    # Previous 24-Hour Comparison Window (24h to 48h ago)
    views_prev_24h: int = 0
    clicks_prev_24h: int = 0
    cart_adds_prev_24h: int = 0
    verified_units_prev_24h: float = 0.0

    # 7-Day Window
    views_7d: int = 0
    impressions_7d: int = 0
    clicks_7d: int = 0
    cart_adds_7d: int = 0
    cart_removes_7d: int = 0
    wishlist_adds_7d: int = 0
    wishlist_removes_7d: int = 0
    verified_orders_7d: int = 0
    verified_units_7d: float = 0.0
    returns_7d: int = 0

    # Previous 7-Day Comparison Window (7d to 14d ago)
    views_prev_7d: int = 0
    clicks_prev_7d: int = 0
    cart_adds_prev_7d: int = 0
    verified_units_prev_7d: float = 0.0

    # 30-Day Window
    views_30d: int = 0
    impressions_30d: int = 0
    clicks_30d: int = 0
    cart_adds_30d: int = 0
    cart_removes_30d: int = 0
    wishlist_adds_30d: int = 0
    wishlist_removes_30d: int = 0
    verified_orders_30d: int = 0
    verified_units_30d: float = 0.0
    returns_30d: int = 0

    # Computed Rate Signals
    ctr_7d: float = 0.0
    engagement_rate_7d: float = 0.0
    cart_conversion_signal_7d: int = 0  # Net cart adds: adds - removes
    wishlist_interest_7d: int = 0        # Net wishlist adds: adds - removes
    growth_rate_24h: float = 0.0         # Acceleration vs prev 24h
    growth_rate_7d: float = 0.0          # Acceleration vs prev 7d
    data_confidence: float = 0.0         # 0.0 - 1.0 sample size dampener
    return_penalty: float = 1.0          # 0.0 - 1.0 return safety factor


class DemandAggregationService:
    """Aggregates telemetry and transaction data to evaluate genuine customer demand."""

    def aggregate_market_demand(
        self,
        db: Session,
        now: Optional[datetime] = None,
    ) -> Dict[int, ProductDemandMetrics]:
        """Aggregate internal demand signals for all eligible public products."""
        if now is None:
            now = datetime.now(timezone.utc)

        # Ensure tz-awareness
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        t24h = now - timedelta(hours=24)
        t48h = now - timedelta(hours=48)
        t7d = now - timedelta(days=7)
        t14d = now - timedelta(days=14)
        t30d = now - timedelta(days=30)
        t60d = now - timedelta(days=60)

        # SQLite vs PostgreSQL datetime compatibility
        bind = db.get_bind()
        is_sqlite = bind.dialect.name == "sqlite"

        def _fmt_time(dt: datetime):
            return dt.replace(tzinfo=None) if is_sqlite and dt.tzinfo is not None else dt

        # 1. Fetch eligible public product IDs
        eligible_query = db.query(Product.id).filter(*public_product_filters(require_available_stock=True))
        eligible_pids: Set[int] = set(r[0] for r in eligible_query.all())

        if not eligible_pids:
            return {}

        metrics_map: Dict[int, ProductDemandMetrics] = {
            pid: ProductDemandMetrics(product_id=pid) for pid in eligible_pids
        }

        # 2. Aggregate Telemetry Events (product_demand_events)
        telemetry_rows = (
            db.query(
                ProductDemandEvent.product_id,
                ProductDemandEvent.event_type,
                func.count(ProductDemandEvent.id).label("total_count"),
                func.coalesce(func.sum(case((ProductDemandEvent.created_at >= _fmt_time(t24h), 1), else_=0)), 0).label("c_24h"),
                func.coalesce(func.sum(case((and_(ProductDemandEvent.created_at >= _fmt_time(t48h), ProductDemandEvent.created_at < _fmt_time(t24h)), 1), else_=0)), 0).label("c_prev_24h"),
                func.coalesce(func.sum(case((ProductDemandEvent.created_at >= _fmt_time(t7d), 1), else_=0)), 0).label("c_7d"),
                func.coalesce(func.sum(case((and_(ProductDemandEvent.created_at >= _fmt_time(t14d), ProductDemandEvent.created_at < _fmt_time(t7d)), 1), else_=0)), 0).label("c_prev_7d"),
                func.coalesce(func.sum(case((ProductDemandEvent.created_at >= _fmt_time(t30d), 1), else_=0)), 0).label("c_30d"),
            )
            .filter(
                ProductDemandEvent.product_id.in_(eligible_pids),
                ProductDemandEvent.created_at >= _fmt_time(t60d),
            )
            .group_by(ProductDemandEvent.product_id, ProductDemandEvent.event_type)
            .all()
        )

        for row in telemetry_rows:
            pid = row.product_id
            if pid not in metrics_map:
                continue
            m = metrics_map[pid]
            et = row.event_type

            c_24 = int(row.c_24h or 0)
            c_prev_24 = int(row.c_prev_24h or 0)
            c_7 = int(row.c_7d or 0)
            c_prev_7 = int(row.c_prev_7d or 0)
            c_30 = int(row.c_30d or 0)

            if et == "PRODUCT_VIEW":
                m.views_24h = c_24
                m.views_prev_24h = c_prev_24
                m.views_7d = c_7
                m.views_prev_7d = c_prev_7
                m.views_30d = c_30
            elif et == "PRODUCT_IMPRESSION":
                m.impressions_24h = c_24
                m.impressions_7d = c_7
                m.impressions_30d = c_30
            elif et == "PRODUCT_CLICK":
                m.clicks_24h = c_24
                m.clicks_prev_24h = c_prev_24
                m.clicks_7d = c_7
                m.clicks_prev_7d = c_prev_7
                m.clicks_30d = c_30
            elif et == "CART_ADD":
                m.cart_adds_24h = c_24
                m.cart_adds_prev_24h = c_prev_24
                m.cart_adds_7d = c_7
                m.cart_adds_prev_7d = c_prev_7
                m.cart_adds_30d = c_30
            elif et == "CART_REMOVE":
                m.cart_removes_24h = c_24
                m.cart_removes_7d = c_7
                m.cart_removes_30d = c_30
            elif et == "WISHLIST_ADD":
                m.wishlist_adds_24h = c_24
                m.wishlist_adds_7d = c_7
                m.wishlist_adds_30d = c_30
            elif et == "WISHLIST_REMOVE":
                m.wishlist_removes_24h = c_24
                m.wishlist_removes_7d = c_7
                m.wishlist_removes_30d = c_30

        # 3. Aggregate Verified Orders (from order_items and orders via get_verified_sales_query)
        sales_records = get_verified_sales_query(db, since_time=t60d, until_time=now).all()
        for row in sales_records:
            pid = row.product_id
            if pid not in metrics_map:
                continue
            m = metrics_map[pid]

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

            qty = float(row.capped_units or 0.0)
            if qty <= 0:
                continue

            if st >= t24h:
                m.verified_orders_24h += 1
                m.verified_units_24h += qty
            elif st >= t48h:
                m.verified_units_prev_24h += qty

            if st >= t7d:
                m.verified_orders_7d += 1
                m.verified_units_7d += qty
            elif st >= t14d:
                m.verified_units_prev_7d += qty

            if st >= t30d:
                m.verified_orders_30d += 1
                m.verified_units_30d += qty

        # 4. Aggregate Returns and Refunds (Completed returns)
        returns_rows = (
            db.query(
                OrderItem.product_id,
                func.coalesce(func.sum(case((ReturnRequest.created_at >= _fmt_time(t7d), ReturnRequest.quantity), else_=0)), 0).label("r_7d"),
                func.coalesce(func.sum(case((ReturnRequest.created_at >= _fmt_time(t30d), ReturnRequest.quantity), else_=0)), 0).label("r_30d"),
            )
            .join(ReturnRequest, ReturnRequest.order_item_id == OrderItem.id)
            .outerjoin(RefundRequest, RefundRequest.return_request_id == ReturnRequest.id)
            .filter(
                OrderItem.product_id.in_(eligible_pids),
                or_(
                    ReturnRequest.status.in_(("COMPLETED", "PROCESSED")),
                    and_(
                        ReturnRequest.status == "APPROVED",
                        RefundRequest.status == "PROCESSED",
                    ),
                ),
                ReturnRequest.created_at >= _fmt_time(t60d),
            )
            .group_by(OrderItem.product_id)
            .all()
        )

        for row in returns_rows:
            pid = row.product_id
            if pid in metrics_map:
                metrics_map[pid].returns_7d = int(row.r_7d or 0)
                metrics_map[pid].returns_30d = int(row.r_30d or 0)

        # 5. Compute Computed Rate Signals and Confidence Dampening
        for m in metrics_map.values():
            # Net Cart & Wishlist Signals
            m.cart_conversion_signal_7d = max(0, m.cart_adds_7d - m.cart_removes_7d)
            m.wishlist_interest_7d = max(0, m.wishlist_adds_7d - m.wishlist_removes_7d)

            # CTR: Clicks / max(Impressions, 1)
            eff_imp_7d = max(m.impressions_7d, m.views_7d)
            m.ctr_7d = round(m.clicks_7d / max(1.0, float(eff_imp_7d)), 4)

            # Engagement Rate: (Clicks + Views + CartAdds + WishlistAdds) / max(Impressions, 1)
            total_eng = float(m.clicks_7d + m.views_7d + m.cart_adds_7d + m.wishlist_adds_7d)
            m.engagement_rate_7d = round(total_eng / max(1.0, float(eff_imp_7d)), 4)

            # Growth Rates (Acceleration)
            # Weighted Demand index for 24h & 7d
            recent_demand_24h = float(m.views_24h + m.clicks_24h + m.cart_adds_24h * 2 + m.verified_units_24h * 4)
            prev_demand_24h = float(m.views_prev_24h + m.clicks_prev_24h + m.cart_adds_prev_24h * 2 + m.verified_units_prev_24h * 4)
            if prev_demand_24h > 0:
                m.growth_rate_24h = round((recent_demand_24h - prev_demand_24h) / prev_demand_24h, 4)
            else:
                m.growth_rate_24h = 1.0 if recent_demand_24h > 0 else 0.0

            recent_demand_7d = float(m.views_7d + m.clicks_7d + m.cart_adds_7d * 2 + m.verified_units_7d * 4)
            prev_demand_7d = float(m.views_prev_7d + m.clicks_prev_7d + m.cart_adds_prev_7d * 2 + m.verified_units_prev_7d * 4)
            if prev_demand_7d > 0:
                m.growth_rate_7d = round((recent_demand_7d - prev_demand_7d) / prev_demand_7d, 4)
            else:
                m.growth_rate_7d = 1.0 if recent_demand_7d > 0 else 0.0

            # Data Confidence Factor: Dampens low-sample anomalies (e.g. 1 view and 1 click -> 100% CTR)
            # Confidence C = N / (N + K) where K = 15 sample size constant
            sample_size = float(eff_imp_7d + m.views_7d)
            m.data_confidence = round(sample_size / (sample_size + 15.0), 4)

            # Return Penalty Factor
            total_sales_units = m.verified_units_7d + float(m.returns_7d)
            if total_sales_units > 0:
                return_ratio = min(1.0, float(m.returns_7d) / total_sales_units)
                m.return_penalty = round(max(0.0, 1.0 - return_ratio), 4)
            else:
                m.return_penalty = 1.0

        return metrics_map

    def get_trending_search_queries(
        self,
        db: Session,
        since_time: Optional[datetime] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Retrieve top search demand keywords and zero-result search terms."""
        if since_time is None:
            since_time = datetime.now(timezone.utc) - timedelta(days=7)

        bind = db.get_bind()
        is_sqlite = bind.dialect.name == "sqlite"
        filter_time = since_time.replace(tzinfo=None) if is_sqlite and since_time.tzinfo is not None else since_time

        rows = (
            db.query(
                SearchDemandEvent.query,
                func.count(SearchDemandEvent.id).label("search_count"),
                func.coalesce(func.sum(case((SearchDemandEvent.is_zero_result == True, 1), else_=0)), 0).label("zero_count"),
                func.avg(SearchDemandEvent.result_count).label("avg_results"),
            )
            .filter(SearchDemandEvent.created_at >= filter_time)
            .group_by(SearchDemandEvent.query)
            .order_by(func.count(SearchDemandEvent.id).desc())
            .limit(limit)
            .all()
        )

        return [
            {
                "query": r.query,
                "search_count": int(r.search_count),
                "zero_result_count": int(r.zero_count),
                "is_predominantly_zero_result": bool(int(r.zero_count) > (int(r.search_count) / 2)),
                "avg_results": round(float(r.avg_results or 0), 1),
            }
            for r in rows
        ]


demand_aggregation_service = DemandAggregationService()
