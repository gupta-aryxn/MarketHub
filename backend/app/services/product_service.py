"""Product, variant, and catalog domain business logic."""

import os
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.models.product import Product, ProductVariant
from app.core.config import PRODUCT_UPLOAD_DIR

try:
    from app.search.product_visibility import effective_product_stock
except ImportError:
    from app.search.product_visibility import effective_product_stock

MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_TYPES = {
    b"\xff\xd8\xff": ("image/jpeg", "jpg"),
    b"\x89PNG\r\n\x1a\n": ("image/png", "png"),
    b"GIF87a": ("image/gif", "gif"),
    b"GIF89a": ("image/gif", "gif"),
}


def detect_image_type(data: bytes) -> str | None:
    """Detect image file format by inspecting file signatures (magic bytes)."""
    for sig, (_, ext) in ALLOWED_IMAGE_TYPES.items():
        if data.startswith(sig):
            return ext
    # WebP signature: RIFF????WEBP
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return "webp"
    return None


def cleanup_orphaned_product_image(db: Session, image_url: str | None, exclude_product_id: int | None = None) -> None:
    """Safely unlink and remove an unreferenced local uploaded product image file."""
    if not image_url or not isinstance(image_url, str):
        return
    if not image_url.startswith("/uploads/products/"):
        return

    filename = os.path.basename(image_url)
    if not filename or filename in (".", "..") or "/" in filename or "\\" in filename:
        return

    query = db.query(Product).filter(Product.image_url == image_url)
    if exclude_product_id is not None:
        query = query.filter(Product.id != exclude_product_id)
    if query.first():
        return

    dest_path = os.path.abspath(os.path.join(PRODUCT_UPLOAD_DIR, filename))
    if dest_path.startswith(os.path.abspath(PRODUCT_UPLOAD_DIR)) and os.path.isfile(dest_path):
        try:
            os.remove(dest_path)
        except OSError:
            pass


def _sync_parent_stock_from_variants(db: Session, product: Product) -> int | None:
    """Keep the parent stock as the sum of active variants when variants exist."""
    db.flush()
    variant_count = (
        db.query(func.count(ProductVariant.id))
        .filter(ProductVariant.product_id == product.id)
        .scalar()
    )
    if not variant_count:
        return None
    active_stock = (
        db.query(func.coalesce(func.sum(ProductVariant.stock_quantity), 0))
        .filter(
            ProductVariant.product_id == product.id,
            ProductVariant.is_active.is_(True),
        )
        .scalar()
    )
    product.stock_quantity = int(active_stock or 0)
    return product.stock_quantity


def _sync_parent_price_from_variants(db: Session, product: Product):
    """Keep parent Product.price as the minimum active variant price when variants exist."""
    db.flush()
    variant_count = (
        db.query(func.count(ProductVariant.id))
        .filter(ProductVariant.product_id == product.id)
        .scalar()
    )
    if not variant_count:
        return None
    min_variant_price = (
        db.query(func.min(ProductVariant.price))
        .filter(
            ProductVariant.product_id == product.id,
            ProductVariant.is_active.is_(True),
            ProductVariant.price > 0,
        )
        .scalar()
    )
    if min_variant_price is not None:
        product.price = min_variant_price
        return product.price
    return None
