"""Comprehensive Test Suite for MarketHub Phase 2: Full Catalog Product Enrichment.
=============================================================================
Tests:
1. Batch Processing: Verification of chunking and batch aggregation.
2. Resume & Idempotency: Verifying already staged products are skipped on resume.
3. Duplicate Prevention: Unique active draft constraint guarantees no duplicate pending rows.
4. Retry & Provider Fallback: Transient 429/connection error backoff and fallback.
5. Rate-Limit Handling: Transient error retries with exponential backoff.
6. Research Failures: Unindexed brands falling back cleanly without invented citations.
7. Validator Failures: Unsupported specs intercepted with FAILED status and error logs.
8. Manual-Review Exclusions: Quarantined items skipped from automatic LLM generation.
9. Safety Invariant: Live products.description, pricing, and stock remain 100% UNTOUCHED.
10. Downstream Safety Invariant: Meilisearch outbox and embeddings untouched in Phase 2.
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import IntegrityError

from app.db.session import Base
from app.models.product import (
    Product,
    Category,
    ProductEnrichmentDraft,
    ProductEmbedding,
    SearchSyncOutbox,
)
from app.models.user import User
from app.services.llm_provider import (
    LLMProviderManager,
    LLMTransientError,
    LLMProviderError,
)
from app.services.product_classification_service import (
    ProductClassificationService,
    EnrichmentGroup,
)
from app.services.product_research_service import (
    ProductResearchService,
)
from app.services.product_enrichment_service import (
    ProductEnrichmentService,
    EnrichedProductPayload,
)
from app.services.product_enrichment_validator import (
    ProductEnrichmentValidator,
)
from app.services.product_enrichment_orchestrator import (
    ProductEnrichmentOrchestrator,
    OrchestrationBatchResult,
)


@pytest.fixture
def isolated_db():
    """Create an isolated in-memory SQLite database session."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    user = User(id=1, email="test_seller@markethub.com", name="Test Seller", hashed_password="pw", role="seller")
    cat1 = Category(id=1, name="Electronics", slug="electronics")
    cat2 = Category(id=2, name="Fashion", slug="fashion")
    session.add_all([user, cat1, cat2])
    session.commit()

    yield session
    session.close()


# =============================================================================
# 1. BATCH PROCESSING & CHUNKING
# =============================================================================

def test_batch_processing_aggregation(isolated_db):
    """Verify batch processing correctly tracks counts across multiple products."""
    p1 = Product(id=10, seller_id=1, category_id=2, name="Linen Shirt", description="Soft shirt", price=1499.0, is_active=True)
    p2 = Product(id=20, seller_id=1, category_id=1, name="Flagship 5G Phone", description="Fast phone", price=29999.0, is_active=True)
    p3 = Product(id=30, seller_id=1, category_id=2, name="Archived Scarf", description="Old scarf", price=499.0, is_active=False)
    isolated_db.add_all([p1, p2, p3])
    isolated_db.commit()

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "long_form_description": "Crafted from fine natural fibers for daily comfort and elegant simplicity.",
            "feature_bullets": ["Breathable weave", "Comfort fit"],
            "extracted_specifications": {},
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    orchestrator = ProductEnrichmentOrchestrator(db=isolated_db, llm_manager=mock_llm)
    batch_res = orchestrator.process_batch([p1, p2, p3], dry_run=False)

    assert batch_res.total_processed == 3
    assert batch_res.enriched_count == 2
    assert batch_res.skipped_count == 1  # p3 is inactive (MANUAL_REVIEW)
    assert batch_res.group_c_skipped == 1


# =============================================================================
# 2. RESUME & IDEMPOTENCY
# =============================================================================

def test_resume_filters_already_staged_products(isolated_db):
    """Verify fetch_eligible_products with resume=True bypasses already staged products."""
    p1 = Product(id=101, seller_id=1, category_id=2, name="Item 1", price=100.0, is_active=True)
    p2 = Product(id=102, seller_id=1, category_id=2, name="Item 2", price=200.0, is_active=True)
    p3 = Product(id=103, seller_id=1, category_id=2, name="Item 3", price=300.0, is_active=True)
    isolated_db.add_all([p1, p2, p3])
    isolated_db.commit()

    # Create a draft for p1 only
    draft1 = ProductEnrichmentDraft(
        product_id=101,
        generated_description="Draft for item 1",
        generation_type="CATALOG_BASED_AI",
        generation_model="test",
        review_status="PENDING_REVIEW",
    )
    isolated_db.add(draft1)
    isolated_db.commit()

    # Query with resume=True
    unprocessed = ProductEnrichmentOrchestrator.fetch_eligible_products(db=isolated_db, resume=True)
    unprocessed_ids = [p.id for p in unprocessed]

    assert 101 not in unprocessed_ids
    assert 102 in unprocessed_ids
    assert 103 in unprocessed_ids


