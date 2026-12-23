"""Meilisearch client and configuration layer for MarketHub.

Provides:
- Thread-safe singleton Meilisearch client.
- Configuration loading from backend/.env (host, master key, index).
- Index retrieval and validation.
- Index configuration helper (searchable, filterable, sortable attributes) with async task verification.
- Health check and connection verification utilities.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any

import meilisearch
from dotenv import load_dotenv
from meilisearch.errors import (
    MeilisearchApiError,
    MeilisearchCommunicationError,
    MeilisearchTimeoutError,
)
from meilisearch.index import Index

from app.search.taxonomy import derive_meilisearch_synonyms

logger = logging.getLogger("markethub.meilisearch")

# 1. Environment Configuration Loading
# Explicitly load .env from the backend directory to avoid current working directory dependency
_ENV_PATH = os.path.join(os.path.dirname(__file__), ".env")
load_dotenv(dotenv_path=_ENV_PATH)
load_dotenv()

MEILI_HOST: str = os.getenv("MEILI_HOST", "http://localhost:7700").strip().rstrip("/")
MEILI_MASTER_KEY: str | None = os.getenv("MEILI_MASTER_KEY")
MEILI_SEARCH_KEY: str | None = (os.getenv("MEILI_SEARCH_KEY") or "").strip() or None
MEILI_INDEX: str = os.getenv("MEILI_INDEX", "products").strip()

# Target Index Settings (Preserving existing configuration + relevance tuning)
EXPECTED_PRIMARY_KEY: str = "id"
SEARCHABLE_ATTRIBUTES: list[str] = [
    "name",
    "sku",
    "category_name",
    "description",
    "seller_name",
]
FILTERABLE_ATTRIBUTES: list[str] = [
    "category_id",
    "category_slug",
    "price",
    "stock_quantity",
    "seller_id",
    "is_in_stock",
    "availability_status",
]
SORTABLE_ATTRIBUTES: list[str] = [
    "price",
    "created_at",
    "stock_quantity",
]
RANKING_RULES: list[str] = [
    "words",
    "typo",
    "proximity",
    "attribute",
    "sort",
    "exactness",
]
TYPO_TOLERANCE_SETTINGS: dict[str, Any] = {
    "enabled": True,
    "minWordSizeForTypos": {
        "oneTypo": 5,
        "twoTypos": 9,
    },
    "disableOnAttributes": [
        "sku",
    ],
}

# Taxonomy-Backed Marketplace Synonyms Mapping
# Automatically derived from MarketHub's authoritative Product Taxonomy structure.
# Eliminates brittle manual dictionary updates whenever new marketplace terms are introduced.
PRODUCT_SYNONYMS: dict[str, list[str]] = derive_meilisearch_synonyms()

# Client singletons and thread lock
_client_instance: meilisearch.Client | None = None
_search_client_instance: meilisearch.Client | None = None
_client_lock = threading.Lock()
_search_key_warned = False


def validate_config() -> None:
    """Validate that required Meilisearch environment variables are configured.

    Raises:
        RuntimeError: If MEILI_HOST or MEILI_MASTER_KEY are missing or empty.
    """
    if not MEILI_HOST:
        raise RuntimeError(
            "MEILI_HOST is missing. Please set MEILI_HOST in backend/.env "
            "(e.g., MEILI_HOST=http://localhost:7700)"
        )
    if not MEILI_MASTER_KEY:
        raise RuntimeError(
            "MEILI_MASTER_KEY is missing. Please set MEILI_MASTER_KEY in backend/.env"
        )
    if not MEILI_INDEX:
        raise RuntimeError(
            "MEILI_INDEX is missing. Please set MEILI_INDEX in backend/.env "
            "(e.g., MEILI_INDEX=products)"
        )


def get_meilisearch_client() -> meilisearch.Client:
    """Return a reusable thread-safe singleton Meilisearch Client instance.

    Guarantees:
    - Reuses the existing client instance across requests.
    - Loads configuration from environment variables.
    - Never creates multiple clients per process.
    - Masks and never logs or exposes the master key.
    """
    global _client_instance
    if _client_instance is None:
        with _client_lock:
            if _client_instance is None:
                validate_config()
                _client_instance = meilisearch.Client(
                    url=MEILI_HOST,
                    api_key=MEILI_MASTER_KEY,
                )
    return _client_instance


def get_meilisearch_search_client() -> meilisearch.Client:
    """Return a reusable Meilisearch Client using read-only MEILI_SEARCH_KEY when configured."""
    global _search_client_instance, _search_key_warned
    if _search_client_instance is None:
        with _client_lock:
            if _search_client_instance is None:
                search_key = (os.getenv("MEILI_SEARCH_KEY") or MEILI_SEARCH_KEY or "").strip()
                if search_key:
                    if not MEILI_HOST:
                        raise RuntimeError("MEILI_HOST is missing.")
                    _search_client_instance = meilisearch.Client(
                        url=MEILI_HOST,
                        api_key=search_key,
                    )
                else:
                    if os.getenv("ENVIRONMENT", "development").strip().lower() == "production" and not _search_key_warned:
                        logger.warning("MEILI_SEARCH_KEY is not set in production; falling back to MEILI_MASTER_KEY for search.")
                        _search_key_warned = True
                    validate_config()
                    _search_client_instance = meilisearch.Client(
                        url=MEILI_HOST,
                        api_key=MEILI_MASTER_KEY,
                    )
    return _search_client_instance


def reset_meilisearch_client() -> None:
    """Reset the singleton client instances (primarily for testing or reconnection)."""
    global _client_instance, _search_client_instance, _search_key_warned
    with _client_lock:
        _client_instance = None
        _search_client_instance = None
        _search_key_warned = False


def get_products_index(index_uid: str | None = None) -> Index:
    """Return the admin/write Index object for the marketplace products catalog."""
    uid = index_uid or MEILI_INDEX
    client = get_meilisearch_client()
    return client.index(uid)


def get_products_search_index(index_uid: str | None = None) -> Index:
    """Return the read/search Index object preferring MEILI_SEARCH_KEY."""
    uid = index_uid or MEILI_INDEX
    client = get_meilisearch_search_client()
    return client.index(uid)


def check_meilisearch_health(index_uid: str | None = None) -> dict[str, Any]:
    """Perform a comprehensive health check on Meilisearch and the products index.

    Verifies:
    1. Meilisearch server is reachable.
    2. The configured index exists (does not silently create a new one).
    3. The index primary key is 'id'.

    Returns:
        dict containing health status, attributes, and safe diagnostic details.
    """
    target_uid = index_uid or MEILI_INDEX
    result: dict[str, Any] = {
        "status": "unhealthy",
        "reachable": False,
        "host": MEILI_HOST,
        "index_uid": target_uid,
        "index_exists": False,
        "primary_key": None,
        "primary_key_valid": False,
        "searchable_attributes": None,
        "filterable_attributes": None,
        "sortable_attributes": None,
        "synonyms": None,
        "error": None,
    }

    try:
        validate_config()
        client = get_meilisearch_client()
        is_healthy = client.is_healthy()
        result["reachable"] = is_healthy

        if not is_healthy:
            result["error"] = f"Meilisearch server at {MEILI_HOST} reported unhealthy status."
            return result

        # Verify that the index exists without silently creating one
        try:
            fetched_index = client.get_index(target_uid)
            result["index_exists"] = True
            primary_key = fetched_index.primary_key
            result["primary_key"] = primary_key
            result["primary_key_valid"] = (primary_key == EXPECTED_PRIMARY_KEY)

            if primary_key != EXPECTED_PRIMARY_KEY:
                result["error"] = (
                    f"Index '{target_uid}' exists, but primary key is '{primary_key}', "
                    f"expected '{EXPECTED_PRIMARY_KEY}'."
                )
                return result

            # Retrieve current index settings
            index_obj = client.index(target_uid)
            result["searchable_attributes"] = index_obj.get_searchable_attributes()
            result["filterable_attributes"] = index_obj.get_filterable_attributes()
            result["sortable_attributes"] = index_obj.get_sortable_attributes()
            result["synonyms"] = index_obj.get_synonyms()

            result["status"] = "healthy"
            return result

        except MeilisearchApiError as e:
            error_code = getattr(e, "code", None)
            status_code = getattr(e, "status_code", None)
            if error_code == "index_not_found" or status_code == 404:
                result["index_exists"] = False
                result["error"] = (
                    f"Configured index '{target_uid}' does not exist in Meilisearch. "
                    "Auto-creation is disabled to prevent accidental index fragmentation."
                )
            else:
                result["error"] = f"Meilisearch API error checking index '{target_uid}': {getattr(e, 'message', str(e))}"
            return result

    except MeilisearchCommunicationError as e:
        result["reachable"] = False
        result["error"] = f"Cannot communicate with Meilisearch at {MEILI_HOST}: {e}"
        return result
    except Exception as e:
        result["reachable"] = False
        result["error"] = f"Unexpected health check error: {str(e)}"
        return result


def _normalize_typo_tolerance(val: Any) -> dict[str, Any]:
    """Normalize a TypoTolerance model instance or raw dictionary to a standard dictionary.

    The Meilisearch Python SDK (0.43.0+) get_typo_tolerance() returns a TypoTolerance
    Pydantic model instance that does not support dictionary .get() access. Conversely,
    update_typo_tolerance() expects a dictionary payload. This helper converts both
    representations into a consistent, comparable dictionary format.
    """
    if val is None:
        return {"enabled": True, "disableOnAttributes": [], "minWordSizeForTypos": {}}

    if isinstance(val, dict):
        raw = dict(val)
    elif hasattr(val, "model_dump"):
        raw = val.model_dump(by_alias=True)
    elif hasattr(val, "dict"):
        raw = val.dict(by_alias=True)
    else:
        raw = {
            "enabled": getattr(val, "enabled", True),
            "disableOnAttributes": getattr(val, "disable_on_attributes", None),
            "minWordSizeForTypos": getattr(val, "min_word_size_for_typos", None),
        }

    # Normalize disableOnAttributes to a sorted list of lowercase attribute names
    attrs = raw.get("disableOnAttributes") or raw.get("disable_on_attributes") or []
    if isinstance(attrs, (list, tuple, set)):
        normalized_attrs = sorted(str(a).strip().lower() for a in attrs)
    else:
        normalized_attrs = []

    # Normalize minWordSizeForTypos mapping
    min_size = raw.get("minWordSizeForTypos") or raw.get("min_word_size_for_typos") or {}
    if hasattr(min_size, "model_dump"):
        min_size = min_size.model_dump(by_alias=True)
    elif hasattr(min_size, "dict"):
        min_size = min_size.dict(by_alias=True)
    elif not isinstance(min_size, dict):
        min_size = {
            "oneTypo": getattr(min_size, "one_typo", None),
            "twoTypos": getattr(min_size, "two_typos", None),
        }

    one_typo = min_size.get("oneTypo") if min_size.get("oneTypo") is not None else min_size.get("one_typo")
    two_typos = min_size.get("twoTypos") if min_size.get("twoTypos") is not None else min_size.get("two_typos")

    normalized_min_size: dict[str, int] = {}
    if one_typo is not None:
        normalized_min_size["oneTypo"] = int(one_typo)
    if two_typos is not None:
        normalized_min_size["twoTypos"] = int(two_typos)

    return {
        "enabled": bool(raw.get("enabled", True)),
        "disableOnAttributes": normalized_attrs,
        "minWordSizeForTypos": normalized_min_size,
    }


def _normalize_synonyms(syn_dict: dict[str, list[str]] | None) -> dict[str, list[str]]:
    """Normalize synonyms mapping for case-insensitive and order-insensitive comparison."""
    if not syn_dict:
        return {}
    return {
        str(k).strip().lower(): sorted(str(item).strip().lower() for item in v)
        for k, v in syn_dict.items()
    }


def configure_products_index(
    index_uid: str | None = None,
    wait: bool = True,
    timeout_ms: int = 15000,
) -> dict[str, Any]:
    """Configure and synchronize index settings for the products index.

    Ensures:
    - Searchable attributes: name, sku, category_name, description, seller_name (relevance tuned)
    - Filterable attributes: category_id, price, stock_quantity, seller_id
    - Sortable attributes: price, created_at
    - Ranking rules: words, typo, proximity, attribute, sort, exactness
    - Typo tolerance: disabled on sku, minWordSizeForTypos 5/9
    - Marketplace taxonomy synonyms

    Verifies that all asynchronous Meilisearch tasks succeed before returning.

    Raises:
        RuntimeError: If index is missing or any task fails.
    """
    target_uid = index_uid or MEILI_INDEX
    client = get_meilisearch_client()

    # Verify index exists before modifying
    try:
        fetched_index = client.get_index(target_uid)
    except MeilisearchApiError as e:
        raise RuntimeError(
            f"Cannot configure index '{target_uid}': index does not exist in Meilisearch. "
            f"Use ensure_products_index_initialized() to auto-create and configure fresh indexes. "
            f"Details: {getattr(e, 'message', str(e))}"
        ) from e

    if fetched_index.primary_key != EXPECTED_PRIMARY_KEY:
        raise RuntimeError(
            f"Index '{target_uid}' primary key is '{fetched_index.primary_key}', "
            f"expected '{EXPECTED_PRIMARY_KEY}'."
        )

    index_obj = client.index(target_uid)
    tasks_executed: list[dict[str, Any]] = []

    # 1. Searchable Attributes (with SKU prioritized)
    current_searchable = index_obj.get_searchable_attributes()
    if current_searchable != SEARCHABLE_ATTRIBUTES:
        task_info = index_obj.update_searchable_attributes(SEARCHABLE_ATTRIBUTES)
        task_record: dict[str, Any] = {
            "setting": "searchable_attributes",
            "task_uid": task_info.task_uid,
        }
        if wait:
            task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
            if task.status != "succeeded":
                raise RuntimeError(
                    f"Failed to update searchable attributes (task #{task.uid}): {task.error}"
                )
            task_record["status"] = task.status
            task_record["duration"] = getattr(task, "duration", None)
        tasks_executed.append(task_record)

    # 2. Filterable Attributes
    current_filterable = sorted(index_obj.get_filterable_attributes())
    expected_filterable = sorted(FILTERABLE_ATTRIBUTES)
    if current_filterable != expected_filterable:
        task_info = index_obj.update_filterable_attributes(FILTERABLE_ATTRIBUTES)
        task_record = {
            "setting": "filterable_attributes",
            "task_uid": task_info.task_uid,
        }
        if wait:
            task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
            if task.status != "succeeded":
                raise RuntimeError(
                    f"Failed to update filterable attributes (task #{task.uid}): {task.error}"
                )
            task_record["status"] = task.status
            task_record["duration"] = getattr(task, "duration", None)
        tasks_executed.append(task_record)

    # 3. Sortable Attributes
    current_sortable = sorted(index_obj.get_sortable_attributes())
    expected_sortable = sorted(SORTABLE_ATTRIBUTES)
    if current_sortable != expected_sortable:
        task_info = index_obj.update_sortable_attributes(SORTABLE_ATTRIBUTES)
        task_record = {
            "setting": "sortable_attributes",
            "task_uid": task_info.task_uid,
        }
        if wait:
            task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
            if task.status != "succeeded":
                raise RuntimeError(
                    f"Failed to update sortable attributes (task #{task.uid}): {task.error}"
                )
            task_record["status"] = task.status
            task_record["duration"] = getattr(task, "duration", None)
        tasks_executed.append(task_record)

    # 4. Ranking Rules Tuning
    current_ranking_rules = index_obj.get_ranking_rules()
    if current_ranking_rules != RANKING_RULES:
        task_info = index_obj.update_ranking_rules(RANKING_RULES)
        task_record = {
            "setting": "ranking_rules",
            "task_uid": task_info.task_uid,
        }
        if wait:
            task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
            if task.status != "succeeded":
                raise RuntimeError(
                    f"Failed to update ranking rules (task #{task.uid}): {task.error}"
                )
            task_record["status"] = task.status
            task_record["duration"] = getattr(task, "duration", None)
        tasks_executed.append(task_record)

    # 5. Typo Tolerance Tuning (Disable typos on SKU)
    raw_typo_tolerance = index_obj.get_typo_tolerance()
    current_typo_tolerance = _normalize_typo_tolerance(raw_typo_tolerance)
    expected_typo_tolerance = _normalize_typo_tolerance(TYPO_TOLERANCE_SETTINGS)

    if (
        current_typo_tolerance["disableOnAttributes"] != expected_typo_tolerance["disableOnAttributes"]
        or current_typo_tolerance["minWordSizeForTypos"] != expected_typo_tolerance["minWordSizeForTypos"]
        or current_typo_tolerance["enabled"] != expected_typo_tolerance["enabled"]
    ):
        task_info = index_obj.update_typo_tolerance(TYPO_TOLERANCE_SETTINGS)
        task_record = {
            "setting": "typo_tolerance",
            "task_uid": task_info.task_uid,
        }
        if wait:
            task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
            if task.status != "succeeded":
                raise RuntimeError(
                    f"Failed to update typo tolerance (task #{task.uid}): {task.error}"
                )
            task_record["status"] = task.status
            task_record["duration"] = getattr(task, "duration", None)
        tasks_executed.append(task_record)

    # 6. Synonyms Configuration
    current_synonyms = index_obj.get_synonyms()
    if _normalize_synonyms(current_synonyms) != _normalize_synonyms(PRODUCT_SYNONYMS):
        task_info = index_obj.update_synonyms(PRODUCT_SYNONYMS)
        task_record = {
            "setting": "synonyms",
            "task_uid": task_info.task_uid,
        }
        if wait:
            task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
            if task.status != "succeeded":
                raise RuntimeError(
                    f"Failed to update synonyms (task #{task.uid}): {task.error}"
                )
            task_record["status"] = task.status
            task_record["duration"] = getattr(task, "duration", None)
        tasks_executed.append(task_record)

    # Fetch final verified settings (normalized to plain dicts for JSON serialization safety)
    final_settings = {
        "searchable_attributes": index_obj.get_searchable_attributes(),
        "filterable_attributes": index_obj.get_filterable_attributes(),
        "sortable_attributes": index_obj.get_sortable_attributes(),
        "ranking_rules": index_obj.get_ranking_rules(),
        "typo_tolerance": _normalize_typo_tolerance(index_obj.get_typo_tolerance()),
        "synonyms": index_obj.get_synonyms(),
    }

    return {
        "status": "success",
        "index_uid": target_uid,
        "primary_key": fetched_index.primary_key,
        "tasks_executed": tasks_executed,
        "final_settings": final_settings,
    }


def ensure_products_index_initialized(
    index_uid: str | None = None,
    wait: bool = True,
    timeout_ms: int = 15000,
) -> dict[str, Any]:
    """Idempotently ensure the Meilisearch products index exists and is properly configured.

    Guarantees:
    - Never crashes application startup if Meilisearch is temporarily unreachable.
    - If the index does not exist, automatically creates it with primaryKey='id'.
    - If the index exists, preserves it without deleting documents or resetting data.
    - Synchronizes searchable, filterable, sortable, ranking rules, typo tolerance, and synonyms.
    - Safe to call concurrently or repeatedly.
    """
    target_uid = index_uid or MEILI_INDEX

    try:
        # 1. Health check Meilisearch accessibility first
        health = check_meilisearch_health(target_uid)
        if not health.get("reachable"):
            logger.warning(
                "Meilisearch host '%s' is not reachable (%s). Deferring index initialization.",
                MEILI_HOST,
                health.get("error"),
            )
            return {
                "status": "skipped",
                "index_uid": target_uid,
                "reason": health.get("error"),
                "health": health,
            }

        client = get_meilisearch_client()

        # 2. Check if index exists; create fresh if missing
        created_new_index = False
        try:
            client.get_index(target_uid)
        except MeilisearchApiError as exc:
            error_code = getattr(exc, "code", None)
            status_code = getattr(exc, "status_code", None)
            if error_code == "index_not_found" or status_code == 404:
                logger.info(
                    "Meilisearch index '%s' does not exist. Auto-creating fresh index with primaryKey='%s'...",
                    target_uid,
                    EXPECTED_PRIMARY_KEY,
                )
                create_task = client.create_index(
                    uid=target_uid,
                    options={"primaryKey": EXPECTED_PRIMARY_KEY},
                )
                if wait:
                    task = client.wait_for_task(create_task.task_uid, timeout_in_ms=timeout_ms)
                    if task.status != "succeeded":
                        raise RuntimeError(
                            f"Failed to create fresh Meilisearch index '{target_uid}': {task.error}"
                        )
                created_new_index = True
                client.get_index(target_uid)
            else:
                raise

        # 3. Apply settings
        config_result = configure_products_index(
            index_uid=target_uid,
            wait=wait,
            timeout_ms=timeout_ms,
        )
        config_result["created_new_index"] = created_new_index
        logger.info(
            "Meilisearch index '%s' auto-configuration completed (created_new=%s, tasks_executed=%d)",
            target_uid,
            created_new_index,
            len(config_result.get("tasks_executed", [])),
        )
        return config_result

    except (MeilisearchCommunicationError, MeilisearchTimeoutError) as exc:
        logger.warning(
            "Meilisearch communication or timeout error during auto-initialization for index '%s': %s",
            target_uid,
            exc,
        )
        return {
            "status": "deferred",
            "index_uid": target_uid,
            "error": str(exc),
        }
    except Exception as exc:
        logger.error(
            "Failed to initialize Meilisearch products index '%s': %s",
            target_uid,
            exc,
            exc_info=True,
        )
        raise


if __name__ == "__main__":
    import json
    print("=" * 60)
    print("MarketHub Meilisearch Client & Configuration (Stage 1)")
    print("=" * 60)
    print(f"Host: {MEILI_HOST}")
    print(f"Index: {MEILI_INDEX}")
    print(f"Master Key Configured: {'Yes' if MEILI_MASTER_KEY else 'No'}")
    print("-" * 60)
    print("Running Health Check...")
    health = check_meilisearch_health()
    print(json.dumps(health, indent=2))
    if health["status"] == "healthy":
        print("-" * 60)
        print("Configuring Products Index Settings...")
        config_result = configure_products_index()
        print(json.dumps(config_result, indent=2))
    print("=" * 60)

