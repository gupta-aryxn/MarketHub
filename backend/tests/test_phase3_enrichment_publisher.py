"""Isolated Unit & Integration Tests for MarketHub Phase 3 Controlled Publisher."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.product import (
    Category,
    Product,
    ProductEmbedding,
    ProductEnrichmentDraft,
    SearchSyncOutbox,
)
from app.models.user import User
from app.services.embedding_service import compute_content_hash, prepare_product_text
from cli.publish_enrichment_drafts import (
    merge_non_conflicting_specifications,
    publish_eligible_drafts,
    rollback_approved_drafts,
)


@pytest.fixture
def isolated_db():
    """Create an isolated in-memory SQLite database session."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    user = User(
        id=1,
        email="seller@markethub.com",
        name="Seller",
        hashed_password="pw",
        role="seller",
    )
    cat = Category(id=1, name="Electronics", slug="electronics")
    session.add_all([user, cat])
    session.commit()

    yield session
    session.close()


def _seed_product_and_draft(
    db,
    product_id: int,
    name: str,
    orig_desc: str | None,
    gen_desc: str,
    generation_type: str,
    validation_status: str,
    specs: dict | None = None,
    ext_specs: dict | None = None,
) -> tuple[Product, ProductEnrichmentDraft]:
    product = Product(
        id=product_id,
        seller_id=1,
        category_id=1,
        name=name,
        description=orig_desc,
        price=Decimal("199.99"),
        stock_quantity=15,
        specifications=specs,
        is_active=True,
        moderation_status="APPROVED",
    )
    draft = ProductEnrichmentDraft(
        product_id=product_id,
        original_description_snapshot=orig_desc,
        generated_description=gen_desc,
        generated_feature_bullets=["Feature 1"],
        extracted_specifications=ext_specs or {},
        source_citations=[],
        generation_type=generation_type,
        generation_model="llama-3.3-70b-versatile",
        confidence_score=Decimal("0.95"),
        validation_status=validation_status,
        validation_errors=[],
        review_status="PENDING_REVIEW",
    )
    db.add_all([product, draft])
    db.commit()
    return product, draft


def test_passed_drafts_publish_and_block_failed_manual_warning(isolated_db):
    p_ai, d_ai = _seed_product_and_draft(
        isolated_db,
        product_id=101,
        name="Studio Headphones",
        orig_desc="Old AI desc",
        gen_desc="Rich verified AI studio headphones description.",
        generation_type="CATALOG_BASED_AI",
        validation_status="PASSED",
        specs={"Brand": "AcmeAudio", "Impedance": "32 Ohm"},
        ext_specs={
            "Brand": "ShouldNotOverwrite",
            "Driver Size": "40mm",
            "price": "199.99",
            "return_policy": "7 days",
        },
    )
    p_ext, d_ext = _seed_product_and_draft(
        isolated_db,
        product_id=102,
        name="Research Speaker",
        orig_desc="Old Ext desc",
        gen_desc="Rich externally researched speaker description.",
        generation_type="EXTERNAL_RESEARCH",
        validation_status="PASSED",
    )
    p_fail, d_fail = _seed_product_and_draft(
        isolated_db,
        product_id=103,
        name="Blocked Failed Item",
        orig_desc="Original failed item desc",
        gen_desc="Hallucinated description.",
        generation_type="CATALOG_BASED_AI",
        validation_status="FAILED",
    )
    p_manual, d_manual = _seed_product_and_draft(
        isolated_db,
        product_id=104,
        name="Blocked Manual Item",
        orig_desc="Original manual item desc",
        gen_desc="Manual review placeholder.",
        generation_type="MANUAL_REVIEW",
        validation_status="WARNING",
    )
    p_warn, d_warn = _seed_product_and_draft(
        isolated_db,
        product_id=105,
        name="Skipped Warning Item",
        orig_desc="Original warning item desc",
        gen_desc="Unverified silk claim description.",
        generation_type="CATALOG_BASED_AI",
        validation_status="WARNING",
    )

    mock_provider = MagicMock()
    mock_provider.is_configured.return_value = True
    mock_provider.model_name = "nomic-embed-text:latest"
    mock_emb_fn = MagicMock(return_value=MagicMock(spec=ProductEmbedding))

    with patch("cli.publish_enrichment_drafts.get_embedding_provider", return_value=mock_provider):
        summary = publish_eligible_drafts(
            isolated_db,
            batch_size=10,
            dry_run=False,
            embedding_fn=mock_emb_fn,
        )

    assert summary.published_count == 2
    assert summary.blocked_failed_count == 1
    assert summary.blocked_manual_review_count == 1
    assert summary.skipped_warning_count == 1
    assert summary.outbox_enqueued_count == 2
    assert summary.embeddings_refreshed_count == 2
    assert summary.failed_count == 0

    isolated_db.refresh(p_ai)
    isolated_db.refresh(d_ai)
    isolated_db.refresh(p_ext)
    isolated_db.refresh(d_ext)
    isolated_db.refresh(p_fail)
    isolated_db.refresh(d_fail)
    isolated_db.refresh(p_manual)
    isolated_db.refresh(d_manual)
    isolated_db.refresh(p_warn)
    isolated_db.refresh(d_warn)

    # Published products updated & commerce fields untouched
    assert p_ai.description == "Rich verified AI studio headphones description."
    assert p_ai.specifications == {"Brand": "AcmeAudio", "Impedance": "32 Ohm", "Driver Size": "40mm"}
    assert p_ai.price == Decimal("199.99")
    assert p_ai.stock_quantity == 15
    assert p_ai.is_active is True
    assert p_ai.moderation_status == "APPROVED"
    assert d_ai.review_status == "APPROVED"
    assert d_ai.reviewed_at is not None

    assert p_ext.description == "Rich externally researched speaker description."
    assert d_ext.review_status == "APPROVED"
    assert d_ext.reviewed_at is not None

    # Blocked/skipped drafts untouched
    assert p_fail.description == "Original failed item desc"
    assert d_fail.review_status == "PENDING_REVIEW"
    assert p_manual.description == "Original manual item desc"
    assert d_manual.review_status == "PENDING_REVIEW"
    assert p_warn.description == "Original warning item desc"
    assert d_warn.review_status == "PENDING_REVIEW"

    # Outbox received SYNC_PRODUCT only for 101 and 102
    outbox_jobs = isolated_db.query(SearchSyncOutbox).order_by(SearchSyncOutbox.entity_id.asc()).all()
    assert [(j.action, j.entity_id, j.status) for j in outbox_jobs] == [
        ("SYNC_PRODUCT", 101, "PENDING"),
        ("SYNC_PRODUCT", 102, "PENDING"),
    ]

    # Idempotence: second run publishes 0
    with patch("cli.publish_enrichment_drafts.get_embedding_provider", return_value=mock_provider):
        second_summary = publish_eligible_drafts(isolated_db, batch_size=10, embedding_fn=mock_emb_fn)
    assert second_summary.published_count == 0
    assert second_summary.outbox_enqueued_count == 0


