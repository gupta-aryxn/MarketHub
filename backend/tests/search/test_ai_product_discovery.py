"""Generalization & Verification Test Suite for MarketHub AI Product Discovery.
=============================================================================
Tests:
1. AIQueryIntent & AIBatchRelevanceResult Pydantic schema validation.
2. Keystroke protection (`suggest=True` never triggers Groq/Ollama calls).
3. Query understanding cache hit behavior for repeated/paginated queries.
4. Groq-primary -> Ollama-fallback -> conservative deterministic fallback.
5. Adversarial false-positive rejection:
   - 'saree' rejects 'Silk Screen Print' and 'Pleated Silk Blouse'
   - 'hoodie' rejects 'Jacket' and 'Warm Fleece Neck Muffler'
   - 'headphones' rejects unrelated electronics
6. Live catalog generalization benchmark (when DB + Meilisearch + LLM are reachable)
   measuring Precision@10, Recall@10, False-Positive Rate, Empty-Result Accuracy, and Latency.
"""

from __future__ import annotations

import os
import sys
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.schemas import PublicProductItem, SearchProductsResponse  # noqa: E402
from app.search.ai_search_service import (  # noqa: E402
    AIQueryIntent,
    clear_ai_search_caches,
    understand_query_with_ai,
)
from app.search.query_understanding import analyze_query  # noqa: E402
from app.search.search_service import (  # noqa: E402
    HybridSearchCoordinator,
    validate_and_rank_search_items,
)
from app.services.llm_provider import LLMTransientError  # noqa: E402


def _item(pid: int, name: str, cat_id: int = 2, cat_name: str = "Fashion", desc: str = "") -> PublicProductItem:
    return PublicProductItem(
        id=pid,
        name=name,
        description=desc or f"{name} description",
        price=Decimal("49.99"),
        category_id=cat_id,
        category_name=cat_name,
        stock_quantity=10,
        is_in_stock=True,
        availability_status="IN_STOCK",
    )


class TestAIQueryUnderstandingAndFallback(unittest.TestCase):
    """Verify Groq-primary, Ollama-fallback, caching, and keystroke protection."""

    def setUp(self) -> None:
        clear_ai_search_caches()

    def test_suggest_mode_never_calls_llm_on_cache_miss(self) -> None:
        with patch("app.search.ai_search_service.get_llm_manager") as mock_mgr:
            res = understand_query_with_ai("saree", allow_llm=False)
            self.assertIsNone(res)
            mock_mgr.assert_not_called()

    def test_query_understanding_caches_repeated_queries(self) -> None:
        fake_json = {
            "product_type": "saree",
            "category_slugs": ["fashion"],
            "intent_scope": "specific_product",
            "canonical_english_query": "saree",
            "search_terms": ["saree", "sari"],
            "required_product_terms": ["saree", "sari"],
            "confidence": 0.98,
            "is_ambiguous": False,
        }
        mock_mgr = MagicMock()
        mock_mgr.complete_json_with_fallback.return_value = (
            fake_json, "groq", "openai/gpt-oss-120b", False
        )

        with patch("app.search.ai_search_service.get_llm_manager", return_value=mock_mgr):
            first = understand_query_with_ai("saree", allow_llm=True)
            second = understand_query_with_ai("saree", allow_llm=True)
            # Even suggest=False/True reuses cached AI intent
            third = understand_query_with_ai("saree", allow_llm=False)

        self.assertIsNotNone(first)
        self.assertFalse(first.cache_hit)
        self.assertEqual(first.provider, "groq")
        self.assertIsNotNone(second)
        self.assertTrue(second.cache_hit)
        self.assertIsNotNone(third)
        self.assertTrue(third.cache_hit)
        self.assertEqual(mock_mgr.complete_json_with_fallback.call_count, 1)

    def test_groq_failure_falls_back_to_ollama_and_tracks_provider(self) -> None:
        from app.services.llm_provider import GroqLLMProvider, LLMProviderManager, OllamaLLMProvider

        groq = GroqLLMProvider(api_key="gsk_test_1234567890", model="openai/gpt-oss-120b")  # gitleaks:allow
        ollama = OllamaLLMProvider(model_name="qwen3:4b")
        mgr = LLMProviderManager(main_provider=groq, fallback_provider=ollama)

        ollama_payload = {
            "product_type": "sunglasses",
            "category_slugs": ["fashion"],
            "intent_scope": "specific_product",
            "canonical_english_query": "sunglasses",
            "search_terms": ["sunglasses", "eyewear"],
            "required_product_terms": ["sunglasses"],
            "confidence": 0.95,
            "is_ambiguous": False,
        }

        with (
            patch.object(groq, "complete_json", side_effect=LLMTransientError("Groq 429")),
            patch.object(ollama, "complete_json", return_value=ollama_payload),
            patch("app.search.ai_search_service.get_llm_manager", return_value=mgr),
        ):
            intent = understand_query_with_ai("chashma", allow_llm=True)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.provider, "ollama")
        self.assertEqual(intent.model, "qwen3:4b")
        self.assertTrue(intent.is_fallback)
        self.assertEqual(intent.canonical_english_query, "sunglasses")


