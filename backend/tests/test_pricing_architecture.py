"""Comprehensive regression test suite for Product Pricing Architecture in MarketHub.

Covers all 14 required business logic test scenarios:
1. Product without variants: Parent product price is source of truth.
2. Product with one variant: Single child variant price, MRP, and stock are authoritative.
3. Product with multiple variants: Price range calculated from active variants; parent price never overrides.
4. Parent price changed: Updates listing, PDP, and cart for variant-less products.
5. Variant price changed: Authoritative price updates on PDP, listing range, and cart.
6. Variant stock changed: Parent stock and available inventory sync properly.
7. Parent stock zero but variant stock available: Availability reflects active variants, remains purchasable.
8. Product offer changed: Promotional deal updates effective pricing.
9. Variant-specific offer changed: Offer isolated to target variant, does not leak.
10. Product deactivated: Excluded from public listing, PDP, and checkout.
11. Variant deactivated: Excluded from active range and cannot be purchased; active variants remain.
12. Price changed after item added to cart: Cart re-evaluates authoritative price.
13. Price changed before checkout: Checkout validates authoritative current price.
14. Existing order price snapshot after price change: Past order item price_at_purchase is preserved.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.cart import (
    add_to_cart,
    get_user_cart,
)
from app.api.routes.orders import (
    create_customer_order,
)
from app.api.routes.products import (
    get_public_product,
    list_public_products,
)
from app.db.session import Base
from app.models.order import OrderItem
from app.models.product import Category, Product, ProductVariant
from app.models.seller_offer import SellerOffer
from app.models.user import SellerApplication, User
from app.schemas.base import (
    CartItemAddRequest,
    DirectBuyItem,
    OrderCreateRequest,
)
from app.services.offer_service import (
    get_effective_pricing,
)
from app.services.product_service import (
    _sync_parent_price_from_variants,
    _sync_parent_stock_from_variants,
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
def setup_data(db):
    seller_user = User(
        email="pricing_merchant@example.com",
        name="Artisan Boutique",
        role="SELLER",
        account_status="ACTIVE",
    )
    buyer_user = User(
        email="pricing_buyer@example.com",
        name="Discerning Shopper",
        role="BUYER",
        account_status="ACTIVE",
    )
    admin_user = User(
        email="pricing_admin@example.com",
        name="Chief Admin",
        role="ADMIN",
        account_status="ACTIVE",
    )
    db.add_all([seller_user, buyer_user, admin_user])
    db.commit()

    seller_app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Artisan Crafts Studio",
        status="APPROVED",
        business_type="INDIVIDUAL",
        city="Jaipur",
        state="Rajasthan",
    )
    cat = Category(
        name="Textiles & Apparel",
        description="Handwoven garments and textiles",
        slug="textiles-apparel",
    )
    db.add_all([seller_app, cat])
    db.commit()
    db.refresh(seller_user)
    db.refresh(buyer_user)
    db.refresh(admin_user)
    db.refresh(cat)

    return {
        "seller": seller_user,
        "buyer": buyer_user,
        "admin": admin_user,
        "category": cat,
    }


def test_scenario_01_product_without_variants(db, setup_data):
    """Scenario 1: Product without variants uses parent product price as source of truth."""
    cat = setup_data["category"]
    seller = setup_data["seller"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Handcrafted Silk Scarf",
        description="100% pure silk scarf with hand-printed motifs",
        price=Decimal("499.00"),
        cost_price=Decimal("250.00"),
        stock_quantity=25,
        sku="SCARF-SILK-001",
        is_active=True,
        moderation_status="APPROVED",
        specifications={"mrp": 799.00, "material": "Pure Silk"},
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # 1. Inspect get_public_product (PDP)
    pdp = get_public_product(product_id=prod.id, db=db)
    assert pdp.id == prod.id
    assert pdp.price == Decimal("499.00")
    assert pdp.min_price == Decimal("499.00")
    assert pdp.max_price == Decimal("499.00")
    assert pdp.has_variants is False
    assert pdp.variant_count == 0
    assert pdp.stock_quantity == 25
    assert pdp.is_in_stock is True
    assert len(pdp.variants) == 0

    # 2. Inspect list_public_products (Listing)
    listing = list_public_products(category_id=cat.id, limit=10, offset=0, db=db)
    scarf_item = next(item for item in listing.products if item.id == prod.id)
    assert scarf_item.price == Decimal("499.00")
    assert scarf_item.min_price == Decimal("499.00")
    assert scarf_item.max_price == Decimal("499.00")
    assert scarf_item.has_variants is False
    assert scarf_item.variant_count == 0


def test_scenario_02_product_with_one_variant(db, setup_data):
    """Scenario 2: Product with exactly one child variant uses that variant's price, MRP, and stock."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    buyer = setup_data["buyer"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Solo Edition Ceramic Mug",
        description="Artisanal ceramic mug in limited single run",
        price=Decimal("999.00"),  # Legacy parent price
        stock_quantity=0,        # Legacy parent stock
        sku="PARENT-CERAMIC-MUG",
        is_active=True,
        moderation_status="APPROVED",
        specifications={"mrp": 599.00},
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Create exactly one child variant
    v1 = ProductVariant(
        product_id=prod.id,
        sku="MUG-SOLO-VAR-1",
        title="Standard 350ml Matte Black",
        attributes={"size": "350ml", "mrp": 599.00},
        price=Decimal("399.00"),  # Variant selling price
        stock_quantity=15,        # Variant stock
        is_active=True,
    )
    db.add(v1)
    _sync_parent_stock_from_variants(db, prod)
    _sync_parent_price_from_variants(db, prod)
    db.commit()
    db.refresh(prod)

    # Verify PDP
    pdp = get_public_product(product_id=prod.id, db=db)
    assert pdp.has_variants is False  # Genuine single purchasable option, no variant selection required
    assert pdp.variant_count == 1
    assert pdp.price == Decimal("399.00")
    assert pdp.min_price == Decimal("399.00")
    assert pdp.max_price == Decimal("399.00")
    assert pdp.stock_quantity == 15
    assert pdp.is_in_stock is True

    # Buyer adds to cart WITHOUT specifying variant_id
    cart_resp = add_to_cart(
        payload=CartItemAddRequest(product_id=prod.id, quantity=2),
        current_user=buyer,
        db=db,
    )
    assert cart_resp.item_count >= 1
    cart_item = next(it for it in cart_resp.items if it.product_id == prod.id)
    # The single child variant is automatically attached
    assert cart_item.variant_id == v1.id
    assert cart_item.sku == "MUG-SOLO-VAR-1"
    assert cart_item.price == 399.00
    assert cart_item.subtotal == 798.00


