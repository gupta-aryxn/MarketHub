"""Test Suite for MarketHub Groq Main LLM + Ollama Fallback Integration.
======================================================================
Covers:
1. Groq successful chat completion response and AITrendAnalysis validation.
2. Groq timeout handling (LLMTransientError).
3. Groq rate limit (HTTP 429) handling (LLMTransientError).
4. Groq server error (HTTP 500/503) handling (LLMTransientError).
5. Groq connection failure handling (LLMTransientError).
6. Ollama fallback activation after eligible Groq transient failure.
7. Both providers unavailable -> deterministic Phase 1 fallback.
8. Invalid Groq API key / configuration error handling with secret sanitization.
9. AITrendAnalysis schema validation with provider field tracking.
10. Strict separation of embeddings: embedding provider remains Ollama 768d.
11. Trending Now engine integration with Groq active and Ollama fallback.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
import pytest
import requests
from pydantic import ValidationError

from app.services.llm_provider import (
    BaseLLMProvider,
    GroqLLMProvider,
    OllamaLLMProvider,
    LLMProviderManager,
    LLMProviderError,
    LLMConfigurationError,
    LLMAuthenticationError,
    LLMTransientError,
    LLMResponseValidationError,
    sanitize_llm_error,
    get_llm_manager,
    reset_llm_manager,
)
from app.services.trend_ai_service import (
    AITrendAnalysis,
    OllamaTrendClassifier,
    AITrendClassifier,
    trend_ai_service,
)
from app.search.embeddings import get_embedding_provider, OllamaEmbeddingProvider


# Sample valid JSON payload returned by LLMs
SAMPLE_LLM_TREND_JSON = {
    "theme_key": "winter",
    "theme_summary": "Surge in thermal apparel, jackets, and room heating appliances.",
    "target_categories": ["fashion", "home-living"],
    "semantic_search_intents": ["warm woolen jacket", "home ceramic heater"],
    "target_keywords": ["wool", "jacket", "fleece", "heater"],
    "target_specifications": {"material": ["wool", "fleece"], "type": ["jacket", "heater"]},
    "confidence_score": 0.94,
}


def make_groq_chat_response(content_dict: dict, status_code: int = 200) -> MagicMock:
    """Create a mock HTTP response in Groq Chat Completions format."""
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    mock_resp.text = json.dumps(content_dict)
    mock_resp.json.return_value = {
        "id": "chatcmpl-test-123",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "llama-3.3-70b-versatile",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": json.dumps(content_dict),
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
    }
    return mock_resp


def make_ollama_generate_response(content_dict: dict, status_code: int = 200) -> MagicMock:
    """Create a mock HTTP response in Ollama /api/generate format."""
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    mock_resp.text = json.dumps(content_dict)
    mock_resp.json.return_value = {
        "model": "qwen3:4b",
        "response": json.dumps(content_dict),
        "done": True,
    }
    return mock_resp


# ============================================================================
# 1. Groq Successful Response
# ============================================================================

def test_01_groq_successful_response():
    """Verify Groq Chat Completions API returns valid AITrendAnalysis with provider='groq'."""
    provider = GroqLLMProvider(api_key="gsk_test_valid_key_12345", model="llama-3.3-70b-versatile")
    assert provider.is_configured() is True
    assert provider.name == "groq"

    mock_resp = make_groq_chat_response(SAMPLE_LLM_TREND_JSON)
    with patch("requests.post", return_value=mock_resp) as mock_post:
        analysis = provider.generate_trend_understanding("Winter Season", "Cold demand", "winter")

        # Verify call headers and endpoint
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args[1]
        assert "Authorization" in call_kwargs["headers"]
        assert call_kwargs["headers"]["Authorization"] == "Bearer gsk_test_valid_key_12345"
        assert "https://api.groq.com/openai/v1/chat/completions" in mock_post.call_args[0][0]

    assert isinstance(analysis, AITrendAnalysis)
    assert analysis.theme_key == "winter"
    assert analysis.confidence_score == 0.94
    assert analysis.provider == "groq"
    assert analysis.is_fallback is False
    assert "fashion" in analysis.target_categories
    assert "wool" in analysis.target_keywords


# ============================================================================
# 2. Groq Timeout Handling
# ============================================================================

def test_02_groq_timeout_error():
    """Verify Groq timeout raises LLMTransientError with sanitized message."""
    provider = GroqLLMProvider(api_key="gsk_test_key_12345", timeout_seconds=5.0)

    with patch("requests.post", side_effect=requests.exceptions.Timeout("Read timed out")):
        with pytest.raises(LLMTransientError) as exc_info:
            provider.generate_trend_understanding("Winter Season", "Cold demand", "winter")

    assert "timed out" in str(exc_info.value).lower()
    assert "gsk_test_key" not in str(exc_info.value)


# ============================================================================
# 3. Groq Rate Limit (HTTP 429) Handling
# ============================================================================

def test_03_groq_rate_limit_429():
    """Verify Groq HTTP 429 raises LLMTransientError."""
    provider = GroqLLMProvider(api_key="gsk_test_key_12345")

    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.text = "Rate limit reached. Please wait 10 seconds."

    with patch("requests.post", return_value=mock_resp):
        with pytest.raises(LLMTransientError) as exc_info:
            provider.generate_trend_understanding("Diwali", "Lights festival", "diwali")

    assert "rate limit" in str(exc_info.value).lower()


# ============================================================================
# 4. Groq Server Error (HTTP 500 / 503) Handling
# ============================================================================

def test_04_groq_server_error_5xx():
    """Verify Groq HTTP 500 and 503 raise LLMTransientError."""
    provider = GroqLLMProvider(api_key="gsk_test_key_12345")

    for code in (500, 502, 503):
        mock_resp = MagicMock()
        mock_resp.status_code = code
        mock_resp.text = f"Internal Server Error {code}"

        with patch("requests.post", return_value=mock_resp):
            with pytest.raises(LLMTransientError) as exc_info:
                provider.generate_trend_understanding("Holi", "Colors festival", "holi")

        assert "server error" in str(exc_info.value).lower() or str(code) in str(exc_info.value)


# ============================================================================
# 5. Groq Connection Failure Handling
# ============================================================================

def test_05_groq_connection_failure():
    """Verify network connection failure raises LLMTransientError."""
    provider = GroqLLMProvider(api_key="gsk_test_key_12345")

    with patch("requests.post", side_effect=requests.exceptions.ConnectionError("Failed to resolve host")):
        with pytest.raises(LLMTransientError) as exc_info:
            provider.generate_trend_understanding("Summer", "Hot weather demand", "summer")

    assert "connection" in str(exc_info.value).lower()


# ============================================================================
# 6. Ollama Fallback After Eligible Groq Failure
# ============================================================================

def test_06_ollama_fallback_on_groq_transient_failure():
    """Verify manager automatically invokes Ollama fallback when Groq experiences transient error."""
    groq_prov = GroqLLMProvider(api_key="gsk_test_valid_key")
    ollama_prov = OllamaLLMProvider(base_url="http://localhost:11434", model_name="qwen3:4b")

    manager = LLMProviderManager(main_provider=groq_prov, fallback_provider=ollama_prov)

    # Groq times out, Ollama succeeds
    mock_ollama_resp = make_ollama_generate_response(SAMPLE_LLM_TREND_JSON)

    def side_effect(url, *args, **kwargs):
        if "api.groq.com" in url:
            raise requests.exceptions.Timeout("Groq socket timeout")
        if "11434" in url:
            return mock_ollama_resp
        raise ValueError(f"Unexpected url: {url}")

    with patch("requests.post", side_effect=side_effect):
        analysis = manager.generate_trend_understanding("Winter Season", "Cold demand", "winter")

    assert analysis.theme_key == "winter"
    assert analysis.provider == "ollama"
    assert analysis.is_fallback is True
    assert "wool" in analysis.target_keywords


# ============================================================================
# 7. Both Providers Unavailable -> Deterministic Fallback
# ============================================================================

def test_07_both_providers_unavailable_deterministic_fallback():
    """Verify that when both Groq and Ollama fail, deterministic Phase 1 fallback is returned."""
    groq_prov = GroqLLMProvider(api_key="gsk_test_valid_key")
    ollama_prov = OllamaLLMProvider()

    manager = LLMProviderManager(main_provider=groq_prov, fallback_provider=ollama_prov)

    with patch("requests.post", side_effect=requests.exceptions.ConnectionError("All networks down")):
        analysis = manager.generate_trend_understanding("Wedding Season", "Bridal wear demand", "wedding_season")

    assert analysis.theme_key == "wedding_season"
    assert analysis.is_fallback is True
    assert analysis.provider == "deterministic"
    assert "fashion" in analysis.target_categories
    assert "silk" in analysis.target_keywords
    assert analysis.confidence_score == 0.85


# ============================================================================
# 8. Invalid Groq API Key / Configuration Error Handling & Secret Sanitization
# ============================================================================

def test_08_invalid_groq_api_key_and_secret_masking():
    """Verify HTTP 401 raises LLMAuthenticationError, secret is never leaked, and fallback triggers."""
    real_secret = "gsk_super_secret_production_key_xyz987"
    provider = GroqLLMProvider(api_key=real_secret)

    mock_resp = MagicMock()
    mock_resp.status_code = 401
    mock_resp.text = f"Invalid API Key: Bearer {real_secret}"

    with patch("requests.post", return_value=mock_resp):
        with pytest.raises(LLMAuthenticationError) as exc_info:
            provider.generate_trend_understanding("Winter", "Cold", "winter")

    # Ensure secret is masked in exception message
    err_str = str(exc_info.value)
    assert "gsk_super_secret" not in err_str
    assert "gsk_***" in err_str or "authentication failed" in err_str.lower()

    # Verify secret sanitization utility
    sanitized = sanitize_llm_error(f"Error connecting with {real_secret} and Bearer {real_secret}")
    assert real_secret not in sanitized
    assert "gsk_***" in sanitized


def test_08b_unconfigured_groq_manager_falls_back():
    """Verify unconfigured Groq (empty key) gracefully delegates to Ollama."""
    unconfigured_groq = GroqLLMProvider(api_key="")
    assert unconfigured_groq.is_configured() is False

    ollama_prov = OllamaLLMProvider()
    manager = LLMProviderManager(main_provider=unconfigured_groq, fallback_provider=ollama_prov)

    mock_ollama_resp = make_ollama_generate_response(SAMPLE_LLM_TREND_JSON)
    with patch("requests.post", return_value=mock_ollama_resp):
        analysis = manager.generate_trend_understanding("Winter Season", "Cold demand", "winter")

    assert analysis.provider == "ollama"
    assert analysis.is_fallback is True


# ============================================================================
# 9. AITrendAnalysis Schema Validation
# ============================================================================

def test_09_schema_validation_and_provider_tracking():
    """Verify AITrendAnalysis schema validation and provider tracking."""
    # Positive case
    valid_model = AITrendAnalysis(
        theme_key="festive",
        theme_summary="Festive holiday shopping interest.",
        target_categories=["fashion", "artisan-crafts"],
        semantic_search_intents=["festive kurta"],
        target_keywords=["silk", "kurta", "festive"],
        target_specifications={"occasion": ["festive"]},
        confidence_score=0.91,
        is_fallback=False,
        provider="groq",
    )
    assert valid_model.provider == "groq"
    assert valid_model.is_fallback is False
    assert valid_model.confidence_score == 0.91

    # Negative case: confidence score out of bounds
    with pytest.raises(ValidationError):
        AITrendAnalysis(
            theme_key="invalid",
            theme_summary="Test invalid confidence.",
            confidence_score=1.5,
        )

    # Negative case: theme_summary too short
    with pytest.raises(ValidationError):
        AITrendAnalysis(
            theme_key="invalid",
            theme_summary="No",
            confidence_score=0.8,
        )


# ============================================================================
# 10. Strict Separation of Embeddings: Provider Remains Ollama 768d
# ============================================================================

def test_10_embeddings_remain_ollama_768d():
    """Verify embedding provider is strictly isolated and remains Ollama nomic-embed-text 768d."""
    provider = get_embedding_provider()
    assert isinstance(provider, OllamaEmbeddingProvider)
    assert provider.provider_name == "ollama"
    assert provider.model_name == "nomic-embed-text:latest"
    assert provider.dimensions == 768

    # Also check trend_ai_service internal embedding provider
    assert trend_ai_service.embedding_provider.dimensions == 768


# ============================================================================
# 11. Trending Engine Integration & Classifier Wrapper Parity
# ============================================================================

def test_11_classifier_wrapper_and_diagnostics():
    """Verify OllamaTrendClassifier backwards compatibility wrapper and status diagnostics."""
    classifier = OllamaTrendClassifier()
    assert hasattr(classifier, "manager")
    assert hasattr(classifier, "generate_trend_understanding")

    status = classifier.manager.get_provider_status()
    assert "main_provider" in status
    assert "fallback_provider" in status
    assert status["main_provider"]["name"] in ("groq", "ollama")
    assert status["fallback_provider"]["name"] in ("ollama", "groq", None)

    # Verify alias parity
    assert AITrendClassifier is OllamaTrendClassifier
