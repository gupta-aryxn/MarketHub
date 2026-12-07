"""MarketHub Phase 3 Controlled Product Enrichment Publisher & Rollback CLI.
=============================================================================
Safely publishes validated Phase 2 staging drafts from `product_enrichment_drafts`
to live `products`, enqueues `SYNC_PRODUCT` in `search_sync_outbox`, and refreshes
`product_embeddings` when content hashes change.

Safety & Integrity Guarantees:
- Auto-publishes ONLY `PASSED` drafts from `CATALOG_BASED_AI` or `EXTERNAL_RESEARCH`.
- Hard-blocks `FAILED` and `MANUAL_REVIEW` drafts (never written to `products`).
- Skips `WARNING` drafts (contain unverified material/spec claims).
- Idempotent: only processes `review_status = 'PENDING_REVIEW'`; marks `APPROVED`
  with `reviewed_at = now()` inside the same per-product transaction.
- Never modifies `price`, `stock_quantity`, `is_active`, or `moderation_status`.
- Supports `--dry-run`, `--limit`, `--batch-size`, and `--rollback`.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

# Ensure backend directory is in sys.path when invoked as a script
_CURRENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _CURRENT_DIR not in sys.path:
    sys.path.insert(0, _CURRENT_DIR)

from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.session import SessionLocal
from app.models.product import Product, ProductEmbedding, ProductEnrichmentDraft
from app.search.embeddings import get_embedding_provider
from app.search.search_sync import enqueue_product_sync
from app.services.embedding_service import (
    compute_content_hash,
    generate_product_embedding,
    prepare_product_text,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("markethub.enrichment.publisher")

ELIGIBLE_GENERATION_TYPES = ("CATALOG_BASED_AI", "EXTERNAL_RESEARCH")
ELIGIBLE_VALIDATION_STATUS = "PASSED"

# Keys in extracted_specifications that represent commerce/metadata rather than
# technical product specifications and must not be merged into products.specifications.
EXCLUDED_SPEC_KEYS = {
    "price",
    "product_name",
    "seller_description",
    "is_returnable",
    "return_window_days",
    "return_policy",
    "returnable",
    "warranty",
    "data_source",
}


@dataclass
class PublishSummary:
    mode: str = "publish"
    dry_run: bool = False
    total_pending: int = 0
    eligible_count: int = 0
    blocked_failed_count: int = 0
    blocked_manual_review_count: int = 0
    skipped_warning_count: int = 0
    published_count: int = 0
    rolled_back_count: int = 0
    specs_updated_count: int = 0
    outbox_enqueued_count: int = 0
    embeddings_refreshed_count: int = 0
    embeddings_unchanged_count: int = 0
    embeddings_failed_count: int = 0
    failed_count: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "dry_run": self.dry_run,
            "total_pending": self.total_pending,
            "eligible_count": self.eligible_count,
            "blocked_failed_count": self.blocked_failed_count,
            "blocked_manual_review_count": self.blocked_manual_review_count,
            "skipped_warning_count": self.skipped_warning_count,
            "published_count": self.published_count,
            "rolled_back_count": self.rolled_back_count,
            "specs_updated_count": self.specs_updated_count,
            "outbox_enqueued_count": self.outbox_enqueued_count,
            "embeddings_refreshed_count": self.embeddings_refreshed_count,
            "embeddings_unchanged_count": self.embeddings_unchanged_count,
            "embeddings_failed_count": self.embeddings_failed_count,
            "failed_count": self.failed_count,
            "errors": self.errors,
        }


def is_draft_eligible_for_publish(draft: ProductEnrichmentDraft) -> bool:
    """Return True only for pending PASSED drafts from AI/research pipelines."""
    if draft.review_status != "PENDING_REVIEW":
        return False
    if draft.generation_type == "MANUAL_REVIEW":
        return False
    if draft.validation_status == "FAILED":
        return False
    if draft.validation_status != ELIGIBLE_VALIDATION_STATUS:
        return False
    if draft.generation_type not in ELIGIBLE_GENERATION_TYPES:
        return False
    if not draft.generated_description or not draft.generated_description.strip():
        return False
    return True


def merge_non_conflicting_specifications(
    existing_specs: dict[str, Any] | None,
    extracted_specs: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, bool]:
    """Merge non-conflicting technical specifications without overwriting existing keys.

    Returns (merged_specs, changed).
    """
    if not extracted_specs or not isinstance(extracted_specs, dict):
        return existing_specs, False

    base: dict[str, Any] = dict(existing_specs) if isinstance(existing_specs, dict) else {}
    existing_lower = {str(k).strip().lower() for k in base.keys()}
    changed = False

    for raw_key, raw_val in extracted_specs.items():
        if raw_key is None:
            continue
        key = str(raw_key).strip()
        key_lower = key.lower()
        if not key or key_lower in EXCLUDED_SPEC_KEYS or "price" in key_lower:
            continue
        if raw_val is None or raw_val == "" or isinstance(raw_val, (dict, list)):
            continue
        if key_lower in existing_lower:
            continue

        base[key] = raw_val
        existing_lower.add(key_lower)
        changed = True

    if not changed:
        return existing_specs, False
    return base, True


def _refresh_embedding_if_changed(
    db: Session,
    product_id: int,
    summary: PublishSummary,
    embedding_fn: Callable[[Session, int], ProductEmbedding | None] = generate_product_embedding,
) -> None:
    """Refresh ProductEmbedding only when content_hash or model_name changed."""
    try:
        provider = get_embedding_provider()
        if not provider.is_configured():
            return

        product = (
            db.query(Product)
            .options(joinedload(Product.category), selectinload(Product.variants))
            .filter(Product.id == product_id)
            .first()
        )
        if not product:
            return

        new_hash = compute_content_hash(prepare_product_text(product))
        existing = (
            db.query(ProductEmbedding)
            .filter(ProductEmbedding.product_id == product_id)
            .first()
        )
        if (
            existing is not None
            and existing.content_hash == new_hash
            and existing.model_name == provider.model_name
        ):
            summary.embeddings_unchanged_count += 1
            return

        result = embedding_fn(db, product_id)
        if result is not None:
            summary.embeddings_refreshed_count += 1
    except Exception as exc:
        db.rollback()
        summary.embeddings_failed_count += 1
        logger.warning("Embedding refresh failed for product_id=%d: %s", product_id, exc)


def publish_eligible_drafts(
    db: Session,
    batch_size: int = 50,
    limit: int | None = None,
    dry_run: bool = False,
    skip_embeddings: bool = False,
    embedding_fn: Callable[[Session, int], ProductEmbedding | None] = generate_product_embedding,
) -> PublishSummary:
    """Publish eligible PASSED enrichment drafts in per-product transactions."""
    summary = PublishSummary(mode="publish", dry_run=dry_run)

    pending_drafts = (
        db.query(ProductEnrichmentDraft)
        .filter(ProductEnrichmentDraft.review_status == "PENDING_REVIEW")
        .order_by(ProductEnrichmentDraft.id.asc())
        .all()
    )
    summary.total_pending = len(pending_drafts)

    eligible_ids: list[int] = []
    for d in pending_drafts:
        if d.generation_type == "MANUAL_REVIEW":
            summary.blocked_manual_review_count += 1
        elif d.validation_status == "FAILED":
            summary.blocked_failed_count += 1
        elif d.validation_status == "WARNING":
            summary.skipped_warning_count += 1
        elif is_draft_eligible_for_publish(d):
            eligible_ids.append(d.id)

    if limit is not None and limit >= 0:
        eligible_ids = eligible_ids[:limit]

    summary.eligible_count = len(eligible_ids)

    logger.info(
        "Publish scan: total_pending=%d, eligible=%d, blocked_failed=%d, blocked_manual_review=%d, skipped_warning=%d, dry_run=%s",
        summary.total_pending,
        summary.eligible_count,
        summary.blocked_failed_count,
        summary.blocked_manual_review_count,
        summary.skipped_warning_count,
        dry_run,
    )

    if dry_run or not eligible_ids:
        return summary

    safe_batch_size = max(1, batch_size)
    for start in range(0, len(eligible_ids), safe_batch_size):
        chunk_ids = eligible_ids[start : start + safe_batch_size]
        logger.info(
            "Publishing batch %d-%d of %d...",
            start + 1,
            start + len(chunk_ids),
            len(eligible_ids),
        )

        for draft_id in chunk_ids:
            try:
                draft = (
                    db.query(ProductEnrichmentDraft)
                    .filter(
                        ProductEnrichmentDraft.id == draft_id,
                        ProductEnrichmentDraft.review_status == "PENDING_REVIEW",
                    )
                    .first()
                )
                if not draft or not is_draft_eligible_for_publish(draft):
                    continue

                product = db.query(Product).filter(Product.id == draft.product_id).first()
                if not product:
                    raise ValueError(f"Product {draft.product_id} not found for draft {draft.id}")

                product.description = draft.generated_description
                merged_specs, specs_changed = merge_non_conflicting_specifications(
                    product.specifications,
                    draft.extracted_specifications,
                )
                if specs_changed:
                    product.specifications = merged_specs
                    summary.specs_updated_count += 1

                draft.review_status = "APPROVED"
                draft.reviewed_at = datetime.now(timezone.utc)

                enqueue_product_sync(db, product.id)
                db.commit()

                summary.published_count += 1
                summary.outbox_enqueued_count += 1

                if not skip_embeddings:
                    _refresh_embedding_if_changed(
                        db=db,
                        product_id=product.id,
                        summary=summary,
                        embedding_fn=embedding_fn,
                    )
            except Exception as exc:
                db.rollback()
                summary.failed_count += 1
                err_msg = f"draft_id={draft_id}: {exc}"
                summary.errors.append(err_msg)
                logger.error("Failed publishing %s", err_msg)

    logger.info("Publish complete: %s", summary.to_dict())
    return summary


def rollback_approved_drafts(
    db: Session,
    batch_size: int = 50,
    limit: int | None = None,
    dry_run: bool = False,
    skip_embeddings: bool = False,
    embedding_fn: Callable[[Session, int], ProductEmbedding | None] = generate_product_embedding,
) -> PublishSummary:
    """Restore original_description_snapshot for APPROVED drafts and revert status."""
    summary = PublishSummary(mode="rollback", dry_run=dry_run)

    query = (
        db.query(ProductEnrichmentDraft)
        .filter(ProductEnrichmentDraft.review_status == "APPROVED")
        .order_by(ProductEnrichmentDraft.reviewed_at.desc(), ProductEnrichmentDraft.id.desc())
    )
    if limit is not None and limit >= 0:
        query = query.limit(limit)

    approved_drafts = query.all()
    draft_ids = [d.id for d in approved_drafts]
    summary.eligible_count = len(draft_ids)

    logger.info(
        "Rollback scan: approved_drafts=%d, dry_run=%s",
        summary.eligible_count,
        dry_run,
    )

    if dry_run or not draft_ids:
        return summary

    safe_batch_size = max(1, batch_size)
    for start in range(0, len(draft_ids), safe_batch_size):
        chunk_ids = draft_ids[start : start + safe_batch_size]
        logger.info(
            "Rolling back batch %d-%d of %d...",
            start + 1,
            start + len(chunk_ids),
            len(draft_ids),
        )

        for draft_id in chunk_ids:
            try:
                draft = (
                    db.query(ProductEnrichmentDraft)
                    .filter(
                        ProductEnrichmentDraft.id == draft_id,
                        ProductEnrichmentDraft.review_status == "APPROVED",
                    )
                    .first()
                )
                if not draft:
                    continue

                product = db.query(Product).filter(Product.id == draft.product_id).first()
                if not product:
                    raise ValueError(f"Product {draft.product_id} not found for draft {draft.id}")

                product.description = draft.original_description_snapshot
                draft.review_status = "PENDING_REVIEW"
                draft.reviewed_at = None

                enqueue_product_sync(db, product.id)
                db.commit()

                summary.rolled_back_count += 1
                summary.outbox_enqueued_count += 1

                if not skip_embeddings:
                    _refresh_embedding_if_changed(
                        db=db,
                        product_id=product.id,
                        summary=summary,
                        embedding_fn=embedding_fn,
                    )
            except Exception as exc:
                db.rollback()
                summary.failed_count += 1
                err_msg = f"rollback draft_id={draft_id}: {exc}"
                summary.errors.append(err_msg)
                logger.error("Failed %s", err_msg)

    logger.info("Rollback complete: %s", summary.to_dict())
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="MarketHub Phase 3 Controlled Enrichment Publisher & Rollback"
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview without mutating database")
    parser.add_argument("--limit", type=int, default=None, help="Maximum drafts to process")
    parser.add_argument("--batch-size", type=int, default=50, help="Batch size for progress logging")
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="Restore original_description_snapshot for APPROVED drafts",
    )
    parser.add_argument(
        "--skip-embeddings",
        action="store_true",
        help="Skip refreshing product_embeddings after DB updates",
    )

    args = parser.parse_args()
    db = SessionLocal()
    try:
        if args.rollback:
            summary = rollback_approved_drafts(
                db=db,
                batch_size=args.batch_size,
                limit=args.limit,
                dry_run=args.dry_run,
                skip_embeddings=args.skip_embeddings,
            )
        else:
            summary = publish_eligible_drafts(
                db=db,
                batch_size=args.batch_size,
                limit=args.limit,
                dry_run=args.dry_run,
                skip_embeddings=args.skip_embeddings,
            )
        print(summary.to_dict())
        return 1 if summary.failed_count > 0 else 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