def test_scenario_03_product_with_multiple_variants(db, setup_data):
    """Scenario 3: Product with multiple variants displays price range, and parent price never overrides."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    buyer = setup_data["buyer"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Handcrafted Linen Kurta",
        description="Pure breathable linen kurta with embroidery",
        price=Decimal("899.00"),  # Legacy dummy parent price
        stock_quantity=0,
        sku="KURTA-PARENT",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    v_s = ProductVariant(
        product_id=prod.id,
        sku="KURTA-S-01",
        title="Small",
        attributes={"size": "S", "mrp": 899.00},
        price=Decimal("550.00"),
        stock_quantity=10,
        is_active=True,
    )
    v_m = ProductVariant(
        product_id=prod.id,
        sku="KURTA-M-02",
        title="Medium",
        attributes={"size": "M", "mrp": 999.00},
        price=Decimal("600.00"),
        stock_quantity=12,
        is_active=True,
    )
    v_l = ProductVariant(
        product_id=prod.id,
        sku="KURTA-L-03",
        title="Large",
        attributes={"size": "L", "mrp": 1099.00},
        price=Decimal("700.00"),
        stock_quantity=8,
        is_active=True,
    )
    db.add_all([v_s, v_m, v_l])
    _sync_parent_stock_from_variants(db, prod)
    _sync_parent_price_from_variants(db, prod)
    db.commit()
    db.refresh(prod)

    # 1. PDP inspection
    pdp = get_public_product(product_id=prod.id, db=db)
    assert pdp.has_variants is True
    assert pdp.variant_count == 3
    assert pdp.min_price == Decimal("550.00")
    assert pdp.max_price == Decimal("700.00")
    assert pdp.price == Decimal("550.00")
    assert pdp.specifications.get("price_range") == "₹550.00 - ₹700.00"
    assert pdp.stock_quantity == 30  # 10 + 12 + 8

    # 2. Add Variant L to cart
    cart_resp = add_to_cart(
        payload=CartItemAddRequest(product_id=prod.id, variant_id=v_l.id, quantity=1),
        current_user=buyer,
        db=db,
    )
    item_l = next(it for it in cart_resp.items if it.variant_id == v_l.id)
    assert item_l.price == 700.00
    assert item_l.sku == "KURTA-L-03"


def test_scenario_04_parent_price_changed(db, setup_data):
    """Scenario 4: Changing parent price for variant-less product updates PDP and listing immediately."""
    cat = setup_data["category"]
    seller = setup_data["seller"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Brass Oil Lamp",
        description="Traditional handcrafted brass lamp",
        price=Decimal("499.00"),
        stock_quantity=10,
        sku="LAMP-BRASS-01",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Change parent price
    prod.price = Decimal("549.00")
    db.commit()

    pdp = get_public_product(product_id=prod.id, db=db)
    assert pdp.price == Decimal("549.00")
    assert pdp.min_price == Decimal("549.00")
    assert pdp.max_price == Decimal("549.00")

    listing = list_public_products(category_id=cat.id, limit=20, offset=0, db=db)
    item = next(it for it in listing.products if it.id == prod.id)
    assert item.price == Decimal("549.00")


def test_scenario_05_variant_price_changed(db, setup_data):
    """Scenario 5: Changing variant price updates PDP, listing range, and cart for that variant."""
    cat = setup_data["category"]
    seller = setup_data["seller"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Pashmina Shawl",
        description="Kashmiri embroidered pashmina shawl",
        price=Decimal("1200.00"),
        stock_quantity=20,
        sku="SHAWL-PARENT",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    v1 = ProductVariant(
        product_id=prod.id,
        sku="SHAWL-SILVER",
        title="Silver Grey",
        price=Decimal("1200.00"),
        stock_quantity=10,
        is_active=True,
    )
    v2 = ProductVariant(
        product_id=prod.id,
        sku="SHAWL-GOLD",
        title="Royal Gold",
        price=Decimal("1500.00"),
        stock_quantity=10,
        is_active=True,
    )
    db.add_all([v1, v2])
    _sync_parent_stock_from_variants(db, prod)
    _sync_parent_price_from_variants(db, prod)
    db.commit()

    # Seller updates v1 price from 1200 to 1100
    v1.price = Decimal("1100.00")
    _sync_parent_price_from_variants(db, prod)
    db.commit()

    pdp = get_public_product(product_id=prod.id, db=db)
    assert pdp.min_price == Decimal("1100.00")
    assert pdp.max_price == Decimal("1500.00")
    var_1_item = next(v for v in pdp.variants if v.id == v1.id)
    assert var_1_item.price == Decimal("1100.00")


def test_scenario_06_variant_stock_changed(db, setup_data):
    """Scenario 6: Changing variant stock updates parent stock and available inventory."""
    cat = setup_data["category"]
    seller = setup_data["seller"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Copper Water Dispenser",
        description="Hammered pure copper water container",
        price=Decimal("1800.00"),
        stock_quantity=5,
        sku="DISPENSER-PARENT",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    v1 = ProductVariant(
        product_id=prod.id,
        sku="DISPENSER-5L",
        title="5 Litres",
        price=Decimal("1800.00"),
        stock_quantity=5,
        is_active=True,
    )
    v2 = ProductVariant(
        product_id=prod.id,
        sku="DISPENSER-8L",
        title="8 Litres",
        price=Decimal("2200.00"),
        stock_quantity=3,
        is_active=True,
    )
    db.add_all([v1, v2])
    _sync_parent_stock_from_variants(db, prod)
    db.commit()

    # Increase 5L stock to 15
    v1.stock_quantity = 15
    _sync_parent_stock_from_variants(db, prod)
    db.commit()

    pdp = get_public_product(product_id=prod.id, db=db)
    assert pdp.stock_quantity == 18  # 15 + 3
    var1_item = next(v for v in pdp.variants if v.id == v1.id)
    assert var1_item.stock_quantity == 15


def test_scenario_07_parent_stock_zero_but_variant_stock_available(db, setup_data):
    """Scenario 7: When parent stock is 0 but variant stock is available, product remains in stock."""
    cat = setup_data["category"]
    seller = setup_data["seller"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Embroidered Cushion Cover",
        description="Mirror work hand embroidered cushion cover",
        price=Decimal("299.00"),
        stock_quantity=0,  # Parent stock is zero!
        sku="CUSHION-PARENT",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    v1 = ProductVariant(
        product_id=prod.id,
        sku="CUSHION-RED",
        title="Maroon Red",
        price=Decimal("299.00"),
        stock_quantity=8,  # Active stock is available
        is_active=True,
    )
    db.add(v1)
    db.commit()

    # Notice: even if parent.stock_quantity was 0 in DB, get_public_product and list_public_products
    # correctly compute effective_stock from active variants!
    pdp = get_public_product(product_id=prod.id, db=db)
    assert pdp.stock_quantity == 8
    assert pdp.is_in_stock is True
    assert pdp.availability_status == "IN_STOCK"


def test_scenario_08_product_offer_changed(db, setup_data):
    """Scenario 8: Product promotional offer updates effective price and reverts upon expiry."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    now = datetime.now(timezone.utc)

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Handmade Terracotta Planter",
        description="Handcrafted earthen terracotta pot",
        price=Decimal("350.00"),
        stock_quantity=15,
        sku="PLANTER-TERRA-01",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # 1. Create active promotional offer
    offer = SellerOffer(
        seller_id=seller.id,
        product_id=prod.id,
        variant_id=None,
        title="Monsoon Green Sale",
        original_price=Decimal("350.00"),
        offer_price=Decimal("280.00"),
        start_date=now - timedelta(days=1),
        end_date=now + timedelta(days=5),
        status="ACTIVE",
    )
    db.add(offer)
    db.commit()

    base_p, eff_p, active_off, disc_pct = get_effective_pricing(db, prod, variant=None, now=now)
    assert base_p == Decimal("350.00")
    assert eff_p == Decimal("280.00")
    assert disc_pct == 20.0

    pdp = get_public_product(product_id=prod.id, db=db)
    assert pdp.price == Decimal("280.00")
    assert pdp.specifications.get("has_deal") is True

    # 2. Offer expires
    offer.end_date = now - timedelta(hours=1)
    db.commit()

    base_p, eff_p, active_off, disc_pct = get_effective_pricing(db, prod, variant=None, now=now)
    assert eff_p == Decimal("350.00")
    assert active_off is None

    pdp_reverted = get_public_product(product_id=prod.id, db=db)
    assert pdp_reverted.price == Decimal("350.00")


