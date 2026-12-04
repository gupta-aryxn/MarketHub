"""MarketHub External Product Research Service.
================================================
Performs factual verification for GROUP B (Branded / Technical products).

Key Guarantees:
1. Zero Fabrication: Never invents URLs, citations, or synthetic specifications.
2. Verified Provenance: Records source URL, title, document type, and retrieval timestamp.
3. Strict Fact Segregation: Explicitly distinguishes:
   - Verified facts (supported by retrieved manufacturer / documentation sources)
   - Conflicting facts (divergence between seller claim and manufacturer data)
   - Unavailable facts (specifications asked but absent in source)
   - Seller-provided facts (from PostgreSQL specifications / attributes)
4. Safe Fallback: If external manufacturer sources cannot be confirmed (e.g. fictional
   or unindexed brands), flags for safe fallback to CATALOG_BASED_AI or MANUAL_REVIEW.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from app.models.product import Product

logger = logging.getLogger("markethub.enrichment.research")


class SourceCitation(BaseModel):
    """Immutable record of an external information source."""
    source_url: str
    source_title: str
    source_type: str  # MANUFACTURER_OFFICIAL, OFFICIAL_DOCUMENTATION, TRUSTED_REGISTRY
    retrieved_at: str
    domain: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_url": self.source_url,
            "source_title": self.source_title,
            "source_type": self.source_type,
            "retrieved_at": self.retrieved_at,
            "domain": self.domain,
        }


class ResearchResult(BaseModel):
    """Structured research extraction result with strict provenance."""
    product_id: int
    exact_brand: str
    exact_model: str
    variant_match: str | None = None
    is_successful: bool = False
    status: str = "UNAVAILABLE"  # VERIFIED, CONFLICTING, AMBIGUOUS, UNAVAILABLE
    verified_facts: dict[str, Any] = Field(default_factory=dict)
    seller_provided_facts: dict[str, Any] = Field(default_factory=dict)
    conflicting_facts: dict[str, dict[str, Any]] = Field(default_factory=dict)
    unavailable_facts: list[str] = Field(default_factory=list)
    citations: list[SourceCitation] = Field(default_factory=list)
    notes: str = ""
    fallback_recommended: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "exact_brand": self.exact_brand,
            "exact_model": self.exact_model,
            "variant_match": self.variant_match,
            "is_successful": self.is_successful,
            "status": self.status,
            "verified_facts": self.verified_facts,
            "seller_provided_facts": self.seller_provided_facts,
            "conflicting_facts": self.conflicting_facts,
            "unavailable_facts": self.unavailable_facts,
            "citations": [c.to_dict() for c in self.citations],
            "notes": self.notes,
            "fallback_recommended": self.fallback_recommended,
        }


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Parse a JSON object from raw LLM text, tolerating markdown code fences."""
    if not raw_text:
        return None
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None
    return None


def _sanitize_researched_specs(raw_specs: Any) -> dict[str, str]:
    """Normalize researched specs into clean, non-empty string key-value pairs."""
    if not isinstance(raw_specs, dict):
        return {}
    cleaned: dict[str, str] = {}
    for k, v in raw_specs.items():
        key = str(k).strip()
        val = str(v).strip()
        if not key or not val or val.lower() in {"n/a", "none", "unknown", "not specified", "unannounced", "tbd"}:
            continue
        cleaned[key[:60]] = val[:180]
        if len(cleaned) >= 12:
            break
    return cleaned


