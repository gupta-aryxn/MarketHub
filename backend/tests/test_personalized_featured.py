"""Tests for Personalized Featured Products (Guest vs Authenticated Buyer)."""

from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services.personalized_homepage_service import get_personalized_featured_products  # noqa: E402


def _make_prod(pid: int, cat_id: int, seller_id: int = 1, name: str | None = None):
    return SimpleNamespace(
        id=pid,
        name=name or f"Product {pid}",
        category_id=cat_id,
        seller_id=seller_id,
        stock_quantity=10,
        is_active=True,
        variants=[],
        category=SimpleNamespace(id=cat_id, name=f"Cat {cat_id}"),
        price=99.0,
        image_url=None,
        description="",
        specifications={},
        is_cod_eligible=True,
        is_returnable=True,
        return_window_days=7,
        warranty_duration=None,
        warranty_details=None,
    )


class TestPersonalizedFeaturedProducts(unittest.TestCase):
    """Verify guest fallback, invalid-token behavior, cart exclusion, repeat-purchase eligibility, and quality preservation."""

    def test_guest_user_returns_global_featured(self) -> None:
        global_prods = [_make_prod(1, 1), _make_prod(2, 2)]
        with patch("app.services.personalized_homepage_service.get_cached_ranking_products", return_value=global_prods):
            res = get_personalized_featured_products(MagicMock(), user_id=None, limit=8)
        self.assertEqual([p.id for p in res], [1, 2])

    def test_cold_start_authenticated_user_falls_back_to_global(self) -> None:
        global_prods = [_make_prod(1, 1), _make_prod(2, 2)]
        with (
            patch("app.services.personalized_homepage_service.get_cached_ranking_products", return_value=global_prods),
            patch("app.services.personalized_homepage_service._collect_user_signals", return_value=({}, set())),
        ):
            res = get_personalized_featured_products(MagicMock(), user_id=42, limit=8)
        self.assertEqual([p.id for p in res], [1, 2])

    def test_excludes_cart_items_but_keeps_past_purchases_and_preserves_quality(self) -> None:
        # Product 10 is in active cart (must be excluded).
        # Product 20 is a past purchase in preferred category 52 (must NOT be excluded).
        # Product 30 is high-quality in preferred category 52.
        # Product 40 is in non-preferred category 3.
        p10 = _make_prod(10, cat_id=52, seller_id=101, name="In-Cart Headphones")
        p20 = _make_prod(20, cat_id=52, seller_id=102, name="Repeat-Purchase Earbuds")
        p30 = _make_prod(30, cat_id=52, seller_id=103, name="High-Quality Studio Headphones")
        p40 = _make_prod(40, cat_id=3, seller_id=104, name="Lamp")
        global_prods = [p40, p10, p30, p20]

        mock_db = MagicMock()
        # Latest version query -> 1
        mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = 1
        # Quality scores from HomepageRankingsCache: p30 & p40 have top quality (1.0), p20 has 0.9
        mock_db.query.return_value.filter.return_value.all.side_effect = [
            [(30, 1.0), (40, 1.0), (20, 0.9), (10, 0.9)],  # cache_rows
            [],  # category candidates (already in global_prods)
            [(20, [1.0, 0.0]), (30, [0.95, 0.05]), (40, [0.0, 1.0])],  # ProductEmbedding rows
        ]

        with (
            patch("app.services.personalized_homepage_service.get_cached_ranking_products", return_value=global_prods),
            patch("app.services.personalized_homepage_service._collect_user_signals", return_value=({10: 2.0, 20: 3.0}, {10})),
            patch("app.services.personalized_homepage_service._build_user_preference_profile", return_value=([1.0, 0.0], {52: 1.0})),
        ):
            res = get_personalized_featured_products(mock_db, user_id=7, limit=4)

        result_ids = [p.id for p in res]
        # Cart item 10 must be excluded
        self.assertNotIn(10, result_ids)
        # Past purchase 20 must remain eligible
        self.assertIn(20, result_ids)
        # Preferred category 52 items (20, 30) rank above non-preferred category 3 item (40)
        self.assertLess(result_ids.index(30), result_ids.index(40))
        self.assertLess(result_ids.index(20), result_ids.index(40))

    def test_homepage_endpoint_invalid_token_falls_back_to_guest_200(self) -> None:
        client = TestClient(app)
        with patch("app.api.routes.homepage.get_automatic_homepage_sections", return_value=[]) as mock_sections:
            resp = client.get(
                "/api/homepage",
                headers={"Authorization": "Bearer invalid.expired.jwt.token"},
            )
        self.assertEqual(resp.status_code, 200)
        mock_sections.assert_called_once()
        self.assertIsNone(mock_sections.call_args.kwargs.get("current_user_id"))

    def test_featured_section_sets_personalized_subtitle_only_when_personalized(self) -> None:
        from app.services.homepage_service import get_automatic_homepage_sections

        prod = _make_prod(1, cat_id=10, seller_id=5, name="Artisan Mug")
        prod.slug = "artisan-mug"
        prod.original_price = None
        prod.category_name = "Home"
        prod.created_at = None

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.all.return_value = []

        mock_prod_payload = {
            "id": 1,
            "name": "Artisan Mug",
            "price": 499.0,
            "category_id": 10,
            "stock_quantity": 5,
            "is_in_stock": True,
        }

        with (
            patch("app.services.homepage_service._get_cached_homepage_metadata", return_value=({}, {})),
            patch("app.services.homepage_service.AUTOMATIC_HOMEPAGE_SECTIONS_SPEC", [
                {
                    "section_key": "featured",
                    "title": "Featured Products",
                    "subtitle": "Handpicked selections curated by our styling editors",
                    "display_order": 1,
                    "max_items": 8,
                }
            ]),
            patch(
                "app.services.personalized_homepage_service.get_personalized_featured_products_with_meta",
                return_value=([prod], True),
            ),
            patch("app.services.homepage_service.serialize_public_product_model", return_value=mock_prod_payload),
        ):
            personalized_sections = get_automatic_homepage_sections(mock_db, current_user_id=7)

        self.assertEqual(len(personalized_sections), 1)
        self.assertIn("Personalized for your taste", personalized_sections[0].subtitle)

        with (
            patch("app.services.homepage_service._get_cached_homepage_metadata", return_value=({}, {})),
            patch("app.services.homepage_service.AUTOMATIC_HOMEPAGE_SECTIONS_SPEC", [
                {
                    "section_key": "featured",
                    "title": "Featured Products",
                    "subtitle": "Handpicked selections curated by our styling editors",
                    "display_order": 1,
                    "max_items": 8,
                }
            ]),
            patch(
                "app.services.personalized_homepage_service.get_personalized_featured_products_with_meta",
                return_value=([prod], False),
            ),
            patch("app.services.homepage_service.serialize_public_product_model", return_value=mock_prod_payload),
        ):
            global_sections = get_automatic_homepage_sections(mock_db, current_user_id=None)

        self.assertEqual(
            global_sections[0].subtitle,
            "Handpicked selections curated by our styling editors",
        )

    def test_picked_for_you_endpoint_uses_recent_ids_and_excludes_current(self) -> None:
        from app.services.personalized_homepage_service import get_picked_for_you_products

        # Cold-start guest with no recent_ids returns empty
        prods, source, is_sem = get_picked_for_you_products(MagicMock(), user_id=None, recent_product_ids=[], exclude_product_id=6)
        self.assertEqual(prods, [])
        self.assertEqual(source, "none")
        self.assertFalse(is_sem)

        # Endpoint delegates properly with recent_ids & exclude_id
        client = TestClient(app)
        p9 = _make_prod(9, cat_id=52, seller_id=101, name="Wool Scarf")
        with (
            patch(
                "app.services.personalized_homepage_service.get_picked_for_you_products",
                return_value=([p9], "recent_views", True),
            ),
            patch("app.services.homepage_service._get_cached_homepage_metadata", return_value=({}, {})),
            patch("app.api.routes.products.serialize_public_product_model", return_value={"id": 9, "name": "Wool Scarf"}),
        ):
            resp = client.get("/api/products/recommendations/picked-for-you?recent_ids=6,2&exclude_id=6&limit=8")

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["source"], "recent_views")
        self.assertTrue(body["is_semantic"])
        self.assertEqual([x["id"] for x in body["items"]], [9])

    def test_auto_embedding_refresh_worker_routes_approved_vs_ineligible(self) -> None:
        from app.services.embedding_service import _run_embedding_refresh_worker

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
            id=55, is_active=True, moderation_status="APPROVED"
        )
        with (
            patch("app.db.session.SessionLocal", return_value=mock_db),
            patch("app.services.embedding_service.generate_product_embedding") as mock_gen,
            patch("app.services.embedding_service.purge_product_embedding") as mock_purge,
        ):
            _run_embedding_refresh_worker(55)
        mock_gen.assert_called_once_with(mock_db, 55)
        mock_purge.assert_not_called()
        mock_db.close.assert_called_once()

        mock_db2 = MagicMock()
        mock_db2.query.return_value.filter.return_value.first.return_value = SimpleNamespace(
            id=56, is_active=False, moderation_status="APPROVED"
        )
        with (
            patch("app.db.session.SessionLocal", return_value=mock_db2),
            patch("app.services.embedding_service.generate_product_embedding") as mock_gen2,
            patch("app.services.embedding_service.purge_product_embedding") as mock_purge2,
        ):
            _run_embedding_refresh_worker(56)
        mock_gen2.assert_not_called()
        mock_purge2.assert_called_once_with(mock_db2, 56)
        mock_db2.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
