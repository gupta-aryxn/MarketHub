"""Comprehensive Verification Suite for PDP Ask AI Product Assistant.

Tests all 9 requirements:
1. Product-specific questions.
2. General knowledge questions.
3. Hinglish questions.
4. Questions about missing specifications (explicit disclosure).
5. Warranty and return policy questions.
6. Running suitability for casual/formal shoes (hybrid domain reasoning).
7. Invalid product IDs (404 handling).
8. LLM provider failures and fallback (deterministic fallback).
9. Different products returning different contextual answers.
"""

from unittest.mock import MagicMock, patch
from types import SimpleNamespace
import pytest
from starlette.testclient import TestClient

from app.main import app
from app.db.session import get_db
from app.services.pdp_ai_service import UNSPECIFIED_ANSWER

client = TestClient(app)


@pytest.fixture
def sample_shoe_product():
    return SimpleNamespace(
        id=101,
        seller_id=10,
        category_id=3,
        name="Brogue Wingtip Tan Leather Oxford Shoes",
        description="Handcrafted formal leather Oxford shoes with wingtip brogue detailing and leather sole.",
        price=2159.0,
        stock_quantity=15,
        warranty_duration="6 Months",
        warranty_details="Covers sole detachment and stitching defects",
        is_returnable=True,
        return_window_days=10,
        is_cod_eligible=True,
        specifications={
            "material": "Genuine Full-Grain Leather",
            "sole": "Leather and Rubber Inset",
            "closure": "Lace-Up",
            "occasion": "Formal, Wedding, Office",
        },
        variants=[],
    )


@pytest.fixture
def sample_phone_product():
    return SimpleNamespace(
        id=102,
        seller_id=11,
        category_id=1,
        name="Iphone 15 Pro",
        description="Experience cutting-edge technology with titanium design and A17 Pro chip.",
        price=31745.22,
        stock_quantity=20,
        warranty_duration="1 Year",
        warranty_details="Apple standard manufacturer warranty",
        is_returnable=True,
        return_window_days=7,
        is_cod_eligible=True,
        specifications={
            "brand": "Apple",
            "storage": "256GB",
            "color": "Natural Titanium",
            "display": "6.1 inch Super Retina XDR",
        },
        variants=[],
    )


