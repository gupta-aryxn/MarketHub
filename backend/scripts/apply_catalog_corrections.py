import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from sqlalchemy import text

from app.db.session import SessionLocal

CORRECTIONS = [
    {"id": 1, "name": "Woolen Scarf", "old_cid": 1, "new_cid": 2, "new_cat": "Fashion", "reason": "Handmade woolen scarf is apparel/fashion, incorrectly assigned to Electronics"},
    {"id": 115, "name": "Alpha Handcrafted Ceramic Vase 48922d0c", "old_cid": 1, "new_cid": 5, "new_cat": "Art & Collectibles", "reason": "Handcrafted ceramic vase is art/decor, incorrectly assigned to Electronics"},
    {"id": 116, "name": "Beta Minimalist Leather Wallet 48922d0c", "old_cid": 1, "new_cid": 2, "new_cat": "Fashion", "reason": "Leather wallet is personal leather goods/fashion, incorrectly assigned to Electronics"},
    {"id": 117, "name": "Alpha Handcrafted Ceramic Vase f5cdc90a", "old_cid": 1, "new_cid": 5, "new_cat": "Art & Collectibles", "reason": "Handcrafted ceramic vase is art/decor, incorrectly assigned to Electronics"},
    {"id": 118, "name": "Beta Minimalist Leather Wallet f5cdc90a", "old_cid": 1, "new_cid": 2, "new_cat": "Fashion", "reason": "Leather wallet is personal leather goods/fashion, incorrectly assigned to Electronics"},
    {"id": 119, "name": "Alpha Handcrafted Ceramic Vase c0fefaf9", "old_cid": 1, "new_cid": 5, "new_cat": "Art & Collectibles", "reason": "Handcrafted ceramic vase is art/decor, incorrectly assigned to Electronics"},
    {"id": 120, "name": "Beta Minimalist Leather Wallet c0fefaf9", "old_cid": 1, "new_cid": 2, "new_cat": "Fashion", "reason": "Leather wallet is personal leather goods/fashion, incorrectly assigned to Electronics"},
    {"id": 127, "name": "Alpha Handcrafted Ceramic Vase 5938a361", "old_cid": 1, "new_cid": 5, "new_cat": "Art & Collectibles", "reason": "Handcrafted ceramic vase is art/decor, incorrectly assigned to Electronics"},
    {"id": 128, "name": "Beta Minimalist Leather Wallet 5938a361", "old_cid": 1, "new_cid": 2, "new_cat": "Fashion", "reason": "Leather wallet is personal leather goods/fashion, incorrectly assigned to Electronics"},
    {"id": 5391, "name": "Handmade Kashmiri Pashmina", "old_cid": 1, "new_cid": 2, "new_cat": "Fashion", "reason": "Handmade Kashmiri Pashmina is luxury apparel/fashion, incorrectly assigned to Electronics"},
    {"id": 5392, "name": "Handmade Kashmiri Pashmina", "old_cid": 1, "new_cid": 2, "new_cat": "Fashion", "reason": "Handmade Kashmiri Pashmina is luxury apparel/fashion, incorrectly assigned to Electronics"},
    {"id": 5394, "name": "Handmade Kashmiri Pashmina", "old_cid": 1, "new_cid": 2, "new_cat": "Fashion", "reason": "Handmade Kashmiri Pashmina is luxury apparel/fashion, incorrectly assigned to Electronics"},
    {"id": 5399, "name": "Alpha Mechanical Keyboard", "old_cid": 5, "new_cid": 1, "new_cat": "Electronics", "reason": "Mechanical keyboard is computing peripheral/electronics, incorrectly assigned to Art & Collectibles"},
    {"id": 5400, "name": "Beta Noise Cancelling Headphones", "old_cid": 5, "new_cid": 52, "new_cat": "High-End Audio", "reason": "Noise cancelling headphones belong to High-End Audio, incorrectly assigned to Art & Collectibles"},
    {"id": 5530, "name": "Water Bottle", "old_cid": 861, "new_cid": 3, "new_cat": "Home & Living", "reason": "Water bottle is a drinkware/home essential, incorrectly assigned to illicit category"},
]

QUARANTINE_ITEMS = [
    {"id": 4078, "name": "Audit In Stock ec91e5aef9", "reassign_cid": 3, "reason": "Prohibited test/audit catalog entry in Methaminepathamine category"},
    {"id": 4079, "name": "Audit Low Stock ec91e5aef9", "reassign_cid": 3, "reason": "Prohibited test/audit catalog entry in Methaminepathamine category"},
    {"id": 4080, "name": "Audit Out Stock ec91e5aef9", "reassign_cid": 3, "reason": "Prohibited test/audit catalog entry in Methaminepathamine category"},
    {"id": 4081, "name": "Other Stock ec91e5aef9", "reassign_cid": 3, "reason": "Prohibited test/audit catalog entry in Methaminepathamine category"},
]

