"""MarketHub Embedding Generation & Vector Similarity Module.
=========================================================
Provides:
- Robust cosine similarity calculation in pure Python with Euclidean L2 normalization,
  zero-division guards, dimension mismatch handling, and numerical clamping.
- Abstract BaseEmbeddingProvider interface for query and document embedding generation.
- Production-ready REST integrations for Gemini (text-embedding-004) and OpenAI (text-embedding-3-small)
  using existing runtime libraries (httpx / requests) without adding new external package dependencies.
- UnavailableEmbeddingProvider fallback when API keys are unconfigured, exposing clear diagnostic
  guidance without raising unhandled exceptions or printing credentials.
- Configurable singleton factory get_embedding_provider().
"""

from __future__ import annotations

import abc
import logging
import math
import os
import time
from collections import OrderedDict
from typing import Sequence
from urllib.parse import urlparse

from dotenv import load_dotenv

# Ensure environment variables are loaded
_ENV_PATH = os.path.join(os.path.dirname(__file__), ".env")
load_dotenv(dotenv_path=_ENV_PATH)
load_dotenv()

logger = logging.getLogger("markethub.embeddings")


def cosine_similarity(
    vec1: Sequence[float] | None,
    vec2: Sequence[float] | None,
) -> float:
    """Calculate the cosine similarity between two numeric vectors in pure Python.

    Formula:
        cos(u, v) = (u . v) / (||u||_2 * ||v||_2)

    Guarantees:
    - Pure Python implementation (requires no NumPy or pgvector dependency).
    - Returns 0.0 if either vector is None, empty, or all zeros.
    - Guards against dimension mismatch (logs warning and returns 0.0).
    - Prevents division by zero with an epsilon guard (1e-9).
    - Clamps the output between -1.0 and 1.0 to eliminate floating-point rounding errors.
    """
    if vec1 is None or vec2 is None:
        return 0.0

    len1 = len(vec1)
    len2 = len(vec2)

    if len1 == 0 or len2 == 0:
        return 0.0

    if len1 != len2:
        logger.warning(
            "Vector dimension mismatch in cosine_similarity: len(vec1)=%d, len(vec2)=%d",
            len1,
            len2,
        )
        return 0.0

    dot_product = 0.0
    norm_sq1 = 0.0
    norm_sq2 = 0.0

    for u, v in zip(vec1, vec2):
        u_val = float(u)
        v_val = float(v)
        dot_product += u_val * v_val
        norm_sq1 += u_val * u_val
        norm_sq2 += v_val * v_val

    if norm_sq1 <= 1e-9 or norm_sq2 <= 1e-9:
        return 0.0

    norm1 = math.sqrt(norm_sq1)
    norm2 = math.sqrt(norm_sq2)

    similarity = dot_product / (norm1 * norm2)

    # Clamp to [-1.0, 1.0] to handle floating-point precision anomalies
    return max(-1.0, min(1.0, similarity))


class EmbeddingProviderError(Exception):
    """Base exception for embedding provider operations."""
    pass


class EmbeddingProviderNotConfiguredError(EmbeddingProviderError):
    """Raised when an embedding operation is attempted but the provider lacks configuration."""
    pass


class BaseEmbeddingProvider(abc.ABC):
    """Abstract interface defining an embedding model provider."""

    @property
    @abc.abstractmethod
    def provider_name(self) -> str:
        """Name of the embedding provider (e.g., 'gemini', 'openai')."""
        ...

    @property
    @abc.abstractmethod
    def model_name(self) -> str:
        """Name of the underlying embedding model (e.g., 'text-embedding-004')."""
        ...

    @property
    @abc.abstractmethod
    def dimensions(self) -> int:
        """Expected output vector dimensionality."""
        ...

    @abc.abstractmethod
    def is_configured(self) -> bool:
        """Return True if required API keys and settings are present."""
        ...

    @abc.abstractmethod
    def generate_query_embedding(self, query: str) -> list[float]:
        """Generate a dense vector embedding for a search query string.

        Args:
            query: Normalized user query text.

        Returns:
            list[float]: Normalized vector embedding.

        Raises:
            EmbeddingProviderNotConfiguredError: If provider is not properly configured.
            EmbeddingProviderError: If remote API call fails.
        """
        ...

    @abc.abstractmethod
    def generate_document_embedding(self, text: str) -> list[float]:
        """Generate a dense vector embedding for a product document.

        Args:
            text: Structured product text (e.g., name + category + description).

        Returns:
            list[float]: Normalized vector embedding.
        """
        ...

    def generate_documents_batch(self, texts: list[str]) -> list[list[float]]:
        """Batch generate dense vector embeddings for multiple documents.

        Default implementation falls back to sequential single-item calls.
        Providers supporting native batching can override this method.
        """
        return [self.generate_document_embedding(t) for t in texts]


