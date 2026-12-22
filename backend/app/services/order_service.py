"""Order processing, inventory restoration, and fulfillment response formatting."""

import hashlib
import json
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import _has_product_variants
from app.models.order import Order, OrderItem, ReturnRequest
from app.models.product import InventoryAdjustment, Product, ProductVariant
from app.models.user import SellerApplication
from app.schemas.order import OrderItemPublic, OrderResponse, OrderSellerFulfillmentGroup
from app.services.product_service import _sync_parent_stock_from_variants


def compute_checkout_request_hash(
    payload_dict: dict,
    cart_items: list[tuple[int, int | None, int]] | None = None,
) -> str:
    """Compute a canonical SHA-256 hash of the checkout request payload and cart items."""
    canonical: dict = {k: v for k, v in payload_dict.items() if k != "idempotency_key"}
    if cart_items is not None:
        canonical["_cart_items"] = sorted(
            [(int(pid), int(vid) if vid is not None else None, int(qty)) for pid, vid, qty in cart_items],
            key=lambda x: (x[0], x[1] or 0, x[2]),
        )
    serialized = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def lock_products_and_variants_ordered(
    db: Session,
    product_ids: list[int] | set[int],
    variant_ids: list[int | None] | set[int | None] = (),
) -> tuple[dict[int, Product], dict[int, ProductVariant]]:
    """Lock Product and ProductVariant rows in deterministic ascending ID order to prevent deadlocks."""
    sorted_pids = sorted({int(pid) for pid in product_ids if pid is not None})
    sorted_vids = sorted({int(vid) for vid in variant_ids if vid is not None})

    products_by_id: dict[int, Product] = {}
    if sorted_pids:
        locked_products = (
            db.query(Product)
            .filter(Product.id.in_(sorted_pids))
            .order_by(Product.id.asc())
            .with_for_update()
            .all()
        )
        products_by_id = {p.id: p for p in locked_products}

    variants_by_id: dict[int, ProductVariant] = {}
    if sorted_vids:
        locked_variants = (
            db.query(ProductVariant)
            .filter(ProductVariant.id.in_(sorted_vids))
            .order_by(ProductVariant.id.asc())
            .with_for_update()
            .all()
        )
        variants_by_id = {v.id: v for v in locked_variants}

    return products_by_id, variants_by_id


def _restore_order_item_inventory(
    db: Session,
    item: OrderItem,
    order: Order,
    reason: str,
) -> int:
    """Restore stock for cancelled or returned order items with inventory audit logging."""
    product = (
        db.query(Product)
        .filter(Product.id == item.product_id)
        .with_for_update()
        .first()
    )
    if not product:
        raise HTTPException(status_code=409, detail="Purchased product no longer exists; inventory needs review")

    variant = None
    if item.variant_id is not None:
        variant = (
            db.query(ProductVariant)
            .filter(
                ProductVariant.id == item.variant_id,
                ProductVariant.product_id == product.id,
            )
            .with_for_update()
            .first()
        )
        if not variant:
            raise HTTPException(status_code=409, detail="Purchased variant no longer exists; inventory needs review")
    elif item.variant_title_snapshot and _has_product_variants(db, product.id):
        raise HTTPException(status_code=409, detail="Purchased variant identity is unavailable; inventory needs review")

    if variant:
        previous_stock = variant.stock_quantity
        variant.stock_quantity += item.quantity
        new_stock = variant.stock_quantity
        _sync_parent_stock_from_variants(db, product)
    else:
        previous_stock = product.stock_quantity
        product.stock_quantity += item.quantity
        new_stock = product.stock_quantity

    db.add(
        InventoryAdjustment(
            product_id=product.id,
            variant_id=variant.id if variant else None,
            seller_id=item.seller_id,
            change_quantity=item.quantity,
            previous_stock=previous_stock,
            new_stock=new_stock,
            reason=reason,
            notes=f"Order #{order.order_number} cancelled",
        )
    )
    return product.id


def _refresh_order_status(order: Order, items: list[OrderItem]) -> None:
    """Synchronize parent order status based on the fulfillment states of its line items."""
    if not items:
        return
    active_items = [item for item in items if item.fulfillment_status != "CANCELLED"]
    if not active_items:
        order.status = "CANCELLED"
        return

    active_statuses = {item.fulfillment_status for item in active_items}
    if active_statuses == {"DELIVERED"}:
        order.status = "DELIVERED"
    elif active_statuses.intersection({"SHIPPED", "DELIVERED"}):
        order.status = "SHIPPED"
    else:
        order.status = "PROCESSING"


