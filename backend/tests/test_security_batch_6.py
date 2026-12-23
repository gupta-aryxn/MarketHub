"""Regression tests for Batch 6 hardening: MH-09 (Meilisearch key separation) and MH-27 (DB sslmode/superuser)."""

import logging
from unittest.mock import patch

import pytest

from app.db.session import validate_database_url
from app.search import meilisearch_client


def test_mh09_meilisearch_search_client_prefers_search_key(monkeypatch):
    meilisearch_client.reset_meilisearch_client()
    monkeypatch.setattr(meilisearch_client, "MEILI_MASTER_KEY", "master-key-123456")
    monkeypatch.setenv("MEILI_SEARCH_KEY", "search-only-key-123456")

    created_clients = []

    def fake_client(url, api_key):
        created_clients.append((url, api_key))
        return {"url": url, "api_key": api_key}

    with patch("app.search.meilisearch_client.meilisearch.Client", side_effect=fake_client):
        search_c = meilisearch_client.get_meilisearch_search_client()
        admin_c = meilisearch_client.get_meilisearch_client()

    assert search_c["api_key"] == "search-only-key-123456"
    assert admin_c["api_key"] == "master-key-123456"
    meilisearch_client.reset_meilisearch_client()


def test_mh27_validate_database_url_sslmode_and_superuser(caplog):
    # 1. External prod host without sslmode -> RuntimeError
    with pytest.raises(RuntimeError, match="sslmode=require"):
        validate_database_url(
            "postgresql+psycopg://appuser:secret@ep-cool-db.us-east-2.aws.neon.tech:5432/markethub",
            environment="production",
        )

    # 2. External prod host with sslmode=disable -> RuntimeError
    with pytest.raises(RuntimeError, match="sslmode=require"):
        validate_database_url(
            "postgresql+psycopg://appuser:secret@ep-cool-db.us-east-2.aws.neon.tech:5432/markethub?sslmode=disable",
            environment="production",
        )

    # 3. External prod host with sslmode=require -> allowed
    validate_database_url(
        "postgresql+psycopg://appuser:secret@ep-cool-db.us-east-2.aws.neon.tech:5432/markethub?sslmode=require",
        environment="production",
    )

    # 4. Docker-internal host 'postgres' allowed without sslmode, but logs warning for superuser 'postgres'
    with caplog.at_level(logging.WARNING):
        validate_database_url(
            "postgresql+psycopg://postgres:secret@postgres:5432/markethub",
            environment="production",
            require_non_superuser=False,
        )
    assert "superuser 'postgres'" in caplog.text

    # 5. Opt-in REQUIRE_NON_SUPERUSER_DB=true rejects superuser 'postgres' in production
    with pytest.raises(RuntimeError, match="REQUIRE_NON_SUPERUSER_DB"):
        validate_database_url(
            "postgresql+psycopg://postgres:secret@postgres:5432/markethub",
            environment="production",
            require_non_superuser=True,
        )