class GeminiEmbeddingProvider(BaseEmbeddingProvider):
    """Google Gemini text embedding provider using text-embedding-004.

    Communicates via Google's standard REST API using httpx or requests without
    requiring the heavy google-generativeai SDK.
    """

    DEFAULT_MODEL = "text-embedding-004"
    DEFAULT_DIMENSIONS = 768

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
    ):
        self._api_key = api_key or os.getenv("GEMINI_API_KEY", "").strip()
        self._model = model or os.getenv("EMBEDDING_MODEL", self.DEFAULT_MODEL).strip()
        self._dimensions = self.DEFAULT_DIMENSIONS

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _call_rest_api(self, text: str, task_type: str = "RETRIEVAL_QUERY") -> list[float]:
        """Call Gemini embedContent REST endpoint securely."""
        if not self.is_configured():
            raise EmbeddingProviderNotConfiguredError(
                "GeminiEmbeddingProvider is unconfigured: GEMINI_API_KEY is missing from backend/.env."
            )

        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self._model}:embedContent"
        )
        params = {"key": self._api_key}
        payload = {
            "model": f"models/{self._model}",
            "content": {
                "parts": [{"text": text}],
            },
            "taskType": task_type,
        }

        try:
            # Prefer httpx if available, fallback to requests
            import httpx
            with httpx.Client(timeout=10.0) as client:
                response = client.post(endpoint, params=params, json=payload)
                if response.status_code != 200:
                    logger.error(
                        "Gemini embedding API error: status %d (endpoint=%s)",
                        response.status_code,
                        self._model,
                    )
                    raise EmbeddingProviderError(
                        f"Gemini API returned HTTP {response.status_code}: {response.text[:200]}"
                    )
                data = response.json()
        except ImportError:
            import requests
            response = requests.post(endpoint, params=params, json=payload, timeout=10.0)
            if response.status_code != 200:
                logger.error(
                    "Gemini embedding API error: status %d",
                    response.status_code,
                )
                raise EmbeddingProviderError(
                    f"Gemini API returned HTTP {response.status_code}: {response.text[:200]}"
                )
            data = response.json()
        except Exception as exc:
            logger.error("Gemini embedding network exception: %s", exc)
            raise EmbeddingProviderError(f"Gemini embedding request failed: {exc}") from exc

        values = data.get("embedding", {}).get("values")
        if not values or not isinstance(values, list):
            raise EmbeddingProviderError(f"Unexpected response format from Gemini: {data}")

        return [float(x) for x in values]

    def generate_query_embedding(self, query: str) -> list[float]:
        return self._call_rest_api(query, task_type="RETRIEVAL_QUERY")

    def generate_document_embedding(self, text: str) -> list[float]:
        return self._call_rest_api(text, task_type="RETRIEVAL_DOCUMENT")


