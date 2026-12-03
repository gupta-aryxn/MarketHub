from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.products import get_public_product
from app.api.routes.seller import (
    create_product_variant,
    create_seller_product,
    get_seller_product,
    list_seller_product_variants,
    update_product_variant,
    update_seller_product,
)
from app.core.dependencies import SellerContext
from app.db.session import Base
from app.models.product import Category, Product, ProductVariant
from app.models.user import SellerApplication, User
from app.schemas.base import ProductCreate, ProductUpdate, ProductVariantCreate, ProductVariantUpdate


@pytest.fixture
def var_img_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()

@pytest.fixture
def var_img_setup(var_img_db):
    seller1 = User(name="Artisan One", email="artisan1@example.com", role="SELLER", account_status="ACTIVE")
    seller2 = User(name="Artisan Two", email="artisan2@example.com", role="SELLER", account_status="ACTIVE")
    var_img_db.add_all([seller1, seller2])
    var_img_db.commit()

    cat = Category(name="Apparel", slug="apparel")
    var_img_db.add(cat)
    var_img_db.commit()

    # Product with parent images
    prod = Product(
        name="Handcrafted Silk Shirt",
        description="Finest pure silk shirt",
        price=Decimal("2999.00"),
        stock_quantity=0,
        image_url="/uploads/products/parent_main.jpg",
        images=["/uploads/products/parent_main.jpg", "/uploads/products/parent_angle2.jpg"],
        seller_id=seller1.id,
        category_id=cat.id,
        is_active=True,
    )
    var_img_db.add(prod)
    var_img_db.commit()

    app1 = SellerApplication(user_id=seller1.id, shop_name="Artisan Studio", status="APPROVED")
    app2 = SellerApplication(user_id=seller2.id, shop_name="Rival Studio", status="APPROVED")
    var_img_db.add_all([app1, app2])
    var_img_db.commit()

    ctx1 = SellerContext(user=seller1, application=app1)
    ctx2 = SellerContext(user=seller2, application=app2)

    return {
        "seller1": seller1,
        "seller2": seller2,
        "ctx1": ctx1,
        "ctx2": ctx2,
        "prod": prod,
        "cat": cat,
    }

def test_variant_images_create_and_retrieve(var_img_db, var_img_setup):
    prod = var_img_setup["prod"]
    ctx1 = var_img_setup["ctx1"]

    # 1. Create variant with multiple images
    v1 = create_product_variant(
        product_id=prod.id,
        variant_data=ProductVariantCreate(
            sku="SILK-NAVY-M",
            title="Navy Blue - Medium",
            price=Decimal("3299.00"),
            stock_quantity=15,
            attributes={"color": "Navy", "size": "M"},
            images=[
                "/uploads/products/variant_navy_front.jpg",
                "/uploads/products/variant_navy_back.jpg",
                "/uploads/products/variant_navy_detail.jpg",
            ],
        ),
        seller=ctx1,
        db=var_img_db,
    )
    assert v1.id is not None
    assert len(v1.images) == 3
    assert v1.images[0] == "/uploads/products/variant_navy_front.jpg"

    # 2. List variants through seller API
    seller_variants = list_seller_product_variants(prod.id, seller=ctx1, db=var_img_db)
    assert len(seller_variants) == 1
    assert seller_variants[0].images == [
        "/uploads/products/variant_navy_front.jpg",
        "/uploads/products/variant_navy_back.jpg",
        "/uploads/products/variant_navy_detail.jpg",
    ]