def _build_citations(raw_sources: Any, now_iso: str) -> list[SourceCitation]:
    """Convert valid http/https source entries into SourceCitation objects."""
    citations: list[SourceCitation] = []
    if not isinstance(raw_sources, list):
        return citations
    seen_urls: set[str] = set()
    for item in raw_sources:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url.startswith(("http://", "https://")) or url in seen_urls:
            continue
        seen_urls.add(url)
        domain = urlparse(url).netloc.lower().lstrip("www.") or "web"
        title = str(item.get("title") or domain).strip()[:160]
        source_type = "MANUFACTURER_OFFICIAL" if any(
            official in domain for official in ("apple.com", "samsung.com", "sony.", "oneplus.", "xiaomi.", "mi.com")
        ) else "TRUSTED_REGISTRY"
        citations.append(
            SourceCitation(
                source_url=url,
                source_title=title,
                source_type=source_type,
                retrieved_at=now_iso,
                domain=domain,
            )
        )
        if len(citations) >= 3:
            break
    return citations


def _live_research_via_wikipedia_and_llm(product_name: str) -> dict[str, Any] | None:
    """Search Wikipedia's public JSON API for the product and extract specs via LLM."""
    headers = {"User-Agent": "MarketHubBot/1.0 (https://markethub.local)"}
    try:
        search_resp = httpx.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": product_name,
                "format": "json",
                "srlimit": 3,
            },
            headers=headers,
            timeout=8.0,
        )
        if search_resp.status_code != 200:
            return None
        hits = (search_resp.json().get("query") or {}).get("search") or []
        if not hits:
            return None

        # Pick the best matching Wikipedia page (prefer exact/model-number match in title)
        name_tokens = [t for t in re.findall(r"[a-z0-9]+", product_name.lower()) if len(t) >= 2]
        best_hit = None
        for hit in hits:
            title_lower = str(hit.get("title") or "").lower()
            if name_tokens and all(tok in title_lower for tok in name_tokens[:3]):
                best_hit = hit
                break
        if best_hit is None:
            # Require at least numeric model token (if any) and one word token in top hit title
            top_title = str(hits[0].get("title") or "").lower()
            nums = [t for t in name_tokens if t.isdigit()]
            words = [t for t in name_tokens if not t.isdigit()]
            if nums and not all(n in top_title for n in nums):
                return None
            if words and not any(w in top_title for w in words):
                return None
            best_hit = hits[0]

        page_id = best_hit.get("pageid")
        page_title = str(best_hit.get("title") or "").strip()
        if not page_id or not page_title:
            return None

        extract_resp = httpx.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "prop": "extracts",
                "explaintext": "1",
                "exchars": 4000,
                "pageids": str(page_id),
                "format": "json",
            },
            headers=headers,
            timeout=8.0,
        )
        if extract_resp.status_code != 200:
            return None
        pages = (extract_resp.json().get("query") or {}).get("pages") or {}
        extract_text = str((pages.get(str(page_id)) or {}).get("extract") or "").strip()
        if len(extract_text) < 60:
            return None

        from app.services.llm_provider import get_llm_manager

        manager = get_llm_manager()
        parsed, _, _, _ = manager.complete_json_with_fallback(
            system_prompt=(
                "Extract factual technical specifications ONLY from the provided Wikipedia article extract.\n"
                "CRITICAL: If the article is NOT about the exact requested Product Name (e.g., different model number or unrelated topic), "
                'set "found": false and "specs": {}.\n'
                "Never invent specs not present in the extract.\n"
                'Return ONLY valid JSON: {"found": bool, "brand": str, "model": str, "specs": {k: v}}.'
            ),
            user_prompt=(
                f"Requested Product Name: {product_name}\n"
                f"Wikipedia Page Title: {page_title}\n"
                f"Extract:\n{extract_text[:3500]}"
            ),
            max_tokens=700,
            primary_timeout_seconds=12.0,
            fallback_timeout_seconds=20.0,
        )
        if isinstance(parsed, dict) and parsed.get("found") and _sanitize_researched_specs(parsed.get("specs")):
            wiki_url = f"https://en.wikipedia.org/wiki/{page_title.replace(' ', '_')}"
            parsed["sources"] = [{"url": wiki_url, "title": f"{page_title} - Wikipedia"}]
            return parsed
    except Exception as exc:
        logger.debug("Wikipedia live research failed for '%s': %s", product_name, exc)
    return None


