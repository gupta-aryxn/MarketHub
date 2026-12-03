"""MarketHub Batch Product Vector Embedding Ingestion Utility.
============================================================
Generates dense vector embeddings for eligible marketplace products and stores
them in the PostgreSQL 'product_embeddings' table.

Guarantees:
- Strictly enforces MarketHub marketplace eligibility rules (active, approved seller,
  approved moderation, price > 0) via product_document.get_eligible_products_query().
- Resumable Execution: Skips products that already have current embeddings unless --force is specified.
- Change Detection: Automatically detects when product content or embedding model has changed.
- Deduplication: Product IDs are unique in product_embeddings (1:1 with Product).
- Exponential Backoff & Retries: Recovers smoothly from transient API throttling or network hiccups.
- Batching: Configurable batch processing with database commit checkpoints.
- Safe Error Handling: Individual product failures are logged and tracked without aborting the batch run.
- Zero Secret Exposure: Never logs API keys or credentials.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any

# Ensure backend directory is in sys.path
_CURRENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _CURRENT_DIR not in sys.path:
    sys.path.insert(0, _CURRENT_DIR)

from sqlalchemy.orm import Session
from app.db.session import SessionLocal
from app.models import Product, ProductEmbedding, Category
from app.search.product_document import get_eligible_products_query, resolve_seller_name
from app.search.embeddings import (
    get_embedding_provider,
    BaseEmbeddingProvider,
    EmbeddingProviderError,
    UnavailableEmbeddingProvider,
)

logger = logging.getLogger("markethub.generate_embeddings")


def build_product_text_representation(
    product_name: str,
    category_name: str | None,
    seller_name: str | None,
    description: str | None,
    sku: str | None,
) -> str:
    """Build standardized structured text representation of a product for semantic embedding."""
    parts = [f"Product: {product_name.strip()}"]
    if category_name:
        parts.append(f"Category: {category_name.strip()}")
    if seller_name:
        parts.append(f"Store: {seller_name.strip()}")
    if sku:
        parts.append(f"SKU: {sku.strip()}")
    if description and description.strip():
        parts.append(f"Description: {description.strip()}")
    return ". ".join(parts)


def compute_text_hash(text: str) -> str:
    """Generate SHA-256 fingerprint of the product text representation."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def generate_all_embeddings(
    batch_size: int = 20,
    force: bool = False,
    dry_run: bool = False,
    delay_between_batches: float = 0.2,
    limit: int | None = None,
    db: Session | None = None,
) -> dict[str, Any]:
    """Batch generate and upsert dense vector embeddings for eligible marketplace products.

    Args:
        batch_size: Number of products to process per batch before committing transaction.
        force: When True, regenerate embeddings even if unchanged.
        dry_run: When True, inspect and report work required without calling API or modifying DB.
        delay_between_batches: Pause in seconds between batches to respect rate limits.
        limit: Optional maximum number of products to process in this run.
        db: Optional active SQLAlchemy session.

    Returns:
        dict: Detailed execution report.
    """
    start_time = time.perf_counter()
    provider = get_embedding_provider()

    if not dry_run and not provider.is_configured():
        reason = getattr(provider, "reason", "Embedding provider is not configured.")
        logger.error("Embedding generation aborted: %s", reason)
        return {
            "status": "failed",
            "reason": reason,
            "provider": provider.provider_name,
            "is_configured": False,
        }

    own_session = db is None
    session = db if db is not None else SessionLocal()

    try:
        # 1. Query eligible products joined with category and seller details
        query = get_eligible_products_query(session).order_by(Product.id.asc())

        if limit is not None and limit > 0:
            query = query.limit(limit)

        products_data = query.all()
        total_eligible = len(products_data)

        # 2. Query existing embeddings for change detection
        existing_embeddings_rows = session.query(
            ProductEmbedding.product_id,
            ProductEmbedding.model_name,
            ProductEmbedding.updated_at,
        ).all()
        existing_embeddings_map = {
            row[0]: {"model_name": row[1], "updated_at": row[2]}
            for row in existing_embeddings_rows
        }

        # 3. Categorize products into pending vs already up-to-date
        pending_items: list[tuple[Product, str]] = []
        skipped_up_to_date = 0

        for prod, cat_id, cat_name, cat_slug, user_id, user_name, shop_name, *rest in products_data:
            resolved_seller = resolve_seller_name(shop_name, user_name, prod.seller_id)
            text_repr = build_product_text_representation(
                product_name=prod.name,
                category_name=cat_name,
                seller_name=resolved_seller,
                description=prod.description,
                sku=prod.sku,
            )

            existing = existing_embeddings_map.get(prod.id)
            is_up_to_date = False

            if existing and not force:
                same_model = existing["model_name"] == provider.model_name
                not_modified_since = (
                    prod.updated_at is not None
                    and existing["updated_at"] is not None
                    and prod.updated_at <= existing["updated_at"]
                )
                if same_model and not_modified_since:
                    is_up_to_date = True

            if is_up_to_date:
                skipped_up_to_date += 1
            else:
                pending_items.append((prod, text_repr))

        if dry_run:
            return {
                "status": "dry_run_completed",
                "provider": provider.provider_name,
                "model": provider.model_name,
                "total_eligible_products": total_eligible,
                "already_up_to_date": skipped_up_to_date,
                "pending_embedding_generation": len(pending_items),
                "force_mode": force,
                "batch_size": batch_size,
                "dry_run": True,
            }

        # 4. Process pending items in batches with retries
        generated_count = 0
        updated_count = 0
        failed_count = 0
        failed_ids: list[int] = []

        total_pending = len(pending_items)
        logger.info(
            "Starting embedding generation: %d products to process (%d already up-to-date)",
            total_pending,
            skipped_up_to_date,
        )

        for i in range(0, total_pending, batch_size):
            batch = pending_items[i : i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (total_pending + batch_size - 1) // batch_size

            # Attempt high-performance batch generation first
            vectors: list[list[float]] | None = None
            try:
                vectors = provider.generate_documents_batch([text_repr for _, text_repr in batch])
            except Exception as batch_exc:
                logger.warning(
                    "Batch %d generation failed (%s), falling back to individual calls: %s",
                    batch_num,
                    type(batch_exc).__name__,
                    batch_exc,
                )
                vectors = None

            for idx, (prod, text_repr) in enumerate(batch):
                vector: list[float] | None = vectors[idx] if (vectors and idx < len(vectors)) else None

                # Fallback / individual retry logic if batch call did not produce vector
                if vector is None:
                    max_retries = 3
                    for attempt in range(1, max_retries + 1):
                        try:
                            vector = provider.generate_document_embedding(text_repr)
                            break
                        except Exception as exc:
                            if attempt < max_retries:
                                backoff = 2 ** attempt
                                logger.warning(
                                    "Transient error embedding product #%d (attempt %d/%d), retrying in %ds: %s",
                                    prod.id,
                                    attempt,
                                    max_retries,
                                    backoff,
                                    exc,
                                )
                                time.sleep(backoff)
                            else:
                                logger.error(
                                    "Failed to generate embedding for product #%d after %d attempts: %s",
                                    prod.id,
                                    max_retries,
                                    exc,
                                )

                if vector is None:
                    failed_count += 1
                    failed_ids.append(prod.id)
                    continue

                # Upsert into PostgreSQL product_embeddings table
                now_utc = datetime.now(timezone.utc)
                existing_record = (
                    session.query(ProductEmbedding)
                    .filter(ProductEmbedding.product_id == prod.id)
                    .first()
                )

                if existing_record:
                    existing_record.embedding = vector
                    existing_record.dimensions = len(vector)
                    existing_record.model_name = provider.model_name
                    existing_record.updated_at = now_utc
                    updated_count += 1
                else:
                    new_emb = ProductEmbedding(
                        product_id=prod.id,
                        embedding=vector,
                        dimensions=len(vector),
                        model_name=provider.model_name,
                        created_at=now_utc,
                        updated_at=now_utc,
                    )
                    session.add(new_emb)
                    generated_count += 1

            # Commit batch transaction checkpoint
            session.commit()
            logger.info(
                "Batch %d/%d committed (%d processed in this batch).",
                batch_num,
                total_batches,
                len(batch),
            )

            if delay_between_batches > 0 and i + batch_size < total_pending:
                time.sleep(delay_between_batches)

        elapsed = round(time.perf_counter() - start_time, 2)
        return {
            "status": "success",
            "provider": provider.provider_name,
            "model": provider.model_name,
            "dimensions": provider.dimensions,
            "total_eligible_products": total_eligible,
            "already_up_to_date": skipped_up_to_date,
            "newly_generated": generated_count,
            "updated_existing": updated_count,
            "failed_count": failed_count,
            "failed_ids": failed_ids,
            "execution_time_seconds": elapsed,
        }

    except Exception as exc:
        session.rollback()
        logger.error("Embedding generation halted due to fatal exception: %s", exc)
        return {
            "status": "failed",
            "error": str(exc),
        }

    finally:
        if own_session:
            session.close()


def main() -> None:
    """CLI entrypoint for batch product vector embedding generation."""
    parser = argparse.ArgumentParser(
        description="MarketHub Batch Product Vector Embedding Ingestion Utility"
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=20,
        help="Number of products per batch checkpoint (default: 20)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force regeneration of embeddings for all eligible products",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Audit products requiring embeddings without modifying data or invoking remote API",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.2,
        help="Delay in seconds between batches to respect API rate limits (default: 0.2)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of products to process in this run",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    print("=" * 65)
    print("MarketHub Batch Product Embedding Generator")
    print("=" * 65)
    print(f"Mode:        {'DRY-RUN AUDIT' if args.dry_run else ('FORCE REGENERATE' if args.force else 'RESUMABLE UPSERT')}")
    print(f"Batch Size:  {args.batch_size}")
    print(f"Delay:       {args.delay}s")
    if args.limit:
        print(f"Limit:       {args.limit} products")
    print("-" * 65)

    report = generate_all_embeddings(
        batch_size=args.batch_size,
        force=args.force,
        dry_run=args.dry_run,
        delay_between_batches=args.delay,
        limit=args.limit,
    )

    print("\nEXECUTION REPORT:")
    print(json.dumps(report, indent=2))
    print("=" * 65)

    if report.get("status") == "failed":
        sys.exit(1)


if __name__ == "__main__":
    main()

