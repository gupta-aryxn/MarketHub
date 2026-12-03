"""Deterministic acceptance & regression tests for Hybrid Search Relevance Fixes."""

import os
import sys
import unittest
from decimal import Decimal
from unittest.mock import MagicMock

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.search.query_understanding import analyze_query
from app.schemas import PublicProductItem, SearchProductsResponse
from app.search.search_service import (
    HybridSearchCoordinator,
    MeilisearchRetriever,
    PostgresqlRetriever,
    SemanticVectorRetriever,
)


def _make_item(pid: int, name: str, cat_id: int = 2, cat_name: str = "Fashion") -> PublicProductItem:
    return PublicProductItem(
        id=pid,
        name=name,
        description=f"{name} description",
        price=Decimal("49.99"),
        category_id=cat_id,
        category_name=cat_name,
        stock_quantity=10,
        is_in_stock=True,
        availability_status="IN_STOCK",
    )


class TestQueryUnderstandingHinglishAndNLP(unittest.TestCase):
    """Phase 2: Hinglish normalization and natural-language winter clothing intents."""

    def test_hinglish_winter_queries(self) -> None:
        for q in ("thand k liye kapde", "sardi ke kapde"):
            a = analyze_query(q)
            self.assertEqual(a.raw_query, q)
            self.assertEqual(a.normalized_query, "winter clothes")
            self.assertEqual(a.search_strategy, "thematic_intent")
            self.assertEqual(a.inferred_category_id, 2)
            self.assertIn("jacket", a.expanded_search_terms)

    def test_garam_jacket(self) -> None:
        a = analyze_query("garam jacket")
        self.assertEqual(a.raw_query, "garam jacket")
        self.assertEqual(a.normalized_query, "warm jacket")
        self.assertEqual(a.search_strategy, "direct")
        self.assertEqual(a.intent_scope, "specific_product")
        self.assertIn("jacket", a.required_product_terms)

    def test_english_natural_winter_queries(self) -> None:
        for q in ("warm jackets", "hoodie for winter"):
            a = analyze_query(q)
            self.assertEqual(a.search_strategy, "direct")
            self.assertEqual(a.intent_scope, "specific_product")

        broad = analyze_query("winter clothes")
        self.assertEqual(broad.search_strategy, "thematic_intent")
        self.assertEqual(broad.intent_scope, "broad_thematic")
        self.assertEqual(broad.inferred_category_id, 2)

    def test_non_fashion_and_gibberish_untouched(self) -> None:
        for q in ("cutting board", "linen curtains", "wireless headphones", "notanactualproductxyz"):
            a = analyze_query(q)
            self.assertNotEqual(a.inferred_category_id, 2)
            self.assertEqual(a.normalized_query, q)