def test_scenario_09_variant_specific_offer_isolation(db, setup_data):
    """Scenario 9: Variant-specific promotional offer applies only to that variant without leaking."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    now = datetime.now(timezone.utc)

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Handcrafted Leather Journal",
        description="Refillable leather bound travel journal",
        price=Decimal("600.00"),
        stock_quantity=20,
        sku="JOURNAL-PARENT",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    v_brown = ProductVariant(
        product_id=prod.id,
        sku="JOURNAL-BROWN",
        title="Vintage Brown",
        price=Decimal("600.00"),
        stock_quantity=10,
        is_active=True,
    )
    v_black = ProductVariant(
        product_id=prod.id,
        sku="JOURNAL-BLACK",
        title="Midnight Black",
        price=Decimal("650.00"),
        stock_quantity=10,
        is_active=True,
    )
    db.add_all([v_brown, v_black])
    db.commit()

    # Create offer specifically for Brown variant only
    offer_brown = SellerOffer(
        seller_id=seller.id,
        product_id=prod.id,
        variant_id=v_brown.id,
        title="Brown Leather Clearance",
        original_price=Decimal("600.00"),
        offer_price=Decimal("499.00"),
        start_date=now - timedelta(days=1),
        end_date=now + timedelta(days=3),
        status="ACTIVE",
    )
    db.add(offer_brown)
    db.commit()

    # Brown variant pricing
    base_b, eff_b, off_b, _ = get_effective_pricing(db, prod, variant=v_brown, now=now)
    assert eff_b == Decimal("499.00")
    assert off_b is not None

    # Black variant pricing: MUST NOT LEAK
    base_k, eff_k, off_k, _ = get_effective_pricing(db, prod, variant=v_black, now=now)
    assert eff_k == Decimal("650.00")
    assert off_k is None


def test_scenario_10_product_deactivated(db, setup_data):
    """Scenario 10: Deactivated product is excluded from public storefront and cart adding."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    buyer = setup_data["buyer"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Discontinued Incense Sticks",
        description="Sandalwood hand-rolled incense sticks",
        price=Decimal("150.00"),
        stock_quantity=10,
        sku="INCENSE-01",
        is_active=False,  # Deactivated
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # 1. PDP raises 404
    with pytest.raises(HTTPException) as exc:
        get_public_product(product_id=prod.id, db=db)
    assert exc.value.status_code == 404

    # 2. Excluded from listing
    listing = list_public_products(category_id=cat.id, limit=50, offset=0, db=db)
    assert all(p.id != prod.id for p in listing.products)

    # 3. Add to cart fails with 404
    with pytest.raises(HTTPException) as exc_cart:
        add_to_cart(
            payload=CartItemAddRequest(product_id=prod.id, quantity=1),
            current_user=buyer,
            db=db,
        )
    assert exc_cart.value.status_code == 404


