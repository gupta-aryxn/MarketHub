"""MarketHub Product Enrichment Staging & Batch Orchestrator.
===========================================================
Coordinates the complete enrichment lifecycle:
1. Product Triage & Classification
2. External Research with Provenance Verification
3. High-Quality Prompt & Copy Generation
4. Factual Grounding & Anti-Hallucination Validation
5. Safe Persistence into Staging Table (product_enrichment_drafts)

Guarantees:
- Phase 2 Safety: NEVER writes to products.description or live marketplace search indexes.
- Resume & Idempotence: Safely skips or updates already-staged products across batches.
- Bounded Retries: Exponential backoff on transient network and LLM rate-limit failures.
- Rate-Limit Throttling: Configurable inter-request delay to respect provider quotas.
- Per-Product Error Isolation: Failure on one product never aborts batch execution.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Optional
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import and_, not_

from app.models.product import Product, ProductEnrichmentDraft
from app.services.llm_provider import (
    LLMProviderManager,
    LLMProviderError,
    LLMTransientError,
    LLMResponseValidationError,
)
from app.services.product_classification_service import (
    ProductClassificationService,
    ProductClassificationResult,
    EnrichmentGroup,
)
from app.services.product_research_service import (
    ProductResearchService,
    ResearchResult,
)
from app.services.product_enrichment_service import (
    ProductEnrichmentService,
    EnrichmentGenerationResult,
)
from app.services.product_enrichment_validator import (
    ProductEnrichmentValidator,
    ValidationOutcome,
)

logger = logging.getLogger("markethub.enrichment.orchestrator")


class OrchestrationProductSummary(BaseModel):
    product_id: int
    product_name: str
    triage_group: str
    generation_type: Optional[str] = None
    generation_model: Optional[str] = None
    provider_name: Optional[str] = None
    validation_status: Optional[str] = None
    draft_id: Optional[int] = None
    citations_count: int = 0
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    status: str  # ENRICHED, SKIPPED, FAILED
    reason: Optional[str] = None


class OrchestrationBatchResult(BaseModel):
    total_processed: int = 0
    enriched_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    group_a_count: int = 0
    group_b_count: int = 0
    group_c_count: int = 0
    group_a_staged: int = 0
    group_b_staged: int = 0
    group_c_skipped: int = 0
    validation_passed_count: int = 0
    validation_warning_count: int = 0
    validation_failed_count: int = 0
    duplicate_prevented_count: int = 0
    provider_counts: dict[str, int] = Field(default_factory=lambda: {"groq": 0, "ollama": 0})
    total_citations_captured: int = 0
    dry_run: bool = False
    items: list[OrchestrationProductSummary] = Field(default_factory=list)


class ProductEnrichmentOrchestrator:
    """Orchestrates end-to-end product enrichment pipeline."""

    def __init__(
        self,
        db: Session,
        llm_manager: Optional[LLMProviderManager] = None,
        throttle_delay_seconds: float = 0.0,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
    ):
        self.db = db
        self.classification_service = ProductClassificationService()
        self.research_service = ProductResearchService()
        self.enrichment_service = ProductEnrichmentService(llm_manager=llm_manager)
        self.validator = ProductEnrichmentValidator()
        self.throttle_delay_seconds = throttle_delay_seconds
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds

    @classmethod
    def fetch_eligible_products(
        cls,
        db: Session,
        resume: bool = True,
        category_id: Optional[int] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> list[Product]:
        """Fetch products for enrichment.

        If resume=True, bypasses products that already have a draft in product_enrichment_drafts.
        """
        query = db.query(Product)

        if category_id is not None:
            query = query.filter(Product.category_id == category_id)

        if resume:
            # Subquery of already staged products
            staged_product_ids = db.query(ProductEnrichmentDraft.product_id)
            query = query.filter(not_(Product.id.in_(staged_product_ids)))

        query = query.order_by(Product.id.asc())

        if offset is not None:
            query = query.offset(offset)
        if limit is not None:
            query = query.limit(limit)

        return query.all()

    def process_single_product(
        self,
        product: Product,
        dry_run: bool = False,
        allow_replace_pending: bool = True,
        record_manual_review_drafts: bool = True,
    ) -> OrchestrationProductSummary:
        """Run complete enrichment pipeline for a single product with retry and backoff."""
        p_id = product.id
        name = product.name or f"Product #{p_id}"

        # 1. Triage Classification
        triage: ProductClassificationResult = self.classification_service.classify_single(product)

        # Handle Group C: Quarantine
        if triage.group == EnrichmentGroup.MANUAL_REVIEW:
            logger.info("Product %s quarantined in MANUAL_REVIEW: %s", p_id, triage.reason)
            draft_id = None
            if not dry_run and record_manual_review_drafts:
                existing_draft = self.db.query(ProductEnrichmentDraft).filter_by(product_id=p_id).first()
                if not existing_draft:
                    manual_draft = ProductEnrichmentDraft(
                        product_id=p_id,
                        original_description_snapshot=product.description,
                        generated_description=product.description or "Quarantined for merchant/admin manual review.",
                        generated_feature_bullets=[],
                        extracted_specifications={},
                        source_citations=[],
                        generation_type="MANUAL_REVIEW",
                        generation_model="manual_review",
                        confidence_score=0.0,
                        validation_status="WARNING",
                        validation_errors=[triage.reason],
                        review_status="PENDING_REVIEW",
                        processing_error=triage.reason,
                    )
                    self.db.add(manual_draft)
                    self.db.commit()
                    self.db.refresh(manual_draft)
                    draft_id = manual_draft.id

            return OrchestrationProductSummary(
                product_id=p_id,
                product_name=name,
                triage_group=triage.group.value,
                generation_type="MANUAL_REVIEW",
                draft_id=draft_id,
                status="SKIPPED",
                reason=triage.reason,
                warnings=[triage.reason],
            )

        # 2. External Research (for Group B)
        research_result: Optional[ResearchResult] = None
        if triage.group == EnrichmentGroup.EXTERNAL_RESEARCH:
            research_result = self.research_service.research_product(product)
            if not research_result.is_successful and research_result.fallback_recommended:
                logger.info(
                    "Product %s external research unavailable, falling back to catalog context: %s",
                    p_id,
                    research_result.notes,
                )

        # 3. Content Generation with bounded retries and exponential backoff
        gen_result: Optional[EnrichmentGenerationResult] = None
        last_gen_err: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            try:
                gen_result = self.enrichment_service.generate_product_enrichment(
                    product=product,
                    classification=triage,
                    research_result=research_result,
                )
                break  # Success
            except (LLMTransientError, LLMResponseValidationError, LLMProviderError) as transient_err:
                last_gen_err = transient_err
                wait_time = self.backoff_seconds * (2 ** (attempt - 1))
                logger.warning(
                    "Product %s transient generation error (attempt %d/%d): %s; backing off %.1fs.",
                    p_id,
                    attempt,
                    self.max_retries,
                    transient_err,
                    wait_time,
                )
                if attempt < self.max_retries:
                    time.sleep(wait_time)
            except Exception as non_transient_err:
                last_gen_err = non_transient_err
                logger.error("Product %s non-transient generation error: %s", p_id, non_transient_err)
                break

        if not gen_result:
            return OrchestrationProductSummary(
                product_id=p_id,
                product_name=name,
                triage_group=triage.group.value,
                status="FAILED",
                errors=[f"Generation error after {self.max_retries} attempts: {str(last_gen_err)}"],
                reason=str(last_gen_err),
            )

        # 4. Grounding Validation (9 verification vectors)
        validation: ValidationOutcome = self.validator.validate_enrichment(
            product=product,
            payload=gen_result.payload,
            research_result=research_result,
        )

        citations_payload = []
        if research_result and research_result.citations:
            citations_payload = [c.to_dict() for c in research_result.citations]

        draft_id = None
        is_duplicate_prevented = False

        if not dry_run:
            # 5. Safe Persistence into Staging Table (Never products.description)
            existing_pending = self.db.query(ProductEnrichmentDraft).filter(
                and_(
                    ProductEnrichmentDraft.product_id == p_id,
                    ProductEnrichmentDraft.review_status == "PENDING_REVIEW",
                )
            ).first()

            if existing_pending:
                if allow_replace_pending:
                    # Update existing pending draft idempotently
                    existing_pending.original_description_snapshot = product.description
                    existing_pending.generated_description = validation.sanitized_description
                    existing_pending.generated_feature_bullets = gen_result.payload.feature_bullets
                    existing_pending.extracted_specifications = validation.sanitized_specifications
                    existing_pending.source_citations = citations_payload
                    existing_pending.generation_type = gen_result.generation_type
                    existing_pending.generation_model = gen_result.generation_model
                    existing_pending.confidence_score = gen_result.confidence_score
                    existing_pending.validation_status = validation.status
                    existing_pending.validation_errors = validation.errors + validation.warnings
                    existing_pending.updated_at = datetime.now(timezone.utc)
                    self.db.commit()
                    draft_id = existing_pending.id
                    is_duplicate_prevented = True
                else:
                    logger.info("Product %s already has pending draft, skipping.", p_id)
                    return OrchestrationProductSummary(
                        product_id=p_id,
                        product_name=name,
                        triage_group=triage.group.value,
                        generation_type=gen_result.generation_type,
                        generation_model=gen_result.generation_model,
                        provider_name=gen_result.provider_name,
                        validation_status=validation.status,
                        draft_id=existing_pending.id,
                        citations_count=len(citations_payload),
                        warnings=["Active pending draft already exists; left unchanged."],
                        status="SKIPPED",
                        reason="Already staged",
                    )
            else:
                new_draft = ProductEnrichmentDraft(
                    product_id=p_id,
                    original_description_snapshot=product.description,
                    generated_description=validation.sanitized_description,
                    generated_feature_bullets=gen_result.payload.feature_bullets,
                    extracted_specifications=validation.sanitized_specifications,
                    source_citations=citations_payload,
                    generation_type=gen_result.generation_type,
                    generation_model=gen_result.generation_model,
                    confidence_score=gen_result.confidence_score,
                    validation_status=validation.status,
                    validation_errors=validation.errors + validation.warnings,
                    review_status="PENDING_REVIEW",
                )
                self.db.add(new_draft)
                self.db.commit()
                self.db.refresh(new_draft)
                draft_id = new_draft.id

        # Throttle delay between LLM calls to respect API rate limits
        if self.throttle_delay_seconds > 0:
            time.sleep(self.throttle_delay_seconds)

        return OrchestrationProductSummary(
            product_id=p_id,
            product_name=name,
            triage_group=triage.group.value,
            generation_type=gen_result.generation_type,
            generation_model=gen_result.generation_model,
            provider_name=gen_result.provider_name,
            validation_status=validation.status,
            draft_id=draft_id,
            citations_count=len(citations_payload),
            errors=validation.errors,
            warnings=validation.warnings,
            status="ENRICHED",
            reason="Updated existing pending draft" if is_duplicate_prevented else "Staged new draft",
        )

    def process_batch(
        self,
        products: list[Product],
        dry_run: bool = False,
        allow_replace_pending: bool = True,
        record_manual_review_drafts: bool = True,
    ) -> OrchestrationBatchResult:
        """Process a collection of products with strict per-item error isolation."""
        result = OrchestrationBatchResult(dry_run=dry_run)

        for product in products:
            result.total_processed += 1
            try:
                summary = self.process_single_product(
                    product=product,
                    dry_run=dry_run,
                    allow_replace_pending=allow_replace_pending,
                    record_manual_review_drafts=record_manual_review_drafts,
                )
                result.items.append(summary)

                # Group counts
                if summary.triage_group == EnrichmentGroup.CATALOG_BASED_AI.value:
                    result.group_a_count += 1
                elif summary.triage_group == EnrichmentGroup.EXTERNAL_RESEARCH.value:
                    result.group_b_count += 1
                elif summary.triage_group == EnrichmentGroup.MANUAL_REVIEW.value:
                    result.group_c_count += 1

                # Status & Validation counts
                if summary.status == "ENRICHED":
                    result.enriched_count += 1
                    if summary.triage_group == EnrichmentGroup.CATALOG_BASED_AI.value:
                        result.group_a_staged += 1
                    elif summary.triage_group == EnrichmentGroup.EXTERNAL_RESEARCH.value:
                        result.group_b_staged += 1

                    if summary.validation_status == "PASSED":
                        result.validation_passed_count += 1
                    elif summary.validation_status == "WARNING":
                        result.validation_warning_count += 1
                    elif summary.validation_status == "FAILED":
                        result.validation_failed_count += 1

                    if summary.reason and "Updated existing" in summary.reason:
                        result.duplicate_prevented_count += 1

                    # Track provider usage
                    if summary.provider_name:
                        prov = summary.provider_name.lower()
                        result.provider_counts[prov] = result.provider_counts.get(prov, 0) + 1

                    result.total_citations_captured += summary.citations_count

                elif summary.status == "SKIPPED":
                    result.skipped_count += 1
                    if summary.triage_group == EnrichmentGroup.MANUAL_REVIEW.value:
                        result.group_c_skipped += 1
                elif summary.status == "FAILED":
                    result.failed_count += 1

            except Exception as item_err:
                logger.error("Unexpected error processing product %s: %s", product.id, item_err)
                try:
                    self.db.rollback()
                except Exception as rollback_err:
                    logger.error(
                        "Session rollback failed after error on product %s: %s",
                        product.id,
                        rollback_err,
                    )
                result.failed_count += 1
                result.items.append(
                    OrchestrationProductSummary(
                        product_id=product.id,
                        product_name=product.name or f"Product #{product.id}",
                        triage_group="UNKNOWN",
                        status="FAILED",
                        errors=[f"Pipeline crash: {str(item_err)}"],
                        reason="Fatal error",
                    )
                )

        return result
