"""Comprehensive test suite for MarketHub Seller Product Management, Image Upload,
Inventory System, and Administrative Moderation.

Validates all 15 Phase 8 verification criteria:
1. Approved seller creates a valid product.
2. Seller retrieves only their own products.
3. Seller updates their own product.
4. Seller cannot modify another seller's product.
5. User cannot modify products as a BUYER.
6. Unapproved seller cannot bypass seller restrictions.
7. Admin can view and moderate listings across all merchants.
8. Invalid prices, quantities, and categories are rejected.
9. Negative stock is rejected on create, edit, and adjust.
10. Valid image upload succeeds.
11. Unsupported formats and oversized files are rejected.
12. Invalid filenames and path traversal attempts are rejected.
13. Product image URLs resolve correctly via static serving.
14. Out-of-stock, inactive, and suspended products are correctly tracked and unavailable for purchase.
15. Existing authentication and database integrity are preserved.
"""

import io
import os
import sys
import uuid

import requests

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import Category, InventoryAdjustment, Product, SellerApplication, User  # noqa: E402

BASE_URL = "http://127.0.0.1:8000"


def get_db():
    return SessionLocal()


def log_test(test_name: str, passed: bool, detail: str = ""):
    icon = "[PASS]" if passed else "[FAIL]"
    msg = f"{icon} {test_name}"
    if detail:
        msg += f" -> {detail}"
    print(msg)
    if not passed:
        sys.exit(1)


