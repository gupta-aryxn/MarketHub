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

# Let's inspect all products whose IDs are between 50 and 4000 as well
# Check category patterns:
electronics_prods = [p for p in products if p.category_id == 1]
fashion_prods = [p for p in products if p.category_id == 2]
home_prods = [p for p in products if p.category_id == 3]
books_prods = [p for p in products if p.category_id == 4]
art_prods = [p for p in products if p.category_id == 5]
audio_prods = [p for p in products if p.category_id == 52]
artisan_prods = [p for p in products if p.category_id == 53]
meth_prods = [p for p in products if p.category_id == 861]

print("Distribution:")
print(f"  Electronics: {len(electronics_prods)}")
print(f"  Fashion: {len(fashion_prods)}")
print(f"  Home & Living: {len(home_prods)}")
print(f"  Books & Stationery: {len(books_prods)}")
print(f"  Art & Collectibles: {len(art_prods)}")
print(f"  High-End Audio: {len(audio_prods)}")
print(f"  Artisan Crafts: {len(artisan_prods)}")
print(f"  Methaminepathamine: {len(meth_prods)}")

# Check for any audio products in Electronics:
audio_in_elec = [p for p in electronics_prods if any(w in p.name.lower() for w in ['headphone', 'audio', 'earbud', 'speaker', 'anc', 'sound', 'dac', 'iem'])]
print(f"\nAudio items in Electronics ({len(audio_in_elec)}):")
for p in audio_in_elec:
    print(f"  ID {p.id}: {p.name}")

# Check for any non-electronic items in Electronics:
non_elec_in_elec = [p for p in electronics_prods if any(w in p.name.lower() for w in ['scarf', 'wallet', 'vase', 'pashmina', 'shirt', 'dress', 'shoe', 'jacket', 'pottery', 'candle', 'blanket', 'quilt', 'rug', 'mug'])]
print(f"\nNon-electronics in Electronics ({len(non_elec_in_elec)}):")
for p in non_elec_in_elec:
    print(f"  ID {p.id}: {p.name} | SKU: {p.sku}")

# Check for non-art items in Art & Collectibles:
non_art_in_art = [p for p in art_prods if any(w in p.name.lower() for w in ['headphone', 'keyboard', 'laptop', 'mouse', 'phone', 'shoe', 'shirt', 'jacket'])]
print(f"\nNon-art in Art & Collectibles ({len(non_art_in_art)}):")
for p in non_art_in_art:
    print(f"  ID {p.id}: {p.name} | SKU: {p.sku}")

# Check for non-books in Books & Stationery:
non_books_in_books = [p for p in books_prods if not any(w in p.name.lower() for w in ['book', 'journal', 'notebook', 'pen', 'fountain', 'atlas', 'sketchbook', 'ink', 'folio', 'vellum', 'quill', 'parchment', 'compendium', 'stationery', 'paper', 'binder', 'agenda', 'planner', 'monograph', 'chronicle', 'ex libris', 'scribe', 'archival'])]
print(f"\nNon-books in Books ({len(non_books_in_books)}):")
for p in non_books_in_books:
    print(f"  ID {p.id}: {p.name}")

# Check for non-home in Home & Living:
non_home_in_home = [p for p in home_prods if not any(w in p.name.lower() for w in ['bed', 'sofa', 'couch', 'chair', 'table', 'lamp', 'desk', 'cushion', 'pillow', 'rug', 'curtain', 'shelf', 'cabinet', 'drawer', 'dining', 'lounge', 'mattress', 'duvet', 'blanket', 'bench', 'ottoman', 'mirror', 'clock', 'vase', 'planter', 'organizer', 'armchair', 'bunk', 'nightstand', 'wardrobe', 'sideboard', 'coffee table', 'credenza', 'stool', 'platter', 'bowl', 'dish', 'mug', 'cup', 'bottle', 'kitchen', 'plate', 'towel', 'linen', 'cookware', 'pan', 'pot', 'cutlery', 'utensil', 'throw', 'decor'])]
print(f"\nNon-home in Home & Living ({len(non_home_in_home)}):")
for p in non_home_in_home:
    print(f"  ID {p.id}: {p.name}")

# Check for non-fashion in Fashion:
non_fashion_in_fashion = [p for p in fashion_prods if not any(w in p.name.lower() for w in ['scarf', 'jacket', 'coat', 'muffler', 'sneaker', 'shoe', 'oxford', 'blazer', 'suit', 'boot', 'dress', 'shirt', 'pant', 'trouser', 'jeans', 'sweater', 'hoodie', 'cardigan', 'bag', 'tote', 'briefcase', 'wallet', 'belt', 'watch', 'sunglass', 'glasses', 'hat', 'cap', 'beanie', 'glove', 'tie', 'vest', 'sock', 'ring', 'necklace', 'bracelet', 'earring', 'jewelry', 'pendant', 'kimono', 'robe', 'trench', 'raincoat', 'parka', 'loafer', 'clog', 'sandal', 'heel', 'derby', 'brogue', 'chelsea', 'shawl', 'pashmina', 'cashmere', 'wool', 'linen', 'silk', 'denim', 'leather', 'cotton', 'apparel', 'tailored'])]
print(f"\nNon-fashion in Fashion ({len(non_fashion_in_fashion)}):")
for p in non_fashion_in_fashion:
    print(f"  ID {p.id}: {p.name}")

db.close()