# 1. Product-specific question using catalog details
def test_product_specific_spec_question(sample_shoe_product):
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_shoe_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "These shoes are crafted from Genuine Full-Grain Leather with a leather and rubber inset sole.",
            "sources": ["specifications"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/101/ask-ai", json={"question": "What material is used for these shoes?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "Genuine Full-Grain Leather" in data["answer"]
    assert "specifications" in data["grounded_sources"]
    assert data["provider"] == "groq"


# 2. General knowledge questions combined with product context (care / maintenance)
def test_general_knowledge_and_care_question(sample_shoe_product):
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_shoe_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "Since these are made from genuine full-grain leather, use a soft horsehair brush to remove dust and apply leather cream regularly. Avoid machine washing or submerging in water.",
            "sources": ["specifications", "general_knowledge"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/101/ask-ai", json={"question": "How should I clean and maintain these?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "leather" in data["answer"].lower()
    assert "general_knowledge" in data["grounded_sources"]


# 3. Hinglish question understanding
def test_hinglish_question_understanding(sample_shoe_product):
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_shoe_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "Haan, office aur formal parties me pehanne ke liye ye genuine leather brogues kaafi stylish aur comfortable hain.",
            "sources": ["specifications", "general_knowledge"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/101/ask-ai", json={"question": "Daily office use ke liye theek hai kya?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert len(data["answer"]) > 10
    assert data["provider"] == "groq"


# 4. Questions about missing specifications (explicit disclosure)
def test_missing_specification_explicit_disclosure(sample_shoe_product):
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_shoe_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "The seller has not specified whether these shoes have waterproof treatment. They are formal leather shoes, so exposure to heavy rain is not recommended.",
            "sources": ["specifications", "general_knowledge"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/101/ask-ai", json={"question": "Is this waterproof certified?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "not specified" in data["answer"].lower()


# 5. Warranty and return policy questions
def test_warranty_and_return_policy_question(sample_shoe_product):
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_shoe_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "This product has a 6 Months warranty covering sole and stitching defects, along with a 10-day return policy.",
            "sources": ["policy"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/101/ask-ai", json={"question": "What is the warranty and return period?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "6 Months" in data["answer"]
    assert "10-day" in data["answer"]
    assert "policy" in data["grounded_sources"]


# 6. Running suitability for casual/formal shoes (Hybrid domain reasoning)
def test_running_suitability_for_formal_shoes(sample_shoe_product):
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_shoe_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "No, these are formal leather Oxford brogues designed for office and formal wear. They do not have athletic cushioning and are not suitable for running or sports.",
            "sources": ["description", "general_knowledge"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/101/ask-ai", json={"question": "Can I use these shoes for daily morning running?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "not suitable for running" in data["answer"].lower() or "not suited" in data["answer"].lower() or "formal" in data["answer"].lower()


# 7. Invalid product ID returns 404
def test_invalid_product_id_returns_404():
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = None

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.post("/api/products/999999/ask-ai", json={"question": "Is this in stock?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 404
    assert "not found" in res.json()["detail"].lower()


# 8. LLM provider failure and deterministic fallback
def test_llm_provider_failure_and_fallback(sample_shoe_product):
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_shoe_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.side_effect = RuntimeError("All LLM providers unreachable")

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/101/ask-ai", json={"question": "What is the return policy?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "10 days" in data["answer"]
    assert data["provider"] == "deterministic"
    assert data["is_fallback"] is True


# 9. Different products return different contextual answers
def test_different_products_return_distinct_context(sample_shoe_product, sample_phone_product):
    mock_db = MagicMock()
    mock_llm = MagicMock()

    # Call 1: Shoes
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_shoe_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm.complete_json_with_fallback.return_value = (
        {"answer": "These Oxford shoes have genuine leather soles.", "sources": ["specifications"]},
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res_shoe = client.post("/api/products/101/ask-ai", json={"question": "Tell me about this"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    # Call 2: Phone
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_phone_product
    mock_llm.complete_json_with_fallback.return_value = (
        {"answer": "This iPhone 15 Pro features 256GB storage and a titanium finish.", "sources": ["specifications"]},
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res_phone = client.post("/api/products/102/ask-ai", json={"question": "Tell me about this"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res_shoe.status_code == 200
    assert res_phone.status_code == 200
    assert res_shoe.json()["answer"] != res_phone.json()["answer"]
    assert "Oxford" in res_shoe.json()["answer"]
    assert "iPhone" in res_phone.json()["answer"]


# 10. Adversarial Test: LLM attempts to fabricate 5000 mAh, 67W, and CleanOS on iPhone
def test_adversarial_hallucinated_specs_intercepted_and_sanitized(sample_phone_product):
    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_phone_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    # Malicious/Hallucinated LLM output attempting to invent unverified Android specs on iPhone 15 Pro
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "This phone has a 6.7-inch Super AMOLED display, 5000 mAh battery with 67W fast charging, and runs on CleanOS.",
            "sources": ["specifications", "general_knowledge"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/102/ask-ai", json={"question": "What are the full specs?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    ans = data["answer"]
    # Verify fabricated claims were intercepted
    assert "CleanOS" not in ans
    assert "5000 mAh" not in ans
    assert "67W" not in ans
    assert "6.7-inch" not in ans
    assert "not specified" in ans.lower()


# 11. Android smartphone specifications
def test_android_smartphone_specifications_grounded():
    sample_android = SimpleNamespace(
        id=103,
        seller_id=12,
        category_id=1,
        name="Vanguard Pro 5G Android Smartphone",
        description="Flagship smartphone powered by Snapdragon processor.",
        price=18999.0,
        stock_quantity=30,
        warranty_duration="1 Year",
        warranty_details="Manufacturer warranty",
        is_returnable=True,
        return_window_days=7,
        is_cod_eligible=True,
        specifications={
            "Brand": "Vanguard",
            "Display": "6.67-inch AMOLED 120Hz",
            "Processor": "Snapdragon 8 Gen 2",
            "Operating System": "Android 14",
            "Battery": "5000 mAh with 67W charging",
        },
        variants=[],
    )

    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_android
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "The Vanguard Pro features a 6.67-inch AMOLED 120Hz screen, Snapdragon 8 Gen 2 chip, and 5000 mAh battery with 67W charging on Android 14.",
            "sources": ["specifications"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/103/ask-ai", json={"question": "What are the specs?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "Snapdragon 8 Gen 2" in data["answer"]
    assert "Android 14" in data["answer"]


# 12. Missing warranty disclosure when DB warranty is empty
def test_missing_warranty_disclosure_enforced(sample_phone_product):
    sample_phone_product.warranty_duration = None
    sample_phone_product.warranty_details = None

    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = sample_phone_product
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    # LLM hallucinates 2 Years warranty even though DB has None
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "This product comes with a 2 Years warranty.",
            "sources": ["policy"],
        },
        "groq",
        "openai/gpt-oss-120b",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/102/ask-ai", json={"question": "What is the warranty?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "not specified warranty" in data["answer"].lower()

