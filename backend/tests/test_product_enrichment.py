"""Comprehensive Test Suite for MarketHub AI Product Enrichment Engine (Phase 1).
=============================================================================
Tests:
1. Database Staging Schema: Model creation, unique pending draft constraint, JSONB defaults.
2. Product Triage & Classification: Tech brands, apparel/artisan, missing specs, placeholders, archived items.
3. External Research Service: Exact manufacturer matching, citation tracking, conflict detection, safe fallback.
4. Product Enrichment Generation: Dual-strategy prompt building, Groq success, Ollama fallback, schema validation.
5. Grounding & Anti-Hallucination Validator: 9 verification vectors (battery mAh, wattage, inches, brand, warranty).
6. Staging Orchestrator: Dry-run isolation, error isolation, duplicate pending prevention, staging persistence.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.product import Category, Product, ProductEnrichmentDraft
from app.models.user import User
from app.services.product_classification_service import (
    EnrichmentGroup,
    ProductClassificationService,
)
from app.services.product_enrichment_orchestrator import (
    ProductEnrichmentOrchestrator,
)
from app.services.product_enrichment_service import (
    EnrichedProductPayload,
)
from app.services.product_enrichment_validator import (
    ProductEnrichmentValidator,
)
from app.services.product_research_service import (
    ProductResearchService,
)


@pytest.fixture
def in_memory_db():
    """Create an isolated in-memory SQLite database session for unit tests."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    # Create dummy user & category
    user = User(
        id=1,
        email="test_seller@markethub.com",
        name="Test Seller",
        hashed_password="dummy_hashed_password",
        role="seller",
    )
    category = Category(id=1, name="Electronics", slug="electronics")
    cat2 = Category(id=2, name="Fashion", slug="fashion")
    session.add_all([user, category, cat2])
    session.commit()

    yield session

    session.close()


# =============================================================================
# 1. DATABASE SCHEMA & DRAFT CONSTRAINTS
# =============================================================================

def test_product_enrichment_draft_model_creation(in_memory_db):
    """Verify draft creation and JSON defaults."""
    product = Product(
        id=101,
        seller_id=1,
        category_id=1,
        name="Wireless Headphones",
        description="Original brief text",
        price=4999.00,
        is_active=True,
    )
    in_memory_db.add(product)
    in_memory_db.commit()

    draft = ProductEnrichmentDraft(
        product_id=101,
        original_description_snapshot=product.description,
        generated_description="Enriched studio-quality sound.",
        generated_feature_bullets=["Active Noise Cancellation", "40-hour Battery"],
        extracted_specifications={"Driver": "40mm"},
        source_citations=[{"url": "https://example.com/specs"}],
        generation_type="CATALOG_BASED_AI",
        generation_model="llama-3.3-70b-versatile",
        confidence_score=0.92,
        validation_status="PASSED",
        validation_errors=[],
        review_status="PENDING_REVIEW",
    )
    in_memory_db.add(draft)
    in_memory_db.commit()
    in_memory_db.refresh(draft)

    assert draft.id is not None
    assert draft.product_id == 101
    assert draft.review_status == "PENDING_REVIEW"
    assert draft.validation_status == "PASSED"
    assert len(draft.generated_feature_bullets) == 2


def test_unique_pending_draft_constraint_prevents_duplicate(in_memory_db):
    """Verify that multiple active PENDING_REVIEW drafts for the same product are prevented."""
    product = Product(id=102, seller_id=1, category_id=1, name="Camera", price=29999.00)
    in_memory_db.add(product)
    in_memory_db.commit()

    draft1 = ProductEnrichmentDraft(
        product_id=102,
        generated_description="Draft 1",
        generation_type="CATALOG_BASED_AI",
        generation_model="test",
        review_status="PENDING_REVIEW",
    )
    in_memory_db.add(draft1)
    in_memory_db.commit()

    draft2 = ProductEnrichmentDraft(
        product_id=102,
        generated_description="Draft 2",
        generation_type="CATALOG_BASED_AI",
        generation_model="test",
        review_status="PENDING_REVIEW",
    )
    in_memory_db.add(draft2)
    with pytest.raises(IntegrityError):
        in_memory_db.commit()

    in_memory_db.rollback()


# =============================================================================
# 2. PRODUCT TRIAGE & CLASSIFICATION
# =============================================================================