class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    """OpenAI text embedding provider using text-embedding-3-small.

    Communicates via OpenAI's standard REST API using httpx or requests without
    requiring the openai Python SDK.
    """

    DEFAULT_MODEL = "text-embedding-3-small"
    DEFAULT_DIMENSIONS = 1536

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
    ):
        self._api_key = api_key or os.getenv("OPENAI_API_KEY", "").strip()
        self._model = model or os.getenv("EMBEDDING_MODEL", self.DEFAULT_MODEL).strip()
        self._dimensions = self.DEFAULT_DIMENSIONS

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _call_rest_api(self, text: str) -> list[float]:
        """Call OpenAI embeddings REST endpoint securely."""
        if not self.is_configured():
            raise EmbeddingProviderNotConfiguredError(
                "OpenAIEmbeddingProvider is unconfigured: OPENAI_API_KEY is missing from backend/.env."
            )

        endpoint = "https://api.openai.com/v1/embeddings"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "input": text,
            "model": self._model,
        }

        try:
            import httpx
            with httpx.Client(timeout=10.0) as client:
                response = client.post(endpoint, headers=headers, json=payload)
                if response.status_code != 200:
                    logger.error("OpenAI embedding API error: status %d", response.status_code)
                    raise EmbeddingProviderError(
                        f"OpenAI API returned HTTP {response.status_code}: {response.text[:200]}"
                    )
                data = response.json()
        except ImportError:
            import requests
            response = requests.post(endpoint, headers=headers, json=payload, timeout=10.0)
            if response.status_code != 200:
                logger.error("OpenAI embedding API error: status %d", response.status_code)
                raise EmbeddingProviderError(
                    f"OpenAI API returned HTTP {response.status_code}: {response.text[:200]}"
                )
            data = response.json()
        except Exception as exc:
            logger.error("OpenAI embedding network exception: %s", exc)
            raise EmbeddingProviderError(f"OpenAI embedding request failed: {exc}") from exc

        results = data.get("data")
        if not results or not isinstance(results, list):
            raise EmbeddingProviderError(f"Unexpected response format from OpenAI: {data}")

        embedding = results[0].get("embedding")
        if not embedding or not isinstance(embedding, list):
            raise EmbeddingProviderError(f"No embedding returned by OpenAI: {data}")

        return [float(x) for x in embedding]

    def generate_query_embedding(self, query: str) -> list[float]:
        return self._call_rest_api(query)

    def generate_document_embedding(self, text: str) -> list[float]:
        return self._call_rest_api(text)


