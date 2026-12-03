"""MarketHub Phase 2: Product Intelligence & Semantic Similarity Test Suite.
===========================================================================
Covers:
1. Structured product text preparation (clean extraction, safe handling of missing fields, HTML cleanup).
2. Content hashing for change detection (SHA-256 determinism).
3. Pure Python cosine similarity (identical, orthogonal, opposite, zero-vectors, dimension mismatch).
4. Local Ollama nomic-embed-text provider integration & batching.
5. Semantic candidate ranking, score thresholding, source product exclusion.
6. Fallback mechanism to category products when embeddings are unpopulated.
7. API route GET /api/products/{id}/similar (validation, limits, error handling).
"""

import math
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from app.db.session import Base, get_db
from app.models.user import User, SellerApplication
from app.models.product import Product, ProductEmbedding, Category, ProductVariant
from app.services.embedding_service import (
    prepare_product_text,
    compute_content_hash,
    clean_text_field,
    extract_brand_from_product,
    format_specifications_summary,
    format_variants_summary,
    generate_product_embedding,
    purge_product_embedding,
)
from app.services.similarity_service import get_similar_products
from app.search.embeddings import (
    cosine_similarity,
    OllamaEmbeddingProvider,
    get_embedding_provider,
    reset_embedding_provider,
)
from app.main import app


# ---------------------------------------------------------------------------
# Fixtures (In-Memory SQLite for deterministic isolation)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def db_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="module")
def db(db_engine):
    SessionLocal = sessionmaker(bind=db_engine, autoflush=False, autocommit=False)
    session = SessionLocal()

    # Seed test seller & category
    seller = User(
        email="approved_seller@markethub.test",
        hashed_password="hash",
        role="SELLER",
        name="Verified Artisan",
        account_status="ACTIVE",
    )
    session.add(seller)
    session.flush()

    app_rec = SellerApplication(
        user_id=seller.id,
        shop_name="Artisan Crafts Co",
        status="APPROVED",
    )
    session.add(app_rec)

    cat_audio = Category(name="Audio & Sound", slug="audio-sound")
    cat_wear = Category(name="Footwear", slug="footwear")
    session.add_all([cat_audio, cat_wear])
    session.flush()

    # Seed products with embeddings
    p1 = Product(
        name="Noise Cancelling Wireless Over-Ear Headphones",
        seller_id=seller.id,
        category_id=cat_audio.id,
        price=199.99,
        stock_quantity=50,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"Brand": "AudioLux", "Type": "Over-Ear"},
        description="Premium ANC headphones with 40-hour battery and deep bass.",
    )
    p2 = Product(
        name="Wireless ANC Studio Headphones",
        seller_id=seller.id,
        category_id=cat_audio.id,
        price=249.99,
        stock_quantity=30,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"Brand": "AudioLux", "Type": "Studio"},
        description="Studio grade active noise cancelling headphones.",
    )
    p3 = Product(
        name="True Wireless Sport Earbuds",
        seller_id=seller.id,
        category_id=cat_audio.id,
        price=89.99,
        stock_quantity=100,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"Brand": "SoundPro", "Type": "Earbuds"},
        description="Compact sweat-proof in-ear sport earbuds.",
    )
    p4 = Product(
        name="Classic Leather Running Shoes",
        seller_id=seller.id,
        category_id=cat_wear.id,
        price=120.00,
        stock_quantity=20,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"Brand": "Stride", "Type": "Sneakers"},
        description="Comfortable cushioned running shoes for marathons.",
    )
    session.add_all([p1, p2, p3, p4])
    session.flush()

    # Vectors designed for controlled cosine similarity testing:
    # p1 and p2 are very close (dot product high)
    # p1 and p3 are moderately close
    # p1 and p4 are distant/orthogonal
    emb1 = ProductEmbedding(
        product_id=p1.id,
        embedding=[0.9, 0.4, 0.1] + [0.0] * 765,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        content_hash="hash_p1",
        status="COMPLETED",
    )
    emb2 = ProductEmbedding(
        product_id=p2.id,
        embedding=[0.88, 0.42, 0.12] + [0.0] * 765,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        content_hash="hash_p2",
        status="COMPLETED",
    )
    emb3 = ProductEmbedding(
        product_id=p3.id,
        embedding=[0.6, 0.3, 0.2] + [0.0] * 765,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        content_hash="hash_p3",
        status="COMPLETED",
    )
    emb4 = ProductEmbedding(
        product_id=p4.id,
        embedding=[0.0, 0.0, 0.9] + [0.0] * 765,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        content_hash="hash_p4",
        status="COMPLETED",
    )
    session.add_all([emb1, emb2, emb3, emb4])
    session.commit()

    yield session
    session.close()


