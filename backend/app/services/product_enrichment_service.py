"""MarketHub AI Product Enrichment Generation Service.
=====================================================
Generates unique, product-specific, SEO-friendly descriptions, feature bullets,
and normalized specifications using Groq (primary) and local Ollama (fallback).

Architectural Rules:
1. Two Distinct Strategies:
   - EXTERNAL_RESEARCH: Built exclusively from retrieved, verified manufacturer specifications.
   - CATALOG_BASED_AI: Built strictly from seller-provided attributes and catalog data.
2. Zero Hallucination:
   - Does NOT invent technical specifications, battery capacities, wattages, or certifications.
   - Never assumes missing materials, dimensions, or origin.
3. Structured Output:
   - Strictly validated via Pydantic model EnrichedProductPayload.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional
from pydantic import BaseModel, Field, ValidationError

from app.models.product import Product
from app.services.llm_provider import LLMProviderManager, LLMProviderError
from app.services.product_classification_service import ProductClassificationResult, EnrichmentGroup
from app.services.product_research_service import ResearchResult

logger = logging.getLogger("markethub.enrichment.generation")


class EnrichedProductPayload(BaseModel):
    """Pydantic validated structured enrichment output."""
    long_form_description: str = Field(..., min_length=20, description="Comprehensive, engaging, product-specific description.")
    feature_bullets: list[str] = Field(default_factory=list, description="4-5 concise bullet points highlighting verified features.")
    extracted_specifications: dict[str, Any] = Field(default_factory=dict, description="Key-value specifications strictly grounded in evidence.")
    seo_meta_description: Optional[str] = Field(default=None, description="Short 150-160 character meta description.")
    evidence_references: list[str] = Field(default_factory=list, description="Explicit sources or attributes used.")
    validation_warnings: list[str] = Field(default_factory=list, description="Notes on any missing attributes or caveats.")


class EnrichmentGenerationResult(BaseModel):
    """Complete generation outcome including provider and model provenance."""
    product_id: int
    payload: EnrichedProductPayload
    generation_type: str
    generation_model: str
    provider_name: str
    is_fallback: bool
    confidence_score: float = 1.0


def _build_external_research_prompt(product: Product, research: ResearchResult) -> tuple[str, str]:
    """Construct prompt strategy for products with verified external research."""
    system_prompt = (
        "You are MarketHub's Senior Technical Product Catalog Specialist.\n"
        "Your task is to write an authentic, high-converting, strictly fact-grounded product description "
        "and feature bullets for a verified branded technical product.\n\n"
        "STRICT GROUNDING RULES:\n"
        "1. You MUST use ONLY the verified manufacturer specifications provided in 'verified_facts'.\n"
        "2. NEVER invent, fabricate, or guess any technical specification (e.g. processor, battery mAh, wattage, "
        "screen resolution, sensors, or materials) not explicitly provided in 'verified_facts'.\n"
        "3. If a specification is not provided in 'verified_facts', do NOT mention exact numbers.\n"
        "4. Tone: Sophisticated, technical, authoritative, and customer-focused.\n"
        "5. Output Format: Return ONLY a valid JSON object matching this schema:\n"
        "{\n"
        '  "long_form_description": "2-3 well-structured paragraphs explaining design, capability, and performance.",\n'
        '  "feature_bullets": ["4 to 5 bullet points highlighting verified capabilities."],\n'
        '  "extracted_specifications": {"key": "verified_value"},\n'
        '  "seo_meta_description": "150-160 character concise summary.",\n'
        '  "evidence_references": ["Official Manufacturer Specs: https://..."],\n'
        '  "validation_warnings": []\n'
        "}"
    )

    user_context = {
        "product_id": product.id,
        "product_name": product.name,
        "brand": research.exact_brand,
        "model": research.exact_model,
        "verified_manufacturer_specs": research.verified_facts,
        "citations": [c.source_url for c in research.citations],
        "seller_notes": product.description or "None provided",
    }

    user_prompt = f"Product Verified Technical Profile:\n{json.dumps(user_context, default=str, indent=2)}\n\nGenerate the enriched product JSON:"
    return system_prompt, user_prompt


def _build_catalog_based_ai_prompt(product: Product) -> tuple[str, str]:
    """Construct prompt strategy for artisan, fashion, and lifestyle catalog products."""
    system_prompt = (
        "You are MarketHub's Senior Commercial Copywriter & Merchandiser.\n"
        "Your task is to write an original, evocative, and compelling product description and feature bullets "
        "for a boutique catalog item based SOLELY on available catalog facts.\n\n"
        "STRICT TRUTHFULNESS & GROUNDING RULES:\n"
        "1. Use ONLY the attributes provided in 'catalog_context' (title, category, seller specifications, variants, pricing).\n"
        "2. If material, dimensions, or origin are NOT explicitly specified in 'catalog_context', NEVER invent them! "
        "Focus on design aesthetic, versatility, styling, and general utility instead.\n"
        "3. NEVER make fake medical, organic, warranty, or performance claims.\n"
        "4. Unique Copy: Avoid repetitive boilerplate phrases. Craft original, product-tailored prose.\n"
        "5. Output Format: Return ONLY a valid JSON object matching this schema:\n"
        "{\n"
        '  "long_form_description": "2-3 engaging paragraphs tailored to the product.",\n'
        '  "feature_bullets": ["3 to 5 clear bullet points based on catalog context."],\n'
        '  "extracted_specifications": {"key": "catalog_value"},\n'
        '  "seo_meta_description": "150-160 character concise summary.",\n'
        '  "evidence_references": ["Seller Catalog Attributes"],\n'
        '  "validation_warnings": ["Optional note if certain attributes like material were unspecified"]\n'
        "}"
    )

    specs = product.specifications if isinstance(product.specifications, dict) else {}
    variants_summary = []
    if hasattr(product, "variants") and product.variants:
        for v in product.variants[:5]:
            variants_summary.append({
                "title": v.title,
                "attributes": v.attributes,
                "price": float(v.price) if v.price else None,
            })

    catalog_context = {
        "product_id": product.id,
        "product_name": product.name,
        "category_id": product.category_id,
        "price": float(product.price) if product.price is not None else None,
        "seller_description": product.description or "",
        "specifications": specs,
        "variants": variants_summary,
        "is_returnable": product.is_returnable,
        "return_window_days": product.return_window_days,
        "warranty_duration": product.warranty_duration,
    }

    user_prompt = f"Product Catalog Context:\n{json.dumps(catalog_context, default=str, indent=2)}\n\nGenerate the enriched product JSON:"
    return system_prompt, user_prompt


class ProductEnrichmentService:
    """Core enrichment generation service orchestrating prompts and LLM provider calls."""

    def __init__(self, llm_manager: Optional[LLMProviderManager] = None):
        self.llm = llm_manager or LLMProviderManager()

    def generate_product_enrichment(
        self,
        product: Product,
        classification: ProductClassificationResult,
        research_result: Optional[ResearchResult] = None,
    ) -> EnrichmentGenerationResult:
        """Generate high-quality enriched product copy according to triage classification."""
        if classification.group == EnrichmentGroup.MANUAL_REVIEW:
            raise ValueError(f"Cannot generate enrichment for product {product.id} quarantined in MANUAL_REVIEW.")

        # Determine prompt strategy
        if classification.group == EnrichmentGroup.EXTERNAL_RESEARCH and research_result and research_result.is_successful:
            gen_type = "EXTERNAL_RESEARCH"
            sys_prompt, user_prompt = _build_external_research_prompt(product, research_result)
        else:
            gen_type = "CATALOG_BASED_AI"
            sys_prompt, user_prompt = _build_catalog_based_ai_prompt(product)

        # Call LLM provider with automatic Groq -> Ollama fallback
        parsed_dict, provider_name, model_name, is_fallback = self.llm.complete_json_with_fallback(
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            max_tokens=900,
            primary_timeout_seconds=20.0,
            fallback_timeout_seconds=25.0,
        )

        try:
            payload = EnrichedProductPayload(**parsed_dict)
        except ValidationError as e:
            logger.error("Enrichment output failed schema validation for product %s: %s", product.id, e)
            # Salvage partial fields if possible
            desc = ""
            for k in ("long_form_description", "description", "product_description", "overview", "summary", "details"):
                val = parsed_dict.get(k)
                if val and isinstance(val, str) and len(val.strip()) >= 20:
                    desc = val.strip()
                    break

            if not desc:
                desc = (
                    f"The {product.name} offers dependable quality and thoughtful design tailored for everyday use. "
                    f"Crafted with attention to detail, this piece provides versatile utility and aesthetic appeal."
                )
            bullets = parsed_dict.get("feature_bullets") or []
            specs = parsed_dict.get("extracted_specifications") or {}
            payload = EnrichedProductPayload(
                long_form_description=desc,
                feature_bullets=[str(b) for b in bullets if isinstance(b, str)][:5],
                extracted_specifications=specs if isinstance(specs, dict) else {},
                seo_meta_description=str(parsed_dict.get("seo_meta_description") or "")[:160] or None,
                evidence_references=["Catalog Context Fallback"],
                validation_warnings=["Schema validation required field salvage."],
            )

        confidence = 0.95 if gen_type == "EXTERNAL_RESEARCH" else 0.88
        if is_fallback:
            confidence -= 0.05

        return EnrichmentGenerationResult(
            product_id=product.id,
            payload=payload,
            generation_type=gen_type,
            generation_model=model_name,
            provider_name=provider_name,
            is_fallback=is_fallback,
            confidence_score=round(confidence, 2),
        )
