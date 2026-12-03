"""Shopping cart business logic and helper functions."""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.cart import Cart
from app.models.product import Product, ProductVariant
from app.models.user import SellerApplication, User
from app.schemas.cart import CartItemDetail, CartResponse
from app.services.offer_service import get_effective_pricing


def get_or_create_cart(user_id: int, db: Session) -> Cart:
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def build_cart_response(cart: Cart, db: Session) -> CartResponse:
    item_details: list[CartItemDetail] = []
    subtotal = Decimal("0.00")

    for item in cart.items:
        prod = db.query(Product).filter(Product.id == item.product_id).first()
        if not prod:
            continue

        var = None
        if item.variant_id:
            var = db.query(ProductVariant).filter(ProductVariant.id == item.variant_id).first()

        base_price, unit_price, active_offer, discount_pct = get_effective_pricing(db, prod, var)
        max_stock = var.stock_quantity if var else prod.stock_quantity

        seller_user = db.query(User).filter(User.id == prod.seller_id).first()
        s_app = db.query(SellerApplication).filter(SellerApplication.user_id == prod.seller_id).first()
        seller_active = bool(
            seller_user
            and seller_user.account_status == "ACTIVE"
            and seller_user.deleted_at is None
            and s_app
            and s_app.status == "APPROVED"
        )
        is_available = (
            (max_stock > 0)
            and bool(prod.is_active)
            and (prod.moderation_status == "APPROVED")
            and seller_active
            and (var is None or bool(var.is_active))
        )

        store_name = s_app.shop_name if s_app and s_app.shop_name else "Merchant Storefront"

        line_subtotal = unit_price * Decimal(str(item.quantity))
        subtotal += line_subtotal

        item_details.append(
            CartItemDetail(
                id=item.id,
                product_id=prod.id,
                product_name=prod.name,
                price=float(round(unit_price, 2)),
                image_url=prod.image_url,
                variant_id=var.id if var else None,
                variant_title=var.title if var else None,
                sku=var.sku if var else prod.sku,
                quantity=item.quantity,
                max_stock=max_stock,
                seller_id=prod.seller_id,
                store_name=store_name,
                subtotal=float(round(line_subtotal, 2)),
                is_available=is_available,
            )
        )

    shipping_fee = Decimal("0.00")
    discount_amount = Decimal("0.00")
    grand_total = subtotal + shipping_fee - discount_amount

    return CartResponse(
        id=cart.id,
        items=item_details,
        item_count=sum(i.quantity for i in item_details),
        subtotal=float(round(subtotal, 2)),
        shipping_estimate=float(round(shipping_fee, 2)),
        discount_amount=float(round(discount_amount, 2)),
        total=float(round(grand_total, 2)),
    )