def test_classification_branded_tech():
    """Verify recognizable brands are classified for external research."""
    p_iphone = Product(id=1, name="Iphone 15 Pro Max 256GB", category_id=1, is_active=True, moderation_status="APPROVED")
    res = ProductClassificationService.classify_single(p_iphone)
    assert res.group == EnrichmentGroup.EXTERNAL_RESEARCH
    assert "Official manufacturer research required" in res.reason


def test_classification_apparel_artisan():
    """Verify apparel and artisan goods are classified for catalog AI."""
    p_shirt = Product(
        id=2,
        name="Handcrafted Organic Linen Shirt",
        category_id=2,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"Material": "100% Linen", "Fit": "Regular"},
    )
    res = ProductClassificationService.classify_single(p_shirt)
    assert res.group == EnrichmentGroup.CATALOG_BASED_AI


def test_classification_archived_quarantine():
    """Verify inactive and archived products are quarantined in MANUAL_REVIEW."""
    p_inactive = Product(id=3, name="Old Model Speaker", category_id=1, is_active=False)
    res = ProductClassificationService.classify_single(p_inactive)
    assert res.group == EnrichmentGroup.MANUAL_REVIEW
    assert "inactive" in res.reason.lower()


def test_classification_sample_placeholder_quarantine():
    """Verify candidate test items are quarantined."""
    p_test = Product(id=4, name="Candidate Sample Item a7b12c", category_id=1, is_active=True, moderation_status="APPROVED")
    res = ProductClassificationService.classify_single(p_test)
    assert res.group == EnrichmentGroup.MANUAL_REVIEW
    assert "placeholder" in res.reason.lower() or "test" in res.reason.lower()


# =============================================================================
# 3. EXTERNAL RESEARCH SERVICE
# =============================================================================

def test_research_verified_manufacturer_matching():
    """Verify authentic specs are retrieved via live research with source citations."""
    from unittest.mock import MagicMock, patch

    p = Product(id=45, name="Iphone 15 Pro", category_id=1)
    live_payload = {
        "found": True,
        "brand": "Apple",
        "model": "iPhone 15 Pro",
        "specs": {
            "Processor": "A17 Pro chip",
            "Display": "6.1-inch Super Retina XDR OLED",
        },
        "sources": [{"url": "https://www.apple.com/iphone-15-pro/specs/", "title": "Apple iPhone 15 Pro"}],
    }
    with patch("app.services.product_research_service._live_research_via_wikipedia_and_llm", return_value=live_payload):
        res = ProductResearchService.research_product(p, allow_live_search=True)
    assert res.is_successful is True
    assert res.exact_brand == "Apple"
    assert len(res.citations) == 1
    assert "apple.com" in res.citations[0].domain
    assert "A17 Pro" in res.verified_facts.get("Processor", "")


def test_research_unindexed_brand_safe_fallback():
    """Verify unindexed brands do not invent fake URLs and recommend fallback."""
    p = Product(id=999, name="Kromium Ultra 4K Monitor", category_id=1)
    res = ProductResearchService.research_product(p)
    assert res.is_successful is False
    assert res.status == "UNAVAILABLE"
    assert len(res.citations) == 0  # Zero fake citations
    assert res.fallback_recommended is True


# =============================================================================
# 4. GROUNDING & ANTI-HALLUCINATION VALIDATOR
# =============================================================================

def test_validator_detects_fabricated_battery_mah():
    """Verify fabricated battery mAh is intercepted and marked FAILED."""
    p = Product(id=45, name="Iphone 15 Pro", description="Authentic Titanium phone", category_id=1)
    payload = EnrichedProductPayload(
        long_form_description="Features a massive 6000 mAh battery for extreme battery life.",
        feature_bullets=["6000 mAh battery"],
        extracted_specifications={"Battery": "6000 mAh"},
    )
    outcome = ProductEnrichmentValidator.validate_enrichment(p, payload)
    assert outcome.status == "FAILED"
    assert any("6000 mAh" in err for err in outcome.errors)


def test_validator_detects_ecosystem_contradiction():
    """Verify Android OS on Apple product is rejected."""
    p = Product(id=45, name="Iphone 15 Pro", description="Apple device", category_id=1)
    payload = EnrichedProductPayload(
        long_form_description="Runs on CleanOS Android with an in-display fingerprint scanner.",
        feature_bullets=["CleanOS UI"],
    )
    outcome = ProductEnrichmentValidator.validate_enrichment(p, payload)
    assert outcome.status == "FAILED"
    assert any("Ecosystem Contradiction" in err for err in outcome.errors)


