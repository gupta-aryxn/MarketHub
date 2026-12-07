import os
import re
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from sqlalchemy import text

from app.db.session import SessionLocal


def run_audit():
    db = SessionLocal()
    products = db.execute(text('''
        SELECT p.id, p.seller_id, p.category_id, c.name as category_name,
               p.name, p.description, p.price, p.sku, p.stock_quantity,
               p.is_active, p.moderation_status, p.specifications
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        ORDER BY p.id
    ''')).fetchall()
    
    print(f"Total products audited: {len(products)}")
    
    # 1. Audit categories
    categories = db.execute(text("SELECT id, name, slug FROM categories ORDER BY id")).fetchall()
    cat_map = {c.id: c.name for c in categories}
    print(f"Categories in DB ({len(categories)}):")
    for c in categories:
        print(f"  ID {c.id}: {c.name} ({c.slug})")

    # 2. Check for dummy / test / suspicious products
    suspicious_patterns = [
        re.compile(r'audit', re.I),
        re.compile(r'test', re.I),
        re.compile(r'meth', re.I),
        re.compile(r'dummy', re.I),
        re.compile(r'sample', re.I),
        re.compile(r'demo', re.I),
        re.compile(r'placeholder', re.I),
    ]
    
    suspicious_products = []
    for p in products:
        p_name = p.name or ""
        p_desc = p.description or ""
        for pat in suspicious_patterns:
            if pat.search(p_name) or pat.search(p_desc):
                suspicious_products.append({
                    "id": p.id,
                    "name": p.name,
                    "category": p.category_name,
                    "category_id": p.category_id,
                    "sku": p.sku,
                    "is_active": p.is_active,
                    "moderation_status": p.moderation_status,
                    "reason": f"Matched pattern '{pat.pattern}'"
                })
                break
                
    print(f"\n--- Suspicious / Test / Audit Products Found ({len(suspicious_products)}) ---")
    for sp in suspicious_products:
        print(f"  ID {sp['id']}: [{sp['category']}] '{sp['name']}' (SKU: {sp['sku']}, Active: {sp['is_active']}, Status: {sp['moderation_status']}) - {sp['reason']}")

    # 3. Analyze products in each category to detect anomalies
    # Let's inspect unique product name types or tokens in each category
    print("\n--- Category Product Analysis ---")
    for cid, cname in cat_map.items():
        cat_prods = [p for p in products if p.category_id == cid]
        print(f"\nCategory {cname} (ID {cid}): {len(cat_prods)} products")
        sample_names = [p.name for p in cat_prods[:10]]
        print(f"  Sample 10 items: {sample_names}")

    db.close()

if __name__ == "__main__":
    run_audit()
