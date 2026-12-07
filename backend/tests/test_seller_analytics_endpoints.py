import os
import sys
from datetime import datetime, timedelta, timezone

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app import models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import SellerContext, get_seller_analytics, get_seller_overview_stats  # noqa: E402


def test_seller_analytics_and_overview_live():
    db = SessionLocal()
    seeded_cleanup = []
    try:
        # Pick existing seller if present, otherwise seed an isolated temporary seller + product + order
        user = db.query(models.User).filter(models.User.id == 148).first()
        if not user:
            seller_app = db.query(models.SellerApplication).filter(models.SellerApplication.status == "APPROVED").first()
            if seller_app:
                user = db.query(models.User).filter(models.User.id == seller_app.user_id).first()
        else:
            seller_app = db.query(models.SellerApplication).filter(models.SellerApplication.user_id == user.id).first()

        if not user or not seller_app:
            import uuid
            from decimal import Decimal

            from app.core.security import hash_password

            suffix = uuid.uuid4().hex[:8]
            cat = db.query(models.Category).first()
            if not cat:
                cat = models.Category(name=f"Analytics Cat {suffix}", slug=f"analytics-cat-{suffix}")
                db.add(cat)
                db.flush()
                seeded_cleanup.append(cat)
            user = models.User(
                name="Analytics Seller",
                email=f"analytics-seller-{suffix}@example.com",
                hashed_password=hash_password("Test@1234"),
                role="SELLER",
            )
            buyer = models.User(
                name="Analytics Buyer",
                email=f"analytics-buyer-{suffix}@example.com",
                hashed_password=hash_password("Test@1234"),
                role="BUYER",
            )
            db.add_all([user, buyer])
            db.flush()
            seller_app = models.SellerApplication(
                user_id=user.id,
                shop_name=f"Analytics Shop {suffix}",
                status="APPROVED",
            )
            prod = models.Product(
                seller_id=user.id,
                category_id=cat.id,
                name=f"Analytics Product {suffix}",
                price=Decimal("499.00"),
                stock_quantity=10,
                is_active=True,
                moderation_status="APPROVED",
            )
            db.add_all([seller_app, prod])
            db.flush()
            order = models.Order(
                order_number=f"ORD-ANA-{suffix}",
                buyer_id=buyer.id,
                customer_name="Analytics Buyer",
                customer_email=buyer.email,
                shipping_address="123 Test St",
                total_amount=Decimal("499.00"),
                subtotal=Decimal("499.00"),
                payment_status="PAID",
                payment_method="COD",
                status="CONFIRMED",
            )
            db.add(order)
            db.flush()
            oi = models.OrderItem(
                order_id=order.id,
                product_id=prod.id,
                seller_id=user.id,
                quantity=1,
                price_at_purchase=Decimal("499.00"),
                subtotal=Decimal("499.00"),
                fulfillment_status="PROCESSING",
            )
            db.add(oi)
            db.commit()
            seeded_cleanup.extend([oi, order, prod, seller_app, buyer, user])

        assert seller_app is not None, "No approved seller found in PostgreSQL"
        assert user is not None, "Seller user not found"

        seller_ctx = SellerContext(user=user, application=seller_app)
        s_id = user.id

        print(f"[TEST] Testing Seller ID: {s_id} ({seller_app.shop_name})")

        # 1. Overview Stats Test
        overview = get_seller_overview_stats(seller=seller_ctx, db=db)
        print(f"[PASS] Overview stats: products={overview.total_products}, active={overview.active_products}, "
              f"orders={overview.total_orders}, gross_sales={overview.gross_sales}, paid={overview.paid_revenue}, "
              f"inventory={overview.total_inventory}")
        assert overview.total_products >= 0
        assert overview.active_products <= overview.total_products
        assert overview.total_inventory >= 0
        assert overview.gross_sales >= 0

        # 2. Analytics Test with all period presets
        periods = ['today', '7d', '30d', '90d', 'year', 'all']
        for p in periods:
            analytics = get_seller_analytics(period=p, seller=seller_ctx, db=db)
            sales_pts = analytics["sales_trend"]
            orders_pts = analytics["orders_trend"]
            top_prods = analytics["top_products"]
            print(f"[PASS] Period '{p}': sales_trend_points={len(sales_pts)}, "
                  f"orders_trend_points={len(orders_pts)}, gross={analytics['gross_sales']}, "
                  f"paid={analytics['paid_revenue']}, earnings={analytics['seller_earnings']}, "
                  f"top_products={len(top_prods)}")
            assert analytics["gross_sales"] >= 0
            assert analytics["paid_revenue"] >= 0
            assert analytics["seller_earnings"] >= 0
            assert len(sales_pts) > 0 or p == 'all'
            assert len(orders_pts) > 0 or p == 'all'

        # 3. Analytics Test with Custom Date Range
        end_d = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        start_d = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%d")
        custom_analytics = get_seller_analytics(period='custom', start_date=start_d, end_date=end_d, seller=seller_ctx, db=db)
        print(f"[PASS] Custom period ({start_d} to {end_d}): {len(custom_analytics['sales_trend'])} days bucketed")
        assert len(custom_analytics['sales_trend']) == 15

        # 4. Strict Scoping Check: Verify no other seller's data is returned
        all_product_ids = {p["product_id"] for p in custom_analytics["top_products"]}
        for pid in all_product_ids:
            prod = db.query(models.Product).filter(models.Product.id == pid).first()
            assert prod is not None and prod.seller_id == s_id, f"Product {pid} does not belong to seller {s_id}"

        print("[SUCCESS] All seller analytics backend assertions passed cleanly!")
    finally:
        for obj in seeded_cleanup:
            try:
                db.delete(obj)
            except Exception:
                pass
        if seeded_cleanup:
            db.commit()
        db.close()

if __name__ == "__main__":
    test_seller_analytics_and_overview_live()