# =============================================================================
# 3. DUPLICATE PREVENTION & RETRY
# =============================================================================

def test_idempotent_duplicate_prevention(isolated_db):
    """Verify processing an already-pending product updates the existing draft without duplicate rows."""
    p = Product(id=105, seller_id=1, category_id=2, name="Ceramic Bowl", description="Original", price=599.0, is_active=True)
    isolated_db.add(p)
    isolated_db.commit()

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "long_form_description": "Initial draft text for ceramic bowl with smooth glazed finish.",
            "feature_bullets": ["Handmade glaze"],
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    orchestrator = ProductEnrichmentOrchestrator(db=isolated_db, llm_manager=mock_llm)
    
    # Run 1
    res1 = orchestrator.process_single_product(p, dry_run=False, allow_replace_pending=True)
    assert res1.status == "ENRICHED"
    initial_draft_id = res1.draft_id

    # Run 2 (re-processing same product)
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "long_form_description": "Updated draft text with enhanced description.",
            "feature_bullets": ["Handmade glaze", "Dishwasher safe"],
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )
    res2 = orchestrator.process_single_product(p, dry_run=False, allow_replace_pending=True)
    assert res2.status == "ENRICHED"
    assert res2.draft_id == initial_draft_id  # Reused same draft ID!

    # Check database count: exactly 1 draft in DB
    total_drafts = isolated_db.query(ProductEnrichmentDraft).filter_by(product_id=105).count()
    assert total_drafts == 1


# =============================================================================
# 4. TRANSIENT RETRY & PROVIDER FALLBACK
# =============================================================================

def test_transient_failure_retries_and_succeeds(isolated_db):
    """Verify orchestrator retries transient failures before succeeding."""
    p = Product(id=110, seller_id=1, category_id=2, name="Silk Scarf", price=999.0, is_active=True)
    isolated_db.add(p)
    isolated_db.commit()

    mock_llm = MagicMock()
    # First call fails with transient rate limit (429), second call succeeds
    mock_llm.complete_json_with_fallback.side_effect = [
        LLMTransientError("Rate limit reached (429)"),
        (
            {
                "long_form_description": "Luxurious pure silk scarf with hand-rolled edges and smooth drape.",
                "feature_bullets": ["100% pure silk"],
            },
            "groq",
            "openai/gpt-oss-20b",
            False,
        ),
    ]

    orchestrator = ProductEnrichmentOrchestrator(
        db=isolated_db,
        llm_manager=mock_llm,
        max_retries=2,
        backoff_seconds=0.01,  # fast test
    )
    summary = orchestrator.process_single_product(p, dry_run=False)

    assert summary.status == "ENRICHED"
    assert summary.provider_name == "groq"
    assert mock_llm.complete_json_with_fallback.call_count == 2


# =============================================================================
# 5. RESEARCH FAILURE HANDLING
# =============================================================================

def test_research_failure_safe_fallback_without_fake_citations():
    """Verify research failure falls back to catalog context with zero synthetic citations."""
    p_fake = Product(id=500, name="FictionalBrand Quantum Phone 9000", category_id=1)
    res = ProductResearchService.research_product(p_fake)

    assert res.is_successful is False
    assert res.status == "UNAVAILABLE"
    assert res.fallback_recommended is True
    assert len(res.citations) == 0  # CRITICAL: No invented URLs


# =============================================================================
# 6. VALIDATOR REJECTION
# =============================================================================

def test_validator_rejects_unsupported_superlative():
    """Verify validator flags forbidden claims with FAILED status."""
    p = Product(id=600, name="Classic Backpack", description="Durable canvas backpack", category_id=2)
    payload = EnrichedProductPayload(
        long_form_description="This backpack is indestructible and guaranteed to last a lifetime.",
        feature_bullets=["Indestructible build"],
    )
    outcome = ProductEnrichmentValidator.validate_enrichment(p, payload)
    assert outcome.status == "FAILED"
    assert any("superlative" in err.lower() for err in outcome.errors)


# =============================================================================
# 7. SAFETY INVARIANTS: ZERO LIVE CATALOG & DOWNSTREAM TOUCH
# =============================================================================