class NvidiaEmbeddingProvider(BaseEmbeddingProvider):
    """NVIDIA NIM text embedding provider using OpenAI-compatible REST API.

    Communicates with NVIDIA's NIM embedding endpoint (https://integrate.api.nvidia.com/v1/embeddings)
    using models such as nvidia/nemotron-3.5-embed-1b.
    """

    DEFAULT_MODEL = "nvidia/nemotron-3.5-embed-1b"
    DEFAULT_BASE_URL = "https://integrate.api.nvidia.com/v1"
    DEFAULT_DIMENSIONS = 2048

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        dimensions: int | None = None,
    ):
        self._api_key = api_key or os.getenv("NVIDIA_API_KEY", "").strip()
        self._base_url = (base_url or os.getenv("NVIDIA_BASE_URL", self.DEFAULT_BASE_URL)).strip().rstrip("/")
        self._model = model or os.getenv("EMBEDDING_MODEL", self.DEFAULT_MODEL).strip()
        self._dimensions = dimensions or int(os.getenv("EMBEDDING_DIMENSIONS", str(self.DEFAULT_DIMENSIONS)))
        self._http_client = None
        self._query_cache: OrderedDict[str, tuple[float, list[float]]] = OrderedDict()

    @property
    def provider_name(self) -> str:
        return "nvidia"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def _call_rest_api(self, text: str, input_type: str = "passage") -> list[float]:
        """Call NVIDIA NIM embeddings endpoint securely."""
        if not self.is_configured():
            raise EmbeddingProviderNotConfiguredError(
                "NvidiaEmbeddingProvider is unconfigured: NVIDIA_API_KEY is missing from backend/.env."
            )

        endpoint = f"{self._base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "input": [text],
            "model": self._model,
            "encoding_format": "float",
            "input_type": input_type,
            "truncate": "END",
        }

        try:
            import httpx
            with httpx.Client(timeout=20.0) as client:
                response = client.post(endpoint, headers=headers, json=payload)
                if response.status_code != 200:
                    logger.error("NVIDIA embedding API error: status %d", response.status_code)
                    raise EmbeddingProviderError(
                        f"NVIDIA API returned HTTP {response.status_code}: {response.text[:200]}"
                    )
                data = response.json()
        except ImportError:
            import requests
            response = requests.post(endpoint, headers=headers, json=payload, timeout=20.0)
            if response.status_code != 200:
                logger.error("NVIDIA embedding API error: status %d", response.status_code)
                raise EmbeddingProviderError(
                    f"NVIDIA API returned HTTP {response.status_code}: {response.text[:200]}"
                )
            data = response.json()
        except Exception as exc:
            logger.error("NVIDIA embedding network exception: %s", exc)
            raise EmbeddingProviderError(f"NVIDIA embedding request failed: {exc}") from exc

        results = data.get("data")
        if not results or not isinstance(results, list):
            raise EmbeddingProviderError(f"Unexpected response format from NVIDIA: {data}")

        embedding = results[0].get("embedding")
        if not embedding or not isinstance(embedding, list):
            raise EmbeddingProviderError(f"No embedding returned by NVIDIA: {data}")

        if len(embedding) != self._dimensions:
            self._dimensions = len(embedding)

        return [float(x) for x in embedding]

    def generate_query_embedding(self, query: str) -> list[float]:
        return self._call_rest_api(query, input_type="query")

    def generate_document_embedding(self, text: str) -> list[float]:
        return self._call_rest_api(text, input_type="passage")

    def generate_documents_batch(self, texts: list[str]) -> list[list[float]]:
        """Batch generate embeddings for multiple texts in a single HTTP request."""
        if not texts:
            return []
        if not self.is_configured():
            raise EmbeddingProviderNotConfiguredError(
                "NvidiaEmbeddingProvider is unconfigured: NVIDIA_API_KEY is missing from backend/.env."
            )

        endpoint = f"{self._base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "input": texts,
            "model": self._model,
            "encoding_format": "float",
            "input_type": "passage",
            "truncate": "END",
        }

        try:
            import httpx
            with httpx.Client(timeout=30.0) as client:
                response = client.post(endpoint, headers=headers, json=payload)
                if response.status_code != 200:
                    logger.error("NVIDIA batch embedding API error: status %d", response.status_code)
                    raise EmbeddingProviderError(
                        f"NVIDIA API returned HTTP {response.status_code}: {response.text[:200]}"
                    )
                data = response.json()
        except ImportError:
            import requests
            response = requests.post(endpoint, headers=headers, json=payload, timeout=30.0)
            if response.status_code != 200:
                logger.error("NVIDIA batch embedding API error: status %d", response.status_code)
                raise EmbeddingProviderError(
                    f"NVIDIA API returned HTTP {response.status_code}: {response.text[:200]}"
                )
            data = response.json()
        except Exception as exc:
            logger.error("NVIDIA batch embedding network exception: %s", exc)
            raise EmbeddingProviderError(f"NVIDIA batch embedding request failed: {exc}") from exc

        results = data.get("data")
        if not results or not isinstance(results, list):
            raise EmbeddingProviderError(f"Unexpected response format from NVIDIA: {data}")

        sorted_results = sorted(results, key=lambda x: x.get("index", 0))
        embeddings = [[float(v) for v in item["embedding"]] for item in sorted_results]

        if embeddings and len(embeddings[0]) != self._dimensions:
            self._dimensions = len(embeddings[0])

        return embeddings