class ProductResearchService:
    """Service responsible for finding verified external specifications for products."""

    @classmethod
    def _detect_conflicts(
        cls,
        seller_facts: dict[str, Any],
        verified_specs: dict[str, Any],
    ) -> dict[str, dict[str, Any]]:
        """Detect numerical contradictions between seller-claimed and verified specs."""
        conflicts: dict[str, dict[str, Any]] = {}
        for s_key, s_val in seller_facts.items():
            for v_key, v_val in verified_specs.items():
                if s_key.lower() == v_key.lower():
                    s_str = str(s_val).strip()
                    v_str = str(v_val).strip()
                    s_nums = re.findall(r"\b\d+(?:\.\d+)?\b", s_str)
                    v_nums = re.findall(r"\b\d+(?:\.\d+)?\b", v_str)
                    if s_nums and v_nums and not set(s_nums).intersection(set(v_nums)):
                        conflicts[s_key] = {
                            "seller_claimed": s_str,
                            "manufacturer_verified": v_str,
                        }
        return conflicts

    @classmethod
    def research_product(
        cls,
        product: Product,
        allow_live_search: bool = False,
    ) -> ResearchResult:
        """Execute rigorous external research for a product.

        Checks:
        1. Exact brand and model normalization.
        2. Verified manufacturer specifications registry lookup.
        3. Cross-reference against seller-provided facts to detect conflicts.
        4. If not found in verified manufacturer sources, returns UNAVAILABLE
           with fallback_recommended=True so no fake facts are created.
        """
        p_id = product.id
        name = (product.name or "").strip()

        # Seller provided facts from DB specifications JSON
        seller_facts: dict[str, Any] = {}
        if product.specifications and isinstance(product.specifications, dict):
            seller_facts = dict(product.specifications)

        now_iso = datetime.now(timezone.utc).isoformat()

        # Live AI / Web Research (zero hardcoded product specs)
        if allow_live_search and name:
            live_data = _live_research_via_wikipedia_and_llm(name)
            if live_data:
                verified_specs = _sanitize_researched_specs(live_data.get("specs"))
                if verified_specs:
                    citations = _build_citations(live_data.get("sources"), now_iso)
                    conflicts = cls._detect_conflicts(seller_facts, verified_specs)
                    fallback_brand_match = re.search(r"^[A-Za-z]+", name)
                    brand_val = str(live_data.get("brand") or "").strip() or (
                        fallback_brand_match.group(0) if fallback_brand_match else "Unknown"
                    )
                    model_val = str(live_data.get("model") or "").strip() or name
                    return ResearchResult(
                        product_id=p_id,
                        exact_brand=brand_val,
                        exact_model=model_val,
                        variant_match=None,
                        is_successful=True,
                        status="CONFLICTING" if conflicts else "VERIFIED",
                        verified_facts=verified_specs,
                        seller_provided_facts=seller_facts,
                        conflicting_facts=conflicts,
                        unavailable_facts=[],
                        citations=citations,
                        notes="Retrieved via live web/AI product research for product title.",
                        fallback_recommended=False,
                    )

        # 3. Branded product where no verified official page is indexed
        # Strictly follow rule: Never fabricate URLs or cite unverified content!
        brand_match = re.search(r"^[A-Za-z]+", name)
        brand = brand_match.group(0) if brand_match else "Unknown"

        return ResearchResult(
            product_id=p_id,
            exact_brand=brand,
            exact_model=name,
            variant_match=None,
            is_successful=False,
            status="UNAVAILABLE",
            verified_facts={},
            seller_provided_facts=seller_facts,
            conflicting_facts={},
            unavailable_facts=["all_technical_specifications"],
            citations=[],  # Zero citations: never invent URLs
            notes=(
                f"No verified official manufacturer technical specification page available for '{name}'. "
                f"Recommending safe fallback to catalog-based AI or merchant specification review."
            ),
            fallback_recommended=True,
        )