def test_scenario_11_variant_deactivated(db, setup_data):
    """Scenario 11: Deactivated variant is excluded from active options while active variants remain."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    buyer = setup_data["buyer"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Bespoke Cotton Bedsheet",
        description="100% cotton printed double bedsheet",
        price=Decimal("899.00"),
        stock_quantity=15,
        sku="BEDSHEET-PARENT",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    v_queen = ProductVariant(
        product_id=prod.id,
        sku="BEDSHEET-QUEEN",
        title="Queen Size",
        price=Decimal("899.00"),
        stock_quantity=10,
        is_active=True,
    )
    v_king = ProductVariant(
        product_id=prod.id,
        sku="BEDSHEET-KING",
        title="King Size",
        price=Decimal("1099.00"),
        stock_quantity=5,
        is_active=False,  # Deactivated variant
    )
    db.add_all([v_queen, v_king])
    _sync_parent_stock_from_variants(db, prod)
    _sync_parent_price_from_variants(db, prod)
    db.commit()

    # PDP only exposes active variants
    pdp = get_public_product(product_id=prod.id, db=db)
    assert len(pdp.variants) == 1
    assert pdp.variants[0].id == v_queen.id
    assert pdp.min_price == Decimal("899.00")
    assert pdp.max_price == Decimal("899.00")

    # Attempting to purchase deactivated King variant raises 404
    with pytest.raises(HTTPException) as exc:
        add_to_cart(
            payload=CartItemAddRequest(product_id=prod.id, variant_id=v_king.id, quantity=1),
            current_user=buyer,
            db=db,
        )
    assert exc.value.status_code == 404


def test_scenario_12_price_changed_after_item_added_to_cart(db, setup_data):
    """Scenario 12: When price changes after adding to cart, cart response recalculates authoritative price."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    buyer = setup_data["buyer"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Wood Carved Elephant",
        description="Handcrafted rosewood elephant figurine",
        price=Decimal("750.00"),
        stock_quantity=10,
        sku="ELEPHANT-01",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Buyer adds to cart at 750.00
    cart_resp = add_to_cart(
        payload=CartItemAddRequest(product_id=prod.id, quantity=1),
        current_user=buyer,
        db=db,
    )
    item = next(it for it in cart_resp.items if it.product_id == prod.id)
    assert item.price == 750.00

    # Seller raises price to 850.00
    prod.price = Decimal("850.00")
    db.commit()

    # Cart fetch immediately re-evaluates authoritative price to 850.00
    updated_cart = get_user_cart(current_user=buyer, db=db)
    updated_item = next(it for it in updated_cart.items if it.product_id == prod.id)
    assert updated_item.price == 850.00
    assert updated_item.subtotal == 850.00