class TestHybridSearchModesAndFallback(unittest.TestCase):
    """Phase 3-5: RRF mode labeling, empty-keyword guard, and stop-word fallback."""

    def test_zero_keyword_with_semantic_is_semantic_not_hybrid(self) -> None:
        kw = MagicMock()
        sem = MagicMock()
        pg = MagicMock()
        sem.is_available.return_value = True

        kw.search.return_value = SearchProductsResponse(
            total=0, page=1, limit=20, total_pages=0, products=[],
            original_query="cozy", normalized_query="cozy", category_facets={},
        )
        sem.search.return_value = [(_make_item(10, "Wool Scarf"), 0.72)]

        coord = HybridSearchCoordinator(kw, sem, pg)
        resp = coord.search(MagicMock(), analyze_query("cozy"))
        self.assertEqual(resp.search_mode, "semantic")
        self.assertEqual(resp.total, 1)

    def test_zero_keyword_and_zero_semantic_and_zero_pg_is_empty(self) -> None:
        kw = MagicMock()
        sem = MagicMock()
        pg = MagicMock()
        sem.is_available.return_value = True

        kw.search.return_value = SearchProductsResponse(
            total=0, page=1, limit=20, total_pages=0, products=[],
            original_query="notanactualproductxyz", normalized_query="notanactualproductxyz", category_facets={},
        )
        sem.search.return_value = []
        pg.search.return_value = SearchProductsResponse(
            total=0, page=1, limit=20, total_pages=0, products=[],
            original_query="notanactualproductxyz", normalized_query="notanactualproductxyz", category_facets={},
        )

        coord = HybridSearchCoordinator(kw, sem, pg)
        resp = coord.search(MagicMock(), analyze_query("notanactualproductxyz"))
        self.assertEqual(resp.search_mode, "empty")
        self.assertEqual(resp.total, 0)

    def test_both_keyword_and_semantic_is_hybrid(self) -> None:
        kw = MagicMock()
        sem = MagicMock()
        pg = MagicMock()
        sem.is_available.return_value = True

        item = _make_item(541, "Classic Wool Trench Coat")
        kw.search.return_value = SearchProductsResponse(
            total=1, page=1, limit=20, total_pages=1, products=[item],
            original_query="winter clothes", normalized_query="winter clothes", category_facets={"2": 1},
        )
        sem.search.return_value = [(item, 0.64)]

        coord = HybridSearchCoordinator(kw, sem, pg)
        resp = coord.search(MagicMock(), analyze_query("winter clothes"))
        self.assertEqual(resp.search_mode, "hybrid")
        self.assertEqual(resp.total, 1)

    def test_meilisearch_stopword_controlled_fallback(self) -> None:
        mock_index = MagicMock()
        # First call ("jacket for travel") -> 0 hits; Second call ("jacket travel") -> 1 hit
        mock_index.search.side_effect = [
            {"hits": [], "totalHits": 0, "totalPages": 0, "facetDistribution": {}},
            {
                "hits": [{
                    "id": 99, "name": "Travel Jacket", "price": 89.0,
                    "category_id": 2, "category_name": "Fashion",
                    "stock_quantity": 5, "is_in_stock": True,
                }],
                "totalHits": 1, "totalPages": 1, "facetDistribution": {"category_id": {"2": 1}},
            },
        ]
        from unittest.mock import patch
        with patch("app.search.search_service.get_products_index", return_value=mock_index):
            ret = MeilisearchRetriever()
            resp = ret.search(MagicMock(), analyze_query("jacket for travel"), limit=10)
        self.assertEqual(resp.total, 1)
        self.assertEqual(resp.products[0].name, "Travel Jacket")
        self.assertEqual(mock_index.search.call_count, 2)


