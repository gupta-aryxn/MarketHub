"""MarketHub Centralized LLM Provider Manager.
=============================================
Manages LLM providers with Groq as the primary cloud provider and local Ollama (qwen3:4b)
as the resilient fallback provider for AI Trend Intelligence.

Key Guarantees:
- Structured Output: Both Groq and Ollama produce strict Pydantic-validated AITrendAnalysis models.
- Graceful Fallback: Transient failures (timeouts, HTTP 429 rate limits, HTTP 5xx server errors,
  network connection failures) automatically trigger fallback to Ollama.
- Security & Privacy: API keys and bearer tokens are strictly masked in all logs and error messages.
- Deterministic Safety: If all LLM providers fail, the system falls back to pre-configured Phase 1
  deterministic theme catalogs without crashing background workers.
"""

from __future__ import annotations

import abc
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
import requests
from pydantic import BaseModel, Field, ValidationError

# Guarantee environment variables from backend/.env are loaded before provider defaults
_env_path = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    ".env",
)
if os.path.exists(_env_path):
    load_dotenv(dotenv_path=_env_path)
load_dotenv()

logger = logging.getLogger("markethub.llm_provider")


# ============================================================================
# Secret & Token Masking
# ============================================================================

def sanitize_llm_error(error_message: Optional[str]) -> str:
    """Mask any potential API keys, bearer tokens, or secrets from error strings."""
    if not error_message:
        return ""
    text = str(error_message)
    # Mask Groq API keys (gsk_...)
    text = re.sub(r"gsk_[A-Za-z0-9_-]+", "gsk_***", text)
    # Mask Generic Bearer tokens
    text = re.sub(r"Bearer\s+[A-Za-z0-9._-]+", "Bearer ***", text, flags=re.IGNORECASE)
    # Mask sensitive headers
    text = re.sub(r"'Authorization':\s*'[^']+'", "'Authorization': 'Bearer ***'", text)
    text = re.sub(r'"Authorization":\s*"[^"]+"', '"Authorization": "Bearer ***"', text)
    return text[:1000]


# ============================================================================
# Exception Hierarchy
# ============================================================================

class LLMProviderError(Exception):
    """Base exception for LLM provider operations."""
    pass


class LLMConfigurationError(LLMProviderError):
    """Raised when an LLM provider has invalid or missing configuration."""
    pass


class LLMAuthenticationError(LLMProviderError):
    """Raised when an LLM provider fails authentication (HTTP 401 / 403)."""
    pass


class LLMTransientError(LLMProviderError):
    """Raised for transient errors that warrant fallback (timeout, 429, 5xx, connection)."""
    pass


class LLMResponseValidationError(LLMProviderError):
    """Raised when the LLM output cannot be parsed or validated against the schema."""
    pass


# ============================================================================
# Prompt Construction
# ============================================================================

def build_trend_classification_prompt(
    context_name: str,
    context_description: str,
    theme_key: str,
) -> str:
    """Construct the standardized structured prompt for trend topic classification."""
    return (
        f"You are MarketHub's AI Trend Intelligence Engine.\n"
        f"Analyze the market-level seasonal or cultural trend below and map it to consumer product demand.\n\n"
        f"Context: {context_name}\n"
        f"Description: {context_description}\n"
        f"Theme Key: {theme_key}\n\n"
        f"MarketHub catalog departments:\n"
        f"- fashion (Apparel, Footwear, Outerwear)\n"
        f"- home-living (Home Decor, Lighting, Furniture, Bedding)\n"
        f"- electronics (Gadgets, Appliances, Computing)\n"
        f"- kitchen-dining (Cookware, Tableware, Cutlery)\n"
        f"- artisan-crafts (Handmade Ceramics, Pottery, Glassware)\n"
        f"- books-stationery (Journals, Planners, Pens, Paper)\n"
        f"- art-collectibles (Sculpture, Vintage Chronometers, Decor)\n"
        f"- high-end-audio (Headphones, Speakers, Sound Systems)\n\n"
        f"CRITICAL REQUIREMENT:\n"
        f"Respond ONLY with a valid JSON object matching this schema (no markdown fences, no explanatory text outside the JSON object):\n\n"
        f"Respond ONLY with a valid JSON object matching this schema:\n"
        f"{{\n"
        f'  "theme_key": "{theme_key}",\n'
        f'  "theme_summary": "Contextual market interest summary...",\n'
        f'  "target_categories": ["fashion", "home-living"],\n'
        f'  "semantic_search_intents": ["warm winter jacket", "room heater"],\n'
        f'  "target_keywords": ["wool", "jacket", "fleece", "heater"],\n'
        f'  "target_specifications": {{"material": ["wool", "fleece"], "type": ["jacket", "heater"]}},\n'
        f'  "confidence_score": 0.90\n'
        f"}}\n"
    )


