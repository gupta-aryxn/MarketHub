"""MarketHub Product Classification & Enrichment Triage Service.
================================================================
Classifies marketplace catalog products into 3 distinct enrichment tiers:
1. CATALOG_BASED_AI: Products with sufficient seller/catalog context (fashion,
   artisan crafts, home & living, books) suitable for direct LLM generation.
2. EXTERNAL_RESEARCH: Branded electronics, smartphones, laptops, and technical
   hardware requiring verified manufacturer research before copy generation.
3. MANUAL_REVIEW: Inactive, archived, test samples, or products with insufficient
   or contradictory identity that must not be automatically enriched.
"""

from __future__ import annotations

import logging
import re
from typing import Any
from enum import Enum
from pydantic import BaseModel, Field

from app.models.product import Product, ProductVariant, Category

logger = logging.getLogger("markethub.enrichment.classification")


class EnrichmentGroup(str, Enum):
    CATALOG_BASED_AI = "CATALOG_BASED_AI"
    EXTERNAL_RESEARCH = "EXTERNAL_RESEARCH"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class ProductClassificationResult(BaseModel):
    """Explainable product triage result detailing enrichment suitability."""
    product_id: int
    product_name: str
    group: EnrichmentGroup
    reason: str
    available_evidence: dict[str, Any] = Field(default_factory=dict)
    missing_information: list[str] = Field(default_factory=list)
    recommended_strategy: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "product_name": self.product_name,
            "group": self.group.value,
            "reason": self.reason,
            "available_evidence": self.available_evidence,
            "missing_information": self.missing_information,
            "recommended_strategy": self.recommended_strategy,
        }


# Known consumer electronics & hardware brands requiring external factual verification
KNOWN_TECH_BRAND_PATTERNS = [
    r"\biphone\b", r"\bapple\b", r"\bsamsung\b", r"\bsony\b", r"\bbose\b",
    r"\bdell\b", r"\blenovo\b", r"\basus\b", r"\bhp\b", r"\bnike\b", r"\badidas\b",
    r"\bpuma\b", r"\bcanon\b", r"\bnikon\b", r"\blogitech\b", r"\bboat\b", r"\bjbl\b",
    r"\bintel\b", r"\bamd\b", r"\bnvidia\b", r"\bplaystation\b", r"\bxbox\b",
    r"\bseiko\b", r"\bcasio\b", r"\btissot\b", r"\bfitbit\b", r"\bgarmin\b",
    r"\bxiaomi\b", r"\boneplus\b", r"\bgoogle pixel\b", r"\bmacbook\b", r"\bipad\b",
    r"\bthinkpad\b", r"\bzenbook\b", r"\brog\b", r"\bgalaxy\b"
]
_TECH_BRAND_REGEX = re.compile("|".join(KNOWN_TECH_BRAND_PATTERNS), re.IGNORECASE)

# Patterns identifying test, sample, audit, or placeholder inventory
TEST_OR_PLACEHOLDER_PATTERNS = [
    r"\bcandidate sample\b",
    r"\bsample product\b",
    r"\btest product\b",
    r"\btest item\b",
    r"\baudit mechanical keyboard\b",
    r"\bplaceholder\b",
    r"\blorem ipsum\b",
    r"\bverified product [0-9a-f]{6,}\b",
    r"\bitem [0-9a-f]{6,}\b",
]
_TEST_PLACEHOLDER_REGEX = re.compile("|".join(TEST_OR_PLACEHOLDER_PATTERNS), re.IGNORECASE)


def extract_brand_name(product: Product) -> str:
    """Safely extract brand name from specifications or title."""
    specs = product.specifications if isinstance(product.specifications, dict) else {}
    for key in ("Brand", "brand", "Brand Name", "Manufacturer", "brand_name"):
        val = specs.get(key)
        if val and isinstance(val, (str, int)):
            sval = str(val).strip()
            if sval and sval.lower() not in ("generic", "unknown", "none", "n/a"):
                return sval

    # Regex heuristic from title
    match = _TECH_BRAND_REGEX.search(product.name or "")
    if match:
        return match.group(0).title()
    return ""


