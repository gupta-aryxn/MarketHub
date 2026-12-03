"""Comprehensive test suite for Parent Product and Product Variant editing in Seller Dashboard."""

from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.seller import (
    SellerContext,
    create_product_variant,
    create_seller_product,
    update_product_variant,
    update_seller_product,
)
from app.db.session import Base
from app.models.product import Category, Product, ProductVariant
from app.models.user import SellerApplication, User
from app.schemas.base import (
    ProductCreate,
    ProductUpdate,
    ProductVariantCreate,
    ProductVariantUpdate,
)


@pytest.fixture(scope="module")
def db_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="module")
def db(db_engine):
    Session = sessionmaker(bind=db_engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture(scope="module")
def setup_seller_data(db):
    seller_user = User(
        email="variant_seller@example.com",
        name="Variant Seller",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(seller_user)
    db.commit()

    application = SellerApplication(
        user_id=seller_user.id,
        shop_name="Variant Store",
        status="APPROVED",
        business_type="INDIVIDUAL",
        city="Bengaluru",
        state="Karnataka",
    )
    cat1 = Category(
        name="Fashion & Apparel",
        description="Clothing and accessories",
        slug="fashion-apparel",
    )
    cat2 = Category(
        name="Home & Kitchen",
        description="Home items",
        slug="home-kitchen",
    )
    db.add_all([application, cat1, cat2])
    db.commit()

    seller_ctx = SellerContext(
        user=seller_user,
        application=application,
    )

    return {
        "seller_user": seller_user,
        "application": application,
        "cat1": cat1,
        "cat2": cat2,
        "seller_ctx": seller_ctx,
    }


def test_variant_editing_and_parent_isolation(db, setup_seller_data):
    seller_ctx = setup_seller_data["seller_ctx"]
    cat1 = setup_seller_data["cat1"]
    cat2 = setup_seller_data["cat2"]

    # 1. Create parent product with 0 stock to allow variant creation
    prod_data = ProductCreate(
        name="Classic Cotton Oxford Shirt",
        description="Premium long-sleeve oxford button-down shirt.",
        price=Decimal("1999.00"),
        cost_price=Decimal("800.00"),
        stock_quantity=0,
        category_id=cat1.id,
        sku="OXFORD-MAIN",
        image_url="https://example.com/shirt.jpg",
    )
    product_resp = create_seller_product(product_data=prod_data, seller=seller_ctx, db=db)
    assert product_resp.id is not None
    assert product_resp.stock_quantity == 0

    product = db.query(Product).filter(Product.id == product_resp.id).first()

    # 2. Add two variants: Variant A (Blue / M) and Variant B (White / L)
    var_a_data = ProductVariantCreate(
        sku="OXFORD-BLU-M",
        title="Oxford Shirt - Blue / M",
        price=Decimal("1999.00"),
        stock_quantity=15,
        attributes={"color": "Blue", "size": "M"},
    )
    var_a = create_product_variant(product_id=product.id, variant_data=var_a_data, seller=seller_ctx, db=db)
    assert var_a.id is not None

    var_b_data = ProductVariantCreate(
        sku="OXFORD-WHT-L",
        title="Oxford Shirt - White / L",
        price=Decimal("2199.00"),
        stock_quantity=20,
        attributes={"color": "White", "size": "L"},
    )
    var_b = create_product_variant(product_id=product.id, variant_data=var_b_data, seller=seller_ctx, db=db)
    assert var_b.id is not None

    # Verify parent stock is synced to sum of active variants (15 + 20 = 35)
    db.refresh(product)
    assert product.stock_quantity == 35

    # 3. Edit Variant A: change SKU, title, price, stock, size, color, is_active
    update_data = ProductVariantUpdate(
        sku="OXFORD-NAVY-M",
        title="Oxford Shirt - Navy Blue / M",
        price=Decimal("1899.00"),
        stock_quantity=25,
        attributes={"color": "Navy Blue", "size": "M", "fit": "Slim"},
        is_active=True,
    )
    updated_var_a = update_product_variant(variant_id=var_a.id, variant_data=update_data, seller=seller_ctx, db=db)
    assert updated_var_a.id == var_a.id
    assert updated_var_a.sku == "OXFORD-NAVY-M"
    assert updated_var_a.title == "Oxford Shirt - Navy Blue / M"
    assert updated_var_a.price == Decimal("1899.00")
    assert updated_var_a.stock_quantity == 25
    assert updated_var_a.attributes["color"] == "Navy Blue"
    assert updated_var_a.attributes["size"] == "M"
    assert updated_var_a.attributes["fit"] == "Slim"

    # Verify parent stock is updated from 35 to 45 (25 + 20)
    db.refresh(product)
    assert product.stock_quantity == 45

    # 4. Verify Sibling Variant B is completely untouched
    sibling_b = db.query(ProductVariant).filter(ProductVariant.id == var_b.id).first()
    assert sibling_b.sku == "OXFORD-WHT-L"
    assert sibling_b.title == "Oxford Shirt - White / L"
    assert sibling_b.price == Decimal("2199.00")
    assert sibling_b.stock_quantity == 20
    assert sibling_b.attributes == {"color": "White", "size": "L"}

    # 5. Verify SKU duplicate validation: cannot change Variant A's SKU to Variant B's SKU
    with pytest.raises(HTTPException) as exc_info:
        update_product_variant(
            variant_id=var_a.id,
            variant_data=ProductVariantUpdate(sku="OXFORD-WHT-L"),
            seller=seller_ctx,
            db=db,
        )
    assert exc_info.value.status_code == 400
    assert "already exists" in exc_info.value.detail

    # 6. Verify updating to same SKU is allowed (idempotent)
    same_sku_update = update_product_variant(
        variant_id=var_a.id,
        variant_data=ProductVariantUpdate(sku="OXFORD-NAVY-M"),
        seller=seller_ctx,
        db=db,
    )
    assert same_sku_update.sku == "OXFORD-NAVY-M"

    # 7. Edit Parent Product: change name, category, description, and base price
    # Ensure this DOES NOT overwrite variant-specific prices or stock
    parent_update = ProductUpdate(
        name="Royal Oxford Button-Down Shirt",
        description="Updated description with cotton luxury weave.",
        price=Decimal("2499.00"),
        category_id=cat2.id,
        stock_quantity=45,  # Matches current synced stock - should not fail
    )
    updated_prod = update_seller_product(product_id=product.id, update_data=parent_update, seller=seller_ctx, db=db)
    assert updated_prod.name == "Royal Oxford Button-Down Shirt"
    assert updated_prod.description == "Updated description with cotton luxury weave."
    assert updated_prod.category_id == cat2.id
    # Under Phase 2 pricing consistency rules, parent Product.price represents the minimum active variant price
    assert updated_prod.price == Decimal("1899.00")

    # Verify variants retain their specific prices and stock
    refreshed_var_a = db.query(ProductVariant).filter(ProductVariant.id == var_a.id).first()
    assert refreshed_var_a.price == Decimal("1899.00")
    assert refreshed_var_a.stock_quantity == 25

    refreshed_var_b = db.query(ProductVariant).filter(ProductVariant.id == var_b.id).first()
    assert refreshed_var_b.price == Decimal("2199.00")
    assert refreshed_var_b.stock_quantity == 20

    # 8. Deactivate Variant B and verify parent stock syncs only active variants
    update_product_variant(
        variant_id=var_b.id,
        variant_data=ProductVariantUpdate(is_active=False),
        seller=seller_ctx,
        db=db,
    )
    db.refresh(product)
    assert product.stock_quantity == 25  # Only var_a (25) is active
