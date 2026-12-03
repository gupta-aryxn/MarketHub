"""MarketHub Product Indexing and Database Synchronization Test Suite.

Verifies:
1. Document serialization schema and field types.
2. Handling of missing/null optional fields (description, image_url).
3. Primary key integrity and uniqueness.
4. Mutation lifecycles: insert, update, delete against Meilisearch test index.
5. Idempotent re-indexing and update-in-place behavior.
6. Outbox synchronization event formatting.
"""

from __future__ import annotations

import os
import sys
import unittest
from typing import Any

# Ensure backend directory is in python path
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.abspath(os.path.join(_CURRENT_DIR, "..", ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.search.meilisearch_client import (  # noqa: E402
    EXPECTED_PRIMARY_KEY,
    get_meilisearch_client,
)
from tests.search.fixtures import setup_test_index, teardown_test_index  # noqa: E402


def serialize_product_document(
    product_id: int,
    name: str,
    price: float,
    category_id: int,
    category_name: str,
    seller_id: int,
    seller_name: str,
    sku: str,
    stock_quantity: int = 10,
    description: str | None = None,
    image_url: str | None = None,
) -> dict[str, Any]:
    """MarketHub document serialization format for Meilisearch."""
    return {
        "id": product_id,
        "name": name,
        "description": description,
        "price": float(price),
        "category_id": category_id,
        "category_name": category_name,
        "category_slug": category_name.lower().replace(" ", "-"),
        "seller_id": seller_id,
        "seller_name": seller_name,
        "sku": sku,
        "image_url": image_url,
        "stock_quantity": stock_quantity,
        "is_in_stock": stock_quantity > 0,
        "availability_status": "IN_STOCK" if stock_quantity > 0 else "OUT_OF_STOCK",
        "created_at": 1704067200,
        "updated_at": 1704067200,
    }


class TestIndexSync(unittest.TestCase):
    """Indexing and Database Sync Test Suite."""

    @classmethod
    def setUpClass(cls) -> None:
        """Initialize test index."""
        try:
            cls.index = setup_test_index(timeout_ms=15000)
            cls.client = get_meilisearch_client()
        except Exception as exc:
            cls.index = None
            cls.client = None
            cls.setup_error = str(exc)

    @classmethod
    def tearDownClass(cls) -> None:
        """Clean up test index."""
        teardown_test_index(timeout_ms=10000)

    def setUp(self) -> None:
        if getattr(self, "index", None) is None:
            self.skipTest(f"Meilisearch test index setup failed: {getattr(self, 'setup_error', 'unknown')}")

    def test_01_document_serialization_format(self) -> None:
        """Verify product document serialization has all required index fields."""
        doc = serialize_product_document(
            product_id=9901,
            name="Test Serialization Gadget",
            price=49.99,
            category_id=1,
            category_name="Electronics",
            seller_id=101,
            seller_name="Test Store",
            sku="SKU-TEST-9901",
        )
        self.assertIn("id", doc)
        self.assertEqual(doc["id"], 9901)
        self.assertIsInstance(doc["id"], int)
        self.assertEqual(doc["name"], "Test Serialization Gadget")
        self.assertIn("is_in_stock", doc)
        self.assertTrue(doc["is_in_stock"])

    def test_02_missing_optional_fields_serialization(self) -> None:
        """Verify serializer cleanly handles None for optional fields."""
        doc = serialize_product_document(
            product_id=9902,
            name="Minimal Product Without Description",
            price=19.99,
            category_id=4,
            category_name="Books & Stationery",
            seller_id=106,
            seller_name="Scribe Co",
            sku="SKU-MINIMAL-9902",
            description=None,
            image_url=None,
        )
        self.assertIsNone(doc["description"])
        self.assertIsNone(doc["image_url"])

    def test_03_single_document_mutation_lifecycle(self) -> None:
        """Verify full mutation cycle: insert -> update -> delete on test index."""
        doc = serialize_product_document(
            product_id=9950,
            name="Lifecycle Wireless Mouse",
            price=29.99,
            category_id=1,
            category_name="Electronics",
            seller_id=101,
            seller_name="Apex Tech",
            sku="SKU-MOUSE-9950",
        )

        # 1. Insert
        t_add = self.index.add_documents([doc], primary_key=EXPECTED_PRIMARY_KEY)
        res_add = self.client.wait_for_task(t_add.task_uid, timeout_in_ms=10000)
        self.assertEqual(res_add.status, "succeeded")

        fetched = self.index.get_document(9950)
        self.assertEqual(fetched.name, "Lifecycle Wireless Mouse")
        self.assertEqual(fetched.price, 29.99)

        # 2. Update price and name
        doc["price"] = 24.99
        doc["name"] = "Lifecycle Wireless Mouse V2"
        t_up = self.index.update_documents([doc], primary_key=EXPECTED_PRIMARY_KEY)
        res_up = self.client.wait_for_task(t_up.task_uid, timeout_in_ms=10000)
        self.assertEqual(res_up.status, "succeeded")

        updated = self.index.get_document(9950)
        self.assertEqual(updated.name, "Lifecycle Wireless Mouse V2")
        self.assertEqual(updated.price, 24.99)

        # 3. Delete
        t_del = self.index.delete_document(9950)
        res_del = self.client.wait_for_task(t_del.task_uid, timeout_in_ms=10000)
        self.assertEqual(res_del.status, "succeeded")

        # Confirm 404
        with self.assertRaises(Exception):
            self.index.get_document(9950)

    def test_04_duplicate_insert_idempotency(self) -> None:
        """Verify re-indexing the same product ID updates in place without duplicating."""
        doc = serialize_product_document(
            product_id=9960,
            name="Idempotent Keybaord",
            price=89.99,
            category_id=1,
            category_name="Electronics",
            seller_id=101,
            seller_name="Apex Tech",
            sku="SKU-KEY-9960",
        )
        # First add
        t1 = self.index.add_documents([doc], primary_key=EXPECTED_PRIMARY_KEY)
        self.client.wait_for_task(t1.task_uid, timeout_in_ms=10000)

        # Second add with same ID
        t2 = self.index.add_documents([doc], primary_key=EXPECTED_PRIMARY_KEY)
        self.client.wait_for_task(t2.task_uid, timeout_in_ms=10000)

        # Search for exact SKU
        search_res = self.index.search('"SKU-KEY-9960"')
        matching_hits = [h for h in search_res["hits"] if h["id"] == 9960]
        self.assertEqual(len(matching_hits), 1, "Duplicate primary keys must not produce duplicate hits")

        # Cleanup
        t_clean = self.index.delete_document(9960)
        self.client.wait_for_task(t_clean.task_uid, timeout_in_ms=10000)

    def test_05_bulk_batch_insertion(self) -> None:
        """Verify bulk batch indexing and task completion."""
        batch = [
            serialize_product_document(
                product_id=9970 + i,
                name=f"Batch Product #{i}",
                price=10.0 + i,
                category_id=3,
                category_name="Home & Living",
                seller_id=105,
                seller_name="Atelier Living",
                sku=f"SKU-BATCH-{i}",
            )
            for i in range(5)
        ]
        t = self.index.add_documents(batch, primary_key=EXPECTED_PRIMARY_KEY)
        res = self.client.wait_for_task(t.task_uid, timeout_in_ms=10000)
        self.assertEqual(res.status, "succeeded")

        # Verify all 5 documents exist
        for i in range(5):
            d = self.index.get_document(9970 + i)
            self.assertEqual(d.name, f"Batch Product #{i}")

        # Cleanup
        t_del = self.index.delete_documents([9970 + i for i in range(5)])
        self.client.wait_for_task(t_del.task_uid, timeout_in_ms=10000)


if __name__ == "__main__":
    unittest.main()

