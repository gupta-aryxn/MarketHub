"""Upgrade a confirmed development database through Alembic and seed categories."""

import os
from pathlib import Path

from alembic.config import Config

from alembic import command
from app.db.session import SessionLocal
from app.models import Category

BASE_DIR = Path(__file__).resolve().parent.parent


def upgrade_schema() -> None:
    if os.getenv("MARKETHUB_ALLOW_SCHEMA_UPGRADE") != "1":
        raise RuntimeError(
            "Refusing to modify an unconfirmed database. Set "
            "MARKETHUB_ALLOW_SCHEMA_UPGRADE=1 only after verifying the target is disposable/development."
        )
    config = Config(str(BASE_DIR / "alembic.ini"))
    command.upgrade(config, "head")


DEFAULT_CATEGORIES = [
    {
        "name": "Electronics",
        "slug": "electronics",
        "description": "Audio, gadgets, mobile accessories, and computing equipment.",
        "image_url": "https://images.unsplash.com/photo-1546868871-7041f2a55e12?auto=format&fit=crop&w=600&q=80",
    },
    {
        "name": "Fashion",
        "slug": "fashion",
        "description": "Apparel, handcrafted jewelry, footwear, and accessories.",
        "image_url": "https://images.unsplash.com/photo-1489987707025-afc232f7ea0f?auto=format&fit=crop&w=600&q=80",
    },
    {
        "name": "Home & Living",
        "slug": "home-living",
        "description": "Minimalist decor, handcrafted pottery, furniture, and kitchenware.",
        "image_url": "https://images.unsplash.com/photo-1513694203232-719a280e022f?auto=format&fit=crop&w=600&q=80",
    },
    {
        "name": "Books & Stationery",
        "slug": "books-stationery",
        "description": "Artisan notebooks, prints, fountain pens, and publications.",
        "image_url": "https://images.unsplash.com/photo-1512820790803-83ca734da794?auto=format&fit=crop&w=600&q=80",
    },
    {
        "name": "Art & Collectibles",
        "slug": "art-collectibles",
        "description": "Original paintings, ceramics, sculptures, and vintage items.",
        "image_url": "https://images.unsplash.com/photo-1514432324607-a09d9b4aefdd?auto=format&fit=crop&w=600&q=80",
    },
]


def seed_default_categories() -> None:
    with SessionLocal() as db:
        for cat_data in DEFAULT_CATEGORIES:
            existing = db.query(Category).filter(Category.slug == cat_data["slug"]).first()
            if not existing:
                db.add(Category(**cat_data))
        db.commit()


if __name__ == "__main__":
    upgrade_schema()
    seed_default_categories()
    print("Alembic schema upgrade and default category seeding completed.")
