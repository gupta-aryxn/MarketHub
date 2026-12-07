import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from sqlalchemy import text

from app.db.session import SessionLocal

db = SessionLocal()
products = db.execute(text('''
    SELECT p.id, p.name, p.category_id, c.name as category_name, p.description, p.price, p.sku,
           p.is_active, p.moderation_status, p.seller_id, p.specifications
    FROM products p
    LEFT JOIN categories c ON p.category_id = c.id
    ORDER BY p.id
''')).fetchall()

print(f"Total products: {len(products)}")

# Let's inspect all products by category and verify each one
# Define classification rules based on semantic domain:
# Categories:
# 1: Electronics (Audio, gadgets, mobile accessories, computing equipment, mechanical keyboards, laptops, phones)
# 2: Fashion (Apparel, jewelry, footwear, accessories, scarves, pashmina, wallets, bags, briefcases, coats, jackets, shoes)
# 3: Home & Living (Decor, pottery, furniture, beds, sofas, kitchenware, cutting boards, dinnerware, cookware, lighting, candles, bottles, water bottles)
# 4: Books & Stationery (Notebooks, journals, pens, prints, atlases, desk organizers, desk mats, art supplies, pads)
# 5: Art & Collectibles (Paintings, ceramics, sculptures, vintage items, crystal specimens, vases, canvas art)
# 52: High-End Audio (Audiophile headphones, wireless ANC headphones, earbuds, hi-fi speakers, studio sound systems)
# 53: Artisan Crafts (Handmade artisan goods, cutting boards, ceramic vases, handcrafted goods)
# 861: Methaminepathamine (Prohibited)

corrections = []
ambiguous = []
quarantine = []

for p in products:
    pid = p.id
    name = (p.name or "").strip()
    desc = (p.description or "").strip()
    cid = p.category_id
    cname = p.category_name
    sku = p.sku or ""
    active = p.is_active
    mod = p.moderation_status
    
    # 1. Prohibited / illicit category or products
    if cid == 861:
        if name.lower() == 'water bottle':
            corrections.append({
                "id": pid,
                "name": name,
                "old_cid": cid,
                "old_cat": cname,
                "new_cid": 3,
                "new_cat": "Home & Living",
                "reason": "Water bottle is a drinkware/home essential, incorrectly assigned to illicit category"
            })
        else:
            quarantine.append({
                "id": pid,
                "name": name,
                "old_cid": cid,
                "old_cat": cname,
                "reason": "Prohibited test/audit catalog entry in Methaminepathamine category"
            })
        continue

    # 2. Check for suspicious test entries
    if name.lower().startswith('audit ') or name.lower().startswith('precision test widget'):
        quarantine.append({
            "id": pid,
            "name": name,
            "old_cid": cid,
            "old_cat": cname,
            "reason": "Test widget / audit placeholder in public catalog"
        })
        continue

    # 3. Specific known misclassifications:
    # Woolen Scarf in Electronics -> Fashion
    if pid == 1 and 'scarf' in name.lower():
        corrections.append({
            "id": pid,
            "name": name,
            "old_cid": cid,
            "old_cat": cname,
            "new_cid": 2,
            "new_cat": "Fashion",
            "reason": "Handmade woolen scarf is apparel/fashion, incorrectly assigned to Electronics"
        })
        continue

    # Handcrafted Ceramic Vase in Electronics -> Art & Collectibles (or Artisan Crafts / Home & Living)
    if 'ceramic vase' in name.lower() and cid == 1:
        corrections.append({
            "id": pid,
            "name": name,
            "old_cid": cid,
            "old_cat": cname,
            "new_cid": 5,
            "new_cat": "Art & Collectibles",
            "reason": "Handcrafted ceramic vase is art/decor, incorrectly assigned to Electronics"
        })
        continue

    # Minimalist Leather Wallet in Electronics -> Fashion
    if 'leather wallet' in name.lower() and cid == 1:
        corrections.append({
            "id": pid,
            "name": name,
            "old_cid": cid,
            "old_cat": cname,
            "new_cid": 2,
            "new_cat": "Fashion",
            "reason": "Leather wallet is personal leather goods/fashion, incorrectly assigned to Electronics"
        })
        continue

    # Handmade Kashmiri Pashmina in Electronics -> Fashion
    if 'pashmina' in name.lower() and cid == 1:
        corrections.append({
            "id": pid,
            "name": name,
            "old_cid": cid,
            "old_cat": cname,
            "new_cid": 2,
            "new_cat": "Fashion",
            "reason": "Handmade Kashmiri Pashmina is luxury apparel/fashion, incorrectly assigned to Electronics"
        })
        continue

    # Alpha Mechanical Keyboard in Art & Collectibles -> Electronics
    if 'mechanical keyboard' in name.lower() and cid == 5:
        corrections.append({
            "id": pid,
            "name": name,
            "old_cid": cid,
            "old_cat": cname,
            "new_cid": 1,
            "new_cat": "Electronics",
            "reason": "Mechanical keyboard is computing peripheral/electronics, incorrectly assigned to Art & Collectibles"
        })
        continue

    # Beta Noise Cancelling Headphones in Art & Collectibles -> High-End Audio (or Electronics)
    if 'headphones' in name.lower() and cid == 5:
        corrections.append({
            "id": pid,
            "name": name,
            "old_cid": cid,
            "old_cat": cname,
            "new_cid": 52,
            "new_cat": "High-End Audio",
            "reason": "Noise cancelling headphones belong to High-End Audio, incorrectly assigned to Art & Collectibles"
        })
        continue

print(f"\n--- Proposed Corrections ({len(corrections)}) ---")
for c in corrections:
    print(f"ID {c['id']}: '{c['name']}' -> from [{c['old_cat']} ({c['old_cid']})] to [{c['new_cat']} ({c['new_cid']})] | Reason: {c['reason']}")

print(f"\n--- Items to Quarantine ({len(quarantine)}) ---")
for q in quarantine:
    print(f"ID {q['id']}: '{q['name']}' in [{q['old_cat']}] | Reason: {q['reason']}")

db.close()