def main():
    parser = argparse.ArgumentParser(description="Apply catalog reclassification corrections")
    parser.add_argument("--apply", action="store_true", help="Apply changes (default is dry-run)")
    args = parser.parse_args()

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"=== RUNNING CATALOG CORRECTIONS [{mode}] ===")

    db = SessionLocal()
    try:
        # Verify initial state
        print(f"\n1. Verifying {len(CORRECTIONS)} products to reclassify:")
        for c in CORRECTIONS:
            p = db.execute(text("SELECT id, name, category_id, is_active FROM products WHERE id = :id"), {"id": c["id"]}).fetchone()
            if p:
                print(f"   [OK] Product #{p.id} '{p.name}': currently in category {p.category_id} -> will move to {c['new_cid']} ({c['new_cat']})")
            else:
                print(f"   [WARN] Product #{c['id']} not found!")

        print(f"\n2. Verifying {len(QUARANTINE_ITEMS)} products to quarantine:")
        for q in QUARANTINE_ITEMS:
            p = db.execute(text("SELECT id, name, category_id, is_active FROM products WHERE id = :id"), {"id": q["id"]}).fetchone()
            if p:
                print(f"   [OK] Quarantine target #{p.id} '{p.name}': currently in category {p.category_id} -> will be deactivated and moved to {q['reassign_cid']}")
            else:
                print(f"   [WARN] Product #{q['id']} not found!")

        cat861 = db.execute(text("SELECT id, name, slug FROM categories WHERE id = 861")).fetchone()
        if cat861:
            print(f"\n3. Prohibited category found: ID {cat861.id} '{cat861.name}' (slug: {cat861.slug}) -> will be safely removed once items are reclassified.")
        else:
            print("\n3. Category 861 already absent.")

        if not args.apply:
            print("\n[DRY-RUN COMPLETE] No database modifications were written. Run with --apply to commit.")
            return

        print("\n--- Applying changes in atomic transaction ---")
        now_utc = datetime.now(timezone.utc)

        # 1. Apply product reclassifications
        for c in CORRECTIONS:
            db.execute(text('''
                UPDATE products
                SET category_id = :new_cid,
                    updated_at = :now
                WHERE id = :id
            '''), {"new_cid": c["new_cid"], "now": now_utc, "id": c["id"]})
            print(f"  Updated Product #{c['id']} -> Category {c['new_cid']}")

        # 2. Apply quarantines
        for q in QUARANTINE_ITEMS:
            db.execute(text('''
                UPDATE products
                SET category_id = :reassign_cid,
                    is_active = FALSE,
                    moderation_status = 'SUSPENDED',
                    moderation_reason = :reason,
                    updated_at = :now
                WHERE id = :id
            '''), {
                "reassign_cid": q["reassign_cid"],
                "reason": "Quarantined prohibited test catalog entry for admin review",
                "now": now_utc,
                "id": q["id"]
            })
            print(f"  Quarantined Product #{q['id']} -> Inactive, SUSPENDED, Reassigned to Category {q['reassign_cid']}")

        # 3. Safely delete Category 861
        if cat861:
            db.execute(text("DELETE FROM categories WHERE id = 861"))
            print(f"  Safely removed prohibited category #{cat861.id} ({cat861.name}) from categories table.")

        db.commit()
        print("\n[TRANSACTION COMMITTED SUCCESSFULLY]")

        # 4. Save audit log
        os.makedirs("backend/backups", exist_ok=True)
        audit_log = {
            "timestamp": now_utc.isoformat(),
            "applied_by": "MarketHub Catalog Data Quality Auditor",
            "corrections_count": len(CORRECTIONS),
            "quarantined_count": len(QUARANTINE_ITEMS),
            "prohibited_category_deleted": "ID 861 (Methaminepathamine)",
            "corrections": CORRECTIONS,
            "quarantined": QUARANTINE_ITEMS,
        }
        with open("backend/backups/catalog_audit_corrections_log.json", "w", encoding="utf-8") as f:
            json.dump(audit_log, f, indent=2)
        print("  Audit log saved to backend/backups/catalog_audit_corrections_log.json")

    except Exception as e:
        db.rollback()
        print(f"\n[ERROR - ROLLED BACK TRANSACTION]: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    main()