@pytest.fixture(scope="module")
def client(db):
    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Product Text Preparation Tests
# ---------------------------------------------------------------------------

def test_clean_text_field():
    assert clean_text_field(None) == ""
    assert clean_text_field("") == ""
    assert clean_text_field("  Hello   World  ") == "Hello World"
    assert clean_text_field("<p>Rich <b>text</b> description</p>") == "Rich text description"
    long_text = "word " * 300
    cleaned = clean_text_field(long_text, max_length=50)
    assert len(cleaned) <= 53
    assert cleaned.endswith("...")


def test_extract_brand_from_product():
    p = Product(name="Wireless Earbuds", specifications={"Brand": "Sony"})
    assert extract_brand_from_product(p) == "Sony"

    p2 = Product(name="Sneakers", specifications={"brand": "Nike"})
    assert extract_brand_from_product(p2) == "Nike"

    p3 = Product(name="Handmade Vase", specifications={})
    assert extract_brand_from_product(p3) == ""

    p4 = Product(name="Generic Bag", specifications=None)
    assert extract_brand_from_product(p4) == ""


def test_format_specifications_summary():
    specs = {
        "Color": "Midnight Black",
        "Connectivity": "Bluetooth 5.3",
        "Battery": "40 hours",
        "brand": "ignored",
        "id": "ignored",
    }
    summary = format_specifications_summary(specs)
    assert "Color: Midnight Black" in summary
    assert "Connectivity: Bluetooth 5.3" in summary
    assert "Battery: 40 hours" in summary
    assert "brand" not in summary.lower()


def test_format_variants_summary():
    v1 = ProductVariant(title="Small / Blue", is_active=True, attributes={"Size": "S", "Color": "Blue"})
    v2 = ProductVariant(title="Medium / Red", is_active=True, attributes={"Size": "M", "Color": "Red"})
    v3 = ProductVariant(title="Inactive Variant", is_active=False)

    summary = format_variants_summary([v1, v2, v3])
    assert "Small / Blue" in summary
    assert "Medium / Red" in summary
    assert "Inactive Variant" not in summary


def test_prepare_product_text_comprehensive():
    cat = Category(name="Electronics", slug="electronics")
    p = Product(
        name="Noise Cancelling Headphones",
        category=cat,
        specifications={"Brand": "AudioTech", "Driver": "40mm", "ANC": "Active"},
        description="<p>Top tier sound experience with high resolution audio.</p>",
    )
    v1 = ProductVariant(title="Matte Black", is_active=True)
    p.variants = [v1]

    text = prepare_product_text(p)
    assert "Product: Noise Cancelling Headphones" in text
    assert "Brand: AudioTech" in text
    assert "Category: Electronics" in text
    assert "Driver: 40mm" in text
    assert "Variants: Matte Black" in text
    assert "Top tier sound experience" in text
    assert "<p>" not in text


def test_compute_content_hash_deterministic():
    text1 = "Product: Phone. Brand: Apple. Category: Electronics."
    text2 = "Product: Phone. Brand: Apple. Category: Electronics."
    text3 = "Product: Tablet. Brand: Apple. Category: Electronics."

    hash1 = compute_content_hash(text1)
    hash2 = compute_content_hash(text2)
    hash3 = compute_content_hash(text3)

    assert hash1 == hash2
    assert hash1 != hash3
    assert len(hash1) == 64


# ---------------------------------------------------------------------------
# 2. Cosine Similarity Tests
# ---------------------------------------------------------------------------

def test_cosine_similarity_identical_vectors():
    vec = [0.1, 0.5, -0.3, 0.8]
    sim = cosine_similarity(vec, vec)
    assert math.isclose(sim, 1.0, rel_tol=1e-5)


def test_cosine_similarity_orthogonal_vectors():
    v1 = [1.0, 0.0]
    v2 = [0.0, 1.0]
    assert math.isclose(cosine_similarity(v1, v2), 0.0, abs_tol=1e-6)


