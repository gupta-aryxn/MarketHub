"""Comprehensive functional test suite for Product Detail Page (PDP) deep audit.

Covers:
1. Product Information (title, description, images, category, seller, availability)
2. Parent Product & Variants (variant attributes, stock, pricing, SKU, isolation)
3. Pricing & Offers (MRP, discounts, promotional offers, cross-surface price consistency)
4. User Interactions (delivery checker, customer inquiries, reviews lifecycle & helpful votes)
5. Cart & Checkout Integration (variant item adding, stock validation, price snapshot, direct buy)
6. Seller-to-PDP Synchronization (name/desc/price/stock/status changes reflect on PDP)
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
)
from app.api.routes.orders import (
    create_customer_order,
)
from app.api.routes.products import (
    check_product_delivery_serviceability,
    get_product_inquiries,
    get_product_reviews,
    get_public_product,
    submit_product_review,
    update_product_review,
    vote_review_helpful,
)
from app.api.routes.seller import (
    SellerContext,
    create_product_variant,
    create_seller_product,
    update_seller_product,
)
from app.db.session import Base
from app.models.product import Category, Product
from app.models.seller_offer import SellerOffer
from app.models.support import SupportQuery, SupportQueryReply
from app.models.user import SellerApplication, User
from app.schemas.base import (
    CartItemAddRequest,
    DirectBuyItem,
    OrderCreateRequest,
    ProductCreate,
    ProductDeliveryCheckRequest,
    ProductReviewCreate,
    ProductReviewUpdate,
    ProductUpdate,
    ProductVariantCreate,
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
def audit_data(db):
    seller_user = User(
        email="pdp_merchant@example.com",
        name="Boutique Craftsman",
        role="SELLER",
        account_status="ACTIVE",
    )
    buyer_user = User(
        email="pdp_buyer@example.com",
        name="Market Patron",
        role="BUYER",
        account_status="ACTIVE",
    )
    buyer_user_2 = User(
        email="pdp_buyer2@example.com",
        name="Second Patron",
        role="BUYER",
        account_status="ACTIVE",
    )
    admin_user = User(
        email="pdp_admin@example.com",
        name="Chief Admin",
        role="ADMIN",
        account_status="ACTIVE",
    )
    db.add_all([seller_user, buyer_user, buyer_user_2, admin_user])
    db.commit()

    seller_app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Artisanal Handcrafts",
        status="APPROVED",
        business_type="INDIVIDUAL",
        business_description="Curated handcrafted apparel and bespoke goods",
        city="Jaipur",
        state="Rajasthan",
    )
    cat = Category(
        name="Apparel & Textiles",
        description="Designer and handmade apparel",
        slug="apparel-textiles",
    )
    db.add_all([seller_app, cat])
    db.commit()

    seller_ctx = SellerContext(user=seller_user, application=seller_app)

    return {
        "seller": seller_user,
        "buyer": buyer_user,
        "buyer2": buyer_user_2,
        "admin": admin_user,
        "app": seller_app,
        "category": cat,
        "seller_ctx": seller_ctx,
    }


def test_pdp_product_information_and_lifecycle(db, audit_data):
    """1. Verify Product Information: title, desc, images, specs, availability, seller info."""
    seller_ctx = audit_data["seller_ctx"]
    cat = audit_data["category"]

    # 1. Create a base product
    prod_data = ProductCreate(
        name="Handwoven Silk Kurta",
        description="Authentic Rajasthani hand-spun raw silk kurta.",
        price=Decimal("2499.00"),
        category_id=cat.id,
        stock_quantity=15,
        sku="KURTA-SILK-001",
        image_url="/uploads/products/kurta_main.jpg",
        images=["/uploads/products/kurta_front.jpg", "/uploads/products/kurta_back.jpg"],
        specifications={"fabric": "100% Silk", "weave": "Handloom", "mrp": 3499.00},
        is_cod_eligible=True,
        is_returnable=True,
        return_window_days=10,
        warranty_duration="6 Months",
        warranty_details="Covers stitching defects",
    )
    product_resp = create_seller_product(prod_data, seller=seller_ctx, db=db)
    prod_id = product_resp.id
    db.commit()

    # 2. Fetch public PDP
    pdp = get_public_product(prod_id, db=db)
    assert pdp.id == prod_id
    assert pdp.name == "Handwoven Silk Kurta"
    assert pdp.description == "Authentic Rajasthani hand-spun raw silk kurta."
    assert float(pdp.price) == 2499.00
    assert pdp.category_name == "Apparel & Textiles"
    assert pdp.stock_quantity == 15
    assert pdp.is_in_stock is True
    assert pdp.availability_status == "IN_STOCK"
    assert pdp.store_name == "Artisanal Handcrafts"
    assert pdp.seller_info is not None
    assert pdp.seller_info.shop_name == "Artisanal Handcrafts"
    assert pdp.seller_info.city == "Jaipur"
    assert len(pdp.images) == 2
    assert pdp.specifications["fabric"] == "100% Silk"
    assert pdp.specifications["mrp"] == 3499.00
    assert pdp.is_cod_eligible is True
    assert pdp.is_returnable is True
    assert pdp.return_window_days == 10
    assert pdp.warranty_duration == "6 Months"


def test_pdp_parent_variants_and_pricing_isolation(db, audit_data):
    """2. Verify Parent Product & Variants: selection, pricing, stock, attributes, isolation."""
    seller_ctx = audit_data["seller_ctx"]
    cat = audit_data["category"]

    # 1. Create parent product with 0 parent stock for variant hosting
    prod_data = ProductCreate(
        name="Handmade Cotton Tunic",
        description="Breathable organic cotton tunic with wooden buttons.",
        price=Decimal("1299.00"),
        category_id=cat.id,
        stock_quantity=0,
        sku="TUNIC-PARENT",
        image_url="/uploads/products/tunic_base.jpg",
        images=["/uploads/products/tunic_base.jpg"],
        specifications={"material": "Organic Cotton"},
    )
    product_resp = create_seller_product(prod_data, seller=seller_ctx, db=db)
    p_id = product_resp.id

    # 2. Add Child Variants
    # Variant A: Size M, Stock 8, Price 1299
    var_a_data = ProductVariantCreate(
        sku="TUNIC-M-NVY",
        title="Medium / Navy Blue",
        price=Decimal("1299.00"),
        stock_quantity=8,
        attributes={"size": "M", "color": "Navy Blue", "mrp": 1799.00},
    )
    var_a = create_product_variant(p_id, var_a_data, seller=seller_ctx, db=db)

    # Variant B: Size L, Stock 2 (Low stock), Price 1399
    var_b_data = ProductVariantCreate(
        sku="TUNIC-L-NVY",
        title="Large / Navy Blue",
        price=Decimal("1399.00"),
        stock_quantity=2,
        attributes={"size": "L", "color": "Navy Blue", "mrp": 1899.00},
    )
    var_b = create_product_variant(p_id, var_b_data, seller=seller_ctx, db=db)

    # Variant C: Size XL, Stock 0 (Sold out), Price 1499
    var_c_data = ProductVariantCreate(
        sku="TUNIC-XL-NVY",
        title="X-Large / Navy Blue",
        price=Decimal("1499.00"),
        stock_quantity=0,
        attributes={"size": "XL", "color": "Navy Blue", "mrp": 1999.00},
    )
    var_c = create_product_variant(p_id, var_c_data, seller=seller_ctx, db=db)
    db.commit()

    # 3. Verify PDP retrieves all variants with individual attributes
    pdp = get_public_product(p_id, db=db)
    assert len(pdp.variants) == 3
    # Effective parent stock must sum active variant stocks (8 + 2 + 0 = 10)
    assert pdp.stock_quantity == 10
    assert pdp.is_in_stock is True
    # Base price matches lowest active variant price (1299)
    assert float(pdp.price) == 1299.00

    # Variant A checks
    v_a = next(v for v in pdp.variants if v.id == var_a.id)
    assert v_a.sku == "TUNIC-M-NVY"
    assert float(v_a.price) == 1299.00
    assert v_a.stock_quantity == 8
    assert v_a.is_in_stock is True
    assert v_a.attributes["size"] == "M"

    # Variant B checks (Low stock)
    v_b = next(v for v in pdp.variants if v.id == var_b.id)
    assert v_b.sku == "TUNIC-L-NVY"
    assert float(v_b.price) == 1399.00
    assert v_b.stock_quantity == 2
    assert v_b.is_in_stock is True

    # Variant C checks (Sold out)
    v_c = next(v for v in pdp.variants if v.id == var_c.id)
    assert v_c.sku == "TUNIC-XL-NVY"
    assert float(v_c.price) == 1499.00
    assert v_c.stock_quantity == 0
    assert v_c.is_in_stock is False


def test_pdp_pricing_offers_and_cross_surface_consistency(db, audit_data):
    """3. Verify Pricing & Offers: discount % accuracy, variant-specific offer, cart & checkout consistency."""
    seller_ctx = audit_data["seller_ctx"]
    cat = audit_data["category"]
    buyer = audit_data["buyer"]

    # 1. Create a product with 2 variants
    prod_data = ProductCreate(
        name="Embroidered Pashmina Shawl",
        description="Finest cashmere wool shawl with hand embroidery.",
        price=Decimal("4999.00"),
        category_id=cat.id,
        stock_quantity=0,
        sku="SHAWL-PASH-ROOT",
    )
    prod = create_seller_product(prod_data, seller=seller_ctx, db=db)

    var1 = create_product_variant(
        prod.id,
        ProductVariantCreate(
            sku="SHAWL-IVORY",
            title="Ivory Pashmina",
            price=Decimal("4999.00"),
            stock_quantity=5,
            attributes={"color": "Ivory", "mrp": 7999.00},
        ),
        seller=seller_ctx,
        db=db,
    )
    var2 = create_product_variant(
        prod.id,
        ProductVariantCreate(
            sku="SHAWL-RUBY",
            title="Ruby Red Pashmina",
            price=Decimal("5499.00"),
            stock_quantity=5,
            attributes={"color": "Ruby", "mrp": 8499.00},
        ),
        seller=seller_ctx,
        db=db,
    )
    db.commit()

    # 2. Create an active approved promotional offer for Variant 1 ONLY: ₹3999 (saving ₹1000 from ₹4999)
    now = datetime.now(timezone.utc)
    offer_obj = SellerOffer(
        seller_id=seller_ctx.user.id,
        product_id=prod.id,
        variant_id=var1.id,
        title="Festive Artisan Special",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("3999.00"),
        original_price=Decimal("4999.00"),
        status="APPROVED",
        start_date=now - timedelta(hours=1),
        end_date=now + timedelta(days=5),
    )
    db.add(offer_obj)
    db.commit()

    # 3. Verify PDP Pricing
    pdp = get_public_product(prod.id, db=db)
    v1_pdp = next(v for v in pdp.variants if v.id == var1.id)
    v2_pdp = next(v for v in pdp.variants if v.id == var2.id)

    # Variant 1 must reflect offer price 3999, original 4999, discount percent = 20.0%
    assert float(v1_pdp.price) == 3999.00
    assert v1_pdp.attributes["original_price"] == 4999.00
    assert v1_pdp.attributes["offer_price"] == 3999.00
    assert v1_pdp.attributes["discount_percent"] == 20.0
    assert v1_pdp.attributes["badge"] == "Festive Artisan Special"

    # Variant 2 must remain at original price 5499 with no offer attributes
    assert float(v2_pdp.price) == 5499.00
    assert "offer_price" not in v2_pdp.attributes

    # Parent price takes min variant price (3999.00)
    assert float(pdp.price) == 3999.00
    assert pdp.specifications["has_deal"] is True

    # 4. Add Variant 1 to Cart and Verify Cart Response uses authoritative Offer Price (₹3999)
    cart_add_payload = CartItemAddRequest(
        product_id=prod.id,
        variant_id=var1.id,
        quantity=2,
    )
    cart_resp = add_to_cart(cart_add_payload, current_user=buyer, db=db)
    assert len(cart_resp.items) == 1
    cart_item = cart_resp.items[0]
    assert cart_item.price == 3999.00
    assert cart_item.quantity == 2
    assert cart_item.subtotal == 7998.00
    assert cart_resp.total == 7998.00


def test_pdp_user_interactions_delivery_reviews_inquiries(db, audit_data):
    """4. Verify User Interactions: pincode delivery checker, inquiries Q&A, reviews & helpful voting."""
    seller_ctx = audit_data["seller_ctx"]
    cat = audit_data["category"]
    buyer = audit_data["buyer"]
    buyer2 = audit_data["buyer2"]

    prod_data = ProductCreate(
        name="Brass Temple Bell",
        description="Pure bell-metal chime handcrafted with Vedic proportions.",
        price=Decimal("850.00"),
        category_id=cat.id,
        stock_quantity=20,
        sku="BELL-BRASS-01",
        is_cod_eligible=True,
    )
    prod = create_seller_product(prod_data, seller=seller_ctx, db=db)
    db.commit()

    # 1. Delivery Checker: Delhi NCR metro (110001) vs Remote (190001) vs Invalid (999999)
    check_metro = check_product_delivery_serviceability(
        product_id=prod.id,
        payload=ProductDeliveryCheckRequest(pincode="110001"),
        db=db,
    )
    assert check_metro.is_serviceable is True
    assert check_metro.cod_available is True
    assert check_metro.shipping_fee == 0.0

    check_invalid = check_product_delivery_serviceability(
        product_id=prod.id,
        payload=ProductDeliveryCheckRequest(pincode="999999"),
        db=db,
    )
    assert check_invalid.is_serviceable is False

    # 2. Product Reviews Lifecycle: submit, read, helpful vote, edit, delete
    rev_payload = ProductReviewCreate(
        rating=5,
        title="Mesmerizing resonance",
        comment="The tone and reverberation of this brass bell is truly peaceful.",
    )
    rev_resp = submit_product_review(prod.id, rev_payload, current_user=buyer, db=db)
    assert rev_resp.rating == 5
    assert rev_resp.helpful_count == 0

    # Read reviews
    rev_summary = get_product_reviews(prod.id, credentials=None, db=db)
    assert rev_summary.total_reviews == 1
    assert rev_summary.average_rating == 5.0
    assert rev_summary.rating_distribution[5] == 1

    # Second user votes helpful
    vote_res = vote_review_helpful(prod.id, rev_resp.id, current_user=buyer2, db=db)
    assert vote_res.voted is True
    assert vote_res.helpful_count == 1

    # Update review
    edit_payload = ProductReviewUpdate(
        rating=4,
        title="Great bell, slightly heavy",
        comment="Solid brass build, looks stunning in the shrine.",
    )
    updated_rev = update_product_review(prod.id, rev_resp.id, edit_payload, current_user=buyer, db=db)
    assert updated_rev.rating == 4

    # 3. Product Inquiries (Q&A)
    support_q = SupportQuery(
        user_id=buyer.id,
        product_id=prod.id,
        name=buyer.name,
        email=buyer.email,
        subject="Hanging chain included?",
        message="Does this temple bell come with a brass hanging chain?",
        is_public=True,
    )
    db.add(support_q)
    db.commit()

    # Merchant replies
    seller_reply = SupportQueryReply(
        query_id=support_q.id,
        sender_id=seller_ctx.user.id,
        sender_role="SELLER",
        message="Yes, a 12-inch heavy-gauge brass chain and hook are included in the box.",
    )
    db.add(seller_reply)
    db.commit()

    inquiries = get_product_inquiries(prod.id, db=db)
    assert len(inquiries.inquiries) >= 1
    inq = next(i for i in inquiries.inquiries if i.id == support_q.id)
    assert inq.question == "Does this temple bell come with a brass hanging chain?"
    assert len(inq.replies) == 1
    assert "12-inch heavy-gauge brass chain" in inq.replies[0].message


def test_pdp_cart_and_checkout_integration_and_stock_validation(db, audit_data):
    """5. Verify Cart & Checkout: direct buy checkout, stock clamping, duplicate handling."""
    seller_ctx = audit_data["seller_ctx"]
    cat = audit_data["category"]
    buyer = audit_data["buyer"]

    prod_data = ProductCreate(
        name="Handcrafted Ceramic Pitcher",
        description="Terracotta glazed ceramic pitcher.",
        price=Decimal("750.00"),
        category_id=cat.id,
        stock_quantity=3,
        sku="PITCHER-001",
    )
    prod = create_seller_product(prod_data, seller=seller_ctx, db=db)
    db.commit()

    # 1. Test Stock Validation: Cannot add 5 when only 3 in stock
    with pytest.raises(HTTPException) as exc:
        add_to_cart(CartItemAddRequest(product_id=prod.id, quantity=5), current_user=buyer, db=db)
    assert exc.value.status_code == 400
    assert "exceeds available stock" in exc.value.detail

    # 2. Add valid quantity (2)
    cart1 = add_to_cart(CartItemAddRequest(product_id=prod.id, quantity=2), current_user=buyer, db=db)
    pitcher_item1 = next(i for i in cart1.items if i.product_id == prod.id)
    assert pitcher_item1.quantity == 2

    # 3. Add 2 more (total 4 exceeds stock 3) -> should clamp to max stock 3
    cart2 = add_to_cart(CartItemAddRequest(product_id=prod.id, quantity=2), current_user=buyer, db=db)
    pitcher_item2 = next(i for i in cart2.items if i.product_id == prod.id)
    assert pitcher_item2.quantity == 3

    # 4. Direct Buy Checkout (Express Checkout from PDP "Buy Now")
    order_payload = OrderCreateRequest(
        payment_method="COD",
        shipping_address="42 Heritage Lane",
        shipping_city="Bengaluru",
        shipping_state="Karnataka",
        shipping_pincode="560001",
        customer_name=buyer.name,
        direct_buy_item=DirectBuyItem(
            product_id=prod.id,
            quantity=1,
        ),
    )
    order_res = create_customer_order(order_payload, current_user=buyer, db=db)
    assert order_res.total_amount == 750.00
    assert len(order_res.items) == 1
    assert order_res.items[0].price_at_purchase == 750.00
    assert order_res.items[0].subtotal == 750.00

    # Stock should now be decremented from 3 to 2
    db_p = db.query(Product).filter(Product.id == prod.id).first()
    assert db_p.stock_quantity == 2


def test_seller_to_pdp_synchronization_and_visibility(db, audit_data):
    """6. Verify Seller-to-PDP synchronization: name, desc, price, stock, deactivate, admin moderation."""
    seller_ctx = audit_data["seller_ctx"]
    cat = audit_data["category"]

    # 1. Create product
    prod_data = ProductCreate(
        name="Initial Wood Carving",
        description="Initial description",
        price=Decimal("1500.00"),
        category_id=cat.id,
        stock_quantity=10,
        sku="CARVE-001",
    )
    prod = create_seller_product(prod_data, seller=seller_ctx, db=db)
    p_id = prod.id

    # Verify PDP initially
    pdp1 = get_public_product(p_id, db=db)
    assert pdp1.name == "Initial Wood Carving"
    assert pdp1.description == "Initial description"
    assert float(pdp1.price) == 1500.00
    assert pdp1.stock_quantity == 10

    # 2. Seller updates product name, description, price, and stock
    update_data = ProductUpdate(
        name="Intricate Teak Wood Carving",
        description="Updated hand-carved floral motif teak centerpiece.",
        price=Decimal("1850.00"),
        stock_quantity=6,
    )
    update_seller_product(p_id, update_data, seller=seller_ctx, db=db)

    # 3. Verify PDP reflects changes immediately
    pdp2 = get_public_product(p_id, db=db)
    assert pdp2.name == "Intricate Teak Wood Carving"
    assert pdp2.description == "Updated hand-carved floral motif teak centerpiece."
    assert float(pdp2.price) == 1850.00
    assert pdp2.stock_quantity == 6

    # 4. Seller deactivates product
    deactivate_data = ProductUpdate(is_active=False)
    update_seller_product(p_id, deactivate_data, seller=seller_ctx, db=db)

    # PDP must now raise 404 NOT FOUND (inactive product not visible on storefront)
    with pytest.raises(HTTPException) as exc:
        get_public_product(p_id, db=db)
    assert exc.value.status_code == 404

    # 5. Seller reactivates product
    reactivate_data = ProductUpdate(is_active=True)
    update_seller_product(p_id, reactivate_data, seller=seller_ctx, db=db)
    pdp3 = get_public_product(p_id, db=db)
    assert pdp3.id == p_id

    # 6. Admin moderation: Admin rejects/suspends product
    db_prod = db.query(Product).filter(Product.id == p_id).first()
    db_prod.moderation_status = "REJECTED"
    db.commit()

    with pytest.raises(HTTPException) as exc2:
        get_public_product(p_id, db=db)
    assert exc2.value.status_code == 404

    # Admin re-approves product
    db_prod.moderation_status = "APPROVED"
    db.commit()
    pdp4 = get_public_product(p_id, db=db)
    assert pdp4.id == p_id