def test_dry_run_does_not_mutate_db(isolated_db):
    p, d = _seed_product_and_draft(
        isolated_db,
        product_id=201,
        name="Dry Run Item",
        orig_desc="Original desc",
        gen_desc="New desc",
        generation_type="CATALOG_BASED_AI",
        validation_status="PASSED",
    )

    summary = publish_eligible_drafts(isolated_db, dry_run=True, skip_embeddings=True)
    assert summary.eligible_count == 1
    assert summary.published_count == 0
    assert summary.outbox_enqueued_count == 0

    isolated_db.refresh(p)
    isolated_db.refresh(d)
    assert p.description == "Original desc"
    assert d.review_status == "PENDING_REVIEW"
    assert isolated_db.query(SearchSyncOutbox).count() == 0


def test_rollback_restores_original_description_and_enqueues_sync(isolated_db):
    p, d = _seed_product_and_draft(
        isolated_db,
        product_id=301,
        name="Rollback Item",
        orig_desc="Original seller description",
        gen_desc="Enriched published description",
        generation_type="CATALOG_BASED_AI",
        validation_status="PASSED",
    )

    # First publish
    pub_summary = publish_eligible_drafts(isolated_db, skip_embeddings=True)
    assert pub_summary.published_count == 1

    isolated_db.refresh(p)
    isolated_db.refresh(d)
    assert p.description == "Enriched published description"
    assert d.review_status == "APPROVED"

    # Now rollback
    rb_summary = rollback_approved_drafts(isolated_db, skip_embeddings=True)
    assert rb_summary.rolled_back_count == 1
    assert rb_summary.outbox_enqueued_count == 1
    assert rb_summary.failed_count == 0

    isolated_db.refresh(p)
    isolated_db.refresh(d)
    assert p.description == "Original seller description"
    assert d.review_status == "PENDING_REVIEW"
    assert d.reviewed_at is None

    outbox_jobs = isolated_db.query(SearchSyncOutbox).all()
    assert len(outbox_jobs) == 2
    assert all(j.action == "SYNC_PRODUCT" and j.entity_id == 301 for j in outbox_jobs)


def test_embedding_skipped_when_hash_unchanged(isolated_db):
    p, d = _seed_product_and_draft(
        isolated_db,
        product_id=401,
        name="Hash Unchanged Item",
        orig_desc="Same desc",
        gen_desc="Same desc",
        generation_type="CATALOG_BASED_AI",
        validation_status="PASSED",
    )
    unchanged_hash = compute_content_hash(prepare_product_text(p))
    isolated_db.add(
        ProductEmbedding(
            product_id=401,
            embedding=[0.1] * 4,
            dimensions=4,
            model_name="nomic-embed-text:latest",
            content_hash=unchanged_hash,
            status="COMPLETED",
        )
    )
    isolated_db.commit()

    mock_provider = MagicMock()
    mock_provider.is_configured.return_value = True
    mock_provider.model_name = "nomic-embed-text:latest"
    mock_emb_fn = MagicMock()

    with patch("cli.publish_enrichment_drafts.get_embedding_provider", return_value=mock_provider):
        summary = publish_eligible_drafts(isolated_db, embedding_fn=mock_emb_fn)

    assert summary.published_count == 1
    assert summary.embeddings_unchanged_count == 1
    assert summary.embeddings_refreshed_count == 0
    mock_emb_fn.assert_not_called()


def test_merge_non_conflicting_specifications():
    merged, changed = merge_non_conflicting_specifications(
        {"Brand": "Sony", "Weight": "250g"},
        {"brand": "Other", "Color": "Black", "price": "99.00", "Warranty": "1 Year"},
    )
    assert changed is True
    assert merged == {"Brand": "Sony", "Weight": "250g", "Color": "Black"}
