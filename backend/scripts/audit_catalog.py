import os
import sys

# Ensure backend root is on sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import text

from app.db.session import SessionLocal


def inspect_schema_and_categories():
    db = SessionLocal()
    try:
        print("--- Table Columns ---")
        for tbl in ['categories', 'products']:
            query = text("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = :t ORDER BY ordinal_position")
            cols = db.execute(query, {'t': tbl}).fetchall()
            print(f"[{tbl}]:", ", ".join(f"{c[0]}:{c[1]}" for c in cols))
        
        print("\n--- Current Categories ---")
        cats = db.execute(text("SELECT * FROM categories ORDER BY id")).fetchall()
        for c in cats:
            m = dict(c._mapping)
            count = db.execute(text("SELECT count(*) FROM products WHERE category_id = :cid"), {'cid': m['id']}).scalar()
            print(f"ID {m['id']}: {m['name']} (slug: {m.get('slug')}) -> {count} products")
        
        null_count = db.execute(text("SELECT count(*) FROM products WHERE category_id IS NULL")).scalar()
        print(f"Products with NULL category_id: {null_count}")
        
    finally:
        db.close()

if __name__ == "__main__":
    inspect_schema_and_categories()
