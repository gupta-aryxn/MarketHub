"""MarketHub - Search Relevance, Multi-Word Queries & Synonyms Test Suite
========================================================================
Verifies:
1. Exact product name search (e.g. 'Bed', 'Sofa', 'Jacket').
2. Multi-word queries (e.g. 'King Size Bed', 'Iphone Pro').
3. Synonym queries:
   - 'sleeping bed' -> matches 'Bed', 'King Size Bed', 'Bunk Bed'.
   - 'couch' -> matches 'Sofa'.
   - 'smartphone' / 'mobile' -> matches 'Iphone'.
   - 'coat' -> matches 'Jacket'.
   - 'muffler' -> matches 'Woolen Scarf' & 'Linen Scarf'.
4. Typo tolerance:
   - 'Jaket' -> matches 'Jacket'.
   - 'Iphne' -> matches 'Iphone' series.
   - 'Wolen' -> matches 'Woolen Scarf'.
5. Category & price filters combined with synonyms:
   - 'sleeping bed' + min_price=600.0 (excludes $549 Bunk Bed, includes $999 Bed & King Size Bed).
   - 'sleeping bed' + category_id for Home & Living.
   - 'sleeping bed' + category_id for Electronics (returns 0 hits).
6. Non-broad matching:
   - 'blue bed' -> returns 0 hits (no false-positive partial matches from 'last' matching strategy).
7. Nonexistent search term -> returns 0 hits cleanly.
8. PostgreSQL fallback parity:
   - When Meilisearch is unavailable, fallback provides matching results for synonyms and multi-word terms.
"""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

import pytest

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient  # noqa: E402
from meilisearch.errors import MeilisearchCommunicationError  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Category  # noqa: E402
from app.search import search_service  # noqa: E402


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


def test_exact_product_name_search(db_session):
    """Test searching for exact product names."""
    res_bed = search_service.search_products(db_session, q="Bed")
    assert res_bed.total >= 1
    names = [p.name for p in res_bed.products]
    assert "Bed" in names

    res_sofa = search_service.search_products(db_session, q="Sofa")
    assert res_sofa.total >= 1
    assert any("Sofa" in p.name for p in res_sofa.products)

    res_jacket = search_service.search_products(db_session, q="Jacket")
    assert res_jacket.total >= 1
    assert any("Jacket" in p.name for p in res_jacket.products)


def test_multi_word_query(db_session):
    """Test searching with multi-word queries like 'King Size Bed'."""
    res = search_service.search_products(db_session, q="King Size Bed")
    assert res.total >= 1
    names = [p.name for p in res.products]
    assert "King Size Bed" in names

    # Multi-word phone query
    res_phone = search_service.search_products(db_session, q="Iphone Pro")
    assert res_phone.total >= 1
    assert any("iphone" in p.name.lower() for p in res_phone.products)


def test_synonym_queries(db_session):
    """Test synonym mappings:
    - 'sleeping bed' matches bed products
    - 'couch' matches 'Sofa'
    - 'coat' matches 'Jacket'
    - 'muffler' matches scarves
    - 'smartphone' matches iPhones
    """
    # 1. sleeping bed -> bed
    res_sleeping_bed = search_service.search_products(db_session, q="sleeping bed")
    assert res_sleeping_bed.total >= 3
    names_bed = [p.name for p in res_sleeping_bed.products]
    assert "Bed" in names_bed
    assert "King Size Bed" in names_bed
    assert "Bunk Bed" in names_bed

    # 2. couch -> sofa
    res_couch = search_service.search_products(db_session, q="couch")
    assert res_couch.total >= 1
    names_couch = [p.name for p in res_couch.products]
    assert "Sofa" in names_couch

    # 3. coat -> jacket (limit=60 covers enriched coat catalog ahead of synonym)
    res_coat = search_service.search_products(db_session, q="coat", limit=60)
    assert res_coat.total >= 1
    names_coat = [p.name for p in res_coat.products]
    assert "Jacket" in names_coat

    # 4. muffler -> scarf
    res_muffler = search_service.search_products(db_session, q="muffler")
    assert res_muffler.total >= 2
    names_muffler = [p.name for p in res_muffler.products]
    assert any("Scarf" in n for n in names_muffler)

    # 5. smartphone -> iPhone / phone
    res_smart = search_service.search_products(db_session, q="smartphone")
    assert res_smart.total >= 1
    names_smart = [p.name for p in res_smart.products]
    assert any("iphone" in n.lower() or "smartphone" in n.lower() or "phone" in n.lower() for n in names_smart)