def test_variant_images_update_reorder_and_delete(var_img_db, var_img_setup):
    prod = var_img_setup["prod"]
    ctx1 = var_img_setup["ctx1"]

    v = create_product_variant(
        product_id=prod.id,
        variant_data=ProductVariantCreate(
            sku="SILK-OLIVE-L",
            title="Olive Green - Large",
            price=Decimal("3499.00"),
            stock_quantity=10,
            images=["/uploads/products/olive_1.jpg", "/uploads/products/olive_2.jpg"],
        ),
        seller=ctx1,
        db=var_img_db,
    )

    # Reorder images (swap 2 and 1) and add a 3rd image
    updated = update_product_variant(
        variant_id=v.id,
        variant_data=ProductVariantUpdate(
            images=["/uploads/products/olive_2.jpg", "/uploads/products/olive_1.jpg", "/uploads/products/olive_3.jpg"]
        ),
        seller=ctx1,
        db=var_img_db,
    )
    assert len(updated.images) == 3
    assert updated.images[0] == "/uploads/products/olive_2.jpg"
    assert updated.images[1] == "/uploads/products/olive_1.jpg"
    assert updated.images[2] == "/uploads/products/olive_3.jpg"

    # Remove images down to single image
    updated2 = update_product_variant(
        variant_id=v.id,
        variant_data=ProductVariantUpdate(
            images=["/uploads/products/olive_2.jpg"]
        ),
        seller=ctx1,
        db=var_img_db,
    )
    assert len(updated2.images) == 1
    assert updated2.images[0] == "/uploads/products/olive_2.jpg"

def test_pdp_variant_images_and_fallback(var_img_db, var_img_setup):
    prod = var_img_setup["prod"]
    ctx1 = var_img_setup["ctx1"]

    # Create variant 1 with images
    v1 = create_product_variant(
        product_id=prod.id,
        variant_data=ProductVariantCreate(
            sku="SILK-RUBY-S",
            title="Ruby Red - Small",
            price=Decimal("3199.00"),
            stock_quantity=5,
            images=["/uploads/products/ruby_front.jpg", "/uploads/products/ruby_back.jpg"],
        ),
        seller=ctx1,
        db=var_img_db,
    )

    # Create variant 2 with NO images (should fall back to parent images on frontend)
    v2 = create_product_variant(
        product_id=prod.id,
        variant_data=ProductVariantCreate(
            sku="SILK-BLACK-S",
            title="Classic Black - Small",
            price=Decimal("3199.00"),
            stock_quantity=5,
            images=None,
        ),
        seller=ctx1,
        db=var_img_db,
    )

    # Fetch PDP response
    pdp_resp = get_public_product(prod.id, db=var_img_db)
    assert pdp_resp.has_variants is True
    assert len(pdp_resp.variants) == 2

    # Check v1 has its images
    resp_v1 = next(v for v in pdp_resp.variants if v.id == v1.id)
    assert resp_v1.images == ["/uploads/products/ruby_front.jpg", "/uploads/products/ruby_back.jpg"]

    # Check v2 has empty images (allowing PDP fallback to parent product images)
    resp_v2 = next(v for v in pdp_resp.variants if v.id == v2.id)
    assert resp_v2.images == []

    # Parent product images remain untouched
    assert pdp_resp.images == ["/uploads/products/parent_main.jpg", "/uploads/products/parent_angle2.jpg"]

def test_seller_ownership_authorization(var_img_db, var_img_setup):
    prod = var_img_setup["prod"]
    ctx1 = var_img_setup["ctx1"]
    ctx2 = var_img_setup["ctx2"]

    v = create_product_variant(
        product_id=prod.id,
        variant_data=ProductVariantCreate(
            sku="SILK-EXCLUSIVE-XL",
            title="Exclusive Edition",
            price=Decimal("4999.00"),
            stock_quantity=3,
            images=["/uploads/products/exclusive.jpg"],
        ),
        seller=ctx1,
        db=var_img_db,
    )

    # Rival seller 2 attempts to edit seller 1's variant images -> 403 Forbidden
    with pytest.raises(HTTPException) as exc_info:
        update_product_variant(
            variant_id=v.id,
            variant_data=ProductVariantUpdate(images=["/uploads/products/hacked.jpg"]),
            seller=ctx2,
            db=var_img_db,
        )
    assert exc_info.value.status_code == 403
    assert "Not authorized" in exc_info.value.detail