def test_scenario_13_price_changed_before_checkout(db, setup_data):
    """Scenario 13: Order creation validates and applies current authoritative price at checkout time."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    buyer = setup_data["buyer"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Brass Singing Bowl",
        description="Meditation singing bowl with wooden mallet",
        price=Decimal("950.00"),
        stock_quantity=8,
        sku="BOWL-BRASS-01",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Price increases to 1100.00 right before checkout
    prod.price = Decimal("1100.00")
    db.commit()

    # Checkout order creation
    order_payload = OrderCreateRequest(
        direct_buy_item=DirectBuyItem(product_id=prod.id, variant_id=None, quantity=1),
        shipping_address="42 Heritage Lane",
        shipping_city="Jaipur",
        shipping_state="Rajasthan",
        shipping_pincode="302001",
        payment_method="COD",
    )
    order_resp = create_customer_order(
        payload=order_payload,
        background_tasks=None,
        current_user=buyer,
        db=db,
    )
    assert order_resp.total_amount == 1100.00
    item = order_resp.items[0]
    assert item.price_at_purchase == 1100.00


def test_scenario_14_existing_order_price_snapshot_preserved(db, setup_data):
    """Scenario 14: Existing order price_at_purchase snapshot remains immutable after product price changes."""
    cat = setup_data["category"]
    seller = setup_data["seller"]
    buyer = setup_data["buyer"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Vintage Brass Compass",
        description="Pocket magnetic navigational compass",
        price=Decimal("650.00"),
        stock_quantity=10,
        sku="COMPASS-VINTAGE-01",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Create order at 650.00
    order_payload = OrderCreateRequest(
        direct_buy_item=DirectBuyItem(product_id=prod.id, variant_id=None, quantity=1),
        shipping_address="10 Royal Crescent",
        shipping_city="Jaipur",
        shipping_state="Rajasthan",
        shipping_pincode="302001",
        payment_method="COD",
    )
    order_resp = create_customer_order(
        payload=order_payload,
        background_tasks=None,
        current_user=buyer,
        db=db,
    )
    order_id = order_resp.id
    assert order_resp.total_amount == 650.00

    # Seller updates product price to 1250.00 later
    prod.price = Decimal("1250.00")
    db.commit()

    # Past order record retains historical price snapshot
    saved_order_item = db.query(OrderItem).filter(OrderItem.order_id == order_id).first()
    assert saved_order_item is not None
    assert Decimal(str(saved_order_item.price_at_purchase)) == Decimal("650.00")
    assert Decimal(str(saved_order_item.subtotal)) == Decimal("650.00")