def classify_product_for_enrichment(product: Product) -> ProductClassificationResult:
    """Classify a product into CATALOG_BASED_AI, EXTERNAL_RESEARCH, or MANUAL_REVIEW.

    Examines:
    - active & moderation status
    - placeholder / test title and description patterns
    - brand recognition and technical model indicators
    - existing specifications, description, and variant coverage
    """
    p_id = product.id
    name = (product.name or "").strip()
    raw_desc = (product.description or "").strip()
    specs = product.specifications if isinstance(product.specifications, dict) else {}
    variants = product.variants if hasattr(product, "variants") and product.variants else []
    cat_id = product.category_id

    # Gather available evidence
    brand = extract_brand_name(product)
    has_specs = len(specs) > 0
    has_variants = len(variants) > 0
    is_active = bool(product.is_active)
    moderation_status = getattr(product, "moderation_status", "APPROVED")

    evidence: dict[str, Any] = {
        "is_active": is_active,
        "moderation_status": moderation_status,
        "category_id": cat_id,
        "brand": brand or None,
        "has_sku": bool(product.sku and product.sku.strip()),
        "specs_count": len(specs),
        "variants_count": len(variants),
        "has_original_description": bool(raw_desc),
        "price": float(product.price) if product.price is not None else None,
    }

    missing_info: list[str] = []
    if not raw_desc:
        missing_info.append("missing_description")
    if not has_specs:
        missing_info.append("missing_specifications")
    if not has_variants:
        missing_info.append("no_variants")
    if not brand:
        missing_info.append("unknown_brand")
    if not product.sku:
        missing_info.append("missing_sku")

    # -------------------------------------------------------------------------
    # RULE 1: Quarantined / Manual Review Conditions
    # -------------------------------------------------------------------------
    # 1. Inactive or Archived products must never be automatically modified
    if not is_active:
        return ProductClassificationResult(
            product_id=p_id,
            product_name=name,
            group=EnrichmentGroup.MANUAL_REVIEW,
            reason=f"Product is inactive (is_active=False).",
            available_evidence=evidence,
            missing_information=missing_info,
            recommended_strategy="Quarantine: Require merchant reactivation before enrichment.",
        )

    if moderation_status != "APPROVED":
        return ProductClassificationResult(
            product_id=p_id,
            product_name=name,
            group=EnrichmentGroup.MANUAL_REVIEW,
            reason=f"Product moderation status is {moderation_status} (must be APPROVED).",
            available_evidence=evidence,
            missing_information=missing_info,
            recommended_strategy="Quarantine: Complete administrative moderation first.",
        )

    # 2. Test, audit, or placeholder items
    if _TEST_PLACEHOLDER_REGEX.search(name):
        return ProductClassificationResult(
            product_id=p_id,
            product_name=name,
            group=EnrichmentGroup.MANUAL_REVIEW,
            reason="Product title matches test, sample, audit, or placeholder nomenclature.",
            available_evidence=evidence,
            missing_information=missing_info,
            recommended_strategy="Manual Review: Decontaminate catalog and verify if genuine inventory.",
        )

    if raw_desc and re.search(r"sample product under review", raw_desc, re.IGNORECASE):
        return ProductClassificationResult(
            product_id=p_id,
            product_name=name,
            group=EnrichmentGroup.MANUAL_REVIEW,
            reason="Product description is a known mock sample placeholder.",
            available_evidence=evidence,
            missing_information=missing_info,
            recommended_strategy="Manual Review: Verify genuine merchant item before AI generation.",
        )

    # 3. Insufficient identity (e.g. no description, no specifications, no variants, and short/generic name)
    if not raw_desc and not has_specs and not has_variants and len(name) < 8:
        return ProductClassificationResult(
            product_id=p_id,
            product_name=name,
            group=EnrichmentGroup.MANUAL_REVIEW,
            reason="Product lacks description, specifications, variants, and distinctive title.",
            available_evidence=evidence,
            missing_information=missing_info,
            recommended_strategy="Manual Review: Request merchant provide product details and SKU.",
        )

    # -------------------------------------------------------------------------
    # RULE 2: External Research Required (Branded Electronics & Hardware)
    # -------------------------------------------------------------------------
    is_tech_brand = bool(_TECH_BRAND_REGEX.search(name) or (brand and _TECH_BRAND_REGEX.search(brand)))
    is_electronics_category = cat_id in (1, 11, 12)  # Electronics, Footwear, High-End Audio
    has_model_number_pattern = bool(re.search(r"\b[A-Za-z0-9]+[-\s]+[0-9]{2,4}[A-Za-z0-9]*\b", name)) or bool(re.search(r"\b(?:pro|max|ultra|plus|mini)\b", name, re.IGNORECASE))

    if is_tech_brand or (is_electronics_category and has_model_number_pattern):
        return ProductClassificationResult(
            product_id=p_id,
            product_name=name,
            group=EnrichmentGroup.EXTERNAL_RESEARCH,
            reason=f"Branded technical/electronics product identified ({brand or 'Identifiable Model'}). Official manufacturer research required.",
            available_evidence=evidence,
            missing_information=missing_info,
            recommended_strategy="External Research: Retrieve verified manufacturer specs and model details before writing description.",
        )

    # -------------------------------------------------------------------------
    # RULE 3: Catalog-Based AI Generation
    # -------------------------------------------------------------------------
    # Active products with clear titles, category context, and attributes/specs
    return ProductClassificationResult(
        product_id=p_id,
        product_name=name,
        group=EnrichmentGroup.CATALOG_BASED_AI,
        reason="Active commercial product with trustworthy catalog context (apparel, artisan, lifestyle, or home goods).",
        available_evidence=evidence,
        missing_information=missing_info,
        recommended_strategy="Catalog AI: Synthesize compelling, SEO-friendly multi-paragraph description and feature bullets from catalog attributes.",
    )


class ProductClassificationService:
    """Service facade for batch or single product enrichment triage."""

    @staticmethod
    def classify_single(product: Product) -> ProductClassificationResult:
        return classify_product_for_enrichment(product)

    @staticmethod
    def classify_batch(products: list[Product]) -> list[ProductClassificationResult]:
        return [classify_product_for_enrichment(p) for p in products]
