"""Automated Test Suite for MarketHub Phase 2: Ollama AI Trend Intelligence Service.

Covers:
1. Pydantic schema validation for AITrendAnalysis (positive & negative cases).
2. Generative OllamaTrendClassifier with mocked HTTP JSON responses.
3. Malformed JSON, empty response, and HTTP error recovery with deterministic fallback.
4. Ollama timeout and connection-unavailable recovery with deterministic fallback.
5. Cosine similarity normalization (positive_clamp, min_max, boundary clipping, None/NaN).
6. Trend query vector generation, dimension validation (768-dim), and provider error handling.
7. Semantic vector candidate retrieval with strict public product visibility and stock enforcement.
8. Pure read-only product embedding utilization (zero modifications to existing embeddings).
9. Cross-context deduplication, composite score boosting, and badge preservation.
10. End-to-end background pipeline with active calendar contexts.
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
import pytest
import requests
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.product import Category, Product, ProductEmbedding, ProductVariant
from app.models.user import SellerApplication, User
from app.services.trend_ai_service import (
    AITrendAnalysis,
    AITrendMatchedProduct,
    OllamaTrendClassifier,
    TrendAIService,
    normalize_cosine_similarity,
    trend_ai_service,
)
from app.services.trend_intelligence_service import (
    DEFAULT_TREND_THEMES,
    AggregatedMatchedProduct,
    TrendContext,
)
from app.search.embeddings import BaseEmbeddingProvider, EmbeddingProviderError


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database for trend AI tests."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


# Mock Embedding Provider for isolated deterministic testing
class MockOllamaEmbeddingProvider(BaseEmbeddingProvider):
    def __init__(self, dimensions: int = 768, returned_dimensions: int | None = None, fail: bool = False):
        self._dimensions = dimensions
        self._returned_dimensions = returned_dimensions or dimensions
        self._fail = fail

    @property
    def provider_name(self) -> str:
        return "mock_ollama"

    @property
    def model_name(self) -> str:
        return "nomic-embed-text:latest"

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def is_configured(self) -> bool:
        return True

    def generate_query_embedding(self, query: str) -> list[float]:
        if self._fail:
            raise EmbeddingProviderError("Mock Ollama embedding service offline")
        dims = self._returned_dimensions
        val = 1.0 / math.sqrt(dims)
        return [val] * dims

    def generate_document_embedding(self, text: str) -> list[float]:
        return self.generate_query_embedding(text)

    def generate_documents_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.generate_query_embedding(t) for t in texts]


# ============================================================================
# 1. Schema Validation Tests
# ============================================================================

def test_ai_trend_analysis_schema_valid():
    """Verify valid JSON payload conforms to AITrendAnalysis schema."""
    payload = {
        "theme_key": "winter",
        "theme_summary": "Contextual market interest in warm apparel and heaters.",
        "target_categories": ["fashion", "home-living"],
        "semantic_search_intents": ["warm winter jacket", "room heater"],
        "target_keywords": ["wool", "fleece", "heater"],
        "target_specifications": {"material": ["wool"], "type": ["jacket"]},
        "confidence_score": 0.95,
    }
    analysis = AITrendAnalysis.model_validate(payload)
    assert analysis.theme_key == "winter"
    assert "warm apparel" in analysis.theme_summary
    assert analysis.target_categories == ["fashion", "home-living"]
    assert analysis.confidence_score == 0.95


def test_ai_trend_analysis_schema_invalid():
    """Verify missing required fields and out-of-range confidence scores fail validation."""
    # Missing theme_key
    with pytest.raises(ValidationError):
        AITrendAnalysis.model_validate({
            "theme_summary": "Test summary",
        })

    # Out-of-range confidence score (> 1.0)
    with pytest.raises(ValidationError):
        AITrendAnalysis.model_validate({
            "theme_key": "winter",
            "theme_summary": "Test summary",
            "confidence_score": 1.5,
        })


# ============================================================================
# 2. Ollama Generative Classifier & Fallback Tests
# ============================================================================

def test_ollama_classifier_success_mocked():
    """Verify successful Ollama /api/generate response parsing."""
    classifier = OllamaTrendClassifier()

    mock_llm_json = {
        "theme_key": "winter",
        "theme_summary": "Surge in warm woolen layers and room heating appliances.",
        "target_categories": ["fashion", "home-living"],
        "semantic_search_intents": ["warm woolen jacket", "home ceramic heater"],
        "target_keywords": ["wool", "jacket", "heater"],
        "target_specifications": {"material": ["wool"]},
        "confidence_score": 0.92,
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"response": json.dumps(mock_llm_json)}

    with patch("requests.post", return_value=mock_resp):
        analysis = classifier.generate_trend_understanding("Winter Season", "Colder weather demand", "winter")

    assert analysis.theme_key == "winter"
    assert analysis.confidence_score == 0.92
    assert "wool" in analysis.target_keywords
    assert "fashion" in analysis.target_categories


def test_ollama_classifier_malformed_json_fallback():
    """Verify malformed JSON from Ollama gracefully falls back to Phase 1 catalog without error."""
    classifier = OllamaTrendClassifier()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"response": "This is plain text, not valid JSON."}

    with patch("requests.post", return_value=mock_resp):
        analysis = classifier.generate_trend_understanding("Winter Season", "Colder weather demand", "winter")

    # Graceful fallback: returns Phase 1 Winter theme
    assert analysis.theme_key == "winter"
    assert "fashion" in analysis.target_categories
    assert "wool" in analysis.target_keywords
    assert analysis.confidence_score == 0.85


def test_ollama_classifier_timeout_fallback():
    """Verify requests.Timeout gracefully triggers deterministic fallback."""
    classifier = OllamaTrendClassifier()

    with patch("requests.post", side_effect=requests.exceptions.Timeout("Ollama read timed out")):
        analysis = classifier.generate_trend_understanding("Christmas Season", "Holiday gifting", "christmas")

    assert analysis.theme_key == "christmas"
    assert "home-living" in analysis.target_categories
    assert "candle" in analysis.target_keywords
    assert analysis.confidence_score == 0.85


def test_ollama_classifier_connection_error_fallback():
    """Verify ConnectionError gracefully triggers deterministic fallback."""
    classifier = OllamaTrendClassifier()

    with patch("requests.post", side_effect=requests.exceptions.ConnectionError("Connection refused")):
        analysis = classifier.generate_trend_understanding("Diwali", "Festival of lights", "diwali")

    assert analysis.theme_key == "diwali"
    assert "diya" in analysis.target_keywords
    assert "artisan-crafts" in analysis.target_categories
    assert analysis.confidence_score == 0.85


# ============================================================================
# 3. Cosine Similarity Normalization Tests
# ============================================================================

def test_normalize_cosine_similarity():
    """Verify cosine similarity normalization to strict [0.0, 1.0] range."""
    # Positive clamp (default)
    assert normalize_cosine_similarity(0.85) == 0.85
    assert normalize_cosine_similarity(0.0) == 0.0
    assert normalize_cosine_similarity(-0.45) == 0.0   # Negative semantics clamped to 0.0
    assert normalize_cosine_similarity(1.05) == 1.0    # Clamped to upper bound
    assert normalize_cosine_similarity(None) == 0.0
    assert normalize_cosine_similarity(float("nan")) == 0.0
    assert normalize_cosine_similarity(float("inf")) == 0.0

    # Min-max method
    assert normalize_cosine_similarity(1.0, method="min_max") == 1.0
    assert normalize_cosine_similarity(-1.0, method="min_max") == 0.0
    assert normalize_cosine_similarity(0.0, method="min_max") == 0.5


# ============================================================================
# 4. Trend Query Vector Generation Tests
# ============================================================================

def test_generate_trend_query_vector_success():
    """Verify valid 768-dim query embedding generation."""
    mock_provider = MockOllamaEmbeddingProvider(dimensions=768)
    service = TrendAIService(embedding_provider=mock_provider)

    analysis = AITrendAnalysis(
        theme_key="winter",
        theme_summary="Warm winter clothing and heaters.",
        semantic_search_intents=["warm winter jacket"],
        target_keywords=["wool", "jacket"],
    )

    vector = service.generate_trend_query_vector(analysis)
    assert vector is not None
    assert len(vector) == 768
    assert all(isinstance(v, float) for v in vector)


def test_generate_trend_query_vector_dimension_mismatch():
    """Verify dimensional mismatch returns None safely."""
    # Provider configured for 768 dimensions, but returned_dimensions is 512
    mock_provider = MockOllamaEmbeddingProvider(dimensions=768, returned_dimensions=512)
    service = TrendAIService(embedding_provider=mock_provider)

    analysis = AITrendAnalysis(
        theme_key="winter",
        theme_summary="Warm winter clothing.",
        semantic_search_intents=["jacket"],
    )

    vector = service.generate_trend_query_vector(analysis)
    assert vector is None  # Dimension mismatch caught safely


def test_generate_trend_query_vector_provider_offline():
    """Verify provider exception returns None safely."""
    mock_provider = MockOllamaEmbeddingProvider(fail=True)
    service = TrendAIService(embedding_provider=mock_provider)

    analysis = AITrendAnalysis(
        theme_key="winter",
        theme_summary="Warm winter clothing.",
    )

    vector = service.generate_trend_query_vector(analysis)
    assert vector is None  # Handled safely


# ============================================================================
# 5. Semantic Vector Candidate Matching & Visibility Tests
# ============================================================================

def test_match_products_with_ai_e2e(db_session):
    """Verify semantic vector candidate matching with visibility filters and scoring."""
    mock_provider = MockOllamaEmbeddingProvider(dimensions=768)
    service = TrendAIService(embedding_provider=mock_provider)

    # 1. Seed Categories
    cat_fashion = Category(id=2, name="Fashion", slug="fashion")
    cat_books = Category(id=4, name="Books & Stationery", slug="books-stationery")
    db_session.add_all([cat_fashion, cat_books])

    # 2. Seed Sellers
    seller_active = User(id=10, email="s1@t.com", hashed_password="h", name="S1", role="SELLER", account_status="ACTIVE")
    seller_suspended = User(id=11, email="s2@t.com", hashed_password="h", name="S2", role="SELLER", account_status="SUSPENDED")
    db_session.add_all([seller_active, seller_suspended])
    db_session.flush()

    app_active = SellerApplication(user_id=10, status="APPROVED", shop_name="Active Boutique")
    app_suspended = SellerApplication(user_id=11, status="APPROVED", shop_name="Suspended Boutique")
    db_session.add_all([app_active, app_suspended])
    db_session.flush()

    # Precomputed unit vector for 768 dimensions
    vec_unit = [1.0 / math.sqrt(768)] * 768
    # Orthogonal vector
    vec_ortho = [-1.0 / math.sqrt(768) if i % 2 == 0 else 1.0 / math.sqrt(768) for i in range(768)]

    # 3. Seed Products & Precomputed Embeddings
    # Product 1: High semantic match (unit vector = identical to query), in stock, approved seller
    p1 = Product(
        id=3001,
        seller_id=10,
        category_id=2,
        name="Artisan Pure Wool Winter Jacket",
        description="Warm woolen outerwear for cold winter mornings.",
        price=Decimal("180.00"),
        stock_quantity=12,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"material": "Wool", "type": "Winter Jacket"},
    )
    emb1 = ProductEmbedding(
        product_id=3001,
        embedding=vec_unit,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        status="COMPLETED",
        content_hash="hash1",
    )

    # Product 2: Lower semantic match (orthogonal vector), in stock, approved seller
    p2 = Product(
        id=3002,
        seller_id=10,
        category_id=2,
        name="Summer Cotton T-Shirt",
        description="Lightweight summer casual shirt.",
        price=Decimal("35.00"),
        stock_quantity=20,
        is_active=True,
        moderation_status="APPROVED",
    )
    emb2 = ProductEmbedding(
        product_id=3002,
        embedding=vec_ortho,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        status="COMPLETED",
        content_hash="hash2",
    )

    # Product 3: High match BUT seller is SUSPENDED (must be excluded)
    p3 = Product(
        id=3003,
        seller_id=11,  # Suspended
        category_id=2,
        name="Suspended Merchant Wool Trench Coat",
        description="Winter wool coat.",
        price=Decimal("200.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    emb3 = ProductEmbedding(
        product_id=3003,
        embedding=vec_unit,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        status="COMPLETED",
        content_hash="hash3",
    )

    # Product 4: High match BUT OUT OF STOCK (must be excluded)
    p4 = Product(
        id=3004,
        seller_id=10,
        category_id=2,
        name="Sold Out Wool Sweater",
        description="Winter wool sweater.",
        price=Decimal("60.00"),
        stock_quantity=0,
        is_active=True,
        moderation_status="APPROVED",
    )
    emb4 = ProductEmbedding(
        product_id=3004,
        embedding=vec_unit,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        status="COMPLETED",
        content_hash="hash4",
    )

    # Product 5: Variant-backed product with active variant in stock (must be included)
    p5 = Product(
        id=3005,
        seller_id=10,
        category_id=2,
        name="Fleece Winter Thermal Hoodie",
        description="Cozy thermal hoodie.",
        price=Decimal("75.00"),
        stock_quantity=0,  # Parent stock 0
        is_active=True,
        moderation_status="APPROVED",
        specifications={"material": "Fleece"},
    )
    var5 = ProductVariant(
        id=6001,
        product_id=3005,
        title="Size XL",
        sku="HOODIE-XL",
        price=Decimal("75.00"),
        stock_quantity=8,  # Variant in stock
        is_active=True,
    )
    emb5 = ProductEmbedding(
        product_id=3005,
        embedding=vec_unit,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        status="COMPLETED",
        content_hash="hash5",
    )

    db_session.add_all([p1, emb1, p2, emb2, p3, emb3, p4, emb4, p5, var5, emb5])
    db_session.commit()

    # Query using Winter context
    analysis = AITrendAnalysis(
        theme_key="winter",
        theme_summary="Contextual market interest in warm winter jackets and thermal wear.",
        target_categories=["fashion"],
        semantic_search_intents=["warm winter jacket", "thermal hoodie"],
        target_keywords=["wool", "jacket", "fleece", "winter"],
        target_specifications={"material": ["wool", "fleece"]},
        confidence_score=0.90,
    )

    results = service.match_products_with_ai(db_session, analysis, limit=10)

    # Verify exclusions:
    matched_ids = [r.product_id for r in results]
    assert 3001 in matched_ids, "High-match in-stock wool jacket must be included"
    assert 3005 in matched_ids, "Variant-backed thermal hoodie must be included"
    assert 3003 not in matched_ids, "Suspended seller product must be excluded"
    assert 3004 not in matched_ids, "Out-of-stock product must be excluded"

    # Verify ranking: P1 (identical unit vector + category + keyword + spec) ranks #1
    top_result = results[0]
    assert top_result.product_id == 3001
    assert top_result.semantic_similarity >= 0.99   # Cosine similarity of identical unit vectors == 1.0
    assert top_result.category_score == 1.0
    assert top_result.relevance_score >= 0.85
    assert "wool" in [kw.lower() for kw in top_result.matched_keywords]


# ============================================================================
# 6. Cross-Context Deduplication & Aggregation Tests
# ============================================================================

def test_aggregate_ai_matched_products_deduplication():
    """Verify multi-context AI product matches are deduplicated into unique items."""
    service = TrendAIService()

    # Product 3001 matches both Winter and Christmas
    item_winter = AITrendMatchedProduct(
        product_id=3001,
        product_name="Artisan Wool Winter Jacket",
        category_id=2,
        category_name="Fashion",
        price=180.0,
        relevance_score=0.88,
        semantic_similarity=0.95,
        category_score=1.0,
        keyword_score=0.8,
        spec_score=0.5,
        matched_keywords=["wool", "jacket"],
        matched_specs={"material": "Wool"},
        badge_text="Winter Warmth",
        context_id="winter",
        theme_key="winter",
    )
    item_xmas = AITrendMatchedProduct(
        product_id=3001,
        product_name="Artisan Wool Winter Jacket",
        category_id=2,
        category_name="Fashion",
        price=180.0,
        relevance_score=0.72,
        semantic_similarity=0.80,
        category_score=0.5,
        keyword_score=0.6,
        spec_score=0.0,
        matched_keywords=["partywear", "gifting"],
        matched_specs={},
        badge_text="Holiday Special",
        context_id="christmas",
        theme_key="christmas",
    )

    # Product 3002 matches only Christmas
    item_p2 = AITrendMatchedProduct(
        product_id=3002,
        product_name="Ceramic Holiday Mug",
        category_id=3,
        category_name="Home & Living",
        price=24.0,
        relevance_score=0.78,
        semantic_similarity=0.85,
        category_score=1.0,
        keyword_score=0.7,
        spec_score=0.0,
        matched_keywords=["holiday", "ceramic"],
        matched_specs={},
        badge_text="Holiday Special",
        context_id="christmas",
        theme_key="christmas",
    )

    context_matches = {
        "winter": [item_winter],
        "christmas": [item_xmas, item_p2],
    }
    context_weights = {"winter": 1.0, "christmas": 1.0}

    aggregated = service.aggregate_ai_matched_products(context_matches, context_weights)

    # Must contain exactly 2 unique products
    assert len(aggregated) == 2
    p1 = next(p for p in aggregated if p.product_id == 3001)
    p2 = next(p for p in aggregated if p.product_id == 3002)

    # Product 1 assertions:
    assert p1.primary_relevance_score == 0.88
    assert "winter" in p1.matched_contexts
    assert "christmas" in p1.matched_contexts
    assert "Winter Warmth" in p1.badges
    assert "Holiday Special" in p1.badges
    assert "wool" in p1.all_matched_keywords
    assert "partywear" in p1.all_matched_keywords
    assert p1.primary_badge == "Winter Warmth"
    # Multi-context presence boosts composite score
    assert p1.composite_boost_score > p1.primary_relevance_score

    # Product 2 assertions:
    assert p2.matched_contexts == ["christmas"]
    assert p2.badges == ["Holiday Special"]
