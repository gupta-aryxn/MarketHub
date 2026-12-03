"""MarketHub AI-Powered Search Query Understanding & Relevance Validation Service.
==================================================================================
Integrates Groq (primary) and local Ollama qwen3:4b (fallback) via LLMProviderManager
into MarketHub's product discovery pipeline.

Capabilities:
1. Structured Query Intent Extraction (Pydantic-validated AIQueryIntent):
   - Understands English, Hindi, and Hinglish natural-language queries without giant
     hardcoded keyword dictionaries.
   - Extracts product type/entity, category slugs, subcategory, brand/model,
     attributes (color, size, material, connectivity, use_case, season), occasion,
     broad vs. specific intent, canonical English query, and confidence.
2. Thread-safe TTL + LRU Caching:
   - Repeated queries, pagination, sorting, and filter refinements reuse cached
     AI intent with zero redundant LLM calls.
   - Typeahead/keystroke mode (`allow_llm=False`) reads cache only and never triggers
     Groq/Ollama calls per keystroke.
3. Batch AI Candidate Relevance Validation:
   - Evaluates uncertain/borderline retrieved candidates in a single batch LLM call
     (never one call per product) to reject false positives such as "Silk Screen Print"
     for "saree" or "Neck Muffler" for "hoodie".
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, Field, ValidationError

from app.services.llm_provider import LLMProviderError, get_llm_manager, sanitize_llm_error

logger = logging.getLogger("markethub.ai_search")


# Authoritative MarketHub category slug <-> ID mapping
CATEGORY_SLUG_TO_ID: dict[str, int] = {
    "electronics": 1,
    "fashion": 2,
    "home-living": 3,
    "books-stationery": 4,
    "art-collectibles": 5,
    "high-end-audio": 52,
    "artisan-crafts": 53,
    "kitchen-dining": 1198,
}

CATEGORY_ID_TO_SLUG: dict[int, str] = {v: k for k, v in CATEGORY_SLUG_TO_ID.items()}

VALID_CATEGORY_SLUGS: tuple[str, ...] = tuple(CATEGORY_SLUG_TO_ID.keys())


# ============================================================================
# Pydantic Schemas
# ============================================================================

class AIQueryIntent(BaseModel):
    """Structured search intent extracted by Groq/Ollama."""

    product_type: Optional[str] = Field(
        default=None,
        description="Canonical singular product type/entity if specific (e.g. 'saree', 'hoodie', 'headphones'), else null",
    )
    category_slugs: List[str] = Field(
        default_factory=list,
        description="Relevant MarketHub category slugs from the valid catalog list",
    )
    subcategory: Optional[str] = Field(
        default=None,
        description="Relevant subcategory or department if clear",
    )
    brand_or_model: Optional[str] = Field(
        default=None,
        description="Explicitly requested brand or model name/number if present",
    )
    attributes: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="Requested attributes (color, size, material, connectivity, use_case, season, style)",
    )
    occasion_or_use: Optional[str] = Field(
        default=None,
        description="Intended occasion, purpose, or use case if stated",
    )
    intent_scope: Literal[
        "empty",
        "broad_category",
        "broad_thematic",
        "specific_product",
        "brand_model",
        "ambiguous",
        "direct",
    ] = Field(
        default="direct",
        description="Granularity of the user's shopping intent",
    )
    canonical_english_query: str = Field(
        default="",
        description="Clean, normalized English search query (translating Hindi/Hinglish and fixing typos)",
    )
    search_terms: List[str] = Field(
        default_factory=list,
        description="Relevant synonyms, inflections, or broad thematic product terms (never invent unrelated types)",
    )
    required_product_terms: List[str] = Field(
        default_factory=list,
        description="Strict product-type nouns/synonyms a matching product must represent when specific",
    )
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    is_ambiguous: bool = Field(default=False)
    extracted_min_price: Optional[float] = Field(default=None, ge=0)
    extracted_max_price: Optional[float] = Field(default=None, ge=0)

    # Operational diagnostics (populated by service, not LLM)
    provider: Optional[str] = Field(default=None)
    model: Optional[str] = Field(default=None)
    is_fallback: bool = Field(default=False)
    cache_hit: bool = Field(default=False)
    latency_ms: float = Field(default=0.0)


class AICandidateVerdict(BaseModel):
    """Relevance verdict for a single candidate product from batch evaluation."""

    id: int
    relevant: bool
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    reason: str = Field(default="")


class AIBatchRelevanceResult(BaseModel):
    """Batch relevance evaluation output for uncertain search candidates."""

    verdicts: List[AICandidateVerdict] = Field(default_factory=list)
    provider: Optional[str] = Field(default=None)
    model: Optional[str] = Field(default=None)
    is_fallback: bool = Field(default=False)
    cache_hit: bool = Field(default=False)
    latency_ms: float = Field(default=0.0)


# ============================================================================
# Thread-Safe TTL + LRU Cache
# ============================================================================

class _TTLLRUCache:
    """Bounded in-memory cache with per-entry TTL expiration."""

    def __init__(self, max_size: int = 512, ttl_seconds: float = 900.0):
        self._max_size = max_size
        self._ttl = ttl_seconds
        self._store: OrderedDict[Any, Tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Any) -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if now > expires_at:
                del self._store[key]
                return None
            self._store.move_to_end(key)
            return value

    def set(self, key: Any, value: Any) -> None:
        now = time.monotonic()
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (now + self._ttl, value)
            while len(self._store) > self._max_size:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


_QUERY_INTENT_CACHE = _TTLLRUCache(max_size=512, ttl_seconds=900.0)
_BATCH_RELEVANCE_CACHE = _TTLLRUCache(max_size=512, ttl_seconds=300.0)


def clear_ai_search_caches() -> None:
    """Clear in-memory AI query understanding and relevance caches (useful for testing)."""
    _QUERY_INTENT_CACHE.clear()
    _BATCH_RELEVANCE_CACHE.clear()


# ============================================================================
# Prompt Builders
# ============================================================================

_QUERY_SYSTEM_PROMPT = (
    "You are MarketHub's AI Search Query Understanding Engine. "
    "Analyze e-commerce shopper queries in English, Hindi, or Hinglish and output strict JSON. "
    "Never invent product types or attributes not supported by the query."
)


def _build_query_understanding_prompt(raw_query: str, category_id: int | None = None) -> str:
    cat_hint = (
        f"Active category filter: {CATEGORY_ID_TO_SLUG[category_id]} (id={category_id})"
        if category_id in CATEGORY_ID_TO_SLUG
        else "Active category filter: none"
    )
    return (
        f'Shopper query: "{raw_query}"\n'
        f"{cat_hint}\n\n"
        "MarketHub valid category_slugs:\n"
        "- electronics (phones, laptops, monitors, cameras, gaming peripherals, mice, keyboards, smartwatches)\n"
        "- fashion (clothing, apparel, jackets, coats, hoodies, sweaters, sarees, dresses, blouses, jeans, shoes, sunglasses, scarves)\n"
        "- home-living (furniture, beds, sofas, tables, benches, rugs, curtains, lamps, lighting, planters)\n"
        "- books-stationery (books, notebooks, journals, pens, stationery, wax seals, bookends)\n"
        "- art-collectibles (paintings, watercolors, silk screen prints, sculptures, amphoras, vintage chronometers, collectibles)\n"
        "- high-end-audio (headphones, earphones, earbuds, speakers, DACs, sound systems)\n"
        "- artisan-crafts (handmade stoneware vases, pottery, ceramics, hand-thrown vessels)\n"
        "- kitchen-dining (cutting boards, dinnerware, cookware, tableware, cutlery, mugs)\n\n"
        "Rules:\n"
        "1. Understand Hindi/Hinglish naturally (e.g. 'thand ke liye garam kapde' -> 'warm winter clothes', "
        "'sardi me pehenne ke kapde' -> 'winter clothes', 'chashma' -> 'sunglasses', 'joota' -> 'shoes').\n"
        "2. Fix obvious misspellings in canonical_english_query (e.g. 'headphnes' -> 'headphones', 'jackt' -> 'jacket').\n"
        "3. intent_scope:\n"
        "   - 'specific_product': user wants a specific item type (e.g. 'saree', 'hoodie', 'gaming mouse', 'headphones', 'silk blouse'). "
        "Set product_type and required_product_terms to true e-commerce synonyms/inflections and closely equivalent item nouns of that product type "
        "(so synonymous catalog titles match), while NEVER including unrelated product types "
        "(e.g. for 'hoodie': ['hoodie', 'hoodies', 'hooded sweatshirt'], NEVER 'jacket' or 'muffler'; "
        "for 'saree': ['saree', 'sarees', 'sari', 'saris'], NEVER 'silk screen print' or 'blouse').\n"
        "   - 'brand_model': user asks for a specific brand/model (e.g. 'iphone 17', 'zenith pro', 'nova studio').\n"
        "   - 'broad_thematic': user wants a seasonal/occasion/lifestyle group (e.g. 'winter clothing', 'thand k liye kapde', 'living room furniture'). "
        "Leave required_product_terms empty and list relevant product nouns in search_terms.\n"
        "   - 'broad_category': user browses a whole department (e.g. 'clothes', 'kapde', 'electronics', 'furniture').\n"
        "   - 'ambiguous': single-word query with multiple unrelated meanings (e.g. 'apple', 'notebook'). Set is_ambiguous=true.\n"
        "   - 'direct': other descriptive queries.\n"
        "4. Extract attributes ONLY for strict explicit specs (color, connectivity, use_case like 'gaming', or explicit material). "
        "Do NOT put soft descriptive/audience/dimension phrases (like 'for men', 'for chopping', 'for living room', '8-inch', 'tactile') into attributes; put those in occasion_or_use instead.\n"
        "5. Budget/Price extraction: If the query specifies a budget or price range (e.g. 'under 300', 'below 500', '500 ke andar', 'between 50 and 150', '100 se 300 ke beech'), "
        "extract numeric extracted_min_price and/or extracted_max_price, and strip the price words from canonical_english_query so product search stays clean.\n\n"
        "Return ONLY valid JSON matching this schema:\n"
        "{\n"
        '  "product_type": string or null,\n'
        '  "category_slugs": [string],\n'
        '  "subcategory": string or null,\n'
        '  "brand_or_model": string or null,\n'
        '  "attributes": {"color": [], "material": [], "connectivity": [], "use_case": [], "season": []},\n'
        '  "occasion_or_use": string or null,\n'
        '  "intent_scope": "specific_product" | "brand_model" | "broad_thematic" | "broad_category" | "ambiguous" | "direct",\n'
        '  "canonical_english_query": string,\n'
        '  "search_terms": [string],\n'
        '  "required_product_terms": [string],\n'
        '  "confidence": float (0.0 to 1.0),\n'
        '  "is_ambiguous": boolean,\n'
        '  "extracted_min_price": number or null,\n'
        '  "extracted_max_price": number or null\n'
        "}"
    )


_RELEVANCE_SYSTEM_PROMPT = (
    "You are MarketHub's AI Product Relevance Judge. "
    "Given a shopper's query and extracted intent, judge whether each candidate product genuinely matches. "
    "Reject false positives that merely share a surface word or are only related accessories/alternatives "
    "(e.g. 'Silk Screen Print' is art, NOT a 'saree'; 'Neck Muffler' is NOT a 'hoodie'; "
    "'Pour-Over Coffee Dripper' is a manual dripper, NOT an automatic 'coffee maker'). Output strict JSON only."
)


def _build_batch_relevance_prompt(
    raw_query: str,
    intent: Optional[AIQueryIntent],
    candidates: Sequence[Dict[str, Any]],
) -> str:
    intent_summary = {
        "canonical_query": intent.canonical_english_query if intent else raw_query,
        "product_type": intent.product_type if intent else None,
        "intent_scope": intent.intent_scope if intent else "direct",
        "expected_categories": intent.category_slugs if intent else [],
        "brand_or_model": intent.brand_or_model if intent else None,
        "attributes": intent.attributes if intent else {},
        "occasion_or_use": intent.occasion_or_use if intent else None,
    }
    return (
        f'Original shopper query: "{raw_query}"\n'
        f"Understood intent: {json.dumps(intent_summary, ensure_ascii=False)}\n\n"
        f"Candidate products ({len(candidates)}):\n"
        f"{json.dumps(list(candidates), ensure_ascii=False)}\n\n"
        "Instructions:\n"
        "- Mark relevant=true ONLY if the product genuinely fulfills the shopper's intent, product type, and requested attributes.\n"
        "- Mark relevant=false if the product is a different item type (e.g. art print for saree, muffler for hoodie, wrong device).\n"
        "- For broad thematic queries (like winter clothing), mark relevant=true for genuinely fitting items (jackets, coats, sweaters, hoodies, scarves, mufflers).\n\n"
        'Return ONLY valid JSON: {"verdicts": [{"id": int, "relevant": bool, "confidence": float, "reason": string}]}'
    )


# ============================================================================
# Normalization Helpers
# ============================================================================

def _coerce_attributes(raw_attrs: Any) -> Dict[str, List[str]]:
    if not isinstance(raw_attrs, dict):
        return {}
    cleaned: Dict[str, List[str]] = {}
    for k, v in raw_attrs.items():
        key = str(k).strip().lower()
        if not key:
            continue
        if isinstance(v, list):
            vals = [str(x).strip().lower() for x in v if str(x).strip()]
        elif isinstance(v, str) and v.strip():
            vals = [v.strip().lower()]
        else:
            vals = []
        if vals:
            cleaned[key] = vals
    return cleaned


def _clean_string_list(raw: Any, max_items: int = 16) -> List[str]:
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out: List[str] = []
    for item in raw:
        val = str(item).strip().lower()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
        if len(out) >= max_items:
            break
    return out


# ============================================================================
# Public AI Search Functions
# ============================================================================

def understand_query_with_ai(
    raw_query: str | None,
    category_id: int | None = None,
    allow_llm: bool = True,
) -> Optional[AIQueryIntent]:
    """Extract structured search intent using Groq (primary) + Ollama qwen3:4b (fallback).

    When `allow_llm=False` (e.g. live keystroke typeahead), returns cached intent if present
    and otherwise returns None without making any external LLM API call.
    """
    if not raw_query or not raw_query.strip():
        return None

    clean_key = " ".join(raw_query.strip().lower().split())
    if len(clean_key) < 2:
        return None

    cache_key = (clean_key, category_id)
    cached = _QUERY_INTENT_CACHE.get(cache_key)
    if cached is not None:
        return cached.model_copy(update={"cache_hit": True, "latency_ms": 0.0})

    if not allow_llm:
        return None

    if os.getenv("ENABLE_AI_SEARCH_UNDERSTANDING", "true").lower() not in ("true", "1", "yes"):
        return None

    primary_timeout = float(os.getenv("SEARCH_GROQ_TIMEOUT_SECONDS", "8.0"))
    fallback_timeout = float(os.getenv("SEARCH_OLLAMA_TIMEOUT_SECONDS", "25.0"))

    started = time.perf_counter()
    try:
        manager = get_llm_manager()
        raw_json, provider_name, model_name, is_fallback = manager.complete_json_with_fallback(
            system_prompt=_QUERY_SYSTEM_PROMPT,
            user_prompt=_build_query_understanding_prompt(raw_query.strip(), category_id=category_id),
            max_tokens=1536,
            primary_timeout_seconds=primary_timeout,
            fallback_timeout_seconds=fallback_timeout,
        )
    except LLMProviderError as exc:
        logger.warning("AI query understanding unavailable (%s); using deterministic fallback.", sanitize_llm_error(str(exc)))
        return None
    except Exception as exc:
        logger.warning("Unexpected error in AI query understanding: %s", sanitize_llm_error(str(exc)))
        return None

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    try:
        valid_slugs = [
            s for s in _clean_string_list(raw_json.get("category_slugs"), max_items=8)
            if s in CATEGORY_SLUG_TO_ID
        ]
        canonical = str(raw_json.get("canonical_english_query") or clean_key).strip().lower()
        search_terms = _clean_string_list(raw_json.get("search_terms"), max_items=15)
        if canonical and canonical not in search_terms:
            search_terms.insert(0, canonical)

        def _opt_price(val: Any) -> Optional[float]:
            if val is None or isinstance(val, bool):
                return None
            try:
                num = float(val)
                return num if num >= 0 else None
            except (ValueError, TypeError):
                return None

        ext_min = _opt_price(raw_json.get("extracted_min_price"))
        ext_max = _opt_price(raw_json.get("extracted_max_price"))
        if ext_min is not None and ext_max is not None and ext_min > ext_max:
            ext_min, ext_max = None, None

        payload = {
            "product_type": str(raw_json["product_type"]).strip().lower() if raw_json.get("product_type") else None,
            "category_slugs": valid_slugs,
            "subcategory": str(raw_json["subcategory"]).strip().lower() if raw_json.get("subcategory") else None,
            "brand_or_model": str(raw_json["brand_or_model"]).strip().lower() if raw_json.get("brand_or_model") else None,
            "attributes": _coerce_attributes(raw_json.get("attributes")),
            "occasion_or_use": str(raw_json["occasion_or_use"]).strip().lower() if raw_json.get("occasion_or_use") else None,
            "intent_scope": raw_json.get("intent_scope") or "direct",
            "canonical_english_query": canonical,
            "search_terms": search_terms,
            "required_product_terms": _clean_string_list(raw_json.get("required_product_terms"), max_items=10),
            "confidence": float(raw_json.get("confidence", 0.85)),
            "is_ambiguous": bool(raw_json.get("is_ambiguous", False)),
            "extracted_min_price": ext_min,
            "extracted_max_price": ext_max,
            "provider": provider_name,
            "model": model_name,
            "is_fallback": is_fallback,
            "cache_hit": False,
            "latency_ms": elapsed_ms,
        }
        intent = AIQueryIntent.model_validate(payload)
        _QUERY_INTENT_CACHE.set(cache_key, intent)
        logger.info(
            "AI query understanding: q=%r scope=%s provider=%s fallback=%s conf=%.2f latency=%.1fms",
            clean_key,
            intent.intent_scope,
            provider_name,
            is_fallback,
            intent.confidence,
            elapsed_ms,
        )
        return intent
    except (ValidationError, ValueError, TypeError) as val_err:
        logger.warning("AIQueryIntent validation failed: %s", sanitize_llm_error(str(val_err)))
        return None


def evaluate_candidates_with_ai(
    raw_query: str,
    intent: Optional[AIQueryIntent],
    candidates: Sequence[Any],
    allow_llm: bool = True,
    max_candidates: int = 20,
) -> Optional[AIBatchRelevanceResult]:
    """Evaluate uncertain candidate products in ONE batch LLM call (Groq primary, Ollama fallback)."""
    if not allow_llm or not candidates or not raw_query.strip():
        return None

    if os.getenv("ENABLE_AI_RELEVANCE_JUDGE", "true").lower() not in ("true", "1", "yes"):
        return None

    trimmed = list(candidates)[:max_candidates]
    compact_candidates = [
        {
            "id": int(getattr(c, "id")),
            "name": str(getattr(c, "name", "") or "")[:120],
            "category": str(getattr(c, "category_name", None) or getattr(c, "category", "") or "")[:60],
            "description": str(getattr(c, "description", "") or "")[:140],
        }
        for c in trimmed
    ]
    cand_ids = tuple(c["id"] for c in compact_candidates)
    norm_q = (intent.canonical_english_query if intent else raw_query).strip().lower()
    cache_key = (norm_q, cand_ids)

    cached = _BATCH_RELEVANCE_CACHE.get(cache_key)
    if cached is not None:
        return cached.model_copy(update={"cache_hit": True, "latency_ms": 0.0})

    primary_timeout = float(os.getenv("SEARCH_GROQ_TIMEOUT_SECONDS", "8.0"))
    fallback_timeout = float(os.getenv("SEARCH_OLLAMA_TIMEOUT_SECONDS", "25.0"))

    started = time.perf_counter()
    try:
        manager = get_llm_manager()
        raw_json, provider_name, model_name, is_fallback = manager.complete_json_with_fallback(
            system_prompt=_RELEVANCE_SYSTEM_PROMPT,
            user_prompt=_build_batch_relevance_prompt(raw_query.strip(), intent, compact_candidates),
            max_tokens=1536,
            primary_timeout_seconds=primary_timeout,
            fallback_timeout_seconds=fallback_timeout,
        )
    except LLMProviderError as exc:
        logger.warning("AI batch relevance judge unavailable: %s", sanitize_llm_error(str(exc)))
        return None
    except Exception as exc:
        logger.warning("Unexpected error in AI batch relevance judge: %s", sanitize_llm_error(str(exc)))
        return None

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)

    try:
        raw_verdicts = raw_json.get("verdicts", [])
        if not isinstance(raw_verdicts, list):
            return None
        verdicts = [AICandidateVerdict.model_validate(v) for v in raw_verdicts if isinstance(v, dict)]
        result = AIBatchRelevanceResult(
            verdicts=verdicts,
            provider=provider_name,
            model=model_name,
            is_fallback=is_fallback,
            cache_hit=False,
            latency_ms=elapsed_ms,
        )
        _BATCH_RELEVANCE_CACHE.set(cache_key, result)
        return result
    except (ValidationError, ValueError, TypeError) as val_err:
        logger.warning("AIBatchRelevanceResult validation failed: %s", sanitize_llm_error(str(val_err)))
        return None
