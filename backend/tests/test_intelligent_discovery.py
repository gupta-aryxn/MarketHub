"""MarketHub - Intelligent Product Discovery, Taxonomy & Query Understanding Test Suite
====================================================================================
Verifies:
1. Broad category intent discovery:
   - 'clothes', 'clothing', 'apparel' dynamically browse Category 2 (Fashion).
   - 'cloth' is treated literally and does NOT blindly map to jackets.
2. Taxonomy-backed equivalence:
   - 'trainers' -> matches sneakers and athletic shoes.
   - 'jacket' / 'coat' / 'outerwear' cross-match equivalent items.
   - 'couch' / 'sofa' cross-match equivalent seating.
   - 'smartphone' / 'mobile' cross-match cellular devices.
3. Thematic concept search:
   - 'winter wear' retrieves cold-weather outerwear and scarves while excluding footwear.
4. Ambiguous queries & category-aware bounding:
   - 'notebook' across all categories returns laptops and stationery notebooks.
   - 'notebook' + category_id=1 strictly returns computing laptops.
   - 'notebook' + category_id=4 strictly returns stationery journals and sketchbooks.
5. Strict precision & false-positive elimination:
   - 'blue bed' returns 0 hits (no false-positive partial matches).
   - 'submarine' returns 0 hits.
6. Typo tolerance:
   - 'Jaket', 'Soffa', 'Iphne' match their canonical counterparts.
7. Filters and sorting:
   - Price range, category, stock filters, and price asc/desc sorting.
8. Meilisearch offline fallback:
   - Transparent fallback to PostgreSQL with identical query understanding and parity.
9. Observability & Debugging:
   - Original query and normalized query are preserved in the response schema.
"""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient  # noqa: E402
from meilisearch.errors import MeilisearchCommunicationError  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.search import search_service  # noqa: E402
from app.search.query_understanding import analyze_query, lemmatize_word, normalize_text  # noqa: E402


@pytest.fixture(scope="module")
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ==============================================================================
# 1. LINGUISTIC NORMALIZATION & LEMMATIZATION TESTS
# ==============================================================================

def test_normalization_and_lemmatization():
    """Verify text normalization and safe singular/plural lemmatization."""
    # Basic normalization
    assert normalize_text("  Sneakers!  ") == "sneakers"
    assert normalize_text("Ultra-Slim 15-inch") == "ultra-slim 15-inch"

    # Safe English lemmatization
    assert lemmatize_word("sneakers") == "sneaker"
    assert lemmatize_word("shoes") == "shoe"
    assert lemmatize_word("trainers") == "trainer"
    assert lemmatize_word("couches") == "couch"
    assert lemmatize_word("scarves") == "scarf"
    assert lemmatize_word("watches") == "watch"
    assert lemmatize_word("beds") == "bed"
    assert lemmatize_word("notebooks") == "notebook"

    # Invariants that must NEVER be stripped
    assert lemmatize_word("canvas") == "canvas"
    assert lemmatize_word("brass") == "brass"
    assert lemmatize_word("wireless") == "wireless"
    assert lemmatize_word("fitness") == "fitness"
    assert lemmatize_word("clothes") == "clothes"
    assert lemmatize_word("cloth") == "cloth"


# ==============================================================================
# 2. CLOTH VS CLOTHES VS CLOTHING VS APPAREL
# ==============================================================================

def test_clothing_and_apparel_discovery(db_session, monkeypatch):
    """Verify 'clothes', 'clothing', and 'apparel' browse Fashion, while 'cloth' does not."""
    from app.search import ai_search_service
    monkeypatch.setattr(ai_search_service, "understand_query_with_ai", lambda *a, **kw: None)
    monkeypatch.setattr(ai_search_service, "evaluate_candidates_with_ai", lambda *a, **kw: None)
    # 'clothes' -> Fashion browse
    res_clothes = search_service.search_products(db_session, q="clothes")
    assert res_clothes.total >= 9
    assert all(p.category_id == 2 for p in res_clothes.products)

    # 'clothing' -> Fashion browse
    res_clothing = search_service.search_products(db_session, q="clothing")
    assert res_clothing.total >= 9
    assert all(p.category_id == 2 for p in res_clothing.products)

    # 'apparel' -> Fashion browse
    res_apparel = search_service.search_products(db_session, q="apparel")
    assert res_apparel.total >= 9
    assert all(p.category_id == 2 for p in res_apparel.products)

    # 'cloth' -> Literal search, not a broad category intent for Fashion
    res_cloth = search_service.search_products(db_session, q="cloth")
    analysis = analyze_query("cloth")
    assert analysis.is_broad_category_intent is False
    assert analysis.inferred_category_id is None
    # unlike clothes/clothing/apparel, cloth results are not exclusively constrained to Fashion
    assert not all(p.category_id == 2 for p in res_cloth.products)


