"""Isolated E2E backend launcher for Playwright browser tests.

Creates a fresh temporary SQLite database, seeds minimal fixture records
(category, approved seller, product, and admin user), and serves FastAPI
on 127.0.0.1:8001 without touching development or production databases.
"""

import os
import sys
from decimal import Decimal
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = ROOT_DIR / "backend"
E2E_DB_PATH = BACKEND_DIR / "e2e_playwright_test.db"

for suffix in ("", "-wal", "-shm"):
    candidate = Path(f"{E2E_DB_PATH}{suffix}")
    if candidate.exists():
        candidate.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{E2E_DB_PATH.as_posix()}"
os.environ["TESTING"] = "true"
os.environ["RATELIMIT_ENABLED"] = "false"
os.environ["ENABLE_EMBEDDED_SEARCH_WORKER"] = "false"
os.environ["ENABLE_EMBEDDED_RANKING_WORKER"] = "false"
os.environ["ENABLE_MEILISEARCH_AUTO_INIT"] = "false"
os.environ["MEILI_HOST"] = "http://127.0.0.1:17700"
os.environ["JWT_SECRET_KEY"] = "e2e-playwright-secret-key-32-chars-minimum"
os.environ["SECRET_KEY"] = "e2e-playwright-secret-key-32-chars-minimum"

sys.path.insert(0, str(BACKEND_DIR))

import uvicorn  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import Base, SessionLocal, engine  # noqa: E402
from app.models import Category, Product, SellerApplication, User  # noqa: E402


def seed_e2e_data() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        cat = Category(name="Electronics", slug="electronics", description="E2E Electronics")
        admin = User(
            name="E2E Admin",
            email="e2e-admin@example.com",
            hashed_password=hash_password("AdminPass123!"),
            role="ADMIN",
        )
        seller = User(
            name="E2E Seller",
            email="e2e-seller@example.com",
            hashed_password=hash_password("SellerPass123!"),
            role="SELLER",
        )
        db.add_all([cat, admin, seller])
        db.flush()

        seller_app = SellerApplication(
            user_id=seller.id,
            shop_name="E2E Audio Boutique",
            status="APPROVED",
        )
        product = Product(
            seller_id=seller.id,
            category_id=cat.id,
            name="E2E Studio Headphones",
            description="High-fidelity wireless studio headphones for E2E verification.",
            price=Decimal("2499.00"),
            stock_quantity=25,
            is_active=True,
            is_cod_eligible=True,
            is_returnable=True,
            return_window_days=14,
            moderation_status="APPROVED",
            sku="E2E-HD-001",
        )
        db.add_all([seller_app, product])
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    seed_e2e_data()
    from app.main import app

    uvicorn.run(app, host="127.0.0.1", port=8001, log_level="warning")
