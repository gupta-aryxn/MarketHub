"""Seller Dashboard AI Assistant Service.

Provides grounded AI listing generation and description polishing for sellers
using the centralized LLMProviderManager (Groq primary + Ollama fallback) and
validates generated copy through ProductEnrichmentValidator before returning a draft.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.product import Product, ProductReview
from app.models.support import SupportQuery
from app.services.llm_provider import LLMProviderError, get_llm_manager
from app.services.product_enrichment_service import EnrichedProductPayload
from app.services.product_enrichment_validator import ProductEnrichmentValidator
from app.services.product_research_service import ProductResearchService, ResearchResult

logger = logging.getLogger("markethub.seller_ai")

MAX_LISTING_DESCRIPTION_LENGTH = 950

_TONE_GUIDANCE: Dict[str, str] = {
    "balanced": "Clear, helpful, and natural marketplace tone balancing readability and buyer confidence.",
    "premium": "Refined, editorial, craftsmanship-focused tone highlighting quality, finish, and feel without exaggeration.",
    "concise": "Crisp, direct, mobile-friendly tone with short sentences and tight bullet points.",
    "technical": "Spec-driven, precise tone emphasizing dimensions, materials, compatibility, and practical performance.",
}


def _truncate_cleanly(text: str, max_len: int = MAX_LISTING_DESCRIPTION_LENGTH) -> str:
    """Normalize whitespace while preserving intentional line breaks and truncate within max_len."""
    raw_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in (text or "").splitlines()]
    # Collapse consecutive blank lines to at most one
    normalized_lines: list[str] = []
    for ln in raw_lines:
        if ln or (normalized_lines and normalized_lines[-1] != ""):
            normalized_lines.append(ln)
    cleaned = "\n".join(normalized_lines).strip()

    if len(cleaned) <= max_len:
        return cleaned

    trimmed = cleaned[: max_len - 1]
    last_nl = trimmed.rfind("\n")
    last_period = trimmed.rfind(".")
    cut_at = max(last_nl, last_period)
    if cut_at >= int(max_len * 0.55):
        return trimmed[: cut_at + 1].strip()
    last_space = trimmed.rfind(" ")
    if last_space > 0:
        return trimmed[:last_space].rstrip(" ,;:-") + "."
    return trimmed + "."


def _sanitize_specs_dict(raw_specs: Any) -> Dict[str, str]:
    """Normalize LLM specifications output into clean string key-value pairs."""
    if not isinstance(raw_specs, dict):
        return {}
    cleaned: Dict[str, str] = {}
    for k, v in raw_specs.items():
        key = str(k).strip()
        val = str(v).strip()
        if not key or not val or val.lower() in {"n/a", "none", "unknown", "not specified"}:
            continue
        cleaned[key[:60]] = val[:160]
        if len(cleaned) >= 10:
            break
    return cleaned


_APPLE_CONTRADICTION_TERMS = (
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
)


def _has_ecosystem_contradiction(title: str, text: Optional[str]) -> bool:
    """Return True when an existing draft clearly contradicts the product title's ecosystem."""
    if not text:
        return False
    t_lower = (title or "").lower()
    txt_lower = text.lower()
    if "iphone" in t_lower or "apple" in t_lower or "macbook" in t_lower or "ipad" in t_lower:
        return any(term in txt_lower for term in _APPLE_CONTRADICTION_TERMS)
    return False


def _deterministic_listing_fallback(
    title: str,
    category_name: str,
    brand_or_material: Optional[str],
    notes: Optional[str],
    existing_description: Optional[str] = None,
    research_result: Optional[ResearchResult] = None,
) -> tuple[str, Dict[str, str]]:
    """Build a structured, strictly grounded listing draft when LLM providers are unavailable."""
    specs: Dict[str, str] = {"Category": category_name}
    bullets: list[str] = []

    if research_result and research_result.is_successful and research_result.verified_facts:
        for k, v in list(research_result.verified_facts.items())[:8]:
            specs[str(k)] = str(v)
            if len(bullets) < 4:
                bullets.append(f"• {k}: {v}")

    if brand_or_material and brand_or_material.strip():
        bm = brand_or_material.strip()
        specs["Material / Brand"] = bm
        if len(bullets) < 4:
            bullets.append(f"• Material / Brand: {bm}")

    if notes and notes.strip():
        for raw_pt in re.split(r"[;\n]+", notes.strip()):
            pt = raw_pt.strip(" •-*")
            if pt and len(bullets) < 4:
                bullets.append(f"• {pt}")

    if research_result and research_result.is_successful and research_result.verified_facts:
        hook = f"{title} — engineered with verified specifications under {category_name}."
    elif existing_description and len(existing_description.strip()) >= 40 and not bullets:
        hook = existing_description.strip()
    else:
        hook = f"{title} — thoughtfully curated under {category_name} for reliable everyday use."

    if not bullets:
        bullets.append(f"• Category: {category_name}")
        bullets.append("• Practical design suited for daily use and clean presentation")

    combined = f"{hook}\n\n" + "\n".join(bullets[:4])
    return _truncate_cleanly(combined), specs


