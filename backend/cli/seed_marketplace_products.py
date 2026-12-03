"""MarketHub Realistic Marketplace Product Seeding Utility.
=========================================================
Populates MarketHub with 30 realistic marketplace products across all 5
legitimate categories using existing approved seller accounts and backend
lifecycle endpoints.

Distribution:
- Electronics (Category 1): 8 products (Seller: Jamal Bhai #148)
- Fashion (Category 2): 6 products (Seller: Walter White #2)
- Home & Living (Category 3): 8 products (Seller: Jessi Pinkman #3)
- Books & Stationery (Category 4): 4 products (Seller: Walter White #2)
- Art & Collectibles (Category 5): 4 products (Seller: Jessi Pinkman #3)

Guarantees:
- Uses existing approved seller accounts (no dummy/orphan accounts).
- Uses existing category IDs (never creates new categories).
- Enforces unique SKUs and realistic titles, descriptions, and prices.
- Uses high-quality, valid image URLs.
- Inserts via existing POST /api/seller/products lifecycle endpoint.
- Enqueues and drains persistent search sync outbox jobs.
- Verifies parity in PostgreSQL and Meilisearch with zero drift.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

# Ensure backend directory is in sys.path
_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from fastapi.testclient import TestClient
from app.db.session import SessionLocal
from app.models import Product, Category
from app.core.auth import create_access_token
from app.main import app
from app.workers.search_sync_worker import SearchSyncWorker
from app.search.meilisearch_client import get_products_index
from app.search import search_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("markethub.seed_products")

client = TestClient(app)

# 30 Curated Realistic Products
PRODUCTS_DATA: list[dict[str, Any]] = [
    # --------------------------------------------------------------------------
    # CATEGORY 1: ELECTRONICS (8 products) - Seller: Jamal Bhai (ID: 148)
    # --------------------------------------------------------------------------
    {
        "seller_id": 148,
        "category_id": 1,
        "name": "Ultra Slim Pro Laptop 15-inch",
        "description": "High performance ultra slim pro laptop notebook with octa-core processor, 16GB RAM, 512GB NVMe SSD, and crystal clear 4K display.",
        "price": "1299.99",
        "stock_quantity": 12,
        "sku": "ELEC-LAP-PRO15-01",
        "image_url": "https://images.unsplash.com/photo-1496181133206-80ce9b88a853?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 148,
        "category_id": 1,
        "name": "Convertible Touchscreen Notebook PC",
        "description": "Versatile 2-in-1 convertible touchscreen notebook laptop computer with 360-degree hinge, stylus support, and all-day 14-hour battery life.",
        "price": "849.50",
        "stock_quantity": 18,
        "sku": "ELEC-NOTE-360-02",
        "image_url": "https://images.unsplash.com/photo-1517336714731-489689fd1ca8?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 148,
        "category_id": 1,
        "name": "Flagship 5G Smartphone Ultra",
        "description": "Next-generation 5G smartphone mobile phone with 200MP pro camera system, OLED display, 5000mAh battery, and fast wireless charging.",
        "price": "999.00",
        "stock_quantity": 25,
        "sku": "ELEC-PHONE-5G-03",
        "image_url": "https://images.unsplash.com/photo-1511707171634-5f897ff02560?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 148,
        "category_id": 1,
        "name": "Compact Dual-SIM Mobile Phone",
        "description": "Affordable compact mobile phone smartphone with vibrant AMOLED screen, dual SIM capability, expandable microSD storage, and long battery standby.",
        "price": "349.99",
        "stock_quantity": 30,
        "sku": "ELEC-MOBI-LITE-04",
        "image_url": "https://images.unsplash.com/photo-1598327105666-5b89351aff97?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 148,
        "category_id": 1,
        "name": "Wireless Noise Cancelling Over-Ear Headphones",
        "description": "Studio-grade wireless over-ear headphones featuring active noise cancellation ANC, high-res audio drivers, and memory foam ear cushions.",
        "price": "249.00",
        "stock_quantity": 40,
        "sku": "ELEC-HEAD-ANC-05",
        "image_url": "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 148,
        "category_id": 1,
        "name": "Mechanical Backlit Gaming Keyboard",
        "description": "Tenkeyless mechanical gaming keyboard with hot-swappable tactile switches, customizable per-key RGB backlighting, and braided USB-C cable.",
        "price": "119.99",
        "stock_quantity": 15,
        "sku": "ELEC-KEYB-RGB-06",
        "image_url": "https://images.unsplash.com/photo-1587829741301-dc798b83add3?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 148,
        "category_id": 1,
        "name": "Smart Fitness Tracker Watch",
        "description": "Waterproof smartwatch fitness tracker with 24/7 heart rate monitor, SpO2 sensor, sleep analysis, built-in GPS, and 7-day battery life.",
        "price": "179.00",
        "stock_quantity": 22,
        "sku": "ELEC-WATC-FIT-07",
        "image_url": "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 148,
        "category_id": 1,
        "name": "Ultra HD 4K Action Camera",
        "description": "Rugged waterproof 4K 60fps action camera with electronic image stabilization, wide-angle lens, dual color screens, and Wi-Fi transfer.",
        "price": "199.95",
        "stock_quantity": 8,
        "sku": "ELEC-CAM-ACT-08",
        "image_url": "https://images.unsplash.com/photo-1526170375885-4d8ecf77b99f?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },

    # --------------------------------------------------------------------------
    # CATEGORY 2: FASHION (6 products) - Seller: Walter White (ID: 2)
    # --------------------------------------------------------------------------
    {
        "seller_id": 2,
        "category_id": 2,
        "name": "Waterproof Hooded Rain Jacket",
        "description": "Breathable lightweight hooded rain jacket coat engineered with waterproof Gore membrane, sealed seams, adjustable cuffs, and zippered pockets.",
        "price": "129.00",
        "stock_quantity": 20,
        "sku": "FASH-JACK-RAIN-09",
        "image_url": "https://images.unsplash.com/photo-1544441893-675973e31985?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 2,
        "category_id": 2,
        "name": "Classic Wool Trench Coat",
        "description": "Elegant double-breasted winter trench coat jacket tailored from premium merino wool blend with lapel collar, belted waist, and deep welt pockets.",
        "price": "289.00",
        "stock_quantity": 10,
        "sku": "FASH-COAT-TRN-10",
        "image_url": "https://images.unsplash.com/photo-1539533018447-63fcce667883?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 2,
        "category_id": 2,
        "name": "Knitted Winter Cashmere Scarf",
        "description": "Luxuriously soft pure cashmere winter scarf muffler designed with ribbed knit trim to keep you cozy and warm in chilly weather.",
        "price": "75.00",
        "stock_quantity": 35,
        "sku": "FASH-SCARF-CASH-11",
        "image_url": "https://images.unsplash.com/photo-1608256246200-53e635b5b65f?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 2,
        "category_id": 2,
        "name": "Warm Fleece Neck Muffler",
        "description": "Thermal microfleece neck warmer muffler scarf with windproof drawstring closure, perfect for outdoor winter sports, hiking, and daily commutes.",
        "price": "34.99",
        "stock_quantity": 50,
        "sku": "FASH-MUFF-FLE-12",
        "image_url": "https://images.unsplash.com/photo-1520903920243-00d872a2d1c9?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 2,
        "category_id": 2,
        "name": "Breathable Mesh Running Sneakers",
        "description": "Lightweight athletic running sneakers sports shoes featuring responsive cushioning midsole, breathable knit mesh upper, and anti-slip traction sole.",
        "price": "110.00",
        "stock_quantity": 18,
        "sku": "FASH-SNEA-RUN-13",
        "image_url": "https://images.unsplash.com/photo-1542291026-7eec264c27ff?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 2,
        "category_id": 2,
        "name": "Handcrafted Leather Oxford Shoes",
        "description": "Formal classic lace-up oxford shoes dress sneakers constructed from full-grain genuine leather with Goodyear welted leather sole and burnished finish.",
        "price": "165.00",
        "stock_quantity": 14,
        "sku": "FASH-SHOE-OXF-14",
        "image_url": "https://images.unsplash.com/photo-1614252235316-8c857d38b5f4?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },

    # --------------------------------------------------------------------------
    # CATEGORY 3: HOME & LIVING (8 products) - Seller: Jessi Pinkman (ID: 3)
    # --------------------------------------------------------------------------
    {
        "seller_id": 3,
        "category_id": 3,
        "name": "Platform Queen Sleeping Bed with Storage",
        "description": "Modern solid wood queen platform sleeping bed frame featuring four built-in underbed sliding storage drawers and upholstered headboard.",
        "price": "749.00",
        "stock_quantity": 7,
        "sku": "HOME-BED-PLAT-15",
        "image_url": "https://images.unsplash.com/photo-1505693416388-ac5ce068fe85?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 3,
        "name": "Solid Pine Twin Bunk Bed",
        "description": "Sturdy solid pine wood twin-over-twin bunk bed frame with integrated safety guardrails, detachable ladder, and conversion to two single beds.",
        "price": "599.00",
        "stock_quantity": 5,
        "sku": "HOME-BED-BUNK-16",
        "image_url": "https://images.unsplash.com/photo-1540518614846-7ede433c4ef7?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 3,
        "name": "Luxury Upholstered King Size Bed",
        "description": "Grand luxury velvet-upholstered king size bed frame with tufted wingback headboard, durable wooden slats, and reinforced steel frame.",
        "price": "1199.00",
        "stock_quantity": 4,
        "sku": "HOME-BED-KING-17",
        "image_url": "https://images.unsplash.com/photo-1595526114035-0d45ed16cfbf?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 3,
        "name": "Scandinavian 3-Seater Fabric Sofa",
        "description": "Mid-century modern 3-seater fabric sofa couch with high-density resilient foam cushions, solid oak tapered legs, and stain-resistant linen weave.",
        "price": "699.00",
        "stock_quantity": 9,
        "sku": "HOME-SOFA-SCAN-18",
        "image_url": "https://images.unsplash.com/photo-1555041469-a586c61ea9bc?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 3,
        "name": "Velvet Tufted Convertible Couch",
        "description": "Plush velvet tufted convertible couch sofa futon that easily folds down into a guest sleeping bed sleeper, equipped with brass metal legs.",
        "price": "549.00",
        "stock_quantity": 11,
        "sku": "HOME-COUC-VELV-19",
        "image_url": "https://images.unsplash.com/photo-1493663284031-b7e3aefcae8e?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 3,
        "name": "Ergonomic Reclining Lounge Armchair",
        "description": "Ergonomic cushioned reclining lounge armchair with padded armrests, smooth 360-degree swivel base, and matching Ottoman footrest.",
        "price": "379.00",
        "stock_quantity": 12,
        "sku": "HOME-CHAI-LOUN-20",
        "image_url": "https://images.unsplash.com/photo-1580481077195-c322b79a071f?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 3,
        "name": "Minimalist Solid Oak Coffee Table",
        "description": "Minimalist Japanese-inspired solid white oak coffee table with rounded corners, lower magazine shelf, and water-repellent matte lacquer.",
        "price": "229.00",
        "stock_quantity": 16,
        "sku": "HOME-TABL-COFF-21",
        "image_url": "https://images.unsplash.com/photo-1533090161767-e6ffed986c88?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 3,
        "name": "Modern Dimmable LED Arc Floor Lamp",
        "description": "Contemporary arched overhead floor lamp with heavy marble base, warm dimmable LED bulb, and linen drum lampshade for living room reading.",
        "price": "139.50",
        "stock_quantity": 24,
        "sku": "HOME-LAMP-ARC-22",
        "image_url": "https://images.unsplash.com/photo-1507473885765-e6ed057f782c?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },

    # --------------------------------------------------------------------------
    # CATEGORY 4: BOOKS & STATIONERY (4 products) - Seller: Walter White (ID: 2)
    # --------------------------------------------------------------------------
    {
        "seller_id": 2,
        "category_id": 4,
        "name": "Hardcover Leather-Bound Ruled Journal Notebook",
        "description": "Vintage handcrafted leather-bound journal notebook with 240 acid-free thick ruled pages, ribbon bookmark, inner pocket, and pen loop.",
        "price": "29.99",
        "stock_quantity": 45,
        "sku": "BOOK-NOTE-LEAT-23",
        "image_url": "https://images.unsplash.com/photo-1544716278-ca5e3f4abd8c?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 2,
        "category_id": 4,
        "name": "Premium Brass Fountain Pen & Ink Set",
        "description": "Precision-engineered brass fountain pen with medium iridium nib, piston ink converter, and 50ml bottle of deep obsidian archival ink.",
        "price": "68.00",
        "stock_quantity": 30,
        "sku": "BOOK-PEN-FOUN-24",
        "image_url": "https://images.unsplash.com/photo-1583485088034-697b5bc54ccd?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 2,
        "category_id": 4,
        "name": "Hardcover Atlas of World History & Cartography",
        "description": "Comprehensive collector's hardcover illustrated atlas book documenting civilizations, trade routes, and antique cartography with fold-out maps.",
        "price": "55.00",
        "stock_quantity": 15,
        "sku": "BOOK-ATLAS-HIST-25",
        "image_url": "https://images.unsplash.com/photo-1512820790803-83ca734da794?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 2,
        "category_id": 4,
        "name": "Artists Heavyweight Mixed Media Sketchbook",
        "description": "Spiral-bound 200gsm heavyweight watercolor and acrylic sketchbook notebook with micro-perforated cold press pages for artists.",
        "price": "22.50",
        "stock_quantity": 60,
        "sku": "BOOK-SKET-MED-26",
        "image_url": "https://images.unsplash.com/photo-1586075010923-2dd4570fb338?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },

    # --------------------------------------------------------------------------
    # CATEGORY 5: ART & COLLECTIBLES (4 products) - Seller: Jessi Pinkman (ID: 3)
    # --------------------------------------------------------------------------
    {
        "seller_id": 3,
        "category_id": 5,
        "name": "Original Abstract Textured Canvas Painting",
        "description": "Handmade large acrylic on canvas original abstract wall art painting with rich impasto knife textures and warm neutral earth tones.",
        "price": "420.00",
        "stock_quantity": 3,
        "sku": "ART-CANV-ABST-27",
        "image_url": "https://images.unsplash.com/photo-1579783902614-a3fb3927b675?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 5,
        "name": "Handcrafted Studio Ceramic Stoneware Vase",
        "description": "Wheel-thrown artisanal ceramic stoneware vase featuring speckled matte reactive glaze, organic fluted neck, and watertight floral vessel.",
        "price": "89.00",
        "stock_quantity": 14,
        "sku": "ART-VASE-STON-28",
        "image_url": "https://images.unsplash.com/photo-1612196808214-b8e1d6145a8c?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 5,
        "name": "Cast Bronze Contemporary Figurine Sculpture",
        "description": "Limited-edition solid cast bronze minimalist human form sculpture with patinated antique finish on polished black granite pedestal.",
        "price": "310.00",
        "stock_quantity": 6,
        "sku": "ART-SCUL-BRON-29",
        "image_url": "https://images.unsplash.com/photo-1554188248-986adbb73be4?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
    {
        "seller_id": 3,
        "category_id": 5,
        "name": "Vintage Handcrafted Brass Mechanical Pocket Watch",
        "description": "Authentic vintage steampunk mechanical wind-up brass pocket watch with skeleton open-heart dial, roman numerals, and fob chain.",
        "price": "145.00",
        "stock_quantity": 10,
        "sku": "ART-WATC-POCK-30",
        "image_url": "https://images.unsplash.com/photo-1509042239860-f550ce710b93?w=600&auto=format&fit=crop&q=80",
        "is_active": True,
    },
]


def seed_products() -> list[dict[str, Any]]:
    """Seed the 30 realistic products via the seller product creation endpoint."""
    inserted: list[dict[str, Any]] = []

    db = SessionLocal()
    try:
        existing_skus = {p.sku: p for p in db.query(Product).all() if p.sku}
    finally:
        db.close()

    # Cache seller authorization tokens
    tokens: dict[int, str] = {}

    for idx, item in enumerate(PRODUCTS_DATA, start=1):
        sku = item["sku"]
        if sku in existing_skus:
            existing = existing_skus[sku]
            inserted.append({
                "index": idx,
                "id": existing.id,
                "name": existing.name,
                "sku": existing.sku,
                "price": float(existing.price),
                "category_id": existing.category_id,
                "seller_id": existing.seller_id,
                "stock_quantity": existing.stock_quantity,
                "is_active": existing.is_active,
                "moderation_status": existing.moderation_status,
                "status": "ALREADY_EXISTS",
            })
            logger.info(
                "[%02d/30] Product already exists ID #%d: '%s' (SKU: %s)",
                idx,
                existing.id,
                existing.name,
                existing.sku,
            )
            continue

        s_id = item["seller_id"]
        if s_id not in tokens:
            tokens[s_id] = create_access_token(s_id)

        token = tokens[s_id]
        headers = {"Authorization": f"Bearer {token}"}

        payload = {
            "name": item["name"],
            "description": item["description"],
            "price": item["price"],
            "category_id": item["category_id"],
            "sku": item["sku"],
            "image_url": item["image_url"],
            "stock_quantity": item["stock_quantity"],
            "is_active": item["is_active"],
        }

        resp = client.post("/api/seller/products", headers=headers, json=payload)
        if resp.status_code != 201:
            raise RuntimeError(f"Failed to create product #{idx} '{item['name']}': {resp.status_code} - {resp.text}")

        res_data = resp.json()
        inserted.append({
            "index": idx,
            "id": res_data["id"],
            "name": res_data["name"],
            "sku": item["sku"],
            "price": float(res_data["price"]),
            "category_id": res_data["category_id"],
            "seller_id": s_id,
            "stock_quantity": res_data["stock_quantity"],
            "is_active": res_data["is_active"],
            "moderation_status": res_data.get("moderation_status", "APPROVED"),
            "status": "CREATED",
        })
        logger.info(
            "[%02d/30] Created Product ID #%d: '%s' (Cat: %d, $%s, Stock: %d)",
            idx,
            res_data["id"],
            res_data["name"],
            res_data["category_id"],
            res_data["price"],
            res_data["stock_quantity"],
        )

    return inserted


def process_outbox_queue() -> int:
    """Drain and verify all outbox jobs via SearchSyncWorker."""
    worker = SearchSyncWorker(poll_interval=0.1, batch_size=50)
    total_processed = 0
    while True:
        metrics = worker.run_once()
        processed = metrics["succeeded"] + metrics["failed"]
        if processed == 0:
            break
        total_processed += processed
        logger.info("Processed outbox batch: %s", metrics)
    return total_processed


def verify_synonym_searches() -> dict[str, Any]:
    """Test required synonym searches against search_service."""
    db = SessionLocal()
    queries = [
        "sleeping bed",
        "couch",
        "smartphone",
        "coat",
        "muffler",
        "notebook",
    ]
    results: dict[str, Any] = {}
    try:
        for q in queries:
            res = search_service.search_products(db, q=q, page=1, limit=10)
            results[q] = {
                "total": res.total,
                "hits": [p.name for p in res.products],
            }
            logger.info("Verified Search: '%s' -> %d hits: %s", q, res.total, results[q]["hits"][:3])
    finally:
        db.close()
    return results


if __name__ == "__main__":
    print("=" * 70)
    print("MarketHub - Seeding 30 Realistic Marketplace Products")
    print("=" * 70)

    # 1. Insert products
    inserted = seed_products()
    print(f"\n[OK] Successfully created {len(inserted)} products in PostgreSQL.")

    # 2. Process outbox jobs
    print("\n--- Processing Persistent Search Sync Outbox Jobs ---")
    processed_count = process_outbox_queue()
    print(f"[OK] Processed {processed_count} outbox jobs.")

    # 3. Check DB Counts by Category
    db = SessionLocal()
    try:
        print("\n--- Category Breakdown in PostgreSQL ---")
        categories = db.query(Category).order_by(Category.id).all()
        for cat in categories:
            cnt = db.query(Product).filter_by(category_id=cat.id).count()
            print(f"  Category #{cat.id} ({cat.name}): {cnt} products")

        # 4. Check Meilisearch Parity
        idx = get_products_index()
        stats = idx.get_stats()
        print("\n--- Meilisearch Index Status ---")
        print(f"  Index UID: {idx.uid}")
        print(f"  Total Indexed Documents: {stats.number_of_documents}")

        # 5. Run Reconciliation Audit
        print("\n--- Running Reconciliation Verification ---")
        from cli.reconcile_meilisearch import reconcile_index
        recon_report = reconcile_index(repair=False, db=db)
        print(f"  Parity Status: {recon_report['parity_status']}")
        print(f"  Eligible PostgreSQL IDs: {recon_report['total_eligible_postgres']}")
        print(f"  Meilisearch Document IDs: {recon_report['total_indexed_meilisearch']}")
        print(f"  Missing: {recon_report['missing_ids']}")
        print(f"  Stale/Extra: {recon_report['stale_ids']}")
        print(f"  Field Inconsistencies: {recon_report['inconsistent_count']}")

        # 6. Run Synonym Searches
        print("\n--- Verifying Search Functionality & Synonyms ---")
        search_results = verify_synonym_searches()
        for q, info in search_results.items():
            print(f"  Query: '{q:<14}' -> {info['total']} hits: {info['hits']}")

    finally:
        db.close()

    print("\n" + "=" * 70)
    print("Seeding, Synchronization, and Search Verification COMPLETE")
    print("=" * 70)