def format_order_response(
    order: Order,
    db: Session,
    *,
    batched_returns: dict[int, ReturnRequest] | None = None,
    batched_seller_names: dict[int, str] | None = None,
) -> OrderResponse:
    """Format Order model into public OrderResponse schema with seller groups and return request details."""
    public_items: list[OrderItemPublic] = []
    seller_groups_map: dict[int, list[OrderItemPublic]] = {}
    seller_names: dict[int, str] = {}

    order_item_ids = [item.id for item in order.items]
    return_requests_by_item: dict[int, ReturnRequest] = batched_returns or {}

    if order_item_ids and batched_returns is None:
        return_requests = (
            db.query(ReturnRequest)
            .filter(
                ReturnRequest.order_item_id.in_(order_item_ids),
                ReturnRequest.buyer_id == order.buyer_id,
            )
            .order_by(ReturnRequest.id.desc())
            .all()
        )
        for return_request in return_requests:
            return_requests_by_item.setdefault(
                return_request.order_item_id,
                return_request,
            )

    for oi in order.items:
        prod = oi.product
        var = oi.variant
        seller_id = oi.seller_id

        if batched_seller_names is not None:
            seller_names[seller_id] = batched_seller_names.get(seller_id, "Merchant Partner")
        elif seller_id not in seller_names:
            s_app = db.query(SellerApplication).filter(SellerApplication.user_id == seller_id).first()
            seller_names[seller_id] = s_app.shop_name if s_app and s_app.shop_name else "Merchant Partner"

        return_request = return_requests_by_item.get(oi.id)

        p_item = OrderItemPublic(
            id=oi.id,
            order_id=order.id,
            product_id=oi.product_id,
            product_name=oi.product_name_snapshot or (prod.name if prod else "Marketplace Item"),
            variant_id=oi.variant_id,
            variant_title=oi.variant_title_snapshot or (var.title if var else None),
            sku=oi.sku_snapshot or (var.sku if var else (prod.sku if prod else None)),
            image_url=prod.image_url if prod else None,
            seller_id=seller_id,
            store_name=seller_names[seller_id],
            quantity=oi.quantity,
            price_at_purchase=float(round(oi.price_at_purchase, 2)),
            subtotal=float(round(oi.subtotal or (oi.price_at_purchase * oi.quantity), 2)),
            fulfillment_status=oi.fulfillment_status,
            carrier_name=oi.carrier_name,
            tracking_number=oi.tracking_number,
            shipped_at=oi.shipped_at,
            delivered_at=oi.delivered_at,
            return_request_id=return_request.id if return_request else None,
            return_status=return_request.status if return_request else None,
            return_request_type=return_request.request_type if return_request else None,
            return_pickup_status=(
                return_request.pickup.status
                if return_request and return_request.pickup
                else None
            ),
            return_reason=return_request.reason if return_request else None,
            return_seller_notes=return_request.seller_notes if return_request else None,
            return_requested_at=return_request.created_at if return_request else None,
        )
        public_items.append(p_item)
        seller_groups_map.setdefault(seller_id, []).append(p_item)

    seller_groups: list[OrderSellerFulfillmentGroup] = []
    for s_id, s_items in seller_groups_map.items():
        statuses = {item.fulfillment_status for item in s_items}
        group_status = (
            "DELIVERED" if statuses == {"DELIVERED"}
            else "CANCELLED" if statuses == {"CANCELLED"}
            else "SHIPPED" if "SHIPPED" in statuses
            else "READY_TO_SHIP" if "READY_TO_SHIP" in statuses
            else "PROCESSING"
        )
        g_subtotal = sum(i.subtotal for i in s_items)
        seller_groups.append(
            OrderSellerFulfillmentGroup(
                seller_id=s_id,
                store_name=seller_names[s_id],
                fulfillment_status=group_status,
                items=s_items,
                group_subtotal=float(round(Decimal(str(g_subtotal)), 2)),
            )
        )

    effective_status = order.status
    if order.status not in ("DELIVERED", "CANCELLED") and public_items:
        item_statuses = {item.fulfillment_status for item in public_items if item.fulfillment_status}
        if item_statuses == {"DELIVERED"}:
            effective_status = "DELIVERED"
        elif item_statuses == {"CANCELLED"}:
            effective_status = "CANCELLED"
        elif "SHIPPED" in item_statuses:
            effective_status = "SHIPPED"
        elif "PROCESSING" in item_statuses or "READY_TO_SHIP" in item_statuses:
            effective_status = "PROCESSING"

    return OrderResponse(
        id=order.id,
        order_number=order.order_number or f"MH-ORD-{order.id}",
        buyer_id=order.buyer_id,
        customer_name=order.customer_name,
        customer_email=order.customer_email,
        shipping_address=order.shipping_address,
        shipping_phone=order.shipping_phone,
        shipping_city=order.shipping_city,
        shipping_state=order.shipping_state,
        shipping_pincode=order.shipping_pincode,
        subtotal=float(round(order.subtotal or order.total_amount, 2)),
        shipping_fee=float(round(order.shipping_fee, 2)),
        discount_amount=float(round(order.discount_amount, 2)),
        total_amount=float(round(order.total_amount, 2)),
        payment_status=order.payment_status,
        payment_method=order.payment_method,
        status=effective_status,
        created_at=order.created_at,
        items=public_items,
        seller_groups=seller_groups,
    )