def test_safety_invariants_live_data_and_downstream_untouched(isolated_db):
    """Verify live products.description, search outbox, and embeddings are 100% UNTOUCHED."""
    original_text = "Seller's exact words that must never change in Phase 2."
    product = Product(
        id=700,
        seller_id=1,
        category_id=2,
        name="Artisan Teak Coaster",
        description=original_text,
        price=399.0,
        is_active=True,
    )
    isolated_db.add(product)
    isolated_db.commit()

    # Pre-check downstream counts
    initial_outbox_count = isolated_db.query(SearchSyncOutbox).count()
    initial_embeddings_count = isolated_db.query(ProductEmbedding).count()

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "long_form_description": "Natural teak wood coaster crafted from reclaimed solid timber with water-resistant finish.",
            "feature_bullets": ["Solid teak wood", "Water-resistant"],
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    orchestrator = ProductEnrichmentOrchestrator(db=isolated_db, llm_manager=mock_llm)
    summary = orchestrator.process_single_product(product, dry_run=False)

    assert summary.status == "ENRICHED"

    # INVARIANT 1: Live product description is strictly identical
    refreshed_prod = isolated_db.query(Product).filter_by(id=700).first()
    assert refreshed_prod.description == original_text

    # INVARIANT 2: Meilisearch sync outbox was NOT enqueued
    final_outbox_count = isolated_db.query(SearchSyncOutbox).count()
    assert final_outbox_count == initial_outbox_count

    # INVARIANT 3: Product embeddings were NOT modified or regenerated
    final_embeddings_count = isolated_db.query(ProductEmbedding).count()
    assert final_embeddings_count == initial_embeddings_count


# =============================================================================
# 8. TRANSACTION RECOVERY: DB COMMIT FAILURE & SESSION ROLLBACK
# =============================================================================

def test_batch_recovers_session_after_commit_failure(isolated_db):
    """Verify a DB commit failure on one product rolls back cleanly so subsequent products succeed."""
    from sqlalchemy.exc import IntegrityError

    p1 = Product(id=801, seller_id=1, category_id=2, name="Handwoven Jute Rug", price=1200.0, is_active=True)
    p2 = Product(id=802, seller_id=1, category_id=2, name="Ceramic Tea Set", price=850.0, is_active=True)
    p3 = Product(id=803, seller_id=1, category_id=2, name="Bamboo Serving Tray", price=650.0, is_active=True)
    isolated_db.add_all([p1, p2, p3])
    isolated_db.commit()

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "long_form_description": "Crafted with natural materials for everyday home use.",
            "feature_bullets": ["Natural material", "Everyday utility"],
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    real_commit = isolated_db.commit
    commit_calls = {"count": 0}

    def flaky_commit():
        commit_calls["count"] += 1
        if commit_calls["count"] == 2:
            # Put session into an invalid/pending-rollback state via IntegrityError
            raise IntegrityError("INSERT", {}, Exception("simulated constraint failure"))
        return real_commit()

    orchestrator = ProductEnrichmentOrchestrator(db=isolated_db, llm_manager=mock_llm)
    with patch.object(isolated_db, "commit", side_effect=flaky_commit):
        batch_res = orchestrator.process_batch([p1, p2, p3], dry_run=False)

    assert batch_res.total_processed == 3
    assert batch_res.enriched_count == 2
    assert batch_res.failed_count == 1
    assert batch_res.items[0].status == "ENRICHED"
    assert batch_res.items[1].status == "FAILED"
    assert batch_res.items[2].status == "ENRICHED"

    # Session must remain healthy for subsequent queries
    staged_ids = {r[0] for r in isolated_db.query(ProductEnrichmentDraft.product_id).all()}
    assert staged_ids == {801, 803}


def test_batch_recovers_session_after_manual_review_commit_failure(isolated_db):
    """Verify a commit failure on a MANUAL_REVIEW product rolls back and allows the next product to succeed."""
    from sqlalchemy.exc import IntegrityError

    p_quarantine = Product(id=811, seller_id=1, category_id=2, name="Inactive Item", price=500.0, is_active=False)
    p_active = Product(id=812, seller_id=1, category_id=2, name="Cotton Table Runner", price=450.0, is_active=True)
    isolated_db.add_all([p_quarantine, p_active])
    isolated_db.commit()

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "long_form_description": "Soft woven cotton table runner suitable for dining tables.",
            "feature_bullets": ["100% cotton", "Easy care"],
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    real_commit = isolated_db.commit
    commit_calls = {"count": 0}

    def fail_first_commit():
        commit_calls["count"] += 1
        if commit_calls["count"] == 1:
            raise IntegrityError("INSERT", {}, Exception("simulated manual_review commit failure"))
        return real_commit()

    orchestrator = ProductEnrichmentOrchestrator(db=isolated_db, llm_manager=mock_llm)
    with patch.object(isolated_db, "commit", side_effect=fail_first_commit):
        batch_res = orchestrator.process_batch([p_quarantine, p_active], dry_run=False)

    assert batch_res.total_processed == 2
    assert batch_res.failed_count == 1
    assert batch_res.enriched_count == 1
    assert batch_res.items[0].status == "FAILED"
    assert batch_res.items[1].status == "ENRICHED"

    staged_ids = {r[0] for r in isolated_db.query(ProductEnrichmentDraft.product_id).all()}
    assert staged_ids == {812}