# ============================================================================
# Abstract Base Provider
# ============================================================================

class BaseLLMProvider(abc.ABC):
    """Abstract interface defining an LLM provider for MarketHub."""

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Provider identifier string (e.g., 'groq', 'ollama')."""
        pass

    @property
    @abc.abstractmethod
    def model_name(self) -> str:
        """Active model identifier string."""
        pass

    @abc.abstractmethod
    def is_configured(self) -> bool:
        """Return True if required environment variables and credentials are set."""
        pass

    def generate_trend_understanding(
        self,
        context_name: str,
        context_description: str,
        theme_key: str,
    ) -> Any:
        """Generate structured AITrendAnalysis from market context."""
        pass


# ============================================================================
# Groq Primary Provider (OpenAI-compatible Chat Completions)
# ============================================================================

class GroqLLMProvider(BaseLLMProvider):
    """Primary LLM provider using Groq's high-speed Chat Completions REST API."""

    DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
    DEFAULT_MODEL = "openai/gpt-oss-120b"
    FALLBACK_MODELS = ("openai/gpt-oss-20b", "qwen/qwen3.8-27b")
    DEFAULT_TIMEOUT_SECONDS = 30.0

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ):
        if api_key is not None:
            self.api_key = api_key.strip()
        else:
            self.api_key = os.getenv("GROQ_API_KEY", "").strip()
        self._model = (
            model
            or os.getenv("GROQ_MODEL")
            or self.DEFAULT_MODEL
        ).strip()
        raw_base = (
            base_url
            or os.getenv("GROQ_BASE_URL", self.DEFAULT_BASE_URL)
        ).strip().rstrip("/")
        if not raw_base.endswith("/openai/v1"):
            raw_base = f"{raw_base}/openai/v1"
        self.base_url = raw_base
        timeout_val = timeout_seconds or os.getenv("GROQ_TIMEOUT_SECONDS", str(self.DEFAULT_TIMEOUT_SECONDS))
        try:
            self.timeout_seconds = float(timeout_val)
        except (ValueError, TypeError):
            self.timeout_seconds = self.DEFAULT_TIMEOUT_SECONDS

    @property
    def name(self) -> str:
        return "groq"

    @property
    def model_name(self) -> str:
        return self._model

    def is_configured(self) -> bool:
        return bool(self.api_key and len(self.api_key) > 5)

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1024,
        timeout_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Execute a generic JSON-mode chat completion against Groq REST API."""
        if not self.is_configured():
            raise LLMConfigurationError(
                "Groq LLM provider is unconfigured: GROQ_API_KEY is missing or empty."
            )

        endpoint = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        eff_timeout = timeout_seconds if timeout_seconds is not None else self.timeout_seconds
        candidate_models: List[str] = []
        for m in (self.model_name, *self.FALLBACK_MODELS):
            if m and m not in candidate_models:
                candidate_models.append(m)

        last_exc: Optional[Exception] = None
        for idx, model_id in enumerate(candidate_models):
            is_reasoning_model = "gpt-oss" in model_id.lower()
            payload: Dict[str, Any] = {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
                "max_tokens": max(max_tokens, 1024) if is_reasoning_model else max_tokens,
            }
            if is_reasoning_model:
                payload["reasoning_effort"] = "low"

            try:
                response = requests.post(
                    endpoint,
                    headers=headers,
                    json=payload,
                    timeout=eff_timeout,
                )

                if response.status_code in (401, 403):
                    raise LLMAuthenticationError(
                        f"Groq API authentication failed (HTTP {response.status_code}): Invalid or expired API key."
                    )
                if response.status_code == 429:
                    last_exc = LLMTransientError("Groq API rate limit reached (HTTP 429).")
                    if idx < len(candidate_models) - 1:
                        logger.warning("Groq model '%s' hit 429 rate limit; trying '%s'.", model_id, candidate_models[idx + 1])
                        continue
                    raise last_exc
                if response.status_code >= 500:
                    raise LLMTransientError(
                        f"Groq API server error (HTTP {response.status_code}): {sanitize_llm_error(response.text[:200])}"
                    )
                if response.status_code == 400 and "json_validate_failed" in (response.text or "") and idx < len(candidate_models) - 1:
                    last_exc = LLMProviderError(
                        f"Groq API returned unexpected HTTP {response.status_code}: {sanitize_llm_error(response.text[:200])}"
                    )
                    logger.warning("Groq model '%s' failed JSON validation; trying '%s'.", model_id, candidate_models[idx + 1])
                    continue
                if response.status_code != 200:
                    raise LLMProviderError(
                        f"Groq API returned unexpected HTTP {response.status_code}: {sanitize_llm_error(response.text[:200])}"
                    )

                data = response.json()
                choices = data.get("choices")
                if not choices or not isinstance(choices, list):
                    raise LLMResponseValidationError(
                        f"Groq API returned invalid response structure: missing 'choices'. {sanitize_llm_error(str(data)[:200])}"
                    )

                raw_content = choices[0].get("message", {}).get("content", "").strip()
                if not raw_content:
                    raise LLMResponseValidationError("Groq API returned an empty message content string.")

                clean_json = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()
                parsed = json.loads(clean_json)
                if not isinstance(parsed, dict):
                    raise LLMResponseValidationError("Groq JSON output is not a JSON object.")
                return parsed

            except requests.exceptions.Timeout as t_err:
                raise LLMTransientError(
                    f"Groq API request timed out after {eff_timeout}s: {sanitize_llm_error(str(t_err))}"
                ) from t_err
            except requests.exceptions.ConnectionError as c_err:
                raise LLMTransientError(
                    f"Groq API connection failure: {sanitize_llm_error(str(c_err))}"
                ) from c_err
            except json.JSONDecodeError as j_err:
                raise LLMResponseValidationError(
                    f"Failed to parse Groq response as JSON: {sanitize_llm_error(str(j_err))}"
                ) from j_err

        if last_exc is not None:
            raise last_exc
        raise LLMTransientError("All Groq candidate models failed.")

    def generate_trend_understanding(
        self,
        context_name: str,
        context_description: str,
        theme_key: str,
    ) -> Any:
        """Execute chat completion with JSON mode against Groq REST API."""
        if not self.is_configured():
            raise LLMConfigurationError(
                "Groq LLM provider is unconfigured: GROQ_API_KEY is missing or empty."
            )

        endpoint = f"{self.base_url}/chat/completions"
        prompt = build_trend_classification_prompt(context_name, context_description, theme_key)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.model_name,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are MarketHub's AI Trend Intelligence Engine. "
                        "You analyze market-level trends and output strict JSON adhering exactly to the requested schema."
                    ),
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
            "max_tokens": 2048,
        }

        try:
            response = requests.post(
                endpoint,
                headers=headers,
                json=payload,
                timeout=self.timeout_seconds,
            )

            # Check status codes
            if response.status_code in (401, 403):
                raise LLMAuthenticationError(
                    f"Groq API authentication failed (HTTP {response.status_code}): Invalid or expired API key."
                )
            if response.status_code == 429:
                raise LLMTransientError(
                    "Groq API rate limit reached (HTTP 429)."
                )
            if response.status_code >= 500:
                raise LLMTransientError(
                    f"Groq API server error (HTTP {response.status_code}): {sanitize_llm_error(response.text[:200])}"
                )
            if response.status_code != 200:
                raise LLMProviderError(
                    f"Groq API returned unexpected HTTP {response.status_code}: {sanitize_llm_error(response.text[:200])}"
                )

            data = response.json()
            choices = data.get("choices")
            if not choices or not isinstance(choices, list):
                raise LLMResponseValidationError(
                    f"Groq API returned invalid response structure: missing 'choices'. {sanitize_llm_error(str(data)[:200])}"
                )

            raw_content = choices[0].get("message", {}).get("content", "").strip()
            if not raw_content:
                raise LLMResponseValidationError(
                    "Groq API returned an empty message content string."
                )

            # Strip any residual thinking tags if model emitted them
            clean_json = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()
            parsed_json = json.loads(clean_json)

            # Ensure theme_key matches
            if "theme_key" not in parsed_json or not parsed_json["theme_key"]:
                parsed_json["theme_key"] = theme_key

            # Coerce target_specifications values from str -> List[str] and drop empty keys/values
            raw_specs = parsed_json.get("target_specifications")
            if isinstance(raw_specs, dict):
                clean_specs: Dict[str, List[str]] = {}
                for sk, sv in raw_specs.items():
                    key_str = str(sk).strip()
                    if not key_str:
                        continue
                    if isinstance(sv, list):
                        vals = [str(x).strip() for x in sv if str(x).strip()]
                        if vals:
                            clean_specs[key_str] = vals
                    elif isinstance(sv, str) and sv.strip():
                        clean_specs[key_str] = [sv.strip()]
                parsed_json["target_specifications"] = clean_specs

            from app.services.trend_ai_service import AITrendAnalysis
            analysis = AITrendAnalysis.model_validate(parsed_json)
            analysis.provider = "groq"
            analysis.is_fallback = False
            logger.info("Successfully generated AI trend understanding via Groq (%s) for theme '%s'.", self.model_name, theme_key)
            return analysis

        except requests.exceptions.Timeout as t_err:
            raise LLMTransientError(
                f"Groq API request timed out after {self.timeout_seconds}s: {sanitize_llm_error(str(t_err))}"
            ) from t_err
        except requests.exceptions.ConnectionError as c_err:
            raise LLMTransientError(
                f"Groq API connection failure: {sanitize_llm_error(str(c_err))}"
            ) from c_err
        except json.JSONDecodeError as j_err:
            raise LLMResponseValidationError(
                f"Failed to parse Groq response as JSON: {sanitize_llm_error(str(j_err))}"
            ) from j_err
        except ValidationError as v_err:
            raise LLMResponseValidationError(
                f"Groq JSON output failed AITrendAnalysis schema validation: {sanitize_llm_error(str(v_err))}"
            ) from v_err


# ============================================================================
# Ollama Fallback Provider (/api/generate)
# ============================================================================

class OllamaLLMProvider(BaseLLMProvider):
    """Fallback LLM provider using local Ollama qwen3:4b with think=False."""

    DEFAULT_BASE_URL = "http://localhost:11434"
    DEFAULT_MODEL = "qwen3:4b"
    DEFAULT_TIMEOUT_SECONDS = 60.0

    def __init__(
        self,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ):
        self.base_url = (
            base_url
            or os.getenv("OLLAMA_BASE_URL", self.DEFAULT_BASE_URL)
        ).strip().rstrip("/")
        self._model = (
            model_name
            or os.getenv("OLLAMA_GEN_MODEL")
            or os.getenv("OLLAMA_MODEL", self.DEFAULT_MODEL)
        ).strip()
        timeout_val = timeout_seconds or os.getenv("OLLAMA_GEN_TIMEOUT_SECONDS", str(self.DEFAULT_TIMEOUT_SECONDS))
        try:
            self.timeout_seconds = float(timeout_val)
        except (ValueError, TypeError):
            self.timeout_seconds = self.DEFAULT_TIMEOUT_SECONDS

    @property
    def name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

    def is_configured(self) -> bool:
        return bool(self.base_url and self._model)

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1024,
        timeout_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Call Ollama /api/generate with think=False and JSON format."""
        if not self.is_configured():
            raise LLMConfigurationError("Ollama LLM provider is unconfigured.")

        endpoint = f"{self.base_url}/api/generate"
        full_prompt = f"{system_prompt}\n\n{user_prompt}" if system_prompt else user_prompt
        payload = {
            "model": self.model_name,
            "prompt": full_prompt,
            "stream": False,
            "format": "json",
            "think": False,
            "options": {
                "temperature": 0.2,
                "num_predict": max_tokens,
                "repeat_penalty": 1.15,
            },
        }
        eff_timeout = timeout_seconds if timeout_seconds is not None else self.timeout_seconds

        try:
            response = requests.post(
                endpoint,
                json=payload,
                timeout=eff_timeout,
            )
            if response.status_code != 200:
                raise LLMTransientError(
                    f"Ollama generate API returned HTTP {response.status_code}: {sanitize_llm_error(response.text[:200])}"
                )

            data = response.json()
            raw_text = data.get("response", "").strip()
            if not raw_text and data.get("thinking"):
                th_text = data.get("thinking", "")
                m = re.search(r"\{[\s\S]*\}", th_text)
                if m:
                    raw_text = m.group(0)

            if not raw_text:
                raise LLMResponseValidationError(
                    f"Ollama returned an empty response string (done_reason={data.get('done_reason')})."
                )

            clean_json = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
            parsed = json.loads(clean_json)
            if not isinstance(parsed, dict):
                raise LLMResponseValidationError("Ollama JSON output is not a JSON object.")
            return parsed

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as conn_err:
            raise LLMTransientError(
                f"Ollama connection unavailable or timed out: {sanitize_llm_error(str(conn_err))}"
            ) from conn_err
        except json.JSONDecodeError as j_err:
            raise LLMResponseValidationError(
                f"Failed to parse Ollama response as JSON: {sanitize_llm_error(str(j_err))}"
            ) from j_err

    def generate_trend_understanding(
        self,
        context_name: str,
        context_description: str,
        theme_key: str,
    ) -> Any:
        """Call Ollama /api/generate with think: False and json format."""
        if not self.is_configured():
            raise LLMConfigurationError("Ollama LLM provider is unconfigured.")

        endpoint = f"{self.base_url}/api/generate"
        prompt = build_trend_classification_prompt(context_name, context_description, theme_key)

        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "think": False,
            "options": {
                "temperature": 0.2,
                "num_predict": 1024,
                "repeat_penalty": 1.05,
            },
        }

        try:
            response = requests.post(
                endpoint,
                json=payload,
                timeout=self.timeout_seconds,
            )

            if response.status_code != 200:
                raise LLMTransientError(
                    f"Ollama generate API returned HTTP {response.status_code}: {response.text[:200]}"
                )

            data = response.json()
            raw_text = data.get("response", "").strip()
            if not raw_text and data.get("thinking"):
                # qwen3 thinking model guard: extract json if model emitted json inside thinking channel
                th_text = data.get("thinking", "")
                m = re.search(r"\{[\s\S]*\}", th_text)
                if m:
                    raw_text = m.group(0)

            if not raw_text:
                raise LLMResponseValidationError(f"Ollama returned an empty response string (done_reason={data.get('done_reason')}).")

            clean_json = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
            parsed_json = json.loads(clean_json)

            if "theme_key" not in parsed_json or not parsed_json["theme_key"]:
                parsed_json["theme_key"] = theme_key

            # Coerce target_specifications values from str -> List[str] and drop empty keys/values
            raw_specs = parsed_json.get("target_specifications")
            if isinstance(raw_specs, dict):
                clean_specs: Dict[str, List[str]] = {}
                for sk, sv in raw_specs.items():
                    key_str = str(sk).strip()
                    if not key_str:
                        continue
                    if isinstance(sv, list):
                        vals = [str(x).strip() for x in sv if str(x).strip()]
                        if vals:
                            clean_specs[key_str] = vals
                    elif isinstance(sv, str) and sv.strip():
                        clean_specs[key_str] = [sv.strip()]
                parsed_json["target_specifications"] = clean_specs

            from app.services.trend_ai_service import AITrendAnalysis
            analysis = AITrendAnalysis.model_validate(parsed_json)
            analysis.provider = "ollama"
            analysis.is_fallback = False
            logger.info("Successfully generated AI trend understanding via Ollama (%s) for theme '%s'.", self.model_name, theme_key)
            return analysis

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as conn_err:
            raise LLMTransientError(
                f"Ollama connection unavailable or timed out: {sanitize_llm_error(str(conn_err))}"
            ) from conn_err
        except json.JSONDecodeError as j_err:
            raise LLMResponseValidationError(
                f"Failed to parse Ollama response as JSON: {sanitize_llm_error(str(j_err))}"
            ) from j_err
        except ValidationError as v_err:
            raise LLMResponseValidationError(
                f"Ollama JSON output failed AITrendAnalysis schema validation: {sanitize_llm_error(str(v_err))}"
            ) from v_err


