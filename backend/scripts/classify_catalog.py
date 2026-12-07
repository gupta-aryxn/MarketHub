import os
import sys
from collections import defaultdict

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from sqlalchemy import text

from app.db.session import SessionLocal

db = SessionLocal()
products = db.execute(text('''
    SELECT p.id, p.name, p.category_id, c.name as category_name, p.description, p.is_active, p.moderation_status
    FROM products p
    LEFT JOIN categories c ON p.category_id = c.id
    ORDER BY p.id
''')).fetchall()

# Let's inspect products per category
by_cat = defaultdict(list)
for p in products:
    by_cat[p.category_name].append(p)

print("=== DETAILED BREAKDOWN OF EACH CATEGORY ===")
for cat, prods in by_cat.items():
    print(f"\n--- {cat} ({len(prods)} products) ---")
    # Show distinct product name patterns / groupings
    names = [p.name for p in prods]
    # Check for anomalies
    anomalies = []
    for p in prods:
        n = p.name.lower()
        d = (p.description or "").lower()
        full_text = f"{n} {d}"
        if cat == "Electronics":
            if any(w in n for w in ["scarf", "wallet", "vase", "t-shirt", "shirt", "jacket", "shoes", "dress", "book"]):
                anomalies.append(p)
        elif cat == "Fashion":
            if any(w in n for w in ["laptop", "phone", "audio", "headphones", "sofa", "bed", "chair", "table", "vase"]):
                anomalies.append(p)
        elif cat == "Home & Living":
            if any(w in n for w in ["laptop", "phone", "headphones", "t-shirt", "dress", "wallet", "novel", "book"]):
                anomalies.append(p)
        elif cat == "Books & Stationery":
            if any(w in n for w in ["laptop", "phone", "shoes", "jacket", "sofa", "bed"]):
                anomalies.append(p)
        elif cat == "Art & Collectibles":
            if any(w in n for w in ["laptop", "phone", "headphones", "shoes", "jacket"]):
                anomalies.append(p)
    if anomalies:
        print(f"  Found {len(anomalies)} potential anomalies in {cat}:")
        for a in anomalies[:20]:
            print(f"    ID {a.id}: '{a.name}' (Active: {a.is_active}, Mod: {a.moderation_status})")
db.close()
