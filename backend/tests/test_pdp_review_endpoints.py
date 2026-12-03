"""
Test suite for Product Detail Page (PDP) Review Endpoints.
Verifies GET, POST, validation, helpful vote, and rating aggregation.
"""

import os
import sys
import uuid

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient  # noqa: E402

from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Category, Product, ProductReview, User  # noqa: E402

client = TestClient(app)

def test_pdp_review_endpoints_full_lifecycle():
    print("=" * 70)
    print("VERIFYING PDP PRODUCT REVIEW ENDPOINTS LIFECYCLE")
    print("=" * 70)

    db = SessionLocal()
    try:
        # 1. Setup test user and product
        test_buyer = User(
            name="PDP Reviewer",
            email=f"pdp_reviewer_{uuid.uuid4().hex[:8]}@test.com",
            hashed_password=hash_password("Pass@123"),
            role="BUYER",
        )
        db.add(test_buyer)

        # Get or create category
        cat = db.query(Category).first()
        if not cat:
            cat = Category(name="Electronics", description="Tech products")
            db.add(cat)
            db.commit()
            db.refresh(cat)

        test_seller = db.query(User).filter(User.role == "SELLER").first()
        if not test_seller:
            test_seller = User(
                name="PDP Seller",
                email=f"pdp_seller_{uuid.uuid4().hex[:8]}@test.com",
                hashed_password=hash_password("Pass@123"),
                role="SELLER",
            )
            db.add(test_seller)
            db.commit()
            db.refresh(test_seller)

        test_product = Product(
            name=f"Premium Audio Headphones {uuid.uuid4().hex[:4]}",
            description="High fidelity studio monitor headphones with active noise cancellation.",
            price=2999.00,
            stock_quantity=15,
            is_active=True,
            seller_id=test_seller.id,
            category_id=cat.id,
        )
        db.add(test_product)
        db.commit()
        db.refresh(test_buyer)
        db.refresh(test_product)

        token = create_access_token(test_buyer.id)
        auth_headers = {"Authorization": f"Bearer {token}"}

        print(f"[SETUP] Created Buyer ID {test_buyer.id}, Product ID {test_product.id}")

        # 2. Test GET reviews on brand new product (empty state)
        res_get_empty = client.get(f"/api/products/{test_product.id}/reviews")
        assert res_get_empty.status_code == 200, f"Expected 200, got {res_get_empty.status_code}"
        data_empty = res_get_empty.json()
        assert data_empty["total_reviews"] == 0
        assert data_empty["average_rating"] == 0.0
        assert "5" in data_empty["rating_distribution"] or 5 in data_empty["rating_distribution"]
        assert data_empty["reviews"] == []
        print("[PASS] GET reviews returns valid zero-state structure")

        # 3. Test POST review without authentication (must require authentication per PDP specification)
        res_unauth = client.post(
            f"/api/products/{test_product.id}/reviews",
            json={"rating": 4, "title": "Guest Review", "comment": "Great product as a guest shopper", "user_name": "Guest Explorer"}
        )
        assert res_unauth.status_code == 401, f"Expected 401 for unauthenticated review, got {res_unauth.status_code}"
        print("[PASS] POST review strictly requires authentication (returns 401 without auth)")

        # 4. Test POST review with invalid rating (e.g. 6)
        res_invalid = client.post(
            f"/api/products/{test_product.id}/reviews",
            json={"rating": 6, "title": "Out of bounds", "comment": "Invalid rating"},
            headers=auth_headers
        )
        assert res_invalid.status_code == 422, f"Expected 422 for rating 6, got {res_invalid.status_code}"
        print("[PASS] POST review validates rating range (1-5) and returns 422")

        # 5. Test POST valid review
        res_create = client.post(
            f"/api/products/{test_product.id}/reviews",
            json={
                "rating": 5,
                "title": "Astonishing sound stage and bass!",
                "comment": "The clarity on these headphones is truly studio-grade. Very comfortable ear cushions.",
            },
            headers=auth_headers
        )
        assert res_create.status_code == 201, f"Expected 201, got {res_create.status_code}: {res_create.text}"
        review_data = res_create.json()
        assert review_data["rating"] == 5
        assert review_data["title"] == "Astonishing sound stage and bass!"
        assert review_data["user_name"] == "PDP Reviewer"
        review_id = review_data["id"]
        print(f"[PASS] POST review created review ID {review_id} with 201 Created")

        # 6. Test GET reviews after creation (1 buyer 5-star review)
        res_get = client.get(f"/api/products/{test_product.id}/reviews")
        assert res_get.status_code == 200
        data_after = res_get.json()
        assert data_after["total_reviews"] == 1
        assert data_after["average_rating"] == 5.0
        assert data_after["rating_distribution"].get("5", data_after["rating_distribution"].get(5)) == 1
        assert len(data_after["reviews"]) == 1
        print("[PASS] GET reviews aggregates counts, average rating (5.0), and includes review")

        # 7. Test author cannot upvote own review (Anti-gaming guard)
        res_self_vote = client.post(
            f"/api/products/{test_product.id}/reviews/{review_id}/helpful",
            headers=auth_headers
        )
        assert res_self_vote.status_code == 400, "Authors must be prohibited from upvoting their own reviews"

        # Another buyer casts a legitimate helpful vote
        buyer2 = User(
            name="Second Buyer",
            email=f"pdp_buyer2_{uuid.uuid4().hex[:8]}@test.com",
            hashed_password=hash_password("Pass@123"),
            role="BUYER",
        )
        db.add(buyer2)
        db.commit()
        db.refresh(buyer2)
        token2 = create_access_token(buyer2.id)
        auth_headers2 = {"Authorization": f"Bearer {token2}"}

        res_helpful = client.post(
            f"/api/products/{test_product.id}/reviews/{review_id}/helpful",
            headers=auth_headers2
        )
        assert res_helpful.status_code == 200, f"Expected 200, got {res_helpful.status_code}"
        helpful_data = res_helpful.json()
        assert helpful_data["helpful_count"] == 1
        print("[PASS] POST helpful vote increments review helpful_count to 1")

        # 8. Test 404 for non-existent product
        res_404 = client.get("/api/products/99999999/reviews")
        assert res_404.status_code == 404
        print("[PASS] GET reviews on non-existent product returns 404")

        # Cleanup test records
        db.query(ProductReview).filter(ProductReview.product_id == test_product.id).delete()
        db.delete(test_product)
        db.delete(test_buyer)
        db.delete(buyer2)
        db.commit()
        print("[CLEANUP] Successfully cleaned up test review, product, and buyer")

    finally:
        db.close()

if __name__ == "__main__":
    test_pdp_review_endpoints_full_lifecycle()