def test_mixed_upload_and_url_images(var_img_db, var_img_setup):
    prod = var_img_setup["prod"]
    ctx1 = var_img_setup["ctx1"]

    # 1. Create variant with mixed images: relative upload path + external HTTPS image URL
    v_mixed = create_product_variant(
        product_id=prod.id,
        variant_data=ProductVariantCreate(
            sku="SILK-MIXED-L",
            title="Mixed Images Edition",
            price=Decimal("3599.00"),
            stock_quantity=8,
            images=[
                "/uploads/products/local_shot.jpg",
                "https://images.unsplash.com/photo-1598033129183-c4f50c736f10",
                "https://cdn.example.com/products/view3.png",
            ],
        ),
        seller=ctx1,
        db=var_img_db,
    )
    assert len(v_mixed.images) == 3
    assert v_mixed.images[0] == "/uploads/products/local_shot.jpg"
    assert v_mixed.images[1] == "https://images.unsplash.com/photo-1598033129183-c4f50c736f10"

    # 2. Reject arbitrary or dangerous URLs (e.g. javascript:, ftp://, or script tags)
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ProductVariantCreate(
            sku="INVALID-URL",
            title="Bad URL Variant",
            price=Decimal("100.00"),
            images=["javascript:alert(1)"],
        )

    with pytest.raises(ValidationError):
        ProductVariantCreate(
            sku="BAD-PROTO",
            title="FTP Variant",
            price=Decimal("100.00"),
            images=["ftp://files.example.com/pic.jpg"],
        )

def test_variant_images_strict_persistence_and_reread(var_img_db, var_img_setup):
    """Verify that updating variant images commits to DB and is cleanly returned on fresh read."""
    prod = var_img_setup["prod"]
    ctx1 = var_img_setup["ctx1"]

    # 1. Create variant with initial image
    v = create_product_variant(
        product_id=prod.id,
        variant_data=ProductVariantCreate(
            sku="PERSIST-SKU-1",
            title="Persistence Test Variant",
            price=Decimal("1999.00"),
            stock_quantity=5,
            images=["/uploads/products/init.jpg"],
        ),
        seller=ctx1,
        db=var_img_db,
    )
    assert v.images == ["/uploads/products/init.jpg"]

    # 2. Update with multiple mixed URLs (local upload + external HTTPS URL)
    new_images = [
        "https://images.unsplash.com/photo-1521572267360-ee0c2909d518",
        "/uploads/products/saved_local.png",
        "https://cdn.example.com/catalog/sample3.webp",
    ]
    updated = update_product_variant(
        variant_id=v.id,
        variant_data=ProductVariantUpdate(images=new_images),
        seller=ctx1,
        db=var_img_db,
    )
    assert updated.images == new_images

    # 3. Evict cache / expire session and query directly from DB via fresh ORM query
    var_img_db.expire_all()
    db_var = var_img_db.query(ProductVariant).filter(ProductVariant.id == v.id).first()
    assert db_var is not None
    assert isinstance(db_var.attributes, dict)
    assert db_var.attributes.get("images") == new_images
    assert db_var.attributes.get("image_url") == new_images[0]

    # 4. Fetch list via seller API
    seller_vars = list_seller_product_variants(prod.id, seller=ctx1, db=var_img_db)
    target_var = next(sv for sv in seller_vars if sv.id == v.id)
    assert target_var.images == new_images

    # 5. Fetch PDP public product and verify variant images are returned
    pdp_resp = get_public_product(prod.id, db=var_img_db)
    pdp_var = next(pv for pv in pdp_resp.variants if pv.id == v.id)
    assert pdp_var.images == new_images


