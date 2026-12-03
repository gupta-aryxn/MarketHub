"""Product Intelligence and Vector Embedding Service.
===================================================
Handles:
- Consistent product text preparation (title, category, brand, specs, variants, description)
- Content hash generation for instant change detection
- Persistent embedding generation via local Ollama nomic-embed-text provider
- Batch embedding generation with transaction-safe persistence
- Lifecycle synchronization and purging for deleted/ineligible products
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any, Sequence

from sqlalchemy.orm import Session, joinedload, selectinload
from sqlalchemy import or_

from app.models.product import Product, ProductEmbedding, ProductVariant, Category
from app.search.embeddings import (
    get_embedding_provider,
    cosine_similarity,
    EmbeddingProviderError,
    EmbeddingProviderNotConfiguredError,
)

logger = logging.getLogger("markethub.embeddings.service")


def clean_text_field(text: str | None, max_length: int = 1000) -> str:
    """Normalize text by stripping whitespace, removing excessive HTML/spaces, and truncating safely."""
    if not text:
        return ""
    # Strip basic HTML tags
    cleaned = re.sub(r"<[^>]+>", " ", str(text))
    # Normalize multiple whitespace characters
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rsplit(" ", 1)[0] + "..."
    return cleaned


def extract_brand_from_product(product: Product) -> str:
    """Extract brand name from specifications or name."""
    if product.specifications and isinstance(product.specifications, dict):
        for key in ("Brand", "brand", "Brand Name", "Manufacturer"):
            val = product.specifications.get(key)
            if val and isinstance(val, (str, int)):
                return str(val).strip()
    return ""


def format_specifications_summary(specs: dict[str, Any] | None, max_items: int = 8) -> str:
    """Format key product specifications into a concise key-value text line."""
    if not specs or not isinstance(specs, dict):
        return ""
    parts = []
    ignored_keys = {"brand", "sku", "images", "description", "id", "created_at"}
    count = 0
    for key, value in specs.items():
        if not key or str(key).lower() in ignored_keys:
            continue
        if value is None or value == "":
            continue
        if isinstance(value, (dict, list)):
            continue
        parts.append(f"{key}: {value}")
        count += 1
        if count >= max_items:
            break
    return "; ".join(parts)


def format_variants_summary(variants: Sequence[ProductVariant] | None, max_variants: int = 8) -> str:
    """Format product variants (titles and key attributes) into concise text."""
    if not variants:
        return ""
    parts = []
    for var in list(variants)[:max_variants]:
        if not var.is_active:
            continue
        title = var.title or ""
        attrs_str = ""
        if var.attributes and isinstance(var.attributes, dict):
            attrs = [f"{k}={v}" for k, v in var.attributes.items() if v]
            if attrs:
                attrs_str = f" ({', '.join(attrs)})"
        parts.append(f"{title}{attrs_str}")
    return "; ".join(parts)


def prepare_product_text(product: Product) -> str:
    """Generate canonical structured text representation for dense semantic embedding.

    Combines:
    - Product title
    - Category name
    - Brand (where available)
    - Key attributes and specifications
    - Relevant variant information
    - Clean description (truncated safely)
    """
    title = clean_text_field(product.name, max_length=200)
    category_name = ""
    if product.category:
        category_name = clean_text_field(product.category.name, max_length=100)
    elif hasattr(product, "category_name") and product.category_name:
        category_name = clean_text_field(str(product.category_name), max_length=100)

    brand = extract_brand_from_product(product)
    specs_str = format_specifications_summary(product.specifications)
    variants_str = format_variants_summary(getattr(product, "variants", None))
    desc = clean_text_field(product.description, max_length=800)

    segments = [f"Product: {title}"]
    if brand:
        segments.append(f"Brand: {brand}")
    if category_name:
        segments.append(f"Category: {category_name}")
    if specs_str:
        segments.append(f"Specifications: {specs_str}")
    if variants_str:
        segments.append(f"Variants: {variants_str}")
    if desc:
        segments.append(f"Description: {desc}")

    return ". ".join(segments)


def compute_content_hash(text: str) -> str:
    """Compute SHA-256 hash of prepared product text for change detection."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def generate_product_embedding(
    db: Session,
    product_id: int,
    force: bool = False,
) -> ProductEmbedding | None:
    """Generate and persist vector embedding for an individual product.

    Guarantees:
    - Change detection: skips generation if content hash matches existing record (unless force=True).
    - Exception safe: never saves fabricated/mock vectors. Raises or logs on genuine errors.
    - Transactional: persists model_name, dimensions, content_hash, and timestamp.
    """
    product = (
        db.query(Product)
        .options(
            joinedload(Product.category),
            selectinload(Product.variants),
        )
        .filter(Product.id == product_id)
        .first()
    )
    if not product:
        logger.warning("generate_product_embedding: Product #%d not found", product_id)
        return None

    provider = get_embedding_provider()
    if not provider.is_configured():
        logger.info("generate_product_embedding: Provider '%s' is not configured", provider.provider_name)
        return None

    text_repr = prepare_product_text(product)
    content_hash = compute_content_hash(text_repr)

    existing = (
        db.query(ProductEmbedding)
        .filter(ProductEmbedding.product_id == product_id)
        .first()
    )

    if (
        existing
        and not force
        and existing.model_name == provider.model_name
        and existing.content_hash == content_hash
    ):
        logger.debug("Product #%d embedding is already up-to-date (hash match)", product_id)
        return existing

    # Generate embedding via provider
    try:
        vector = provider.generate_document_embedding(text_repr)
    except Exception as exc:
        logger.error("Failed to generate embedding for Product #%d: %s", product_id, exc)
        raise

    if not vector or not isinstance(vector, list):
        raise EmbeddingProviderError(f"Provider returned invalid vector for product #{product_id}")

    now_utc = datetime.now(timezone.utc)
    if existing:
        existing.embedding = vector
        existing.dimensions = len(vector)
        existing.model_name = provider.model_name
        existing.content_hash = content_hash
        existing.status = "COMPLETED"
        existing.updated_at = now_utc
        emb_record = existing
    else:
        emb_record = ProductEmbedding(
            product_id=product_id,
            embedding=vector,
            dimensions=len(vector),
            model_name=provider.model_name,
            content_hash=content_hash,
            status="COMPLETED",
            created_at=now_utc,
            updated_at=now_utc,
        )
        db.add(emb_record)

    db.commit()
    db.refresh(emb_record)
    logger.info("Successfully generated embedding for Product #%d (dims=%d)", product_id, len(vector))
    return emb_record