class OllamaEmbeddingProvider(BaseEmbeddingProvider):
    """Local Ollama embedding provider using nomic-embed-text.

    Generates dense vector embeddings locally via Ollama's REST API (/api/embed).
    Zero cloud API keys, zero external cost, runs fully on local hardware.
    """

    DEFAULT_MODEL = "nomic-embed-text:latest"
    DEFAULT_BASE_URL = "http://localhost:11434"
    DEFAULT_DIMENSIONS = 768

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        dimensions: int | None = None,
    ):
        self._base_url = (
            base_url
            or os.getenv("OLLAMA_BASE_URL", self.DEFAULT_BASE_URL)
        ).strip().rstrip("/")
        self._model = (
            model
            or os.getenv("OLLAMA_EMBED_MODEL")
            or os.getenv("EMBEDDING_MODEL", self.DEFAULT_MODEL)
        ).strip()
        self._dimensions = dimensions or int(os.getenv("EMBEDDING_DIMENSIONS", str(self.DEFAULT_DIMENSIONS)))
        self._http_client = None
        self._query_cache: OrderedDict[str, tuple[float, list[float]]] = OrderedDict()

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def is_configured(self) -> bool:
        return bool(self._base_url and self._model)

    def _call_embed_api(self, text_or_texts: str | list[str]) -> list[list[float]]:
        """Call Ollama /api/embed endpoint with resilient fallback to urllib."""
        if not self.is_configured():
            raise EmbeddingProviderNotConfiguredError(
                "OllamaEmbeddingProvider is unconfigured: base_url or model is missing."
            )

        endpoint = f"{self._base_url}/api/embed"
        payload = {
            "model": self._model,
            "input": text_or_texts,
        }

        try:
            import httpx
            if self._http_client is None:
                self._http_client = httpx.Client(
                    timeout=httpx.Timeout(connect=2.0, read=10.0, write=5.0, pool=2.0),
                    limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
                )
            response = self._http_client.post(endpoint, json=payload)
            if response.status_code != 200:
                logger.error(
                    "Ollama embed API error: status %d (%s)",
                    response.status_code,
                    response.text[:200],
                )
                raise EmbeddingProviderError(
                    f"Ollama API returned HTTP {response.status_code}: {response.text[:200]}"
                )
            data = response.json()
        except ImportError:
            import json
            import urllib.request
            if urlparse(endpoint).scheme not in ("http", "https"):
                raise EmbeddingProviderError("Unsupported URL scheme for Ollama endpoint")
            req_data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                endpoint,
                data=req_data,
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=30.0) as resp:
                    if resp.status != 200:
                        raise EmbeddingProviderError(f"Ollama API returned HTTP {resp.status}")
                    data = json.loads(resp.read().decode("utf-8"))
            except Exception as exc:
                logger.error("Ollama embedding connection error via urllib: %s", exc)
                raise EmbeddingProviderError(f"Ollama embed request failed: {exc}") from exc
        except Exception as exc:
            logger.error("Ollama embedding network exception: %s", exc)
            raise EmbeddingProviderError(f"Ollama embed request failed: {exc}") from exc

        embeddings = data.get("embeddings")
        if not embeddings or not isinstance(embeddings, list):
            raise EmbeddingProviderError(f"Unexpected response format from Ollama: {data}")

        if embeddings and len(embeddings[0]) != self._dimensions:
            self._dimensions = len(embeddings[0])

        return [[float(x) for x in emb] for emb in embeddings]

    def generate_query_embedding(self, query: str) -> list[float]:
        key = query.strip().lower()
        now = time.monotonic()
        cached = self._query_cache.get(key)
        if cached is not None:
            if (now - cached[0]) < 300.0:
                self._query_cache.move_to_end(key)
                return cached[1]
            self._query_cache.pop(key, None)
        results = self._call_embed_api(query)
        if not results:
            raise EmbeddingProviderError("Ollama returned empty embedding list for query")
        vec = results[0]
        if len(self._query_cache) >= 256:
            self._query_cache.popitem(last=False)
        self._query_cache[key] = (now, vec)
        self._query_cache.move_to_end(key)
        return vec

    def generate_document_embedding(self, text: str) -> list[float]:
        results = self._call_embed_api(text)
        if not results:
            raise EmbeddingProviderError("Ollama returned empty embedding list for document")
        return results[0]

    def generate_documents_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return self._call_embed_api(texts)


class UnavailableEmbeddingProvider(BaseEmbeddingProvider):
    """Fallback provider when no valid embedding credentials are configured.

    Prevents application crashes, reports clear diagnostic status, and guarantees
    that unconfigured providers gracefully return empty semantic results.
    """

    def __init__(
        self,
        provider_name: str = "unavailable",
        reason: str = "Embedding API credentials not configured in backend/.env",
    ):
        self._provider_name = provider_name
        self._reason = reason

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def model_name(self) -> str:
        return "none"

    @property
    def dimensions(self) -> int:
        return 0

    @property
    def reason(self) -> str:
        return self._reason

    def is_configured(self) -> bool:
        return False

    def generate_query_embedding(self, query: str) -> list[float]:
        raise EmbeddingProviderNotConfiguredError(self._reason)

    def generate_document_embedding(self, text: str) -> list[float]:
        raise EmbeddingProviderNotConfiguredError(self._reason)


