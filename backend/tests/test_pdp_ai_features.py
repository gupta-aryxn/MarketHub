"""Tests for PDP AI features: AI Compare Between Products & Ask AI About This Product."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.pdp_ai_service import UNSPECIFIED_ANSWER

client = TestClient(app)


def test_ai_compare_endpoint_returns_winner_tags_and_summary():
    fake_prod = SimpleNamespace(
        id=101,
        seller_id=2,
        category_id=1,
        name="Apex Wireless Headphones",
        description="Over-ear ANC headphones",
        price=2999.0,
        stock_quantity=15,
        image_url="https://example.com/a.jpg",
        warranty_duration="1 Year",
        return_window_days=7,
        is_cod_eligible=True,
        specifications={"driver": "40mm", "bluetooth": "5.3", "mrp": 4999},
    )
    fake_sim_1 = SimpleNamespace(
        id=102,
        seller_id=2,
        category_id=1,
        name="Nova Studio ANC Headphones",
        description="Studio ANC",
        price=2499.0,
        stock_quantity=8,
        image_url="https://example.com/b.jpg",
        warranty_duration="1 Year",
        return_window_days=7,
        is_cod_eligible=True,
        specifications={"driver": "40mm", "bluetooth": "5.2"},
    )
    fake_sim_resp = {"items": [{"id": 102}], "is_semantic": True}

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "tags": {"101": "Premium Pick", "102": "Best Value"},
            "summary": "Nova Studio saves ₹500 while Apex offers newer Bluetooth 5.3.",
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    with (
        patch("app.services.pdp_ai_service.get_similar_products", return_value=fake_sim_resp),
        patch("app.services.pdp_ai_service._get_rating_stats", return_value={101: (4.6, 12), 102: (4.3, 8)}),
        patch("app.services.pdp_ai_service._get_store_names", return_value={2: "Audio Store"}),
        patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm),
        patch("app.db.session.SessionLocal") as _,
    ):
        # Override get_db dependency for isolated test
        from app.db.session import get_db

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = fake_prod
        mock_db.query.return_value.filter.return_value.all.return_value = [fake_sim_1]

        app.dependency_overrides[get_db] = lambda: mock_db
        try:
            res = client.get("/api/products/101/ai-compare")
        finally:
            app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert data["source_product_id"] == 101
    assert len(data["items"]) == 2
    assert data["items"][0]["winner_tag"] == "Premium Pick"
    assert data["items"][1]["winner_tag"] == "Best Value"
    assert "Bluetooth 5.3" in data["comparison_summary"]
    assert data["provider"] == "groq"


def test_ask_ai_returns_unspecified_when_llm_unavailable_and_detail_missing():
    from app.db.session import get_db

    fake_prod = SimpleNamespace(
        id=201,
        seller_id=2,
        category_id=2,
        name="Classic Cotton Shirt",
        description="Breathable cotton shirt",
        price=899.0,
        stock_quantity=10,
        warranty_duration=None,
        warranty_details=None,
        is_returnable=True,
        return_window_days=7,
        is_cod_eligible=True,
        specifications={"fabric": "100% Cotton"},
        variants=[],
    )

    mock_db = MagicMock()
    # First query: Product with options().filter().first()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = fake_prod
    # Second query: ProductReview with filter().order_by().limit().all()
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.side_effect = RuntimeError("LLM offline")

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/201/ask-ai", json={"question": "Does it support MagSafe?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert data["answer"] == UNSPECIFIED_ANSWER
    assert data["is_fallback"] is True


def test_ask_ai_returns_grounded_answer_from_llm():
    from app.db.session import get_db

    fake_prod = SimpleNamespace(
        id=202,
        seller_id=2,
        category_id=1,
        name="Mechanical Keyboard",
        description="Hot-swappable RGB keyboard",
        price=2299.0,
        stock_quantity=5,
        warranty_duration="1 Year",
        warranty_details="Manufacturer warranty",
        is_returnable=True,
        return_window_days=7,
        is_cod_eligible=True,
        specifications={"switches": "Red Linear"},
        variants=[],
    )

    mock_db = MagicMock()
    mock_db.query.return_value.options.return_value.filter.return_value.first.return_value = fake_prod
    mock_db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

    mock_llm = MagicMock()
    mock_llm.complete_json_with_fallback.return_value = (
        {
            "answer": "It comes with a 1 Year manufacturer warranty and 7-day return window.",
            "sources": ["policy"],
        },
        "groq",
        "llama-3.3-70b-versatile",
        False,
    )

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("app.services.pdp_ai_service.get_llm_manager", return_value=mock_llm):
            res = client.post("/api/products/202/ask-ai", json={"question": "Warranty?"})
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200
    data = res.json()
    assert "1 Year" in data["answer"]
    assert data["grounded_sources"] == ["policy"]
    assert data["provider"] == "groq"


def test_ai_compare_rejects_cross_category_products():
    from app.db.session import get_db

    fake_phone = SimpleNamespace(
        id=45,
        seller_id=148,
        category_id=1,
        name="Iphone 15 Pro",
        description="Smartphone",
        price=40699.0,
        stock_quantity=5,
        image_url="https://example.com/phone.jpg",
        warranty_duration="1 Year",
        return_window_days=7,
        is_cod_eligible=True,
        specifications={},
    )
    fake_hoodie = SimpleNamespace(
        id=999,
        seller_id=2,
        category_id=2,
        name="Varsity Graphic Fleece Hoodie",
        description="Hoodie",
        price=1689.0,
        stock_quantity=10,
        image_url="https://example.com/hoodie.jpg",
        warranty_duration=None,
        return_window_days=7,
        is_cod_eligible=True,
        specifications={},
    )

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = fake_phone
    mock_db.query.return_value.filter.return_value.all.return_value = [fake_hoodie]

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.get("/api/products/45/ai-compare?compare_ids=999")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 400
    assert "same category" in res.json()["detail"].lower()


def test_ai_compare_rejects_different_product_types_in_same_category():
    from app.db.session import get_db

    fake_bottle = SimpleNamespace(
        id=5530,
        seller_id=2,
        category_id=1198,
        name="1L Vacuum Hot & Cold Insulated Steel Bottle",
        description="Steel water bottle",
        price=799.0,
        stock_quantity=10,
        image_url="https://example.com/bottle.jpg",
        warranty_duration="1 Year",
        return_window_days=7,
        is_cod_eligible=True,
        specifications={"subcategory": "Water Bottles"},
    )
    fake_knife = SimpleNamespace(
        id=6080,
        seller_id=2,
        category_id=1198,
        name="8\" Japanese Damascus Stainless Chef Knife",
        description="Chef knife",
        price=1499.0,
        stock_quantity=10,
        image_url="https://example.com/knife.jpg",
        warranty_duration="1 Year",
        return_window_days=7,
        is_cod_eligible=True,
        specifications={"subcategory": "Chef Knives"},
    )

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = fake_bottle
    mock_db.query.return_value.filter.return_value.all.return_value = [fake_knife]

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.get("/api/products/5530/ai-compare?compare_ids=6080")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 400
    assert "water bottles" in res.json()["detail"].lower()
    assert "chef knives" in res.json()["detail"].lower()