class TestStrictProductIntentAndAttributes(unittest.TestCase):
    """Strict product-intent and attribute validation prevents unrelated catalog fill."""

    @staticmethod
    def _coord_with_candidates(candidates: list[PublicProductItem], query: str) -> SearchProductsResponse:
        kw = MagicMock()
        sem = MagicMock()
        pg = MagicMock()
        sem.is_available.return_value = True
        kw.search.return_value = SearchProductsResponse(
            total=len(candidates),
            page=1,
            limit=50,
            total_pages=1 if candidates else 0,
            products=candidates,
            original_query=query,
            normalized_query=query,
            category_facets={},
        )
        sem.search.return_value = [(item, 0.72) for item in candidates]
        coord = HybridSearchCoordinator(kw, sem, pg)
        return coord.search(MagicMock(), analyze_query(query))

    def test_hoodie_rejects_jackets_and_sweaters(self) -> None:
        candidates = [
            _make_item(1, "Classic Wool Trench Coat"),
            _make_item(2, "Atelier Essential Merino Turtleneck Sweater"),
            _make_item(3, "Waterproof Hooded Rain Jacket"),
        ]
        for q in ("hoodie", "hoodie for winter"):
            resp = self._coord_with_candidates(candidates, q)
            self.assertEqual(resp.total, 0)
            self.assertEqual(resp.search_mode, "empty")
            self.assertEqual(resp.products, [])

    def test_red_shoes_rejects_unmatched_color_and_shoe_bench(self) -> None:
        candidates = [
            PublicProductItem(
                id=544,
                name="Breathable Mesh Running Sneakers",
                description="Lightweight black mesh sneakers",
                price=Decimal("79.99"),
                category_id=2,
                category_name="Fashion",
                stock_quantity=10,
                is_in_stock=True,
                availability_status="IN_STOCK",
            ),
            PublicProductItem(
                id=1353,
                name="Oak Wood Storage Bench",
                description="Entryway bench with shoe storage rack",
                price=Decimal("149.99"),
                category_id=3,
                category_name="Home & Living",
                stock_quantity=5,
                is_in_stock=True,
                availability_status="IN_STOCK",
            ),
        ]
        resp = self._coord_with_candidates(candidates, "red shoes")
        self.assertEqual(resp.total, 0)
        self.assertEqual(resp.search_mode, "empty")

    def test_gaming_mouse_rejects_office_mouse(self) -> None:
        candidates = [
            PublicProductItem(
                id=878,
                name="Ergonomic Wireless Mouse",
                description="Silent productivity mouse for office work",
                price=Decimal("39.99"),
                category_id=1,
                category_name="Electronics",
                stock_quantity=10,
                is_in_stock=True,
                availability_status="IN_STOCK",
            ),
        ]
        resp = self._coord_with_candidates(candidates, "gaming mouse")
        self.assertEqual(resp.total, 0)
        self.assertEqual(resp.search_mode, "empty")

    def test_wireless_headphones_excludes_earbuds_and_wired(self) -> None:
        candidates = [
            _make_item(838, "Apex Prime Wireless ANC Headphones", cat_id=4, cat_name="High-End Audio"),
            _make_item(848, "True Wireless Earbuds", cat_id=1, cat_name="Electronics"),
            _make_item(900, "Wired Studio Headphones", cat_id=4, cat_name="High-End Audio"),
        ]
        resp = self._coord_with_candidates(candidates, "wireless headphones")
        self.assertEqual(resp.total, 1)
        self.assertEqual(resp.products[0].id, 838)

    def test_iphone_model_number_strict_match(self) -> None:
        candidates = [
            _make_item(46, "Iphone 16 Pro", cat_id=1, cat_name="Electronics"),
            _make_item(47, "Iphone 17 Pro", cat_id=1, cat_name="Electronics"),
        ]
        resp_17 = self._coord_with_candidates(candidates, "iPhone 17")
        self.assertEqual(resp_17.total, 1)
        self.assertEqual(resp_17.products[0].id, 47)

        resp_99 = self._coord_with_candidates(candidates, "iPhone 99 Ultra Max")
        self.assertEqual(resp_99.total, 0)
        self.assertEqual(resp_99.search_mode, "empty")

    def test_sorting_options_and_safe_fallbacks(self) -> None:
        from datetime import datetime, timezone
        c1 = PublicProductItem(
            id=1,
            name="Budget Field Jacket",
            description="Jacket",
            price=Decimal("100.00"),
            category_id=2,
            category_name="Fashion",
            stock_quantity=5,
            is_in_stock=True,
            availability_status="IN_STOCK",
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        c2 = PublicProductItem(
            id=2,
            name="Luxury Field Jacket",
            description="Jacket",
            price=Decimal("500.00"),
            category_id=2,
            category_name="Fashion",
            stock_quantity=5,
            is_in_stock=True,
            availability_status="IN_STOCK",
            created_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        )
        c3 = PublicProductItem(
            id=3,
            name="Midrange Field Jacket",
            description="Jacket",
            price=Decimal("250.00"),
            category_id=2,
            category_name="Fashion",
            stock_quantity=5,
            is_in_stock=True,
            availability_status="IN_STOCK",
            created_at=None,
        )

        kw = MagicMock()
        sem = MagicMock()
        pg = MagicMock()
        sem.is_available.return_value = True
        kw.search.return_value = SearchProductsResponse(
            total=3, page=1, limit=200, total_pages=1, products=[c2, c3, c1],
            original_query="jacket", normalized_query="jacket", category_facets={"2": 3},
        )
        sem.search.return_value = [(c3, 0.9), (c1, 0.8), (c2, 0.7)]
        coord = HybridSearchCoordinator(kw, sem, pg)
        analysis = analyze_query("jacket")

        asc_resp = coord.search(MagicMock(), analysis, sort="price_asc")
        self.assertEqual([p.id for p in asc_resp.products], [1, 3, 2])

        desc_resp = coord.search(MagicMock(), analysis, sort="price_desc")
        self.assertEqual([p.id for p in desc_resp.products], [2, 3, 1])

        newest_resp = coord.search(MagicMock(), analysis, sort="newest")
        self.assertEqual([p.id for p in newest_resp.products], [2, 1, 3])


if __name__ == "__main__":
    unittest.main()