# Provider singleton and lock
_provider_instance: BaseEmbeddingProvider | None = None


def reset_embedding_provider() -> None:
    """Reset the singleton embedding provider instance (for testing and re-configuration)."""
    global _provider_instance
    _provider_instance = None


def get_embedding_provider() -> BaseEmbeddingProvider:
    """Return the configured singleton embedding provider.

    Resolution order:
    1. Reads EMBEDDING_PROVIDER from environment (supports 'ollama', 'nvidia', 'gemini', 'openai').
    2. Auto-detects based on available config (prefers local Ollama when configured).
    3. If unconfigured, returns an UnavailableEmbeddingProvider with clear diagnostic info.
    """
    global _provider_instance
    if _provider_instance is not None:
        return _provider_instance

    target_provider = os.getenv("EMBEDDING_PROVIDER", "").strip().lower()

    # Auto-detect provider if unspecified
    if not target_provider:
        if os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_EMBED_MODEL"):
            target_provider = "ollama"
        elif os.getenv("NVIDIA_API_KEY"):
            target_provider = "nvidia"
        elif os.getenv("GEMINI_API_KEY"):
            target_provider = "gemini"
        elif os.getenv("OPENAI_API_KEY"):
            target_provider = "openai"
        else:
            target_provider = "ollama"

    if target_provider == "ollama":
        provider = OllamaEmbeddingProvider()
        if provider.is_configured():
            _provider_instance = provider
            logger.info(
                "Initialized OllamaEmbeddingProvider (model: %s, url: %s, dims: %d)",
                _provider_instance.model_name,
                provider._base_url,
                _provider_instance.dimensions,
            )
        else:
            _provider_instance = UnavailableEmbeddingProvider(
                provider_name="ollama",
                reason=(
                    "Ollama is unconfigured. Set OLLAMA_BASE_URL (default: http://localhost:11434) "
                    "and ensure nomic-embed-text is pulled."
                ),
            )
            logger.info("Semantic vector search disabled: %s", _provider_instance.reason)

    elif target_provider == "nvidia":
        nvidia_key = os.getenv("NVIDIA_API_KEY", "").strip()
        if nvidia_key:
            _provider_instance = NvidiaEmbeddingProvider(api_key=nvidia_key)
            logger.info("Initialized NvidiaEmbeddingProvider (model: %s)", _provider_instance.model_name)
        else:
            _provider_instance = UnavailableEmbeddingProvider(
                provider_name="nvidia",
                reason=(
                    "NVIDIA_API_KEY is not set in backend/.env. "
                    "Set NVIDIA_API_KEY to enable dense vector semantic search."
                ),
            )
            logger.info("Semantic vector search disabled: %s", _provider_instance.reason)

    elif target_provider == "gemini":
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        if gemini_key:
            _provider_instance = GeminiEmbeddingProvider(api_key=gemini_key)
            logger.info("Initialized GeminiEmbeddingProvider (model: %s)", _provider_instance.model_name)
        else:
            _provider_instance = UnavailableEmbeddingProvider(
                provider_name="gemini",
                reason=(
                    "GEMINI_API_KEY is not set in backend/.env. "
                    "Set GEMINI_API_KEY to enable dense vector semantic search."
                ),
            )
            logger.info("Semantic vector search disabled: %s", _provider_instance.reason)

    elif target_provider == "openai":
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        if openai_key:
            _provider_instance = OpenAIEmbeddingProvider(api_key=openai_key)
            logger.info("Initialized OpenAIEmbeddingProvider (model: %s)", _provider_instance.model_name)
        else:
            _provider_instance = UnavailableEmbeddingProvider(
                provider_name="openai",
                reason=(
                    "OPENAI_API_KEY is not set in backend/.env. "
                    "Set OPENAI_API_KEY to enable dense vector semantic search."
                ),
            )
            logger.info("Semantic vector search disabled: %s", _provider_instance.reason)

    else:
        _provider_instance = UnavailableEmbeddingProvider(
            provider_name=target_provider,
            reason=f"Unsupported EMBEDDING_PROVIDER '{target_provider}'. Supported values: ollama, nvidia, gemini, openai.",
        )
        logger.warning(_provider_instance.reason)

    return _provider_instance

