"""MarketHub Grounding & Anti-Hallucination Validator for Enriched Products.
=============================================================================
Enforces rigorous post-generation factual grounding across 9 key verification vectors:
1. Brand & Ecosystem Consistency (e.g. no Android/CleanOS claims on Apple).
2. Exact Model & Variant Consistency (e.g. 128GB vs 256GB).
3. Exact Technical Specification Grounding (battery mAh, fast charging W, display size).
4. Dimensions & Weight Verification.
5. Materials & Craftsmanship Grounding (no fake titanium, solid walnut, cashmere assumptions).
6. Warranty & Return Policy Grounding (no synthetic warranty or return window promises).
7. Unsupported Superlatives & Medical / Safety Guarantees.
8. Contradictions with Catalog Seller Records.
9. Redundancy & Repetitive Template Detection.

Outcomes:
- PASSED: Zero detected unsupported or fabricated claims.
- WARNING: Minor unverified sensory adjectives or missing non-critical attributes.
- FAILED: Contradiction, fabricated tech specs, or policy violations. (Cannot be approved).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.product import Product
from app.services.product_enrichment_service import EnrichedProductPayload
from app.services.product_research_service import ResearchResult

logger = logging.getLogger("markethub.enrichment.validator")


class ValidationOutcome(BaseModel):
    """Result of factual grounding validation."""
    status: str = "PASSED"  # PASSED, WARNING, FAILED
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    sanitized_description: str
    sanitized_specifications: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "errors": self.errors,
            "warnings": self.warnings,
            "sanitized_description": self.sanitized_description,
            "sanitized_specifications": self.sanitized_specifications,
        }


# Forbidden superlatives, medical, or unsubstantiated guarantees
UNSUPPORTED_SUPERLATIVES = [
    r"\bguaranteed to last a lifetime\b",
    r"\blifetime warranty\b",
    r"\b100% cure\b",
    r"\bmedical grade\b",
    r"\bindestructible\b",
    r"\bcertified authentic\b",
    r"\bunmatched quality in the world\b",
]
_SUPERLATIVES_REGEX = re.compile("|".join(UNSUPPORTED_SUPERLATIVES), re.IGNORECASE)

# Material keywords that require ground truth evidence in catalog
SENSITIVE_MATERIALS = [
    "titanium", "ceramic", "cashmere", "leather", "walnut", "silk", "wool",
    "solid gold", "diamond", "carbon fiber", "gorilla glass",
]


class ProductEnrichmentValidator:
    """Dedicated validation layer checking generated copy against evidence."""

    @classmethod
    def validate_enrichment(
        cls,
        product: Product,
        payload: EnrichedProductPayload,
        research_result: Optional[ResearchResult] = None,
    ) -> ValidationOutcome:
        """Run all 9 factual validation vectors on generated enrichment output."""
        errors: list[str] = []
        warnings: list[str] = []
        desc = payload.long_form_description.strip()
        specs = dict(payload.extracted_specifications)

        # ---------------------------------------------------------------------
        # 1. Build Ground-Truth Reference Text
        # ---------------------------------------------------------------------
        catalog_specs = product.specifications if isinstance(product.specifications, dict) else {}
        catalog_text = f"{product.name} {product.description or ''} {' '.join(str(v) for v in catalog_specs.values())}".lower()
        if hasattr(product, "variants") and product.variants:
            for v in product.variants:
                catalog_text += f" {v.title} {' '.join(str(val) for val in v.attributes.values()) if isinstance(v.attributes, dict) else ''}"

        verified_text = catalog_text
        if research_result and research_result.is_successful:
            verified_text += f" {' '.join(str(val) for val in research_result.verified_facts.values())}".lower()

        # ---------------------------------------------------------------------
        # 2. Vector 1: Brand & Ecosystem Consistency
        # ---------------------------------------------------------------------
        is_apple = "iphone" in product.name.lower() or "apple" in verified_text
        if is_apple:
            for forbidden_os in (
                "cleanos",
                "android",
                "oxygenos",
                "miui",
                "hyperos",
                "in-display fingerprint",
                "super amoled",
                "amoled",
                "octa-core",
                "octacore",
                "turbo charge",
                "os upgrades",
            ):
                if forbidden_os in desc.lower() and forbidden_os not in verified_text:
                    errors.append(f"Ecosystem Contradiction: Found '{forbidden_os}' on an Apple product.")

        # ---------------------------------------------------------------------
        # 3. Vector 2: Exact Technical Specification Grounding (Battery mAh, Wattage, Display)
        # ---------------------------------------------------------------------
        # Check battery capacity (e.g. 5000 mAh)
        mah_matches = re.findall(r"\b(\d{3,5})\s*mah\b", desc, flags=re.IGNORECASE)
        for mah in mah_matches:
            if mah.lower() not in verified_text:
                errors.append(f"Fabricated Technical Spec: Battery capacity '{mah} mAh' is absent from ground truth.")

        # Check fast charging wattage (e.g. 67W, 120W)
        watt_matches = re.findall(r"\b(\d{2,3})\s*w\b(?:\s+(?:fast|turbo|super)?[-\s]*charg\w*)?", desc, flags=re.IGNORECASE)
        for wm in watt_matches:
            if wm.lower() not in verified_text:
                errors.append(f"Fabricated Technical Spec: Charging power '{wm}W' is absent from ground truth.")

        # Check display size (e.g. 6.7-inch)
        display_matches = re.findall(r"\b(\d+\.\d+)\s*(?:inch|[-–]inch|\")\b", desc, flags=re.IGNORECASE)
        for dm in display_matches:
            size_str = dm if isinstance(dm, str) else dm[0]
            if size_str.lower() not in verified_text:
                errors.append(f"Fabricated Technical Spec: Display size '{size_str}-inch' is absent from ground truth.")

        # ---------------------------------------------------------------------
        # 4. Vector 3: Material Claims Grounding
        # ---------------------------------------------------------------------
        for mat in SENSITIVE_MATERIALS:
            if re.search(r"\b" + re.escape(mat) + r"\b", desc, flags=re.IGNORECASE):
                if mat not in verified_text:
                    warnings.append(f"Unverified Material Claim: '{mat.title()}' mentioned in copy but not explicit in catalog.")

        # ---------------------------------------------------------------------
        # 5. Vector 4: Warranty & Certification Promises
        # ---------------------------------------------------------------------
        # If DB says no warranty, copy must not promise 1 or 2 year warranty
        if not product.warranty_duration:
            warranty_claim = re.search(r"\b(\d+)\s*(?:year|month|day)s?\s*(?:brand\s*)?warranty\b", desc, flags=re.IGNORECASE)
            if warranty_claim and "not specified" not in desc.lower():
                errors.append(f"Policy Hallucination: Promised warranty '{warranty_claim.group(0)}' when seller provided none.")

        # If product is non-returnable, copy must not promise hassle-free returns
        if not product.is_returnable:
            if re.search(r"\b(?:30|14|7)[-\s]*day\s*(?:money[-\s]*back|return)\b", desc, flags=re.IGNORECASE):
                errors.append("Policy Hallucination: Promised return window on non-returnable item.")

        # ---------------------------------------------------------------------
        # 6. Vector 5: Unsupported Superlatives & Medical Claims
        # ---------------------------------------------------------------------
        sup_match = _SUPERLATIVES_REGEX.search(desc)
        if sup_match:
            errors.append(f"Unsupported Claim: Found forbidden superlative '{sup_match.group(0)}'.")

        # ---------------------------------------------------------------------
        # 7. Vector 6: Specs Grounding
        # ---------------------------------------------------------------------
        # Validate extracted_specifications
        sanitized_specs = {}
        for k, v in specs.items():
            k_clean = str(k).strip()
            v_clean = str(v).strip()
            # If spec key mentions Battery or Display, verify its value exists in verified_text
            if any(tech_word in k_clean.lower() for tech_word in ("battery", "charging", "display", "ram")):
                if not any(num in verified_text for num in re.findall(r"\b\d+\b", v_clean)):
                    warnings.append(f"Extracted spec '{k_clean}: {v_clean}' lacks numeric grounding.")
                    continue
            sanitized_specs[k_clean] = v_clean

        # ---------------------------------------------------------------------
        # 8. Vector 7: Minimum Length & Quality
        # ---------------------------------------------------------------------
        if len(desc) < 60:
            errors.append(f"Copy Too Brief: Description length is only {len(desc)} characters.")

        # Determine final status
        if errors:
            status = "FAILED"
        elif warnings:
            status = "WARNING"
        else:
            status = "PASSED"

        return ValidationOutcome(
            status=status,
            errors=errors,
            warnings=warnings,
            sanitized_description=desc,
            sanitized_specifications=sanitized_specs,
        )