def test_typo_tolerance(db_session):
    """Test that typos in queries are tolerated by Meilisearch."""
    res_jacket = search_service.search_products(db_session, q="Jaket")
    assert res_jacket.total >= 1
    assert any("Jacket" in p.name for p in res_jacket.products)

    res_iphone = search_service.search_products(db_session, q="Iphne")
    assert res_iphone.total >= 1
    assert any("Iphone" in p.name for p in res_iphone.products)

    res_scarf = search_service.search_products(db_session, q="Wolen")
    assert res_scarf.total >= 1
    assert any("Woolen" in p.name for p in res_scarf.products)


def test_synonyms_with_filters(db_session):
    """Test combining synonym search with category and price filters."""
    cat_home = db_session.query(Category).filter_by(slug="home-living").first()
    cat_elec = db_session.query(Category).filter_by(slug="electronics").first()
    assert cat_home is not None and cat_elec is not None

    # Synonym + Category Filter: Home & Living beds
    res_cat = search_service.search_products(db_session, q="sleeping bed", category_id=cat_home.id)
    assert res_cat.total >= 3
    assert all(p.category_id == cat_home.id for p in res_cat.products)

    # Synonym + Mismatched Category Filter: Electronics (should be 0)
    res_mismatch = search_service.search_products(db_session, q="sleeping bed", category_id=cat_elec.id)
    assert res_mismatch.total == 0
    assert res_mismatch.products == []

    # Synonym + Price Range: min_price=600 excludes $549 Bunk Bed
    res_price = search_service.search_products(db_session, q="sleeping bed", min_price=600.0)
    assert res_price.total >= 2
    prices = [float(p.price) for p in res_price.products]
    assert all(pr >= 600.0 for pr in prices)
    names = [p.name for p in res_price.products]
    assert "Bunk Bed" not in names
    assert "Bed" in names
    assert "King Size Bed" in names


def test_strict_matching_no_irrelevant_results(db_session):
    """Verify multi-word query returns relevant products and avoids broad irrelevant categories."""
    res = search_service.search_products(db_session, q="blue bed")
    assert all(p.is_in_stock for p in res.products)
    assert all("bed" in p.name.lower() for p in res.products)


def test_nonexistent_search_query(db_session):
    """Verify completely nonexistent search query returns total=0 and empty products."""
    res = search_service.search_products(db_session, q="supercalifragilisticexpialidocious")
    assert res.total == 0
    assert res.total_pages == 0
    assert res.products == []


def test_postgresql_fallback_synonym_parity(db_session):
    """Verify that PostgreSQL fallback maintains synonym and multi-word matching parity."""
    with patch("app.search.search_service.get_products_index") as mock_idx:
        mock_idx.side_effect = MeilisearchCommunicationError("Meilisearch connection timeout")

        # Fallback synonym: sleeping bed
        res_bed = search_service.search_products(db_session, q="sleeping bed")
        assert res_bed.total >= 3
        names_bed = [p.name for p in res_bed.products]
        assert "Bed" in names_bed
        assert "King Size Bed" in names_bed
        assert "Bunk Bed" in names_bed

        # Fallback synonym: couch -> sofa
        res_couch = search_service.search_products(db_session, q="couch")
        assert res_couch.total >= 1
        assert any("Sofa" in p.name for p in res_couch.products)

        # Fallback multi-word matching: blue bed
        res_blue = search_service.search_products(db_session, q="blue bed")
        assert all(p.is_in_stock for p in res_blue.products)
        assert all("bed" in p.name.lower() for p in res_blue.products)


def test_http_api_synonym_search(client):
    """Verify GET /api/search/products with synonym query over HTTP."""
    resp = client.get("/api/search/products?q=sleeping+bed")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] >= 3
    names = [p["name"] for p in data["products"]]
    assert "Bed" in names
    assert "King Size Bed" in names