def purge_product_embedding(db: Session, product_id: int) -> bool:
    """Remove vector embedding for deleted or inactive products."""
    existing = (
        db.query(ProductEmbedding)
        .filter(ProductEmbedding.product_id == product_id)
        .first()
    )
    if existing:
        db.delete(existing)
        db.commit()
        logger.info("Purged embedding for Product #%d", product_id)
        return True
    return False


def batch_generate_embeddings(
    db: Session,
    batch_size: int = 50,
    force: bool = False,
) -> dict[str, int]:
    """Batch generate embeddings for all approved active products requiring indexing.

    Returns:
        dict with counts: {"total": ..., "generated": ..., "skipped": ..., "failed": ...}
    """
    provider = get_embedding_provider()
    if not provider.is_configured():
        logger.warning("batch_generate_embeddings: Embedding provider is not configured")
        return {"total": 0, "generated": 0, "skipped": 0, "failed": 0}

    # Fetch all active and approved products
    products = (
        db.query(Product)
        .options(
            joinedload(Product.category),
            selectinload(Product.variants),
        )
        .filter(
            Product.is_active == True,
            Product.moderation_status == "APPROVED",
        )
        .order_by(Product.id.asc())
        .all()
    )

    total = len(products)
    generated = 0
    skipped = 0
    failed = 0

    # Pre-load existing embeddings
    existing_embs = {
        emb.product_id: emb
        for emb in db.query(ProductEmbedding).all()
    }

    pending_items: list[tuple[Product, str, str]] = []  # (product, text, hash)

    for p in products:
        text = prepare_product_text(p)
        c_hash = compute_content_hash(text)
        existing = existing_embs.get(p.id)

        if (
            existing
            and not force
            and existing.model_name == provider.model_name
            and existing.content_hash == c_hash
        ):
            skipped += 1
        else:
            pending_items.append((p, text, c_hash))

    logger.info(
        "Batch embedding sync: %d total products, %d already up-to-date, %d pending",
        total,
        skipped,
        len(pending_items),
    )

    # Process in chunks using provider's batch API
    for i in range(0, len(pending_items), batch_size):
        chunk = pending_items[i : i + batch_size]
        texts = [item[1] for item in chunk]

        try:
            vectors = provider.generate_documents_batch(texts)
            now_utc = datetime.now(timezone.utc)

            for (p, text, c_hash), vector in zip(chunk, vectors):
                existing = existing_embs.get(p.id)
                if existing:
                    existing.embedding = vector
                    existing.dimensions = len(vector)
                    existing.model_name = provider.model_name
                    existing.content_hash = c_hash
                    existing.status = "COMPLETED"
                    existing.updated_at = now_utc
                else:
                    new_emb = ProductEmbedding(
                        product_id=p.id,
                        embedding=vector,
                        dimensions=len(vector),
                        model_name=provider.model_name,
                        content_hash=c_hash,
                        status="COMPLETED",
                        created_at=now_utc,
                        updated_at=now_utc,
                    )
                    db.add(new_emb)
                    existing_embs[p.id] = new_emb

                generated += 1

            db.commit()
            logger.info("Saved batch of %d embeddings to database", len(chunk))

        except Exception as exc:
            db.rollback()
            logger.error("Failed batch embedding chunk %d-%d: %s", i, i + len(chunk), exc)
            failed += len(chunk)

    return {
        "total": total,
        "generated": generated,
        "skipped": skipped,
        "failed": failed,
    }