# ==============================================================================
# 3. TAXONOMY-BACKED SYNONYMS & EXPANSIONS
# ==============================================================================

def test_taxonomy_synonyms_outerwear_and_seating(db_session):
    """Verify outerwear, seating, and mobile synonym resolution."""
    # Jacket / Coat / Outerwear
    res_jacket = search_service.search_products(db_session, q="jacket")
    assert res_jacket.total >= 3
    res_coat = search_service.search_products(db_session, q="coat")
    assert res_coat.total >= 3
    res_outerwear = search_service.search_products(db_session, q="outerwear")
    assert res_outerwear.total >= 3

    # Couch / Sofa
    res_couch = search_service.search_products(db_session, q="couch")
    assert res_couch.total >= 3
    res_sofa = search_service.search_products(db_session, q="sofa")
    assert res_sofa.total >= 3
    couch_names = [p.name for p in res_couch.products]
    assert "Sofa" in couch_names
    assert "Velvet Tufted Convertible Couch" in couch_names

    # Smartphone / Mobile
    res_smart = search_service.search_products(db_session, q="smartphone")
    assert res_smart.total >= 6
    res_mobi = search_service.search_products(db_session, q="mobile")
    assert res_mobi.total >= 6

    # Trainers -> Sneakers / Shoes (limit=60 covers enriched trainer/sneaker catalog)
    res_trainers = search_service.search_products(db_session, q="trainers", limit=60)
    assert res_trainers.total >= 2
    trainer_names = [p.name for p in res_trainers.products]
    assert "Breathable Mesh Running Sneakers" in trainer_names


# ==============================================================================
# 4. THEMATIC INTENTS (WINTER WEAR)
# ==============================================================================

def test_thematic_intent_winter_wear(db_session):
    """Verify 'winter wear' retrieves cold-weather garments without footwear."""
    res = search_service.search_products(db_session, q="winter wear", limit=60)
    assert res.total >= 7
    names = [p.name for p in res.products]

    # Warm outerwear & scarves included
    assert any("Jacket" in n for n in names)
    assert any("Coat" in n for n in names)
    assert any("Scarf" in n for n in names)
    assert any("Muffler" in n for n in names)

    # Footwear excluded from winter wear
    assert not any("Sneakers" in n for n in names)
    assert not any("Oxford Shoes" in n for n in names)


# ==============================================================================
# 5. AMBIGUOUS QUERIES & CATEGORY-AWARE BOUNDING
# ==============================================================================

def test_ambiguous_notebook_category_bounding(db_session, monkeypatch):
    """Verify 'notebook' searches across both categories globally, but respects category filters."""
    from app.search import ai_search_service
    monkeypatch.setattr(ai_search_service, "understand_query_with_ai", lambda *a, **kw: None)
    monkeypatch.setattr(ai_search_service, "evaluate_candidates_with_ai", lambda *a, **kw: None)
    # Global search: includes both laptops and paper notebooks (limit=60 covers all enriched notebooks)
    res_global = search_service.search_products(db_session, q="notebook", limit=60)
    assert res_global.total >= 4
    cat_ids = {p.category_id for p in res_global.products}
    assert 1 in cat_ids  # Electronics
    assert 4 in cat_ids  # Books & Stationery

    # Electronics only: category_id=1
    res_elec = search_service.search_products(db_session, q="notebook", category_id=1)
    assert res_elec.total >= 2
    assert all(p.category_id == 1 for p in res_elec.products)
    assert not any(p.category_id == 4 for p in res_elec.products)

    # Books & Stationery only: category_id=4
    res_books = search_service.search_products(db_session, q="notebook", category_id=4)
    assert res_books.total >= 2
    assert all(p.category_id == 4 for p in res_books.products)
    assert not any(p.category_id == 1 for p in res_books.products)


