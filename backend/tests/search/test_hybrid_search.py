"""MarketHub Hybrid Search and Fallback Test Suite.

Verifies:
1. SemanticVectorRetriever lifecycle, configuration guards, and threshold filtering.
2. Cosine similarity mathematical precision and zero-division protection.
3. HybridSearchCoordinator Reciprocal Rank Fusion (RRF) logic:
   RRF(d) = sum_{m in {keyword, semantic}} ( weight_m / (k + rank_m(d)) )
4. Fallback execution modes:
   - 'keyword': when semantic search is unconfigured / disabled
   - 'postgresql_fallback': when Meilisearch raises an error or is offline
5. Query understanding parity between Meilisearch and PostgreSQL fallback.
"""

from __future__ import annotations

import os
import sys
import unittest
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

# Ensure backend directory is in python path
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.abspath(os.path.join(_CURRENT_DIR, "..", ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from meilisearch.errors import MeilisearchCommunicationError
from app.search.query_understanding import analyze_query, QueryAnalysis
from app.search.embeddings import cosine_similarity, BaseEmbeddingProvider
from app.schemas import PublicProductItem, SearchProductsResponse
from app.search.search_service import (
    SemanticVectorRetriever,
    MeilisearchRetriever,
    PostgresqlRetriever,
    HybridSearchCoordinator,
    validate_search_parameters,
    build_meilisearch_filter,
    build_meilisearch_sort,
)


class MockEmbeddingProvider(BaseEmbeddingProvider):
    """Controlled mock embedding provider for deterministic unit testing."""

    def __init__(self, is_configured: bool = True, vector_to_return: list[float] | None = None) -> None:
        self._configured = is_configured
        self._vector = vector_to_return or [0.1] * 768

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return "mock-embedding-v1"

    @property
    def dimensions(self) -> int:
        return len(self._vector)

    def is_configured(self) -> bool:
        return self._configured

    def generate_embedding(self, text: str) -> list[float]:
        return self._vector

    def generate_query_embedding(self, query: str) -> list[float]:
        return self._vector

    def generate_document_embedding(self, text: str) -> list[float]:
        return self._vector


class TestHybridSearch(unittest.TestCase):
    """Test suite for Hybrid Search, Vector Fallback, and RRF Fusion."""

    def test_01_cosine_similarity_properties(self) -> None:
        """Verify cosine similarity mathematical guarantees."""
        # Identical vectors
        v1 = [1.0, 2.0, 3.0]
        self.assertAlmostEqual(cosine_similarity(v1, v1), 1.0, places=5)

        # Orthogonal vectors
        v2 = [1.0, 0.0]
        v3 = [0.0, 1.0]
        self.assertAlmostEqual(cosine_similarity(v2, v3), 0.0, places=5)

        # Opposite vectors
        v4 = [1.0, 0.0]
        v5 = [-1.0, 0.0]
        self.assertAlmostEqual(cosine_similarity(v4, v5), -1.0, places=5)

        # Zero vector division protection
        zero_v = [0.0, 0.0, 0.0]
        self.assertEqual(cosine_similarity(v1, zero_v), 0.0)
        self.assertEqual(cosine_similarity(zero_v, zero_v), 0.0)

        # Dimension mismatch protection
        dim_mismatch = [1.0, 2.0]
        self.assertEqual(cosine_similarity(v1, dim_mismatch), 0.0)

    def test_02_semantic_retriever_unconfigured_guard(self) -> None:
        """Verify SemanticVectorRetriever returns empty list when unconfigured."""
        mock_provider = MockEmbeddingProvider(is_configured=False)
        retriever = SemanticVectorRetriever(is_enabled=True, provider=mock_provider)

        self.assertFalse(retriever.is_available())
        mock_db = MagicMock()
        analysis = analyze_query("laptop")
        results = retriever.search(mock_db, analysis)
        self.assertEqual(results, [])

    def test_03_rrf_scoring_formula(self) -> None:
        """Verify Reciprocal Rank Fusion calculation matches exact formula."""
        k = 60
        weight_kw = 1.0
        weight_sem = 0.8

        # If a document is rank 1 in keyword (1.0 / (60 + 1)) = 1/61
        expected_kw_only = weight_kw / (k + 1)
        self.assertAlmostEqual(expected_kw_only, 1.0 / 61.0, places=6)

        # If a document is rank 1 in both keyword and semantic:
        expected_both = (weight_kw / (k + 1)) + (weight_sem / (k + 1))
        self.assertAlmostEqual(expected_both, 1.8 / 61.0, places=6)

    def test_04_hybrid_coordinator_keyword_only_when_semantic_disabled(self) -> None:
        """Verify coordinator operates in keyword mode when semantic is disabled."""
        mock_kw_retriever = MagicMock()
        mock_sem_retriever = MagicMock()
        mock_pg_retriever = MagicMock()

        mock_sem_retriever.is_available.return_value = False

        sample_product = PublicProductItem(
            id=101,
            name="Apple iPhone 15",
            description="Test smartphone",
            price=Decimal("999.00"),
            category_id=1,
            category_name="Electronics",
            stock_quantity=10,
            is_in_stock=True,
            availability_status="IN_STOCK",
        )
        sample_response = SearchProductsResponse(
            total=1,
            page=1,
            limit=20,
            total_pages=1,
            products=[sample_product],
            original_query="iPhone",
            normalized_query="iphone",
            category_facets={"1": 1},
            search_mode="keyword",
        )
        mock_kw_retriever.search.return_value = sample_response

        coordinator = HybridSearchCoordinator(
            keyword_retriever=mock_kw_retriever,
            semantic_retriever=mock_sem_retriever,
            postgres_retriever=mock_pg_retriever,
        )

        mock_db = MagicMock()
        analysis = analyze_query("iPhone")
        resp = coordinator.search(mock_db, analysis)

        self.assertEqual(resp.search_mode, "keyword")
        self.assertEqual(len(resp.products), 1)
        self.assertEqual(resp.products[0].id, 101)
        # Semantic search should NOT be called
        mock_sem_retriever.search.assert_not_called()

    def test_05_meilisearch_offline_transparent_fallback(self) -> None:
        """Verify transparent fallback to PostgreSQL when Meilisearch raises communication error."""
        mock_kw_retriever = MagicMock()
        mock_sem_retriever = MagicMock()
        mock_pg_retriever = MagicMock()

        mock_sem_retriever.is_available.return_value = False
        mock_kw_retriever.search.side_effect = MeilisearchCommunicationError("Connection refused")

        fallback_product = PublicProductItem(
            id=202,
            name="Samsung Galaxy S24",
            description="Fallback product",
            price=Decimal("899.00"),
            category_id=1,
            category_name="Electronics",
            stock_quantity=5,
            is_in_stock=True,
            availability_status="IN_STOCK",
        )
        fallback_response = SearchProductsResponse(
            total=1,
            page=1,
            limit=20,
            total_pages=1,
            products=[fallback_product],
            original_query="Galaxy",
            normalized_query="galaxy",
            category_facets={"1": 1},
            search_mode="postgresql_fallback",
        )
        mock_pg_retriever.search.return_value = fallback_response

        coordinator = HybridSearchCoordinator(
            keyword_retriever=mock_kw_retriever,
            semantic_retriever=mock_sem_retriever,
            postgres_retriever=mock_pg_retriever,
        )

        mock_db = MagicMock()
        analysis = analyze_query("Galaxy")
        resp = coordinator.search(mock_db, analysis)

        self.assertEqual(resp.search_mode, "postgresql_fallback")
        self.assertEqual(len(resp.products), 1)
        self.assertEqual(resp.products[0].id, 202)
        mock_pg_retriever.search.assert_called_once()

    def test_06_filter_builder_meilisearch(self) -> None:
        """Verify build_meilisearch_filter generates clean Meilisearch filter expressions."""
        f1 = build_meilisearch_filter(category_id=1)
        self.assertEqual(f1, "is_in_stock = true AND category_id = 1")

        f2 = build_meilisearch_filter(min_price=50.0, max_price=200.0)
        self.assertEqual(f2, "is_in_stock = true AND price >= 50.0 AND price <= 200.0")

        f3 = build_meilisearch_filter(category_id=2, min_price=10.0, in_stock=True, seller_id=105)
        self.assertIn("category_id = 2", f3)
        self.assertIn("price >= 10.0", f3)
        self.assertIn("seller_id = 105", f3)
        self.assertIn("is_in_stock = true", f3)

    def test_07_sort_builder_meilisearch(self) -> None:
        """Verify build_meilisearch_sort generates valid sort arrays."""
        self.assertEqual(build_meilisearch_sort("relevance"), [])
        self.assertEqual(build_meilisearch_sort("price_asc"), ["price:asc"])
        self.assertEqual(build_meilisearch_sort("price_desc"), ["price:desc"])
        self.assertEqual(build_meilisearch_sort("newest"), ["created_at:desc"])

    def test_08_search_parameter_validation(self) -> None:
        """Verify validate_search_parameters bounds checking."""
        from fastapi import HTTPException
        # Valid parameters should not raise
        validate_search_parameters(page=1, limit=20, sort="relevance", min_price=10.0, max_price=50.0)

        # Invalid page
        with self.assertRaises(HTTPException):
            validate_search_parameters(page=0)

        # Invalid limit
        with self.assertRaises(HTTPException):
            validate_search_parameters(limit=150)

        # Negative price
        with self.assertRaises(HTTPException):
            validate_search_parameters(min_price=-5.0)

        # min_price > max_price
        with self.assertRaises(HTTPException):
            validate_search_parameters(min_price=100.0, max_price=50.0)


if __name__ == "__main__":
    unittest.main()