def _run_embedding_refresh_worker(product_id: int) -> None:
    """Background worker that refreshes or purges a single product's embedding."""
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        prod = db.query(Product).filter(Product.id == product_id).first()
        if prod and prod.is_active and prod.moderation_status == "APPROVED":
            generate_product_embedding(db, product_id)
        else:
            purge_product_embedding(db, product_id)
    except Exception as exc:
        logger.warning("Background embedding refresh skipped/failed for Product #%d: %s", product_id, exc)
    finally:
        db.close()


def _run_embedding_purge_worker(product_id: int) -> None:
    """Background worker that purges a deleted/ineligible product's embedding."""
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        purge_product_embedding(db, product_id)
    except Exception as exc:
        logger.warning("Background embedding purge failed for Product #%d: %s", product_id, exc)
    finally:
        db.close()


def schedule_product_embedding_refresh(product_id: int) -> None:
    """Non-blocking background trigger to keep ProductEmbedding in sync after product create/edit."""
    if not product_id or os.getenv("PYTEST_CURRENT_TEST"):
        return
    threading.Thread(
        target=_run_embedding_refresh_worker,
        args=(int(product_id),),
        name=f"emb-refresh-{product_id}",
        daemon=True,
    ).start()


def schedule_product_embedding_purge(product_id: int) -> None:
    """Non-blocking background trigger to purge ProductEmbedding after product removal/deactivation."""
    if not product_id or os.getenv("PYTEST_CURRENT_TEST"):
        return
    threading.Thread(
        target=_run_embedding_purge_worker,
        args=(int(product_id),),
        name=f"emb-purge-{product_id}",
        daemon=True,
    ).start()