def generate_seller_listing_draft(
    title: str,
    category_name: str = "General",
    brand_or_material: Optional[str] = None,
    notes: Optional[str] = None,
    existing_description: Optional[str] = None,
    tone: str = "balanced",
    existing_specifications: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Generate or polish a grounded product description + specifications draft for a seller."""
    clean_title = title.strip()
    clean_category = (category_name or "General").strip()
    clean_brand_mat = (brand_or_material or "").strip() or None
    clean_notes = (notes or "").strip() or None
    clean_existing_desc = (existing_description or "").strip() or None
    clean_tone = tone.strip().lower() if tone and tone.strip().lower() in _TONE_GUIDANCE else "balanced"
    tone_instruction = _TONE_GUIDANCE[clean_tone]
    base_specs = dict(existing_specifications or {})

    # Perform live product-name research so branded/named products (e.g., iPhone 18 Pro)
    # get verified specs grounded by Product Title instead of relying on stale/wrong seller drafts.
    research_result: Optional[ResearchResult] = None
    try:
        lookup_product = Product(id=0, name=clean_title, specifications=base_specs)
        research_result = ProductResearchService.research_product(lookup_product, allow_live_search=True)
    except Exception as exc:
        logger.warning("Product-name research skipped due to error (%s).", exc)

    has_verified_research = bool(
        research_result and research_result.is_successful and research_result.verified_facts
    )
    has_conflicts = bool(research_result and research_result.conflicting_facts)
    effective_existing_desc = (
        None
        if (clean_existing_desc and (_has_ecosystem_contradiction(clean_title, clean_existing_desc) or has_conflicts))
        else clean_existing_desc
    )

    mode_instruction = (
        "Improve and polish the seller's existing description into a clearer, higher-converting listing. "
        "CRITICAL: Cross-check the existing description against the Product Title and Verified Researched Specifications (if provided). "
        "If the existing description contains wrong, contradictory, or unrelated product details, replace and correct them to match the Product Title and verified facts instead of preserving inaccuracies."
        if effective_existing_desc
        else "Write a fresh, conversion-ready product description from the Product Title, Verified Researched Specifications (if provided), category, and seller notes."
    )

    system_prompt = (
        "You are an expert e-commerce catalog copywriter for MarketHub (an Indian multi-vendor marketplace).\n"
        f"{mode_instruction}\n"
        f"Tone: {tone_instruction}\n\n"
        "Output a valid JSON object with exact keys:\n"
        '  "description": string (200 to 850 characters, formatted for scannability:\n'
        "    - Start with 1 crisp opening sentence explaining what the product is and its main benefit.\n"
        "    - Follow with 3-4 short bullet points starting with '• ' covering key features, specs, material, or usage.\n"
        "    - End with 1 brief care/usage note if relevant.\n"
        "    - STRICT GROUNDING: Base technical specs (display size, processor, camera, battery mAh, wattage, materials, etc.) ONLY on Verified Researched Specifications (when provided) or verified seller input. Do NOT invent unverified numbers, warranties, return windows, or banned superlatives like 'lifetime warranty' or 'indestructible'.),\n"
        '  "specifications": object (3 to 8 clean key-value string pairs such as Display, Processor, Camera, Material, Fit, Finish, Dimensions, Usage — strictly grounded in Verified Researched Specifications or seller input).\n'
    )
    researched_specs_block = (
        json.dumps(research_result.verified_facts, ensure_ascii=False)
        if has_verified_research and research_result is not None
        else "None"
    )
    user_prompt = (
        f"Product Title: {clean_title}\n"
        f"Category: {clean_category}\n"
        f"Brand / Material: {clean_brand_mat or (research_result.exact_brand if has_verified_research and research_result else 'Not provided')}\n"
        f"Verified Researched Specifications (from Product Title): {researched_specs_block}\n"
        f"Seller Notes: {clean_notes or 'None'}\n"
        f"Existing Description to Improve (verify against Product Title): {effective_existing_desc or 'None'}\n"
        f"Existing Specifications: {base_specs or 'None'}\n"
        "Return ONLY valid JSON."
    )

    provider_used = "fallback"
    model_used = "deterministic"
    is_fallback = True
    raw_description = ""
    raw_specs: Dict[str, str] = {}

    try:
        manager = get_llm_manager()
        data, provider_used, model_used, is_fallback = manager.complete_json_with_fallback(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=800,
            primary_timeout_seconds=15.0,
            fallback_timeout_seconds=25.0,
        )
        raw_description = _truncate_cleanly(str(data.get("description") or ""))
        raw_specs = _sanitize_specs_dict(data.get("specifications"))
    except LLMProviderError as exc:
        logger.warning("Seller AI listing LLM unavailable (%s); using grounded fallback.", exc)
    except Exception as exc:
        logger.warning("Unexpected error in seller AI listing generation (%s); using grounded fallback.", exc)

    if len(raw_description) < 60:
        raw_description, fallback_specs = _deterministic_listing_fallback(
            title=clean_title,
            category_name=clean_category,
            brand_or_material=clean_brand_mat,
            notes=clean_notes,
            existing_description=effective_existing_desc,
            research_result=research_result,
        )
        if not raw_specs:
            raw_specs = fallback_specs
        provider_used = "fallback"
        model_used = "deterministic"
        is_fallback = True

    # Build transient product record with verified seller-provided ground truth (never trust unverified existing_description)
    ground_truth_desc = " ".join(
        p for p in [clean_brand_mat or "", clean_notes or ""] if p
    ).strip()
    transient_product = Product(
        name=clean_title,
        description=ground_truth_desc,
        specifications=base_specs,
        is_returnable=True,
        warranty_duration=None,
    )
    payload = EnrichedProductPayload(
        long_form_description=raw_description,
        extracted_specifications=raw_specs,
    )
    outcome = ProductEnrichmentValidator.validate_enrichment(
        product=transient_product,
        payload=payload,
        research_result=research_result,
    )

    return {
        "description": _truncate_cleanly(outcome.sanitized_description),
        "specifications": outcome.sanitized_specifications,
        "validation_status": outcome.status,
        "warnings": outcome.warnings,
        "errors": outcome.errors,
        "provider": provider_used,
        "model": model_used,
        "is_fallback": is_fallback,
    }


_REPLY_TONE_GUIDANCE: Dict[str, str] = {
    "professional": "Polite, clear, concise, and business-professional tone.",
    "friendly": "Warm, approachable, and helpful merchant tone.",
    "apologetic": "Empathetic, accountable, and solution-oriented tone acknowledging the customer's concern.",
}


def _build_product_ground_truth(product: Optional[Product]) -> Dict[str, Any]:
    """Extract strictly grounded catalog, variant, and policy facts for reply drafting."""
    if not product:
        return {}
    specs = product.specifications if isinstance(product.specifications, dict) else {}
    variants = [
        {
            "title": getattr(v, "title", None) or getattr(v, "sku", None),
            "price_inr": float(v.price) if getattr(v, "price", None) is not None else None,
            "stock_quantity": int(getattr(v, "stock_quantity", 0) or 0),
            "attributes": getattr(v, "attributes", None) or {},
        }
        for v in (getattr(product, "variants", None) or [])
        if getattr(v, "is_active", True)
    ][:8]
    return {
        "name": product.name,
        "description": product.description or "",
        "specifications": specs,
        "variants": variants,
        "price_inr": float(product.price) if product.price is not None else None,
        "stock_quantity": int(product.stock_quantity or 0),
        "is_returnable": bool(product.is_returnable),
        "return_window_days": int(product.return_window_days if product.return_window_days is not None else 7),
        "warranty_duration": product.warranty_duration,
        "warranty_details": product.warranty_details,
        "is_cod_eligible": bool(product.is_cod_eligible),
    }


def _deterministic_reply_fallback(
    target_type: str,
    customer_text: str,
    product: Optional[Product],
    tone: str,
    rating: Optional[int] = None,
) -> tuple[str, list[str]]:
    """Build a grounded, tone-appropriate reply draft when LLM providers are unavailable."""
    prod_name = product.name if product else "this product"
    q = (customer_text or "").lower()
    sources: list[str] = ["catalog"] if product else []

    if target_type == "review":
        is_low = rating is not None and rating <= 3
        if tone == "apologetic" or is_low:
            prefix = f"Thank you for sharing your honest feedback on {prod_name}. We are sorry your experience did not fully meet expectations."
            if product and product.is_returnable:
                days = product.return_window_days if product.return_window_days is not None else 7
                sources.append("policy")
                suffix = f" If you need assistance, this item is covered by our {days}-day return window, and our team is here to help."
            else:
                suffix = " We are reviewing your feedback with our quality team to improve."
            return _truncate_cleanly(prefix + suffix, 900), sources
        if tone == "friendly":
            return _truncate_cleanly(
                f"Thanks so much for reviewing {prod_name}! We're thrilled to hear from you and truly appreciate your support.",
                900,
            ), sources
        return _truncate_cleanly(
            f"Thank you for your review of {prod_name}. We appreciate your feedback and look forward to serving you again.",
            900,
        ), sources

    # Inquiry fallback grounded in product facts
    if product:
        if any(w in q for w in ("return", "refund", "exchange", "wapas")):
            sources.append("policy")
            if product.is_returnable:
                days = product.return_window_days if product.return_window_days is not None else 7
                return f"Hello! {prod_name} is eligible for return within {days} days of delivery.", sources
            return f"Hello! Please note that {prod_name} is marked as non-returnable.", sources

        if "warranty" in q or "guarantee" in q:
            sources.append("policy")
            if product.warranty_duration:
                details = f" ({product.warranty_details})" if product.warranty_details else ""
                return f"Hello! {prod_name} includes {product.warranty_duration} warranty{details}.", sources
            return f"Hello! Warranty coverage is not currently specified in the listing for {prod_name}.", sources

        if any(w in q for w in ("cod", "cash")):
            sources.append("policy")
            cod_msg = "is available" if product.is_cod_eligible else "is not available"
            return f"Hello! Cash on Delivery (COD) {cod_msg} for {prod_name}.", sources

        if any(w in q for w in ("price", "cost", "rate", "kitne", "daam")) and product.price is not None:
            return f"Hello! {prod_name} is currently listed at ₹{float(product.price):,.2f}.", sources

        if any(w in q for w in ("stock", "available", "milega")):
            qty = int(product.stock_quantity or 0)
            msg = f"is currently in stock ({qty} units available)" if qty > 0 else "is currently out of stock"
            return f"Hello! {prod_name} {msg}.", sources

        variants = [v for v in (getattr(product, "variants", None) or []) if getattr(v, "is_active", True)]
        if variants and any(w in q for w in ("variant", "size", "color", "colour", "option")):
            opts = []
            for v in variants[:5]:
                attrs = v.attributes if isinstance(v.attributes, dict) else {}
                lbl = ", ".join(f"{k}: {val}" for k, val in attrs.items()) if attrs else (v.title or v.sku or "Option")
                opts.append(f"{lbl} (₹{float(v.price):,.2f})")
            return f"Hello! {prod_name} is available in: " + "; ".join(opts) + ".", sources

        specs = product.specifications if isinstance(product.specifications, dict) else {}
        for k, v in specs.items():
            if k.lower() in q and v:
                sources.append("specifications")
                return f"Hello! Regarding {prod_name}, {k}: {v}. Let us know if you need anything else!", sources

        q_tokens = {t for t in re.findall(r"[a-z0-9]{3,}", q) if t not in {"what", "this", "that", "does", "have", "with", "from", "about"}}
        if q_tokens and specs:
            matched = [f"{k}: {v}" for k, v in specs.items() if v and any(tok in f"{k} {v}".lower() for tok in q_tokens)]
            if matched:
                sources.append("specifications")
                return f"Hello! For {prod_name}: " + "; ".join(matched[:4]) + ".", sources

        if product.description:
            sources.append("description")
            return _truncate_cleanly(
                f"Hello! Thank you for your interest in {prod_name}. {product.description}",
                900,
            ), sources

    if tone == "apologetic":
        return f"Hello, thank you for reaching out about {prod_name}. We appreciate your patience and are happy to help clarify any details.", sources
    if tone == "friendly":
        return f"Hi there! Thanks for asking about {prod_name}. Let us know if you'd like any additional details!", sources
    return f"Hello, thank you for your inquiry regarding {prod_name}. Please let us know if you need any further details.", sources


def generate_seller_reply_draft(
    db: Session,
    seller_id: int,
    seller_role: str,
    target_type: str,
    target_id: int,
    tone: str = "professional",
    existing_draft: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a grounded AI reply draft for a seller's product inquiry or customer review."""
    clean_tone = tone.strip().lower() if tone and tone.strip().lower() in _REPLY_TONE_GUIDANCE else "professional"
    tone_instruction = _REPLY_TONE_GUIDANCE[clean_tone]

    product: Optional[Product] = None
    customer_context: Dict[str, Any] = {}
    customer_text = ""
    rating_val: Optional[int] = None

    if target_type == "inquiry":
        inquiry = db.query(SupportQuery).filter(SupportQuery.id == target_id).first()
        if not inquiry:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")
        if inquiry.seller_id != seller_id and seller_role != "ADMIN":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not authorized to draft replies for another merchant's inquiry",
            )
        if inquiry.product_id:
            product = db.query(Product).filter(Product.id == inquiry.product_id).first()
        customer_text = f"{inquiry.subject or ''} {inquiry.message or ''}".strip()
        customer_context = {
            "type": "product_inquiry",
            "subject": inquiry.subject or "",
            "question": inquiry.message or "",
        }
    else:
        review = db.query(ProductReview).filter(ProductReview.id == target_id).first()
        if not review:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")
        product = db.query(Product).filter(Product.id == review.product_id).first()
        if not product or (product.seller_id != seller_id and seller_role != "ADMIN"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not authorized to draft replies for another merchant's review",
            )
        rating_val = int(review.rating) if review.rating is not None else None
        customer_text = f"{review.title or ''} {review.comment or ''}".strip()
        customer_context = {
            "type": "customer_review",
            "rating": rating_val,
            "title": review.title or "",
            "comment": review.comment or "",
        }

    product_facts = _build_product_ground_truth(product)
    clean_existing_draft = (existing_draft or "").strip() or None

    draft_mode = (
        "Polish and improve the seller's rough draft reply below into a clear, well-structured response while keeping their intent."
        if clean_existing_draft
        else "Draft a fresh, helpful merchant response directly addressing the buyer's specific point(s)."
    )

    system_prompt = (
        "You are MarketHub's Seller Reply Copilot.\n"
        f"{draft_mode}\n"
        f"Length & Tone: 2-4 concise sentences (max 750 chars). Tone: {tone_instruction}\n"
        "STRICT GROUNDING & QUALITY RULES:\n"
        "- Directly reference the specific question, praise, or concern raised by the buyer (avoid generic templates).\n"
        "- Use ONLY facts present in 'product_catalog_facts' (description, specifications, variants, policy, stock, price).\n"
        "- NEVER invent warranties, return windows, battery/wattage/dimensions, or refund promises not in 'product_catalog_facts'.\n"
        "- If the buyer asks for a specification missing from 'product_catalog_facts', politely state it is not currently listed and offer to verify.\n"
        "- If the buyer wrote in Hinglish, you may reply in clear, polite English (or natural English-Hinglish if appropriate).\n"
        "- Return ONLY valid JSON: {\"draft_reply\": \"...\", \"sources\": [\"description\" | \"specifications\" | \"policy\" | \"catalog\"]}"
    )
    user_prompt = (
        f"Customer Input:\n{json.dumps(customer_context, ensure_ascii=False)}\n\n"
        f"Seller's Rough Draft to Improve: {clean_existing_draft or 'None'}\n\n"
        f"Product Catalog Facts:\n{json.dumps(product_facts, ensure_ascii=False)}"
    )

    draft_reply = ""
    sources: list[str] = []
    provider_used = "fallback"
    model_used = "deterministic"
    is_fallback = True

    try:
        manager = get_llm_manager()
        data, provider_used, model_used, is_fallback = manager.complete_json_with_fallback(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=450,
            primary_timeout_seconds=15.0,
            fallback_timeout_seconds=25.0,
        )
        candidate = _truncate_cleanly(str(data.get("draft_reply") or ""), 900)
        if len(candidate) >= 15:
            draft_reply = candidate
            raw_sources = data.get("sources") or []
            sources = [
                str(s)
                for s in raw_sources
                if isinstance(s, str) and s in ("description", "specifications", "policy", "catalog")
            ][:4]
            if not sources:
                sources = ["catalog"]
    except LLMProviderError as exc:
        logger.warning("Seller AI draft-reply LLM unavailable (%s); using grounded fallback.", exc)
    except Exception as exc:
        logger.warning("Unexpected error in seller AI draft-reply (%s); using grounded fallback.", exc)

    if not draft_reply:
        draft_reply, sources = _deterministic_reply_fallback(
            target_type=target_type,
            customer_text=customer_text,
            product=product,
            tone=clean_tone,
            rating=rating_val,
        )
        provider_used = "fallback"
        model_used = "deterministic"
        is_fallback = True

    return {
        "draft_reply": draft_reply,
        "grounded_sources": sources,
        "provider": provider_used,
        "model": model_used,
        "is_fallback": is_fallback,
    }