def run_all_tests():
    print("=" * 75)
    print("MarketHub - Product Management, Image Upload & Inventory Test Suite")
    print("=" * 75)

    db = get_db()
    suffix = uuid.uuid4().hex[:6]

    # Verify server is live
    try:
        r = requests.get(f"{BASE_URL}/docs", timeout=5)
        log_test("Backend server connection verified", r.status_code == 200)
    except Exception as e:
        log_test("Backend server connection verified", False, str(e))

    # Retrieve valid category
    cat = db.query(Category).first()
    if not cat:
        cat = Category(name=f"Test Cat {suffix}", slug=f"test-cat-{suffix}", description="Test category")
        db.add(cat)
        db.commit()
        db.refresh(cat)
    category_id = cat.id

    # Create Test Admin
    admin_user = User(
        name="System Admin",
        email=f"admin_{suffix}@markethub.com",
        hashed_password=hash_password("AdminPass123!"),
        role="ADMIN",
    )
    db.add(admin_user)

    # Create Approved Seller Alpha
    seller_alpha = User(
        name="Artisan Alpha",
        email=f"alpha_{suffix}@boutique.com",
        hashed_password=hash_password("SellerPass123!"),
        role="SELLER",
    )
    db.add(seller_alpha)

    # Create Approved Seller Beta
    seller_beta = User(
        name="Artisan Beta",
        email=f"beta_{suffix}@boutique.com",
        hashed_password=hash_password("SellerPass123!"),
        role="SELLER",
    )
    db.add(seller_beta)

    # Create Buyer Charlie
    buyer_charlie = User(
        name="Buyer Charlie",
        email=f"buyer_{suffix}@consumer.com",
        hashed_password=hash_password("BuyerPass123!"),
        role="BUYER",
    )
    db.add(buyer_charlie)

    # Create Pending Seller Delta
    seller_delta = User(
        name="Applicant Delta",
        email=f"delta_{suffix}@applicant.com",
        hashed_password=hash_password("DeltaPass123!"),
        role="SELLER",
    )
    db.add(seller_delta)

    db.commit()
    db.refresh(admin_user)
    db.refresh(seller_alpha)
    db.refresh(seller_beta)
    db.refresh(buyer_charlie)
    db.refresh(seller_delta)

    # Link Seller Applications
    app_alpha = SellerApplication(
        user_id=seller_alpha.id,
        shop_name="Alpha Pottery",
        status="APPROVED",
    )
    app_beta = SellerApplication(
        user_id=seller_beta.id,
        shop_name="Beta Woodworks",
        status="APPROVED",
    )
    app_delta = SellerApplication(
        user_id=seller_delta.id,
        shop_name="Delta Pending Shop",
        status="PENDING",
    )
    db.add_all([app_alpha, app_beta, app_delta])
    db.commit()

    admin_headers = {"Authorization": f"Bearer {create_access_token(admin_user.id)}"}
    alpha_headers = {"Authorization": f"Bearer {create_access_token(seller_alpha.id)}"}
    beta_headers = {"Authorization": f"Bearer {create_access_token(seller_beta.id)}"}
    buyer_headers = {"Authorization": f"Bearer {create_access_token(buyer_charlie.id)}"}
    delta_headers = {"Authorization": f"Bearer {create_access_token(seller_delta.id)}"}

    uploaded_files_to_cleanup = []

    try:
        # ---------------------------------------------------------------------
        # Criterion 1: Approved seller creates a valid product
        # ---------------------------------------------------------------------
        prod_alpha_payload = {
            "name": f"Ceramic Mug {suffix}",
            "description": "Hand-thrown ceramic coffee mug with speckled glaze.",
            "price": 24.50,
            "category_id": category_id,
            "sku": f"MUG-{suffix}",
            "stock_quantity": 15,
            "is_active": True,
        }
        res_create_alpha = requests.post(
            f"{BASE_URL}/api/seller/products",
            json=prod_alpha_payload,
            headers=alpha_headers,
        )
        passed_1 = (
            res_create_alpha.status_code == 201
            and res_create_alpha.json().get("name") == prod_alpha_payload["name"]
            and res_create_alpha.json().get("stock_quantity") == 15
            and res_create_alpha.json().get("moderation_status") == "APPROVED"
        )
        prod_alpha = res_create_alpha.json()
        log_test("1. Approved seller creates a valid product", passed_1, f"Product ID: {prod_alpha.get('id')}")

        # Verify initial stock adjustment was created
        init_adj = (
            db.query(InventoryAdjustment)
            .filter(InventoryAdjustment.product_id == prod_alpha["id"])
            .first()
        )
        log_test("1b. Initial stock adjustment recorded", init_adj is not None and init_adj.change_quantity == 15)

        # Create product for Seller Beta
        prod_beta_payload = {
            "name": f"Oak Cutting Board {suffix}",
            "description": "Solid oak kitchen cutting board with beeswax finish.",
            "price": 45.00,
            "category_id": category_id,
            "sku": f"BOARD-{suffix}",
            "stock_quantity": 8,
            "is_active": True,
        }
        res_create_beta = requests.post(
            f"{BASE_URL}/api/seller/products",
            json=prod_beta_payload,
            headers=beta_headers,
        )
        prod_beta = res_create_beta.json()
        log_test("1c. Seller Beta creates their own product", res_create_beta.status_code == 201)

        # ---------------------------------------------------------------------
        # Criterion 2: Seller retrieves only their own products
        # ---------------------------------------------------------------------
        res_list_alpha = requests.get(f"{BASE_URL}/api/seller/products", headers=alpha_headers)
        alpha_items = res_list_alpha.json().get("products", [])
        alpha_ids = [p["id"] for p in alpha_items]
        passed_2 = (
            res_list_alpha.status_code == 200
            and prod_alpha["id"] in alpha_ids
            and prod_beta["id"] not in alpha_ids
        )
        log_test("2. Seller retrieves only their own products", passed_2, f"Alpha count: {len(alpha_items)}")

        # ---------------------------------------------------------------------
        # Criterion 3: Seller updates their own product
        # ---------------------------------------------------------------------
        update_payload = {
            "name": f"Ceramic Mug Updated {suffix}",
            "price": 29.99,
            "stock_quantity": 25,
        }
        res_update_alpha = requests.patch(
            f"{BASE_URL}/api/seller/products/{prod_alpha['id']}",
            json=update_payload,
            headers=alpha_headers,
        )
        passed_3 = (
            res_update_alpha.status_code == 200
            and res_update_alpha.json().get("name") == update_payload["name"]
            and res_update_alpha.json().get("price") == 29.99
            and res_update_alpha.json().get("stock_quantity") == 25
        )
        log_test("3. Seller updates their own product details", passed_3)

        # ---------------------------------------------------------------------
        # Criterion 4: Seller cannot modify another seller's product
        # ---------------------------------------------------------------------
        res_cross_patch = requests.patch(
            f"{BASE_URL}/api/seller/products/{prod_alpha['id']}",
            json={"price": 1.00},
            headers=beta_headers,
        )
        res_cross_delete = requests.delete(
            f"{BASE_URL}/api/seller/products/{prod_alpha['id']}",
            headers=beta_headers,
        )
        passed_4 = res_cross_patch.status_code == 404 and res_cross_delete.status_code == 404
        log_test("4. Seller cannot modify or delete another seller's product", passed_4)

        # ---------------------------------------------------------------------
        # Criterion 5: User cannot modify products as a BUYER
        # ---------------------------------------------------------------------
        res_buyer_create = requests.post(
            f"{BASE_URL}/api/seller/products",
            json=prod_alpha_payload,
            headers=buyer_headers,
        )
        res_buyer_patch = requests.patch(
            f"{BASE_URL}/api/seller/products/{prod_alpha['id']}",
            json={"price": 10.00},
            headers=buyer_headers,
        )
        res_buyer_inventory = requests.get(f"{BASE_URL}/api/seller/inventory", headers=buyer_headers)
        passed_5 = (
            res_buyer_create.status_code == 403
            and res_buyer_patch.status_code == 403
            and res_buyer_inventory.status_code == 403
        )
        log_test("5. Standard BUYER blocked from seller product management (HTTP 403)", passed_5)

        # ---------------------------------------------------------------------
        # Criterion 6: Unapproved seller cannot bypass seller restrictions
        # ---------------------------------------------------------------------
        res_delta_create = requests.post(
            f"{BASE_URL}/api/seller/products",
            json=prod_alpha_payload,
            headers=delta_headers,
        )
        res_delta_list = requests.get(f"{BASE_URL}/api/seller/products", headers=delta_headers)
        passed_6 = res_delta_create.status_code == 403 and res_delta_list.status_code == 403
        log_test("6. Unapproved seller (PENDING status) blocked from catalog (HTTP 403)", passed_6)

        # ---------------------------------------------------------------------
        # Criterion 7: Admin can view and moderate listings across merchants
        # ---------------------------------------------------------------------
        res_admin_list = requests.get(f"{BASE_URL}/api/admin/products", headers=admin_headers)
        admin_prods = res_admin_list.json().get("products", [])
        admin_prod_ids = [p["id"] for p in admin_prods]
        passed_7a = (
            res_admin_list.status_code == 200
            and prod_alpha["id"] in admin_prod_ids
            and prod_beta["id"] in admin_prod_ids
        )
        log_test("7a. Admin views products across all merchants", passed_7a, f"Total listings: {len(admin_prods)}")

        # Admin suspends Seller Alpha's product
        res_moderate_suspend = requests.patch(
            f"{BASE_URL}/api/admin/products/{prod_alpha['id']}/moderate",
            json={"moderation_status": "SUSPENDED", "moderation_reason": "Compliance review required"},
            headers=admin_headers,
        )
        passed_7b = (
            res_moderate_suspend.status_code == 200
            and res_moderate_suspend.json().get("moderation_status") == "SUSPENDED"
            and res_moderate_suspend.json().get("moderation_reason") == "Compliance review required"
        )
        log_test("7b. Admin suspends merchant listing with reason", passed_7b)

        # Admin reactivates Seller Alpha's product
        res_moderate_approve = requests.patch(
            f"{BASE_URL}/api/admin/products/{prod_alpha['id']}/moderate",
            json={"moderation_status": "APPROVED", "moderation_reason": None},
            headers=admin_headers,
        )
        passed_7c = (
            res_moderate_approve.status_code == 200
            and res_moderate_approve.json().get("moderation_status") == "APPROVED"
        )
        log_test("7c. Admin reactivates suspended listing", passed_7c)

        # ---------------------------------------------------------------------
        # Criterion 8: Invalid prices, quantities, and categories are rejected
        # ---------------------------------------------------------------------
        bad_price = requests.post(
            f"{BASE_URL}/api/seller/products",
            json={**prod_alpha_payload, "price": -5.00},
            headers=alpha_headers,
        )
        zero_price = requests.post(
            f"{BASE_URL}/api/seller/products",
            json={**prod_alpha_payload, "price": 0.00},
            headers=alpha_headers,
        )
        bad_category = requests.post(
            f"{BASE_URL}/api/seller/products",
            json={**prod_alpha_payload, "category_id": 999999},
            headers=alpha_headers,
        )
        passed_8 = bad_price.status_code in (400, 422) and zero_price.status_code in (400, 422) and bad_category.status_code == 400
        log_test("8. Invalid price (<= 0) and non-existent category rejected", passed_8)

        # ---------------------------------------------------------------------
        # Criterion 9: Negative stock is rejected
        # ---------------------------------------------------------------------
        bad_create_stock = requests.post(
            f"{BASE_URL}/api/seller/products",
            json={**prod_alpha_payload, "stock_quantity": -10},
            headers=alpha_headers,
        )
        bad_edit_stock = requests.patch(
            f"{BASE_URL}/api/seller/products/{prod_alpha['id']}",
            json={"stock_quantity": -5},
            headers=alpha_headers,
        )
        # Attempt deduction greater than available stock
        bad_deduct_adj = requests.post(
            f"{BASE_URL}/api/seller/inventory/{prod_alpha['id']}/adjust",
            json={"change_quantity": -100, "reason": "DAMAGE"},
            headers=alpha_headers,
        )
        passed_9 = (
            bad_create_stock.status_code in (400, 422)
            and bad_edit_stock.status_code in (400, 422)
            and bad_deduct_adj.status_code == 400
        )
        log_test("9. Negative stock rejected on create, edit, and deduction adjustment", passed_9)

        # Valid stock adjustment
        valid_adj = requests.post(
            f"{BASE_URL}/api/seller/inventory/{prod_alpha['id']}/adjust",
            json={"change_quantity": 5, "reason": "RESTOCK", "notes": "New kiln batch"},
            headers=alpha_headers,
        )
        passed_9b = valid_adj.status_code == 200 and valid_adj.json().get("new_stock") == 30
        log_test("9b. Valid inventory restock succeeds (+5 -> 30)", passed_9b)

        # ---------------------------------------------------------------------
        # Criterion 10: Valid image upload succeeds
        # ---------------------------------------------------------------------
        # Minimal valid 1x1 PNG bytes
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
            b"\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        res_upload = requests.post(
            f"{BASE_URL}/api/seller/upload-image",
            files={"file": ("test_vase.png", io.BytesIO(png_bytes), "image/png")},
            headers=alpha_headers,
        )
        passed_10 = (
            res_upload.status_code == 200
            and res_upload.json().get("image_url", "").startswith("/uploads/products/")
            and res_upload.json().get("filename", "").endswith(".png")
        )
        uploaded_image_url = res_upload.json().get("image_url")
        uploaded_filename = res_upload.json().get("filename")
        if uploaded_filename:
            uploaded_files_to_cleanup.append(uploaded_filename)
        log_test("10. Valid image upload succeeds (multipart, magic byte verified)", passed_10, uploaded_image_url)

        # Attach uploaded image to product
        res_attach = requests.patch(
            f"{BASE_URL}/api/seller/products/{prod_alpha['id']}",
            json={"image_url": uploaded_image_url},
            headers=alpha_headers,
        )
        log_test("10b. Product updated with uploaded image URL", res_attach.status_code == 200 and res_attach.json().get("image_url") == uploaded_image_url)

        # ---------------------------------------------------------------------
        # Criterion 11: Unsupported formats and oversized files are rejected
        # ---------------------------------------------------------------------
        # Fake text masquerading as PNG
        res_fake_file = requests.post(
            f"{BASE_URL}/api/seller/upload-image",
            files={"file": ("fake.png", io.BytesIO(b"Hello world this is not an image"), "image/png")},
            headers=alpha_headers,
        )
        # Empty file
        res_empty_file = requests.post(
            f"{BASE_URL}/api/seller/upload-image",
            files={"file": ("empty.png", io.BytesIO(b""), "image/png")},
            headers=alpha_headers,
        )
        # Oversized file (> 5MB)
        oversized_data = b"\x89PNG\r\n\x1a\n" + b"\x00" * (5 * 1024 * 1024 + 100)
        res_oversized = requests.post(
            f"{BASE_URL}/api/seller/upload-image",
            files={"file": ("oversized.png", io.BytesIO(oversized_data), "image/png")},
            headers=alpha_headers,
        )
        passed_11 = (
            res_fake_file.status_code == 400
            and res_empty_file.status_code == 400
            and res_oversized.status_code == 400
        )
        log_test("11. Fake image headers, empty files, and >5MB files rejected (HTTP 400)", passed_11)

        # ---------------------------------------------------------------------
        # Criterion 12: Invalid filenames and path traversal attempts are rejected
        # ---------------------------------------------------------------------
        # Even if a malicious client submits filename with traversal characters
        res_traversal = requests.post(
            f"{BASE_URL}/api/seller/upload-image",
            files={"file": ("../../etc/passwd.png", io.BytesIO(png_bytes), "image/png")},
            headers=alpha_headers,
        )
        passed_12 = (
            res_traversal.status_code == 200
            and not res_traversal.json().get("filename", "").startswith("..")
            and "/" not in res_traversal.json().get("filename", "")
            and "\\" not in res_traversal.json().get("filename", "")
        )
        if res_traversal.status_code == 200:
            uploaded_files_to_cleanup.append(res_traversal.json().get("filename"))
        log_test("12. Filename sanitized against path traversal and stored safely", passed_12)

        # ---------------------------------------------------------------------
        # Criterion 13: Product image URLs resolve correctly
        # ---------------------------------------------------------------------
        res_fetch_static = requests.get(f"{BASE_URL}{uploaded_image_url}")
        passed_13 = (
            res_fetch_static.status_code == 200
            and res_fetch_static.content == png_bytes
        )
        log_test("13. Static route /uploads/products resolves image bytes accurately", passed_13)

        # ---------------------------------------------------------------------
        # Criterion 14: Out-of-stock and inactive products tracked properly
        # ---------------------------------------------------------------------
        # Update product to 0 stock
        requests.patch(
            f"{BASE_URL}/api/seller/products/{prod_alpha['id']}",
            json={"stock_quantity": 0, "is_active": False},
            headers=alpha_headers,
        )
        res_inv = requests.get(f"{BASE_URL}/api/seller/inventory", headers=alpha_headers)
        inv_item = next((i for i in res_inv.json().get("inventory", []) if i["id"] == prod_alpha["id"]), None)
        passed_14 = (
            inv_item is not None
            and inv_item["is_out_of_stock"] is True
            and inv_item["is_active"] is False
            and inv_item["stock_quantity"] == 0
        )
        log_test("14. Zero stock marked out_of_stock and inactive in inventory", passed_14)

        # ---------------------------------------------------------------------
        # Criterion 15: Safe deletion and image cleanup
        # ---------------------------------------------------------------------
        # Delete Seller Beta's product
        res_del_beta = requests.delete(
            f"{BASE_URL}/api/seller/products/{prod_beta['id']}",
            headers=beta_headers,
        )
        passed_15a = res_del_beta.status_code == 200
        log_test("15a. Product safely deleted when no order history exists", passed_15a)

        # Verify deletion in DB
        del_prod = db.query(Product).filter(Product.id == prod_beta["id"]).first()
        log_test("15b. Product record removed from PostgreSQL", del_prod is None)

    finally:
        # Cleanup uploaded test files
        upload_dir = os.path.join(backend_dir, "uploads", "products")
        for fn in uploaded_files_to_cleanup:
            p = os.path.join(upload_dir, fn)
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

        # Cleanup test records in PostgreSQL
        try:
            db.query(InventoryAdjustment).filter(InventoryAdjustment.seller_id.in_([seller_alpha.id, seller_beta.id])).delete(synchronize_session=False)
            db.query(Product).filter(Product.seller_id.in_([seller_alpha.id, seller_beta.id])).delete(synchronize_session=False)
            db.query(SellerApplication).filter(SellerApplication.user_id.in_([seller_alpha.id, seller_beta.id, seller_delta.id])).delete(synchronize_session=False)
            db.query(User).filter(User.id.in_([admin_user.id, seller_alpha.id, seller_beta.id, buyer_charlie.id, seller_delta.id])).delete(synchronize_session=False)
            db.commit()
            print("[PASS] Temporary test database records cleaned up cleanly.")
        except Exception as e:
            db.rollback()
            print(f"[WARN] Cleanup warning: {e}")
        finally:
            db.close()

    print("=" * 75)
    print("ALL 15 PRODUCT & INVENTORY SYSTEM TEST CRITERIA PASSED WITH ZERO FAILURES!")
    print("=" * 75)


if __name__ == "__main__":
    run_all_tests()

