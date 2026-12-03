"""Unit and API tests for Seller Dashboard AI Product Listing & Spec Generator."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.core.dependencies import SellerContext, get_current_approved_seller
from app.main import app
from app.services.llm_provider import LLMTransientError
from app.services.seller_ai_service import (
    MAX_LISTING_DESCRIPTION_LENGTH,
    generate_seller_listing_draft,
)


def test_generate_seller_listing_draft_llm_success():
    mock_manager = MagicMock()
    mock_manager.complete_json_with_fallback.return_value = (
        {
            "description": (
                "Handwoven pure cotton kurta designed for breathable everyday comfort. "
                "Features clean stitching and a relaxed regular fit."
            ),
            "specifications": {
                "Material": "100% Cotton",
                "Fit": "Regular Fit",
                "Care": "Gentle Machine Wash",
            },
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    with patch("app.services.seller_ai_service.get_llm_manager", return_value=mock_manager):
        res = generate_seller_listing_draft(
            title="Handwoven Cotton Kurta",
            category_name="Ethnic Wear",
            brand_or_material="100% Cotton",
            notes="Breathable, regular fit, gentle wash",
        )

    assert res["validation_status"] == "PASSED"
    assert res["provider"] == "groq"
    assert res["is_fallback"] is False
    assert len(res["description"]) <= MAX_LISTING_DESCRIPTION_LENGTH
    assert res["specifications"]["Material"] == "100% Cotton"


def test_generate_seller_listing_draft_catches_hallucination():
    mock_manager = MagicMock()
    mock_manager.complete_json_with_fallback.return_value = (
        {
            "description": (
                "Premium steel bottle guaranteed to last a lifetime with a 5 year warranty "
                "and 5000 mAh battery indicator."
            ),
            "specifications": {"Material": "Stainless Steel"},
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    with patch("app.services.seller_ai_service.get_llm_manager", return_value=mock_manager):
        res = generate_seller_listing_draft(
            title="Insulated Steel Bottle",
            category_name="Kitchen",
        )

    assert res["validation_status"] == "FAILED"
    assert len(res["errors"]) >= 1


def test_generate_seller_listing_draft_offline_fallback():
    mock_manager = MagicMock()
    mock_manager.complete_json_with_fallback.side_effect = LLMTransientError("Connection refused")

    with patch("app.services.seller_ai_service.get_llm_manager", return_value=mock_manager):
        res = generate_seller_listing_draft(
            title="Ceramic Coffee Mug",
            category_name="Home & Kitchen",
            brand_or_material="Ceramic",
            notes="350ml capacity, microwave safe",
        )

    assert res["is_fallback"] is True
    assert res["provider"] == "fallback"
    assert res["validation_status"] == "PASSED"
    assert "Ceramic Coffee Mug" in res["description"]
    assert "\n• " in res["description"]
    assert res["specifications"]["Category"] == "Home & Kitchen"


def test_generate_seller_listing_draft_polish_existing_with_tone():
    mock_manager = MagicMock()
    mock_manager.complete_json_with_fallback.return_value = (
        {
            "description": (
                "Refined brass table lamp crafted for warm ambient lighting.\n\n"
                "• Solid brushed brass finish\n"
                "• Compact bedside footprint"
            ),
            "specifications": {"Material": "Brushed Brass", "Finish": "Matte"},
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    with patch("app.services.seller_ai_service.get_llm_manager", return_value=mock_manager):
        res = generate_seller_listing_draft(
            title="Brass Table Lamp",
            category_name="Home Decor",
            existing_description="Nice brass lamp for bedside table.",
            tone="premium",
        )

    assert res["validation_status"] == "PASSED"
    assert "\n• Solid brushed brass finish" in res["description"]
    call_kwargs = mock_manager.complete_json_with_fallback.call_args.kwargs
    assert "polish the seller's existing description" in call_kwargs["system_prompt"]
    assert "craftsmanship-focused tone" in call_kwargs["system_prompt"]


def test_seller_ai_generate_listing_endpoint_auth_and_success():
    client = TestClient(app)

    # Unauthenticated request must be rejected
    unauth = client.post("/api/seller/ai/generate-listing", json={"title": "Cotton Kurta"})
    assert unauth.status_code in (401, 403)

    # Approved seller request succeeds
    mock_ctx = MagicMock(spec=SellerContext)
    mock_ctx.seller_id = 1
    app.dependency_overrides[get_current_approved_seller] = lambda: mock_ctx
    try:
        with patch(
            "app.services.seller_ai_service.generate_seller_listing_draft",
            return_value={
                "description": "Clean cotton kurta crafted for breathable comfort across all-day wear.",
                "specifications": {"Material": "Cotton"},
                "validation_status": "PASSED",
                "warnings": [],
                "errors": [],
                "provider": "fallback",
                "model": "deterministic",
                "is_fallback": True,
            },
        ):
            resp = client.post(
                "/api/seller/ai/generate-listing",
                json={"title": "Cotton Kurta", "category_name": "Apparel"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["validation_status"] == "PASSED"
        assert body["specifications"] == {"Material": "Cotton"}
    finally:
        app.dependency_overrides.pop(get_current_approved_seller, None)


def test_generate_seller_reply_draft_inquiry_fallback_and_review_apologetic():
    from app.models.product import Product, ProductReview
    from app.models.support import SupportQuery
    from app.services.seller_ai_service import generate_seller_reply_draft

    mock_product = Product(
        id=10,
        seller_id=5,
        name="Handcrafted Brass Kettle",
        description="1L pure brass kettle with heat-resistant handle.",
        specifications={"Capacity": "1L", "Material": "Brass"},
        is_returnable=True,
        return_window_days=7,
        is_cod_eligible=True,
    )
    mock_inquiry = SupportQuery(
        id=101,
        seller_id=5,
        product_id=10,
        subject="Return policy?",
        message="Can I return this kettle if it doesn't fit my stove?",
    )
    mock_review = ProductReview(
        id=202,
        product_id=10,
        rating=2,
        title="Small handle",
        comment="Handle felt slightly tight.",
    )

    mock_db = MagicMock()

    def _query_side_effect(model):
        q = MagicMock()
        if model is SupportQuery:
            q.filter.return_value.first.return_value = mock_inquiry
        elif model is ProductReview:
            q.filter.return_value.first.return_value = mock_review
        elif model is Product:
            q.filter.return_value.first.return_value = mock_product
        return q

    mock_db.query.side_effect = _query_side_effect

    mock_manager = MagicMock()
    mock_manager.complete_json_with_fallback.side_effect = LLMTransientError("Rate limited")

    with patch("app.services.seller_ai_service.get_llm_manager", return_value=mock_manager):
        inq_res = generate_seller_reply_draft(
            db=mock_db,
            seller_id=5,
            seller_role="SELLER",
            target_type="inquiry",
            target_id=101,
            tone="professional",
        )
        rev_res = generate_seller_reply_draft(
            db=mock_db,
            seller_id=5,
            seller_role="SELLER",
            target_type="review",
            target_id=202,
            tone="apologetic",
        )

    assert inq_res["is_fallback"] is True
    assert "7 days" in inq_res["draft_reply"]
    assert "policy" in inq_res["grounded_sources"]

    assert rev_res["is_fallback"] is True
    assert "sorry" in rev_res["draft_reply"].lower()
    assert "7-day return window" in rev_res["draft_reply"]


def test_generate_seller_reply_draft_polish_existing_and_price_fallback():
    from app.models.product import Product
    from app.models.support import SupportQuery
    from app.services.seller_ai_service import generate_seller_reply_draft

    mock_product = Product(
        id=11,
        seller_id=5,
        name="Cotton Kurta",
        price=999.0,
        stock_quantity=12,
        is_returnable=True,
        return_window_days=7,
    )
    mock_inquiry = SupportQuery(
        id=102,
        seller_id=5,
        product_id=11,
        subject="Price?",
        message="Kitne ka hai ye kurta?",
    )

    mock_db = MagicMock()

    def _query_side_effect(model):
        q = MagicMock()
        if model is SupportQuery:
            q.filter.return_value.first.return_value = mock_inquiry
        elif model is Product:
            q.filter.return_value.first.return_value = mock_product
        return q

    mock_db.query.side_effect = _query_side_effect

    mock_manager = MagicMock()
    mock_manager.complete_json_with_fallback.return_value = (
        {"draft_reply": "Hello! This Cotton Kurta is priced at ₹999.00 and includes a 7-day return window.", "sources": ["catalog", "policy"]},
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    with patch("app.services.seller_ai_service.get_llm_manager", return_value=mock_manager):
        res = generate_seller_reply_draft(
            db=mock_db,
            seller_id=5,
            seller_role="SELLER",
            target_type="inquiry",
            target_id=102,
            tone="friendly",
            existing_draft="price 999 hai 7 day return",
        )

    assert res["is_fallback"] is False
    assert "999.00" in res["draft_reply"]
    call_kwargs = mock_manager.complete_json_with_fallback.call_args.kwargs
    assert "price 999 hai 7 day return" in call_kwargs["user_prompt"]

    # Also verify Hinglish price fallback when LLM fails
    mock_manager.complete_json_with_fallback.side_effect = LLMTransientError("Offline")
    with patch("app.services.seller_ai_service.get_llm_manager", return_value=mock_manager):
        fb_res = generate_seller_reply_draft(
            db=mock_db,
            seller_id=5,
            seller_role="SELLER",
            target_type="inquiry",
            target_id=102,
            tone="professional",
        )
    assert fb_res["is_fallback"] is True
    assert "999.00" in fb_res["draft_reply"]


def test_seller_ai_draft_reply_endpoint_auth_and_success():
    client = TestClient(app)

    unauth = client.post(
        "/api/seller/ai/draft-reply",
        json={"target_type": "inquiry", "target_id": 1, "tone": "professional"},
    )
    assert unauth.status_code in (401, 403)

    mock_ctx = MagicMock(spec=SellerContext)
    mock_ctx.seller_id = 5
    mock_ctx.user = MagicMock(role="SELLER")
    app.dependency_overrides[get_current_approved_seller] = lambda: mock_ctx
    try:
        with patch(
            "app.services.seller_ai_service.generate_seller_reply_draft",
            return_value={
                "draft_reply": "Hello! This product includes a 7-day return window.",
                "grounded_sources": ["policy"],
                "provider": "groq",
                "model": "openai/gpt-oss-120b",
                "is_fallback": False,
            },
        ):
            resp = client.post(
                "/api/seller/ai/draft-reply",
                json={"target_type": "inquiry", "target_id": 1, "tone": "friendly"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["draft_reply"].startswith("Hello!")
        assert body["grounded_sources"] == ["policy"]
    finally:
        app.dependency_overrides.pop(get_current_approved_seller, None)
