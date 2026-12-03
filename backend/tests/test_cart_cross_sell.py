"""Unit tests for Cart Cross-Sell Recommendations (P0/P1/P2 quality & safety)."""

from __future__ import annotations

import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.api.routes.cart import _extract_product_head_nouns  # noqa: E402


class TestCartCrossSellQuality(unittest.TestCase):
    """Verify P0 head-noun substitute detection does not suppress accessories."""

    def test_p0_allows_accessories_and_blocks_substitutes(self) -> None:
        laptop_h1, laptop_h2 = _extract_product_head_nouns("Apex Pro Pro Laptop")
        self.assertEqual(laptop_h1, "laptop")

        # True substitutes match head noun
        for sub in ("Nova Elite Pro Laptop", "Ultra Slim Pro Laptop 15-inch", "Pulse Air Slim Ultrabook"):
            sh1, _sh2 = _extract_product_head_nouns(sub)
            self.assertEqual(sh1, laptop_h1, f"Expected {sub!r} to match {laptop_h1!r}")

        # Genuine accessories must NOT match laptop head noun
        for acc in ("Leather Laptop Bag", "Aluminum Laptop Stand", "Neoprene Laptop Sleeve", "Wireless ANC Headphones"):
            ah1, ah2 = _extract_product_head_nouns(acc)
            self.assertNotEqual(ah1, laptop_h1, f"Accessory {acc!r} should not be penalized")
            self.assertNotEqual(ah2, laptop_h2)

    def test_p0_allows_knife_sharpener_and_table_runner(self) -> None:
        knife_h1, _ = _extract_product_head_nouns("Hygge Organic Damascus Chef Knife")
        sharpener_h1, _ = _extract_product_head_nouns("Ceramic Knife Sharpener")
        self.assertEqual(knife_h1, "knife")
        self.assertEqual(sharpener_h1, "sharpener")
        self.assertNotEqual(sharpener_h1, knife_h1)

        table_h1, _ = _extract_product_head_nouns("Hygge Timeless Walnut Coffee Table")
        runner_h1, _ = _extract_product_head_nouns("Linen Table Runner")
        self.assertEqual(table_h1, "table")
        self.assertEqual(runner_h1, "runner")
        self.assertNotEqual(runner_h1, table_h1)


if __name__ == "__main__":
    unittest.main()
