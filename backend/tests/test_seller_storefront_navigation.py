import os
import sys

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi import HTTPException  # noqa: E402

from app import models  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import get_public_product, get_public_store_profile  # noqa: E402


def test_seller_storefront_navigation():
    db = SessionLocal()
    seeded_cleanup = []
    try:
        # Find 2 approved sellers with products
        sellers_with_products = (
            db.query(models.Product.seller_id)
            .join(models.SellerApplication, (models.SellerApplication.user_id == models.Product.seller_id) & (models.SellerApplication.status == "APPROVED"))
            .filter(models.Product.is_active.is_(True), models.Product.moderation_status == "APPROVED")
            .group_by(models.Product.seller_id)
            .having(models.func.count(models.Product.id) >= 2)
            .limit(3)
            .all()
        )
        if len(sellers_with_products) < 2:
            import uuid
            from decimal import Decimal

            from app.core.security import hash_password

            suffix = uuid.uuid4().hex[:8]
            cat = db.query(models.Category).first()
            if not cat:
                cat = models.Category(name=f"Nav Cat {suffix}", slug=f"nav-cat-{suffix}")
                db.add(cat)
                db.flush()
                seeded_cleanup.append(cat)
            for idx in range(2):
                s_user = models.User(
                    name=f"Nav Seller {idx}",
                    email=f"nav-seller-{idx}-{suffix}@example.com",
                    hashed_password=hash_password("Test@1234"),
                    role="SELLER",
                )
                db.add(s_user)
                db.flush()
                s_app = models.SellerApplication(
                    user_id=s_user.id,
                    shop_name=f"Nav Shop {idx} {suffix}",
                    status="APPROVED",
                )
                db.add(s_app)
                seeded_cleanup.extend([s_user, s_app])
                for p_idx in range(2):
                    prod = models.Product(
                        seller_id=s_user.id,
                        category_id=cat.id,
                        name=f"Nav Prod {idx}-{p_idx} {suffix}",
                        price=Decimal("299.00"),
                        stock_quantity=5,
                        is_active=True,
                        moderation_status="APPROVED",
                    )
                    db.add(prod)
                    seeded_cleanup.append(prod)
            db.commit()
            sellers_with_products = (
                db.query(models.Product.seller_id)
                .join(models.SellerApplication, (models.SellerApplication.user_id == models.Product.seller_id) & (models.SellerApplication.status == "APPROVED"))
                .filter(models.Product.is_active.is_(True), models.Product.moderation_status == "APPROVED")
                .group_by(models.Product.seller_id)
                .having(models.func.count(models.Product.id) >= 2)
                .limit(3)
                .all()
            )
        assert len(sellers_with_products) >= 2, "Need at least 2 sellers with active products for navigation test"

        seller_ids = [s[0] for s in sellers_with_products]
        print(f"[TEST] Testing with Sellers: {seller_ids}")

        for s_id in seller_ids:
            seller_app = db.query(models.SellerApplication).filter(models.SellerApplication.user_id == s_id).first()
            assert seller_app is not None
            shop_name = seller_app.shop_name
            print(f"\n--- Testing Seller ID: {s_id} ('{shop_name}') ---")

            # 1. Fetch a product belonging to this seller
            product = (
                db.query(models.Product)
                .filter(models.Product.seller_id == s_id, models.Product.is_active.is_(True), models.Product.moderation_status == "APPROVED")
                .first()
            )
            assert product is not None, f"No active product found for seller {s_id}"

            # 2. Verify PDP API response contains store navigation fields
            pdp_data = get_public_product(product_id=product.id, db=db)
            print(f"[PASS] Product #{product.id} ('{pdp_data.name}'):")
            print(f"       seller_id={pdp_data.seller_id}, store_name='{pdp_data.store_name}', store_slug='{pdp_data.store_slug}'")
            assert pdp_data.seller_id == s_id
            assert pdp_data.store_name == shop_name
            assert pdp_data.store_slug is not None
            assert pdp_data.seller_info is not None
            assert pdp_data.seller_info.seller_id == s_id
            assert pdp_data.seller_info.shop_name == shop_name
            assert pdp_data.seller_info.slug == pdp_data.store_slug

            # 3. Test public store profile by numeric ID
            store_by_id = get_public_store_profile(seller_id_or_slug=str(s_id), db=db)
            print(f"[PASS] Storefront by ID ({s_id}): shop_name='{store_by_id.shop_name}', "
                  f"products_count={len(store_by_id.products)}, is_verified={store_by_id.is_verified}")
            assert store_by_id.seller_id == s_id
            assert store_by_id.shop_name == shop_name
            assert store_by_id.is_verified is True
            assert len(store_by_id.products) > 0

            # 4. Strict Scoping Check: Every product on this storefront MUST belong to this seller
            for prod_item in store_by_id.products:
                assert prod_item.seller_id == s_id, f"Product #{prod_item.id} has seller_id {prod_item.seller_id}, expected {s_id}"
            print(f"[PASS] Strict scoping verified: All {len(store_by_id.products)} products strictly belong to seller {s_id}")

            # 5. Test public store profile by slug
            slug = pdp_data.store_slug
            store_by_slug = get_public_store_profile(seller_id_or_slug=slug, db=db)
            print(f"[PASS] Storefront by SLUG ('{slug}'): resolved seller_id={store_by_slug.seller_id}, "
                  f"shop_name='{store_by_slug.shop_name}'")
            assert store_by_slug.seller_id == s_id
            assert store_by_slug.shop_name == shop_name
            assert len(store_by_slug.products) == len(store_by_id.products)

        # 6. Verify error handling for invalid seller ID and slug
        try:
            get_public_store_profile(seller_id_or_slug="99999999", db=db)
            assert False, "Expected 404 for invalid seller ID"
        except HTTPException as ex:
            assert ex.status_code == 404
            print(f"[PASS] Error state verified for nonexistent seller ID (HTTP {ex.status_code})")

        try:
            get_public_store_profile(seller_id_or_slug="nonexistent-merchant-store-xyz", db=db)
            assert False, "Expected 404 for nonexistent slug"
        except HTTPException as ex:
            assert ex.status_code == 404
            print(f"[PASS] Error state verified for nonexistent slug (HTTP {ex.status_code})")

        print("\n[SUCCESS] All seller storefront navigation and scoping tests passed successfully!")
    finally:
        for obj in reversed(seeded_cleanup):
            try:
                db.delete(obj)
                db.flush()
            except Exception:
                db.rollback()
        if seeded_cleanup:
            db.commit()
        db.close()

if __name__ == "__main__":
    test_seller_storefront_navigation()