# ============================================================================
# Centralized LLM Provider Manager
# ============================================================================

class LLMProviderManager:
    """Orchestrates primary and fallback LLM providers with automatic transient failover."""

    def __init__(
        self,
        main_provider: Optional[BaseLLMProvider] = None,
        fallback_provider: Optional[BaseLLMProvider] = None,
    ):
        main_type = os.getenv("LLM_MAIN_PROVIDER", "groq").strip().lower()
        fallback_type = os.getenv("LLM_FALLBACK_PROVIDER", "ollama").strip().lower()

        if main_provider is not None:
            self.main_provider = main_provider
        elif main_type == "groq":
            self.main_provider = GroqLLMProvider()
        else:
            self.main_provider = OllamaLLMProvider()

        if fallback_provider is not None:
            self.fallback_provider = fallback_provider
        elif fallback_type == "ollama":
            self.fallback_provider = OllamaLLMProvider()
        elif fallback_type == "groq":
            self.fallback_provider = GroqLLMProvider()
        else:
            self.fallback_provider = None

    def get_provider_status(self) -> Dict[str, Any]:
        """Return diagnostic status of configured providers without exposing secrets."""
        main_configured = self.main_provider.is_configured() if self.main_provider else False
        fallback_configured = self.fallback_provider.is_configured() if self.fallback_provider else False

        status: Dict[str, Any] = {
            "main_provider": {
                "name": self.main_provider.name if self.main_provider else None,
                "model": self.main_provider.model_name if self.main_provider else None,
                "configured": main_configured,
            },
            "fallback_provider": {
                "name": self.fallback_provider.name if self.fallback_provider else None,
                "model": self.fallback_provider.model_name if self.fallback_provider else None,
                "configured": fallback_configured,
            },
        }

        if hasattr(self.main_provider, "base_url"):
            status["main_provider"]["base_url"] = getattr(self.main_provider, "base_url")
        if hasattr(self.fallback_provider, "base_url"):
            status["fallback_provider"]["base_url"] = getattr(self.fallback_provider, "base_url")

        return status

    def complete_json_with_fallback(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1024,
        primary_timeout_seconds: Optional[float] = None,
        fallback_timeout_seconds: Optional[float] = None,
    ) -> tuple[Dict[str, Any], str, str, bool]:
        """Execute JSON completion via primary provider with automatic fallback.

        Returns:
            tuple: (parsed_json_dict, provider_name, model_name, is_fallback)
        Raises:
            LLMProviderError: If both primary and fallback providers fail.
        """
        last_error: Optional[Exception] = None

        if self.main_provider:
            if not self.main_provider.is_configured():
                logger.warning(
                    "Primary LLM provider '%s' is not configured. Falling back to '%s'.",
                    self.main_provider.name,
                    self.fallback_provider.name if self.fallback_provider else "none",
                )
            else:
                try:
                    data = self.main_provider.complete_json(
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        max_tokens=max_tokens,
                        timeout_seconds=primary_timeout_seconds,
                    )
                    return data, self.main_provider.name, self.main_provider.model_name, False
                except Exception as err:
                    last_error = err
                    logger.warning(
                        "Primary LLM provider '%s' JSON completion failed (%s): %s. Falling back to '%s'.",
                        self.main_provider.name,
                        err.__class__.__name__,
                        sanitize_llm_error(str(err)),
                        self.fallback_provider.name if self.fallback_provider else "none",
                    )

        if self.fallback_provider:
            if not self.fallback_provider.is_configured():
                logger.warning(
                    "Fallback LLM provider '%s' is not configured.",
                    self.fallback_provider.name,
                )
            else:
                try:
                    data = self.fallback_provider.complete_json(
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        max_tokens=max_tokens,
                        timeout_seconds=fallback_timeout_seconds,
                    )
                    return data, self.fallback_provider.name, self.fallback_provider.model_name, True
                except Exception as fb_err:
                    last_error = fb_err
                    logger.warning(
                        "Fallback LLM provider '%s' JSON completion failed (%s): %s.",
                        self.fallback_provider.name,
                        fb_err.__class__.__name__,
                        sanitize_llm_error(str(fb_err)),
                    )

        raise LLMProviderError(
            f"All LLM providers failed for JSON completion: {sanitize_llm_error(str(last_error))}"
        )

    def generate_trend_understanding(
        self,
        context_name: str,
        context_description: str,
        theme_key: str,
    ) -> Any:
        """Generate structured trend analysis with automated failover and deterministic safety."""
        # 1. Attempt Primary Provider
        if self.main_provider:
            if not self.main_provider.is_configured():
                logger.warning(
                    "Primary LLM provider '%s' is not configured. Falling back to '%s'.",
                    self.main_provider.name,
                    self.fallback_provider.name if self.fallback_provider else "deterministic",
                )
            else:
                try:
                    return self.main_provider.generate_trend_understanding(
                        context_name=context_name,
                        context_description=context_description,
                        theme_key=theme_key,
                    )
                except LLMAuthenticationError as auth_err:
                    logger.error(
                        "Primary LLM provider '%s' authentication failed: %s. Falling back to '%s'.",
                        self.main_provider.name,
                        sanitize_llm_error(str(auth_err)),
                        self.fallback_provider.name if self.fallback_provider else "deterministic",
                    )
                except (LLMTransientError, LLMResponseValidationError, LLMProviderError) as trans_err:
                    logger.warning(
                        "Primary LLM provider '%s' failed (%s): %s. Falling back to '%s'.",
                        self.main_provider.name,
                        trans_err.__class__.__name__,
                        sanitize_llm_error(str(trans_err)),
                        self.fallback_provider.name if self.fallback_provider else "deterministic",
                    )
                except Exception as unk_err:
                    logger.warning(
                        "Primary LLM provider '%s' encountered unexpected error: %s. Falling back to '%s'.",
                        self.main_provider.name,
                        sanitize_llm_error(str(unk_err)),
                        self.fallback_provider.name if self.fallback_provider else "deterministic",
                    )

        # 2. Attempt Fallback Provider (Ollama)
        if self.fallback_provider:
            if not self.fallback_provider.is_configured():
                logger.warning(
                    "Fallback LLM provider '%s' is not configured. Using deterministic Phase 1 fallback.",
                    self.fallback_provider.name,
                )
            else:
                try:
                    fallback_analysis = self.fallback_provider.generate_trend_understanding(
                        context_name=context_name,
                        context_description=context_description,
                        theme_key=theme_key,
                    )
                    fallback_analysis.is_fallback = True
                    return fallback_analysis
                except (LLMTransientError, LLMResponseValidationError, LLMProviderError, Exception) as fb_err:
                    logger.warning(
                        "Fallback LLM provider '%s' failed (%s): %s. Using deterministic Phase 1 fallback.",
                        self.fallback_provider.name,
                        fb_err.__class__.__name__,
                        sanitize_llm_error(str(fb_err)),
                    )

        # 3. Deterministic Phase 1 Fallback
        return self._deterministic_fallback(theme_key, context_name, context_description)

    def _deterministic_fallback(
        self,
        theme_key: str,
        context_name: str,
        context_description: str,
    ) -> Any:
        """Produce deterministic, high-quality fallback using Phase 1 theme catalog."""
        from app.services.trend_intelligence_service import DEFAULT_TREND_THEMES
        from app.services.trend_ai_service import AITrendAnalysis

        default_theme = DEFAULT_TREND_THEMES.get(theme_key)
        if default_theme:
            return AITrendAnalysis(
                theme_key=theme_key,
                theme_summary=f"Contextual market interest for {context_name}: {context_description}",
                target_categories=list(default_theme.target_categories),
                semantic_search_intents=list(default_theme.search_intents),
                target_keywords=list(default_theme.target_keywords),
                target_specifications=dict(default_theme.spec_affinities),
                confidence_score=0.85,
                is_fallback=True,
                provider="deterministic",
            )

        return AITrendAnalysis(
            theme_key=theme_key,
            theme_summary=f"Contextual potential demand for {context_name}.",
            target_categories=["fashion", "home-living", "electronics"],
            semantic_search_intents=[f"{context_name.lower()} essentials"],
            target_keywords=[context_name.lower(), "gift", "special", "seasonal"],
            target_specifications={},
            confidence_score=0.70,
            is_fallback=True,
            provider="deterministic",
        )


# Singleton factory
_llm_manager_instance: Optional[LLMProviderManager] = None


def get_llm_manager() -> LLMProviderManager:
    """Return the global singleton LLMProviderManager instance."""
    global _llm_manager_instance
    if _llm_manager_instance is None:
        _llm_manager_instance = LLMProviderManager()
    return _llm_manager_instance


def reset_llm_manager() -> None:
    """Reset the singleton instance (primarily for testing and re-configuration)."""
    global _llm_manager_instance
    _llm_manager_instance = None
    if os.path.exists(_env_path):
        load_dotenv(dotenv_path=_env_path, override=True)
    load_dotenv(override=True)