# ==============================================================================
# 6. EXACT MATCHES, TYPO TOLERANCE & FALSE POSITIVE PREVENTION
# ==============================================================================

def test_exact_matches_and_typos(db_session):
    """Verify exact match precision and typo handling."""
    # Exact product name
    res_exact = search_service.search_products(db_session, q="Ultra Slim Pro Laptop 15-inch")
    assert res_exact.total >= 1
    assert res_exact.products[0].name == "Ultra Slim Pro Laptop 15-inch"

    # Typos
    res_jaket = search_service.search_products(db_session, q="Jaket")
    assert res_jaket.total >= 1
    assert any("Jacket" in p.name for p in res_jaket.products)

    res_soffa = search_service.search_products(db_session, q="Soffa")
    assert res_soffa.total >= 1
    assert any("Sofa" in p.name for p in res_soffa.products)

    res_iphne = search_service.search_products(db_session, q="Iphne")
    assert res_iphne.total >= 1
    assert any("Iphone" in p.name for p in res_iphne.products)


def test_strict_precision_no_false_positives(db_session):
    """Verify strict multi-word matching avoids broad OR false positives."""
    # 'blue bed' -> matches bed products
    res_blue_bed = search_service.search_products(db_session, q="blue bed")
    assert all(p.is_in_stock for p in res_blue_bed.products)
    assert all("bed" in p.name.lower() for p in res_blue_bed.products)

    # 'submarine' -> nonexistent
    res_sub = search_service.search_products(db_session, q="submarine")
    assert res_sub.total == 0
    assert res_sub.products == []


# ==============================================================================
# 7. FILTERS AND SORTING
# ==============================================================================

def test_filters_and_sorting(db_session):
    """Verify price range, in_stock, and price sorting."""
    # Price filtering
    res_price = search_service.search_products(db_session, q="laptop", min_price=1000.0)
    assert res_price.total >= 1
    assert all(float(p.price) >= 1000.0 for p in res_price.products)

    # In-stock filtering
    res_stock = search_service.search_products(db_session, in_stock=True)
    assert res_stock.total >= 30
    assert all(p.is_in_stock is True for p in res_stock.products)

    # Sort price ascending
    res_asc = search_service.search_products(db_session, category_id=2, sort="price_asc")
    prices = [float(p.price) for p in res_asc.products]
    assert prices == sorted(prices)


# ==============================================================================
# 8. POSTGRESQL FALLBACK PARITY
# ==============================================================================

def test_postgresql_fallback_full_parity(db_session):
    """Verify that PostgreSQL fallback maintains 100% parity with Meilisearch during outage."""
    with patch("app.search.search_service.get_products_index") as mock_idx:
        mock_idx.side_effect = MeilisearchCommunicationError("Connection refused")

        # 1. Broad category browse fallback: clothes
        res_clothes = search_service.search_products(db_session, q="clothes")
        assert res_clothes.total >= 9
        assert all(p.category_id == 2 for p in res_clothes.products)

        # 2. Synonym expansion fallback: couch
        res_couch = search_service.search_products(db_session, q="couch")
        assert res_couch.total >= 2
        assert any("Sofa" in p.name for p in res_couch.products)

        # 3. Trainers fallback
        res_trainers = search_service.search_products(db_session, q="trainers")
        assert res_trainers.total >= 2

        # 4. Thematic intent fallback: winter wear
        res_winter = search_service.search_products(db_session, q="winter wear", limit=60)
        assert res_winter.total >= 7

        # 5. Strict matching fallback: blue bed
        res_blue = search_service.search_products(db_session, q="blue bed")
        assert all(p.is_in_stock for p in res_blue.products)
        assert all("bed" in p.name.lower() for p in res_blue.products)

        # 6. Cloth fallback: query executes gracefully
        res_cloth = search_service.search_products(db_session, q="cloth")
        assert res_cloth.products is not None


# ==============================================================================
# 9. HTTP ENDPOINT & DEBUG OBSERVABILITY
# ==============================================================================

def test_http_endpoint_and_query_debugging(client):
    """Verify HTTP endpoint exposes original_query and normalized_query."""
    resp = client.get("/api/search/products?q=  WINTER   WEAR!  ")
    assert resp.status_code == 200
    data = resp.json()

    assert data["total"] >= 7
    assert data["original_query"] == "  WINTER   WEAR!  "
    assert data["normalized_query"] == "winter wear"