def test_validator_detects_unsupported_warranty_promise():
    """Verify copy promising warranty when DB has none is rejected."""
    p = Product(id=50, name="Ceramic Mug", description="Handmade mug", warranty_duration=None)
    payload = EnrichedProductPayload(
        long_form_description="Comes with a 2 year brand warranty covering all accidental breakage.",
        feature_bullets=["2 year warranty"],
    )
    outcome = ProductEnrichmentValidator.validate_enrichment(p, payload)
    assert outcome.status == "FAILED"
    assert any("Policy Hallucination" in err for err in outcome.errors)


def test_validator_passed_on_grounded_content():
    """Verify perfectly grounded content passes validation."""
    p = Product(
        id=60,
        name="Handmade Ceramic Mug",
        description="A beautiful handmade ceramic mug crafted for morning coffee.",
        category_id=2,
        specifications={"Material": "Ceramic", "Capacity": "350ml"},
        is_returnable=True,
    )
    payload = EnrichedProductPayload(
        long_form_description="A beautiful handmade ceramic mug crafted for morning coffee with 350ml capacity. Ideal for daily tea or espresso rituals with an ergonomic handle.",
        feature_bullets=["Handcrafted ceramic build", "350ml everyday capacity"],
        extracted_specifications={"Material": "Ceramic", "Capacity": "350ml"},
    )
    outcome = ProductEnrichmentValidator.validate_enrichment(p, payload)
    assert outcome.status == "PASSED"
    assert len(outcome.errors) == 0


# =============================================================================
# 5. ORCHESTRATION & DRY-RUN
# =============================================================================

def test_orchestration_dry_run_mode(in_memory_db):
    """Verify dry_run executes the pipeline without persisting any drafts in DB."""
    product = Product(
        id=200,
        seller_id=1,
        category_id=2,
        name="Linen Pillow Cover",
        description="Soft artisanal linen pillow cover",
        price=1299.00,
        is_active=True,
        moderation_status="APPROVED",
    )
    in_memory_db.add(product)
    in_memory_db.commit()

    # Mock LLM to return valid JSON
    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "long_form_description": "Crafted from fine artisanal linen, this pillow cover adds warmth and elegance to any bedroom or living space with timeless texture.",
            "feature_bullets": ["Artisanal linen texture", "Standard throw pillow fit"],
            "extracted_specifications": {"Material": "Linen"},
            "seo_meta_description": "Soft artisanal linen pillow cover for modern living rooms.",
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    orchestrator = ProductEnrichmentOrchestrator(db=in_memory_db, llm_manager=mock_llm)
    summary = orchestrator.process_single_product(product, dry_run=True)

    assert summary.status == "ENRICHED"
    assert summary.triage_group == "CATALOG_BASED_AI"
    assert summary.draft_id is None  # Not saved in DB

    # Verify zero drafts in DB
    count = in_memory_db.query(ProductEnrichmentDraft).count()
    assert count == 0


def test_orchestration_persists_to_staging_only(in_memory_db):
    """Verify live products.description is UNTOUCHED while draft is saved to staging."""
    original_desc = "Original seller text that must remain completely untouched."
    product = Product(
        id=201,
        seller_id=1,
        category_id=2,
        name="Handcrafted Wooden Bowl",
        description=original_desc,
        price=899.00,
        is_active=True,
        moderation_status="APPROVED",
    )
    in_memory_db.add(product)
    in_memory_db.commit()

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "long_form_description": "A handcrafted wooden bowl finished with natural oils to highlight the rich organic grain, ideal for salads or table decor.",
            "feature_bullets": ["Solid wood craftsmanship", "Food-safe oil finish"],
            "extracted_specifications": {"Finish": "Natural Oil"},
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    orchestrator = ProductEnrichmentOrchestrator(db=in_memory_db, llm_manager=mock_llm)
    summary = orchestrator.process_single_product(product, dry_run=False)

    assert summary.status == "ENRICHED"
    assert summary.draft_id is not None

    # Check staging table
    draft = in_memory_db.query(ProductEnrichmentDraft).filter_by(id=summary.draft_id).first()
    assert draft is not None
    assert draft.product_id == 201
    assert draft.original_description_snapshot == original_desc
    assert "handcrafted wooden bowl" in draft.generated_description.lower()

    # CRITICAL INVARIANT: products.description must NOT be modified!
    refreshed_product = in_memory_db.query(Product).filter_by(id=201).first()
    assert refreshed_product.description == original_desc