def test_parent_product_multiple_images_create_update_and_reread(var_img_db, var_img_setup):
    """Test parent product multiple images creation, updating, reordering, removal, and re-reading."""
    cat = var_img_setup["cat"]
    ctx1 = var_img_setup["ctx1"]
    ctx2 = var_img_setup["ctx2"]

    # 1. Create product with multiple images
    create_payload = ProductCreate(
        name="Handcrafted Ceramic Bowl",
        description="Artisan glazed bowl",
        price=Decimal("1499.00"),
        category_id=cat.id,
        sku="BOWL-001",
        images=[
            "/uploads/products/bowl_front.jpg",
            "https://images.unsplash.com/photo-1578749556568-bc2c40e68b61",
            "/uploads/products/bowl_angle.jpg",
        ],
    )
    new_prod = create_seller_product(product_data=create_payload, seller=ctx1, db=var_img_db)
    assert new_prod.id is not None
    assert new_prod.image_url == "/uploads/products/bowl_front.jpg"
    assert len(new_prod.images) == 3
    assert new_prod.images[0] == "/uploads/products/bowl_front.jpg"
    assert new_prod.images[1] == "https://images.unsplash.com/photo-1578749556568-bc2c40e68b61"

    # 2. Re-read directly from seller endpoint
    fetched = get_seller_product(product_id=new_prod.id, seller=ctx1, db=var_img_db)
    assert fetched.image_url == "/uploads/products/bowl_front.jpg"
    assert fetched.images == new_prod.images

    # 3. Update images (reorder + add + remove)
    reordered_images = [
        "https://images.unsplash.com/photo-1578749556568-bc2c40e68b61",
        "/uploads/products/bowl_front.jpg",
        "https://cdn.example.com/products/bowl_lifestyle.jpg",
    ]
    updated = update_seller_product(
        product_id=new_prod.id,
        update_data=ProductUpdate(images=reordered_images),
        seller=ctx1,
        db=var_img_db,
    )
    # Primary image is automatically synced to first image
    assert updated.image_url == reordered_images[0]
    assert updated.images == reordered_images

    # 4. Check DB persistence directly after clearing session
    var_img_db.expire_all()
    db_p = var_img_db.query(Product).filter(Product.id == new_prod.id).first()
    assert db_p is not None
    assert db_p.image_url == reordered_images[0]
    assert db_p.images == reordered_images

    # 5. PDP shows complete parent gallery for products without variants
    pdp_resp = get_public_product(new_prod.id, db=var_img_db)
    assert pdp_resp.has_variants is False
    assert pdp_resp.image_url == reordered_images[0]
    assert pdp_resp.images == reordered_images

    # 6. Unauthorized seller cannot update product images -> 404/403
    with pytest.raises(HTTPException) as exc_info:
        update_seller_product(
            product_id=new_prod.id,
            update_data=ProductUpdate(images=["/uploads/products/hacked.jpg"]),
            seller=ctx2,
            db=var_img_db,
        )
    assert exc_info.value.status_code == 404

    # 7. Validation: maximum 10 images limit enforced
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ProductCreate(
            name="Too Many Images Bowl",
            price=Decimal("1000.00"),
            category_id=cat.id,
            images=[f"/uploads/products/pic_{i}.jpg" for i in range(11)],
        )


def test_parent_and_variant_images_independence(var_img_db, var_img_setup):
    """Ensure parent product images and variant images do not overwrite or cross-pollinate."""
    prod = var_img_setup["prod"]
    ctx1 = var_img_setup["ctx1"]

    parent_original_imgs = [
        "/uploads/products/parent_angle1.jpg",
        "/uploads/products/parent_angle2.jpg",
    ]
    # Update parent images
    update_seller_product(
        product_id=prod.id,
        update_data=ProductUpdate(images=parent_original_imgs),
        seller=ctx1,
        db=var_img_db,
    )

    # Create variant with its own images
    v = create_product_variant(
        product_id=prod.id,
        variant_data=ProductVariantCreate(
            sku="INDEP-VAR-1",
            title="Independent Variant",
            price=Decimal("2999.00"),
            stock_quantity=10,
            images=["/uploads/products/var_angle1.jpg", "/uploads/products/var_angle2.jpg"],
        ),
        seller=ctx1,
        db=var_img_db,
    )

    # Check PDP: parent product has its images, variant has its own
    pdp_resp = get_public_product(prod.id, db=var_img_db)
    assert pdp_resp.images == parent_original_imgs
    var_resp = next(x for x in pdp_resp.variants if x.id == v.id)
    assert var_resp.images == ["/uploads/products/var_angle1.jpg", "/uploads/products/var_angle2.jpg"]

    # Updating parent product unrelated field (e.g. description) preserves images
    update_seller_product(
        product_id=prod.id,
        update_data=ProductUpdate(description="Updated description with preserved images"),
        seller=ctx1,
        db=var_img_db,
    )
    pdp_resp2 = get_public_product(prod.id, db=var_img_db)
    assert pdp_resp2.images == parent_original_imgs