def test_cosine_similarity_opposite_vectors():
    v1 = [1.0, 2.0, 3.0]
    v2 = [-1.0, -2.0, -3.0]
    assert math.isclose(cosine_similarity(v1, v2), -1.0, rel_tol=1e-5)


def test_cosine_similarity_edge_cases():
    assert cosine_similarity(None, [1.0, 2.0]) == 0.0
    assert cosine_similarity([1.0, 2.0], None) == 0.0
    assert cosine_similarity([], []) == 0.0
    assert cosine_similarity([1.0, 2.0], [1.0, 2.0, 3.0]) == 0.0
    assert cosine_similarity([0.0, 0.0], [0.0, 0.0]) == 0.0


# ---------------------------------------------------------------------------
# 3. Ollama Provider Unit Tests
# ---------------------------------------------------------------------------

def test_ollama_provider_configuration():
    provider = OllamaEmbeddingProvider(
        base_url="http://localhost:11434",
        model="nomic-embed-text:latest",
        dimensions=768,
    )
    assert provider.provider_name == "ollama"
    assert provider.model_name == "nomic-embed-text:latest"
    assert provider.dimensions == 768
    assert provider.is_configured() is True


def test_ollama_provider_mocked_calls():
    provider = OllamaEmbeddingProvider()
    mock_embeddings = [[0.1] * 768, [0.2] * 768]

    with patch.object(provider, "_call_embed_api", return_value=mock_embeddings) as mock_embed:
        res = provider.generate_documents_batch(["Text 1", "Text 2"])
        assert len(res) == 2
        assert len(res[0]) == 768
        mock_embed.assert_called_once_with(["Text 1", "Text 2"])

    with patch.object(provider, "_call_embed_api", return_value=[[0.5] * 768]):
        single_doc = provider.generate_document_embedding("Single document")
        assert len(single_doc) == 768

        single_query = provider.generate_query_embedding("Single query")
        assert len(single_query) == 768


# ---------------------------------------------------------------------------
# 4. Similar Products Service & Candidate Ranking Tests
# ---------------------------------------------------------------------------

def test_similar_products_semantic_ranking(db: Session):
    # p1 = Headphones
    p1 = db.query(Product).filter(Product.name.like("%Over-Ear%")).first()
    assert p1 is not None

    result = get_similar_products(db, product_id=p1.id, limit=3, min_similarity=0.20)
    assert result["is_semantic"] is True
    assert result["total"] >= 1

    # First ranked item must be p2 (Studio Headphones) because its vector has highest cosine similarity to p1
    top_item = result["items"][0]
    assert "Studio" in top_item.name
    assert top_item.similarity_score is not None
    assert top_item.similarity_score > 0.90

    # Ensure source product is excluded
    for item in result["items"]:
        assert item.id != p1.id


def test_similar_products_service_fallback(db: Session):
    p1 = db.query(Product).filter(Product.name.like("%Over-Ear%")).first()
    assert p1 is not None

    # Threshold set to 1.01 (impossible for non-identical normalized vectors) to test clean fallback
    result = get_similar_products(db, product_id=p1.id, limit=2, min_similarity=1.01)
    assert result["is_semantic"] is False
    assert len(result["items"]) <= 2
    for item in result["items"]:
        assert item.id != p1.id
        assert item.similarity_score is None


# ---------------------------------------------------------------------------
# 5. Similar Products API Endpoint Tests
# ---------------------------------------------------------------------------

def test_similar_products_api_endpoint(client: TestClient, db: Session):
    p1 = db.query(Product).filter(Product.name.like("%Over-Ear%")).first()
    assert p1 is not None

    response = client.get(f"/api/products/{p1.id}/similar?limit=2")
    assert response.status_code == 200
    data = response.json()

    assert "items" in data
    assert "total" in data
    assert "is_semantic" in data
    assert len(data["items"]) <= 2
    assert data["items"][0]["id"] != p1.id


def test_similar_products_api_invalid_id(client: TestClient):
    response = client.get("/api/products/999999/similar")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 6. Phase 2.1 Optimization Specific Tests (Stratification & Async Decoupling)
# ---------------------------------------------------------------------------

