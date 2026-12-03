"""MarketHub Full-Catalog Product Enrichment Batch CLI.
======================================================
Executes Phase 2 batch staging with:
- Configurable batch size (--batch-size)
- Cap on products to process (--limit)
- Safe resume mode (--resume, default True)
- Configurable throttle delay (--throttle, default 0.5s)
- Dry-run preview (--dry-run)
- Category filter (--category-id)
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from collections import Counter

from app.db.session import SessionLocal
from app.models.product import Product, ProductEnrichmentDraft, Category
from app.services.product_classification_service import ProductClassificationService, EnrichmentGroup
from app.services.product_enrichment_orchestrator import ProductEnrichmentOrchestrator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("markethub.enrichment.batch")


def run_batch_enrichment(
    batch_size: int = 25,
    limit: int | None = None,
    category_id: int | None = None,
    resume: bool = True,
    dry_run: bool = False,
    throttle_delay: float = 0.5,
    record_manual_review: bool = True,
) -> dict:
    db = SessionLocal()
    try:
        # 1. Total Catalog Count
        total_in_db = db.query(Product).count()
        total_drafts_before = db.query(ProductEnrichmentDraft).count()

        logger.info(
            "Starting enrichment batch: Total Products=%d, Existing Drafts=%d, Resume=%s, DryRun=%s",
            total_in_db,
            total_drafts_before,
            resume,
            dry_run,
        )

        # 2. Fetch candidates
        candidates = ProductEnrichmentOrchestrator.fetch_eligible_products(
            db=db,
            resume=resume,
            category_id=category_id,
            limit=limit,
        )

        logger.info("Found %d eligible products to process in this run.", len(candidates))
        if not candidates:
            logger.info("No remaining products to process. Catalog is fully up-to-date!")
            return {
                "total_scanned": total_in_db,
                "candidates_processed": 0,
                "staged_new": 0,
                "total_drafts": total_drafts_before,
            }

        orchestrator = ProductEnrichmentOrchestrator(
            db=db,
            throttle_delay_seconds=throttle_delay,
            max_retries=3,
            backoff_seconds=1.5,
        )

        # Process in chunks of batch_size
        total_enriched = 0
        total_skipped = 0
        total_failed = 0
        val_passed = 0
        val_warning = 0
        val_failed = 0
        citations_total = 0
        provider_stats = Counter()

        for i in range(0, len(candidates), batch_size):
            chunk = candidates[i : i + batch_size]
            logger.info("Processing batch chunk %d-%d of %d...", i + 1, i + len(chunk), len(candidates))
            batch_res = orchestrator.process_batch(
                products=chunk,
                dry_run=dry_run,
                allow_replace_pending=True,
                record_manual_review_drafts=record_manual_review,
            )

            total_enriched += batch_res.enriched_count
            total_skipped += batch_res.skipped_count
            total_failed += batch_res.failed_count
            val_passed += batch_res.validation_passed_count
            val_warning += batch_res.validation_warning_count
            val_failed += batch_res.validation_failed_count
            citations_total += batch_res.total_citations_captured
            for prov, cnt in batch_res.provider_counts.items():
                provider_stats[prov] += cnt

            logger.info(
                "Chunk complete: Enriched=%d, Skipped=%d, Failed=%d, ValPassed=%d",
                batch_res.enriched_count,
                batch_res.skipped_count,
                batch_res.failed_count,
                batch_res.validation_passed_count,
            )

        total_drafts_after = db.query(ProductEnrichmentDraft).count()

        summary = {
            "total_scanned": total_in_db,
            "candidates_processed": len(candidates),
            "total_enriched": total_enriched,
            "total_skipped": total_skipped,
            "total_failed": total_failed,
            "validation_passed": val_passed,
            "validation_warning": val_warning,
            "validation_failed": val_failed,
            "total_citations_captured": citations_total,
            "provider_usage": dict(provider_stats),
            "drafts_before": total_drafts_before,
            "drafts_after": total_drafts_after,
            "dry_run": dry_run,
        }

        logger.info("Batch enrichment execution finished successfully: %s", summary)
        return summary
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MarketHub Catalog Enrichment Batch Runner")
    parser.add_argument("--batch-size", type=int, default=25, help="Batch chunk size")
    parser.add_argument("--limit", type=int, default=None, help="Maximum products to process")
    parser.add_argument("--category-id", type=int, default=None, help="Category ID filter")
    parser.add_argument("--no-resume", action="store_true", help="Do not skip already staged products")
    parser.add_argument("--dry-run", action="store_true", help="Preview without staging")
    parser.add_argument("--throttle", type=float, default=0.5, help="Inter-request delay in seconds")

    args = parser.parse_args()
    run_batch_enrichment(
        batch_size=args.batch_size,
        limit=args.limit,
        category_id=args.category_id,
        resume=not args.no_resume,
        dry_run=args.dry_run,
        throttle_delay=args.throttle,
    )
