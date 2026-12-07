import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from sqlalchemy import text

from app.db.session import SessionLocal

db = SessionLocal()
products = db.execute(text('''
    SELECT p.id, p.name, p.category_id, c.name as category_name, p.description, p.price, p.sku,
           p.is_active, p.moderation_status, p.seller_id
    FROM products p
    LEFT JOIN categories c ON p.category_id = c.id
    ORDER BY p.id
''')).fetchall()

print(f"Total products: {len(products)}")

# Let's inspect every product in ID range 1..200, 201..500, 501..1000, 1001..2000, 2001..6000
# Let's check how many unique sellers exist
sellers = set(p.seller_id for p in products)
print(f"Total unique sellers: {len(sellers)}")

# Let's check products with IDs < 100
print("\n--- Low ID Products (1 to 50) ---")
for p in products:
    if p.id <= 50:
        print(f"ID {p.id}: [{p.category_name} (ID {p.category_id})] '{p.name}' | Desc: {p.description}")

# Let's check products with IDs > 4000
print("\n--- High ID Products (> 4000) ---")
for p in products:
    if p.id > 4000:
        print(f"ID {p.id}: [{p.category_name} (ID {p.category_id})] '{p.name}' | SKU: {p.sku} | Active: {p.is_active} | Mod: {p.moderation_status}")

db.close()