def test_similar_products_cross_category_stratification(db: Session):
    """Verify that stratified candidate retrieval includes and ranks semantically close cross-category products."""
    seller = db.query(User).filter(User.role == "SELLER").first()
    cat_acc = Category(name="Electronics Accessories", slug="electronics-accessories")
    db.add(cat_acc)
    db.flush()

    # Product in different category (Accessories) with high semantic similarity to Over-Ear Headphones (p1)
    p_cross = Product(
        name="Protective Hard Shell Headphone Carrying Case",
        seller_id=seller.id,
        category_id=cat_acc.id,
        price=29.99,
        stock_quantity=40,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"Brand": "AudioLux", "Compatibility": "Over-Ear"},
        description="Shockproof travel case custom molded for over-ear ANC headphones.",
    )
    db.add(p_cross)
    db.flush()

    # Vector specifically aligned with p1 vector [0.9, 0.4, 0.1, ...]
    emb_cross = ProductEmbedding(
        product_id=p_cross.id,
        embedding=[0.89, 0.41, 0.11] + [0.0] * 765,
        dimensions=768,
        model_name="nomic-embed-text:latest",
        content_hash="hash_cross",
        status="COMPLETED",
    )
    db.add(emb_cross)
    db.commit()

    p1 = db.query(Product).filter(Product.name.like("%Over-Ear Headphones%")).first()
    assert p1 is not None

    result = get_similar_products(db, product_id=p1.id, limit=5, min_similarity=0.20)
    assert result["is_semantic"] is True

    item_ids = [item.id for item in result["items"]]
    # Verify no duplicates
    assert len(item_ids) == len(set(item_ids))
    # Verify cross-category product is successfully included
    assert p_cross.id in item_ids


def test_missing_source_embedding_never_calls_ollama(client: TestClient, db: Session):
    """Verify that PDP / similar requests for un-embedded products immediately fall back without Ollama calls."""
    seller = db.query(User).filter(User.role == "SELLER").first()
    cat = db.query(Category).first()

    # Product with strictly NO embedding record
    p_unindexed = Product(
        name="Brand New Unindexed Artisan Craft",
        seller_id=seller.id,
        category_id=cat.id,
        price=45.00,
        stock_quantity=15,
        is_active=True,
        moderation_status="APPROVED",
        description="Freshly listed artisan craft awaiting background index worker.",
    )
    db.add(p_unindexed)
    db.commit()

    with patch("app.search.embeddings.OllamaEmbeddingProvider._call_embed_api") as mock_ollama:
        # Direct service call
        res_service = get_similar_products(db, product_id=p_unindexed.id, limit=3)
        assert res_service["is_semantic"] is False
        assert mock_ollama.called is False

        # HTTP API endpoint call
        res_api = client.get(f"/api/products/{p_unindexed.id}/similar")
        assert res_api.status_code == 200
        data = res_api.json()
        assert data["is_semantic"] is False
        assert mock_ollama.called is False


def test_candidate_retrieval_respects_visibility_filters(db: Session):
    """Verify that inactive, rejected, or out-of-stock products are excluded from candidate pools."""
    seller = db.query(User).filter(User.role == "SELLER").first()
    cat = db.query(Category).first()

    # Inactive product with matching vector
    p_inactive = Product(
        name="Discontinued Clone Headphone",
        seller_id=seller.id,
        category_id=cat.id,
        price=199.99,
        stock_quantity=50,
        is_active=False,  # Inactive
        moderation_status="APPROVED",
    )
    # Out of stock product with matching vector
    p_oos = Product(
        name="Sold Out Clone Headphone",
        seller_id=seller.id,
        category_id=cat.id,
        price=199.99,
        stock_quantity=0,  # Out of stock
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add_all([p_inactive, p_oos])
    db.flush()

    emb_inv = ProductEmbedding(
        product_id=p_inactive.id,
        embedding=[0.9, 0.4, 0.1] + [0.0] * 765,
        dimensions=768,
        model_name="nomic-embed-text:latest",
    )
    emb_oos = ProductEmbedding(
        product_id=p_oos.id,
        embedding=[0.9, 0.4, 0.1] + [0.0] * 765,
        dimensions=768,
        model_name="nomic-embed-text:latest",
    )
    db.add_all([emb_inv, emb_oos])
    db.commit()

    p1 = db.query(Product).filter(Product.name.like("%Over-Ear Headphones%")).first()
    result = get_similar_products(db, product_id=p1.id, limit=10, min_similarity=0.20)

    recommended_ids = {item.id for item in result["items"]}
    assert p_inactive.id not in recommended_ids
    assert p_oos.id not in recommended_ids

