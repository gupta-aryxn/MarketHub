"""Reusable JSON Catalog Bulk Importer for MarketHub.

Validates JSON product entries, inserts Products + ProductVariants idempotently,
syncs parent prices/stocks from variants, indexes into Meilisearch, and generates
768-dim Ollama ProductEmbedding vectors.

Usage:
    python backend/scripts/import_catalog_json.py --file backend/data/india_master_catalog.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal
from typing import Any, Dict, List

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.db.session import SessionLocal
from app.models import Category, Product, ProductVariant
from app.services.embedding_service import batch_generate_embeddings
from app.services.product_service import _sync_parent_price_from_variants, _sync_parent_stock_from_variants
from app.search import search_sync


def import_catalog(json_path: str, skip_embeddings: bool = False) -> Dict[str, Any]:
    with open(json_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    items: List[Dict[str, Any]] = payload if isinstance(payload, list) else payload.get("products", [])
    if not items:
        return {"inserted": 0, "skipped": 0, "total_in_file": 0}

    db = SessionLocal()
    inserted_ids: List[int] = []
    skipped = 0

    try:
        existing_skus = {r[0] for r in db.query(Product.sku).filter(Product.sku.isnot(None)).all()}
        existing_names = {(r[0] or "").strip().lower() for r in db.query(Product.name).all()}
        valid_cat_ids = {r[0] for r in db.query(Category.id).all()}

        for idx, item in enumerate(items):
            name = (item.get("name") or "").strip()
            sku = (item.get("sku") or "").strip()
            cat_id = int(item.get("category_id") or 0)
            seller_id = int(item.get("seller_id") or 0)
            if not name or not sku or cat_id not in valid_cat_ids or seller_id <= 0:
                skipped += 1
                continue
            if sku in existing_skus or name.lower() in existing_names:
                skipped += 1
                continue

            variants_data = item.get("variants") or []
            base_price = Decimal(str(item.get("price") or 0))
            if variants_data:
                base_price = min(Decimal(str(v.get("price") or base_price)) for v in variants_data)
                total_stock = sum(int(v.get("stock_quantity") or 0) for v in variants_data)
            else:
                total_stock = int(item.get("stock_quantity") or 20)

            specs = dict(item.get("specifications") or {})
            if item.get("mrp") and float(item["mrp"]) > float(base_price):
                specs.setdefault("mrp", float(item["mrp"]))
            specs.setdefault("data_source", "curated_illustrative")

            prod = Product(
                seller_id=seller_id,
                category_id=cat_id,
                name=name,
                sku=sku,
                description=item.get("description") or f"{name} crafted for everyday reliability and value.",
                price=base_price,
                stock_quantity=total_stock,
                image_url=item.get("image_url") or "",
                images=item.get("images") or ([item["image_url"]] if item.get("image_url") else []),
                specifications=specs,
                is_active=True,
                moderation_status="APPROVED",
                is_cod_eligible=bool(item.get("is_cod_eligible", True)),
                is_returnable=bool(item.get("is_returnable", True)),
                return_window_days=int(item.get("return_window_days") or 7),
                warranty_duration=item.get("warranty_duration"),
                warranty_details=item.get("warranty_details"),
            )
            db.add(prod)
            db.flush()

            for v_idx, v in enumerate(variants_data):
                v_sku = (v.get("sku") or f"{sku}-V{v_idx+1}").strip()
                var = ProductVariant(
                    product_id=prod.id,
                    sku=v_sku,
                    title=v.get("title") or f"Option {v_idx+1}",
                    price=Decimal(str(v.get("price") or base_price)),
                    stock_quantity=int(v.get("stock_quantity") or 10),
                    attributes=dict(v.get("attributes") or {}),
                    is_active=True,
                )
                db.add(var)

            if variants_data:
                db.flush()
                _sync_parent_price_from_variants(db, prod)
                _sync_parent_stock_from_variants(db, prod)

            existing_skus.add(sku)
            existing_names.add(name.lower())
            inserted_ids.append(prod.id)

            if len(inserted_ids) % 100 == 0:
                db.commit()
                print(f"Committed {len(inserted_ids)} products...")

        db.commit()
        print(f"Import complete: inserted={len(inserted_ids)}, skipped={skipped}")

        # Sync to Meilisearch
        if inserted_ids:
            sync_res = search_sync.sync_products_to_meilisearch(db, inserted_ids)
            print(f"Meilisearch sync: status={sync_res.get('status')}, indexed={sync_res.get('indexed_count')}")

        # Generate Ollama embeddings in batches
        if inserted_ids and not skip_embeddings:
            emb_res = batch_generate_embeddings(db, batch_size=50, force=False)
            print(f"Embeddings sync: {emb_res}")

        return {
            "total_in_file": len(items),
            "inserted": len(inserted_ids),
            "skipped": skipped,
        }
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import MarketHub JSON product catalog.")
    parser.add_argument("--file", required=True, help="Path to JSON catalog file")
    parser.add_argument("--skip-embeddings", action="store_true", help="Skip Ollama embedding generation")
    args = parser.parse_args()
    res = import_catalog(args.file, skip_embeddings=args.skip_embeddings)
    print("Summary:", res)