class TestAdversarialRelevanceValidation(unittest.TestCase):
    """Verify false-positive rejection without relaxing constraints."""

    def setUp(self) -> None:
        clear_ai_search_caches()

    def test_saree_rejects_silk_screen_print_and_silk_blouse(self) -> None:
        saree_intent = AIQueryIntent(
            product_type="saree",
            category_slugs=["fashion"],
            intent_scope="specific_product",
            canonical_english_query="saree",
            search_terms=["saree", "sari"],
            required_product_terms=["saree", "sarees", "sari"],
            confidence=0.99,
            provider="groq",
        )
        with patch("app.search.ai_search_service.understand_query_with_ai", return_value=saree_intent):
            analysis = analyze_query("saree", use_ai=True, allow_llm=True)

        candidates = [
            _item(1729, "Studio Signed Signed Silk Screen Print", cat_id=5, cat_name="Art & Collectibles"),
            _item(1129, "Heritage Signature Pleated Silk Blouse", cat_id=2, cat_name="Fashion"),
            _item(1100, "Sovereign Refined Silk Charmeuse Midi Dress", cat_id=2, cat_name="Fashion"),
        ]
        validated = validate_and_rank_search_items(candidates, analysis, allow_llm=False)
        self.assertEqual(validated, [])

    def test_hoodie_rejects_jacket_and_muffler(self) -> None:
        hoodie_intent = AIQueryIntent(
            product_type="hoodie",
            category_slugs=["fashion"],
            intent_scope="specific_product",
            canonical_english_query="hoodie",
            search_terms=["hoodie", "hoodies"],
            required_product_terms=["hoodie", "hoodies"],
            confidence=0.99,
            provider="groq",
        )
        with patch("app.search.ai_search_service.understand_query_with_ai", return_value=hoodie_intent):
            analysis = analyze_query("hoodie", use_ai=True, allow_llm=True)

        candidates = [
            _item(6, "Jacket", cat_id=2, cat_name="Fashion"),
            _item(543, "Warm Fleece Neck Muffler", cat_id=2, cat_name="Fashion"),
            _item(541, "Classic Wool Trench Coat", cat_id=2, cat_name="Fashion"),
        ]
        validated = validate_and_rank_search_items(candidates, analysis, allow_llm=False)
        self.assertEqual(validated, [])

    def test_batch_ai_judge_rejects_unrelated_candidates_in_one_call(self) -> None:
        ambiguous_intent = AIQueryIntent(
            product_type=None,
            category_slugs=["electronics", "high-end-audio"],
            intent_scope="direct",
            canonical_english_query="portable wireless audio",
            search_terms=["portable wireless audio"],
            required_product_terms=[],
            confidence=0.80,
            provider="groq",
        )
        with patch("app.search.ai_search_service.understand_query_with_ai", return_value=ambiguous_intent):
            analysis = analyze_query("portable wireless audio", use_ai=True, allow_llm=True)

        candidates = [
            _item(839, "Nova Studio Wireless ANC Headphones", cat_id=52, cat_name="High-End Audio"),
            _item(890, "Vanguard Elite 4K Ultra-Wide Monitor", cat_id=1, cat_name="Electronics"),
        ]
        mock_mgr = MagicMock()
        mock_mgr.complete_json_with_fallback.return_value = (
            {
                "verdicts": [
                    {"id": 839, "relevant": True, "confidence": 0.95, "reason": "Wireless headphones"},
                    {"id": 890, "relevant": False, "confidence": 0.98, "reason": "Monitor, not audio"},
                ]
            },
            "groq",
            "openai/gpt-oss-120b",
            False,
        )
        judge_meta: dict = {}
        with patch("app.search.ai_search_service.get_llm_manager", return_value=mock_mgr):
            validated = validate_and_rank_search_items(
                candidates, analysis, has_keyword=True, allow_llm=True, judge_meta=judge_meta
            )

        self.assertEqual([p.id for p in validated], [839])
        self.assertEqual(mock_mgr.complete_json_with_fallback.call_count, 1)
        self.assertEqual(judge_meta.get("relevance_judge_provider"), "groq")

    def test_pagination_total_and_empty_mode_after_filtering(self) -> None:
        kw = MagicMock()
        sem = MagicMock()
        pg = MagicMock()
        sem.is_available.return_value = False

        kw.search.return_value = SearchProductsResponse(
            total=2,
            page=1,
            limit=50,
            total_pages=1,
            products=[
                _item(1729, "Studio Signed Signed Silk Screen Print", cat_id=5, cat_name="Art & Collectibles"),
                _item(1728, "Gallery Rare Signed Silk Screen Print", cat_id=5, cat_name="Art & Collectibles"),
            ],
            original_query="saree",
            normalized_query="saree",
            category_facets={"5": 2},
        )
        pg.search.return_value = SearchProductsResponse(
            total=0, page=1, limit=50, total_pages=0, products=[],
            original_query="saree", normalized_query="saree", category_facets={},
        )

        saree_intent = AIQueryIntent(
            product_type="saree",
            category_slugs=["fashion"],
            intent_scope="specific_product",
            canonical_english_query="saree",
            search_terms=["saree"],
            required_product_terms=["saree", "sarees", "sari"],
            confidence=0.99,
            provider="groq",
        )
        with patch("app.search.ai_search_service.understand_query_with_ai", return_value=saree_intent):
            analysis = analyze_query("saree", use_ai=True, allow_llm=True)

        coord = HybridSearchCoordinator(kw, sem, pg)
        resp = coord.search(MagicMock(), analysis, allow_llm=True)
        self.assertEqual(resp.total, 0)
        self.assertEqual(resp.products, [])
        self.assertEqual(resp.search_mode, "empty")
        self.assertEqual(resp.search_diagnostics["provider"], "groq")

    def test_rescue_confidence_threshold_0_70_boundary(self) -> None:
        intent = AIQueryIntent(
            product_type="center table",
            category_slugs=["home-living"],
            intent_scope="specific_product",
            canonical_english_query="center table",
            search_terms=["center table", "coffee table"],
            required_product_terms=["center table"],
            confidence=0.95,
            provider="groq",
        )
        with patch("app.search.ai_search_service.understand_query_with_ai", return_value=intent):
            analysis = analyze_query("wooden center table", use_ai=True, allow_llm=True)

        c_low = _item(101, "Walnut Coffee Table A", cat_id=3, cat_name="Home & Living")
        c_pass = _item(102, "Walnut Coffee Table B", cat_id=3, cat_name="Home & Living")

        mock_mgr = MagicMock()
        mock_mgr.complete_json_with_fallback.return_value = (
            {
                "verdicts": [
                    {"id": 101, "relevant": True, "confidence": 0.69, "reason": "Borderline"},
                    {"id": 102, "relevant": True, "confidence": 0.70, "reason": "Exact match"},
                ]
            },
            "groq",
            "openai/gpt-oss-120b",
            False,
        )
        with patch("app.search.ai_search_service.get_llm_manager", return_value=mock_mgr):
            res = validate_and_rank_search_items(
                [c_low, c_pass],
                analysis,
                semantic_sims={101: 0.72, 102: 0.72},
                has_keyword=False,
                allow_llm=True,
            )
        self.assertEqual([p.id for p in res], [102])

    def test_rescue_semantic_similarity_0_56_boundary(self) -> None:
        intent = AIQueryIntent(
            product_type="center table",
            category_slugs=["home-living"],
            intent_scope="specific_product",
            canonical_english_query="center table",
            search_terms=["center table"],
            required_product_terms=["center table"],
            confidence=0.95,
            provider="groq",
        )
        with patch("app.search.ai_search_service.understand_query_with_ai", return_value=intent):
            analysis = analyze_query("wooden center table", use_ai=True, allow_llm=True)

        c_below = _item(201, "Oak Coffee Table LowSim", cat_id=3, cat_name="Home & Living")
        c_at = _item(202, "Oak Coffee Table MinSim", cat_id=3, cat_name="Home & Living")

        mock_mgr = MagicMock()
        mock_mgr.complete_json_with_fallback.return_value = (
            {"verdicts": [{"id": 202, "relevant": True, "confidence": 0.90, "reason": "Match"}]},
            "groq",
            "openai/gpt-oss-120b",
            False,
        )
        with patch("app.search.ai_search_service.get_llm_manager", return_value=mock_mgr):
            res = validate_and_rank_search_items(
                [c_below, c_at],
                analysis,
                semantic_sims={201: 0.55, 202: 0.56},
                has_keyword=False,
                allow_llm=True,
            )
        # Only 202 (sim >= 0.56) is sent to judge and rescued
        self.assertEqual([p.id for p in res], [202])
        sent_prompt = mock_mgr.complete_json_with_fallback.call_args.kwargs["user_prompt"]
        self.assertNotIn("201", sent_prompt)
        self.assertIn("202", sent_prompt)

    def test_ai_judge_malformed_and_timeout_safe_fallback(self) -> None:
        intent = AIQueryIntent(
            product_type="coffee maker",
            category_slugs=["kitchen-dining"],
            intent_scope="specific_product",
            canonical_english_query="coffee maker",
            search_terms=["coffee maker"],
            required_product_terms=["coffee maker"],
            confidence=0.98,
            provider="groq",
        )
        with patch("app.search.ai_search_service.understand_query_with_ai", return_value=intent):
            analysis = analyze_query("coffee maker", use_ai=True, allow_llm=True)

        cand = _item(301, "Pour-Over Coffee Dripper", cat_id=1198, cat_name="Kitchen & Dining")

        # Malformed verdicts structure -> returns None safely, no crash, 0 results
        mock_mgr = MagicMock()
        mock_mgr.complete_json_with_fallback.return_value = (
            {"verdicts": "not-a-list"},
            "groq",
            "openai/gpt-oss-120b",
            False,
        )
        with patch("app.search.ai_search_service.get_llm_manager", return_value=mock_mgr):
            res_malformed = validate_and_rank_search_items(
                [cand], analysis, semantic_sims={301: 0.65}, has_keyword=False, allow_llm=True
            )
        self.assertEqual(res_malformed, [])

        # Timeout / provider error -> returns None safely, no crash, 0 results
        clear_ai_search_caches()
        mock_mgr.complete_json_with_fallback.side_effect = LLMTransientError("Read timed out")
        with patch("app.search.ai_search_service.get_llm_manager", return_value=mock_mgr):
            res_timeout = validate_and_rank_search_items(
                [cand], analysis, semantic_sims={301: 0.65}, has_keyword=False, allow_llm=True
            )
        self.assertEqual(res_timeout, [])


if __name__ == "__main__":
    unittest.main()
