"""MarketHub Search Compatibility Test Suite.

Verifies:
1. Meilisearch client initialization and singleton lifecycle.
2. TypoTolerance Pydantic model vs dictionary normalization (verifying the fix for the known bug).
3. Index settings schema validation: searchable, filterable, sortable attributes, ranking rules.
4. Primary key enforcement ('id').
5. Idempotent configuration execution without settings drift.
6. Keyword search execution and response schema validation.
"""

from __future__ import annotations

import os
import sys
import unittest
from typing import Any

# Ensure backend directory is in python path
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.abspath(os.path.join(_CURRENT_DIR, "..", ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from meilisearch.errors import MeilisearchApiError
from app.search.meilisearch_client import (
    get_meilisearch_client,
    reset_meilisearch_client,
    check_meilisearch_health,
    configure_products_index,
    _normalize_typo_tolerance,
    _normalize_synonyms,
    SEARCHABLE_ATTRIBUTES,
    FILTERABLE_ATTRIBUTES,
    SORTABLE_ATTRIBUTES,
    RANKING_RULES,
    TYPO_TOLERANCE_SETTINGS,
    PRODUCT_SYNONYMS,
    EXPECTED_PRIMARY_KEY,
)
from tests.search.fixtures import setup_test_index, teardown_test_index, TEST_INDEX_UID, TEST_PRODUCTS


class TestMeilisearchCompatibility(unittest.TestCase):
    """Meilisearch SDK and Client Compatibility Tests."""

    @classmethod
    def setUpClass(cls) -> None:
        """Initialize the isolated test index once for the test suite."""
        try:
            cls.index = setup_test_index(timeout_ms=15000)
            cls.client = get_meilisearch_client()
        except Exception as exc:
            cls.index = None
            cls.client = None
            cls.setup_error = str(exc)

    @classmethod
    def tearDownClass(cls) -> None:
        """Tear down isolated test index."""
        teardown_test_index(timeout_ms=10000)

    def setUp(self) -> None:
        if getattr(self, "index", None) is None:
            self.skipTest(f"Meilisearch test index setup failed: {getattr(self, 'setup_error', 'unknown')}")

    def test_01_client_singleton(self) -> None:
        """Verify get_meilisearch_client returns the identical singleton instance."""
        c1 = get_meilisearch_client()
        c2 = get_meilisearch_client()
        self.assertIs(c1, c2, "Client should be a singleton instance across calls")

    def test_02_health_check(self) -> None:
        """Verify Meilisearch health check endpoint returns reachable status."""
        health = self.client.health()
        self.assertEqual(health.get("status"), "available", f"Expected available status, got: {health}")

    def test_03_index_primary_key(self) -> None:
        """Verify the test index has the expected primary key 'id'."""
        idx_info = self.client.get_index(TEST_INDEX_UID)
        self.assertEqual(idx_info.primary_key, EXPECTED_PRIMARY_KEY)

    def test_04_typo_tolerance_model_normalization(self) -> None:
        """Verify that _normalize_typo_tolerance cleanly handles both Pydantic models and dictionaries.

        Root-cause regression test for:
        'TypoTolerance' object has no attribute 'get'
        """
        # 1. Plain dictionary input
        dict_input = {
            "enabled": True,
            "minWordSizeForTypos": {"oneTypo": 5, "twoTypos": 9},
            "disableOnAttributes": ["sku"],
        }
        res_dict = _normalize_typo_tolerance(dict_input)
        self.assertTrue(res_dict["enabled"])
        self.assertEqual(res_dict["disableOnAttributes"], ["sku"])
        self.assertEqual(res_dict["minWordSizeForTypos"]["oneTypo"], 5)
        self.assertEqual(res_dict["minWordSizeForTypos"]["twoTypos"], 9)

        # 2. Mock object mimicking Pydantic model returned by Meilisearch SDK 0.43.0
        class MockTypoToleranceModel:
            enabled = True
            disable_on_attributes = ["sku"]
            min_word_size_for_typos = {"oneTypo": 5, "twoTypos": 9}

            def model_dump(self, **kwargs: Any) -> dict[str, Any]:
                return {
                    "enabled": self.enabled,
                    "disableOnAttributes": self.disable_on_attributes,
                    "minWordSizeForTypos": self.min_word_size_for_typos,
                }

        mock_model = MockTypoToleranceModel()
        self.assertFalse(hasattr(mock_model, "get"), "Model should not have a .get() method")
        res_model = _normalize_typo_tolerance(mock_model)
        self.assertTrue(res_model["enabled"])
        self.assertEqual(res_model["disableOnAttributes"], ["sku"])
        self.assertEqual(res_model["minWordSizeForTypos"]["oneTypo"], 5)

        # 3. Live SDK get_typo_tolerance() call
        live_tt = self.index.get_typo_tolerance()
        normalized_live = _normalize_typo_tolerance(live_tt)
        self.assertIsInstance(normalized_live, dict)
        self.assertIn("enabled", normalized_live)
        self.assertIn("sku", normalized_live["disableOnAttributes"])

    def test_05_searchable_attributes_configuration(self) -> None:
        """Verify searchable attributes list matches expected ranking order."""
        searchable = self.index.get_searchable_attributes()
        self.assertEqual(
            searchable,
            SEARCHABLE_ATTRIBUTES,
            f"Searchable attributes mismatch: {searchable} vs {SEARCHABLE_ATTRIBUTES}",
        )

    def test_06_filterable_attributes_configuration(self) -> None:
        """Verify filterable attributes list includes all required marketplace facets."""
        filterable = sorted(self.index.get_filterable_attributes())
        expected = sorted(FILTERABLE_ATTRIBUTES)
        self.assertEqual(
            filterable,
            expected,
            f"Filterable attributes mismatch: {filterable} vs {expected}",
        )

    def test_07_sortable_attributes_configuration(self) -> None:
        """Verify sortable attributes list includes price and created_at."""
        sortable = sorted(self.index.get_sortable_attributes())
        expected = sorted(SORTABLE_ATTRIBUTES)
        self.assertEqual(
            sortable,
            expected,
            f"Sortable attributes mismatch: {sortable} vs {expected}",
        )

    def test_08_ranking_rules_configuration(self) -> None:
        """Verify ranking rules configuration matches MarketHub standard."""
        rules = self.index.get_ranking_rules()
        self.assertEqual(
            rules,
            RANKING_RULES,
            f"Ranking rules mismatch: {rules} vs {RANKING_RULES}",
        )

    def test_09_synonyms_configuration(self) -> None:
        """Verify marketplace synonyms are registered correctly in Meilisearch."""
        synonyms = self.index.get_synonyms()
        norm_actual = _normalize_synonyms(synonyms)
        norm_expected = _normalize_synonyms(PRODUCT_SYNONYMS)
        for key in ["mobile", "phone", "laptop", "shoes", "clothes"]:
            if key in norm_expected:
                self.assertIn(key, norm_actual, f"Synonym key '{key}' missing from Meilisearch index")

    def test_10_configuration_idempotency(self) -> None:
        """Verify running configure_products_index twice executes cleanly without drift."""
        result_first = configure_products_index(index_uid=TEST_INDEX_UID, wait=True)
        result_second = configure_products_index(index_uid=TEST_INDEX_UID, wait=True)
        self.assertIsInstance(result_first, dict)
        self.assertIsInstance(result_second, dict)
        self.assertEqual(result_second.get("status"), "success")
        self.assertEqual(len(result_second.get("tasks_executed", [])), 0, "No tasks should execute on synchronized index")

    def test_11_basic_search_execution(self) -> None:
        """Verify simple keyword query returns matching product."""
        res = self.index.search("iPhone", {"limit": 5, "matchingStrategy": "all"})
        self.assertGreater(len(res["hits"]), 0)
        self.assertEqual(res["hits"][0]["id"], 9001)

    def test_12_sku_exact_search_no_typo(self) -> None:
        """Verify SKU search works exactly and rejects mistyped SKU."""
        res_exact = self.index.search('"SKU-IPHONE-15PM-9001"', {"limit": 5, "matchingStrategy": "all"})
        self.assertGreater(len(res_exact["hits"]), 0)
        self.assertEqual(res_exact["hits"][0]["id"], 9001)

        # SKU with typo should NOT match because typo is disabled on sku attribute
        res_typo = self.index.search('"SKU-IPHONE-99PM-9001"', {"limit": 5, "matchingStrategy": "all"})
        matched_ids = [h["id"] for h in res_typo["hits"]]
        self.assertNotIn(9001, matched_ids)


if __name__ == "__main__":
    unittest.main()
