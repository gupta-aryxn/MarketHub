"""MarketHub API Route Handler."""

import json
import logging
import os
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Query, UploadFile, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.responses import FileResponse

from app.core.config import (
    LEGACY_RETURN_UPLOAD_DIR,
    MAX_IMAGE_UPLOAD_BYTES,
    RETURN_UPLOAD_DIR,
)
from app.core.dependencies import (
    _get_default_variant,
    _get_sellable_product,
    _has_product_variants,
    get_current_user,
)
from app.db.session import get_db
from app.integrations.notifications import (
    send_order_confirmation_notification,
    send_return_requested_notification,
    send_seller_order_cancellation_notification,
    send_seller_order_notification,
)
from app.models import (
    CartItem,
    IdempotencyKey,
    InventoryAdjustment,
    Order,
    OrderItem,
    Product,
    ProductVariant,
    RefundRequest,
    ReturnRequest,
    SellerApplication,
    User,
    UserAddress,
)
from app.schemas import (
    ImageUploadResponse,
    OrderCancelRequest,
    OrderCreateRequest,
    OrderItemPublic,
    OrderListResponse,
    OrderResponse,
    OrderSellerFulfillmentGroup,
    ReturnRequestCreate,
    ReturnVariantOption,
)
from app.search import search_sync
from app.services.cart_service import (
    get_or_create_cart,
)
from app.services.event_bus import emit_after_commit, order_channel, seller_channel
from app.services.offer_service import get_effective_pricing
from app.services.order_service import (
    _restore_order_item_inventory,
    compute_checkout_request_hash,
    lock_products_and_variants_ordered,
)
from app.services.product_service import (
    _sync_parent_stock_from_variants,
    detect_image_type,
)
from app.services.seller_service import (
    ACTIVE_RETURN_STATUSES,
    _record_return_event,
    _serialize_return,
    create_seller_notification,
    log_seller_activity,
)
from app.services.state_machine import (
    ORDER_ITEM_TRANSITIONS,
    validate_transition,
)

logger = logging.getLogger(__name__)

router = APIRouter()



def format_order_response(order: Order, db: Session) -> OrderResponse:
    public_items: list[OrderItemPublic] = []
    seller_groups_map: dict[int, list[OrderItemPublic]] = {}
    seller_names: dict[int, str] = {}

    order_item_ids = [item.id for item in order.items]

    return_requests_by_item: dict[int, ReturnRequest] = {}

    if order_item_ids:
        return_requests = (
            db.query(ReturnRequest)
            .filter(
                ReturnRequest.order_item_id.in_(order_item_ids),
                ReturnRequest.buyer_id == order.buyer_id
            )
            .order_by(ReturnRequest.id.desc())
            .all()
        )

        for return_request in return_requests:
            return_requests_by_item.setdefault(
                return_request.order_item_id,
                return_request
            )

    for oi in order.items:
        prod = oi.product
        var = oi.variant
        seller_id = oi.seller_id

        if seller_id not in seller_names:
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
        active_s_items = [i for i in s_items if i.fulfillment_status != "CANCELLED"]
        if not active_s_items:
            group_status = "CANCELLED"
        else:
            active_s_statuses = {i.fulfillment_status for i in active_s_items}
            if active_s_statuses == {"DELIVERED"}:
                group_status = "DELIVERED"
            elif "SHIPPED" in active_s_statuses or "DELIVERED" in active_s_statuses:
                group_status = "SHIPPED"
            elif "READY_TO_SHIP" in active_s_statuses:
                group_status = "READY_TO_SHIP"
            else:
                group_status = "PROCESSING"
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

    # Derive effective overall status based on active fulfillment of items
    effective_status = order.status
    if public_items:
        active_items = [i for i in public_items if i.fulfillment_status != "CANCELLED"]
        if not active_items:
            effective_status = "CANCELLED"
        else:
            active_statuses = {i.fulfillment_status for i in active_items if i.fulfillment_status}
            if active_statuses == {"DELIVERED"}:
                effective_status = "DELIVERED"
            elif "SHIPPED" in active_statuses or "DELIVERED" in active_statuses:
                effective_status = "SHIPPED"
            else:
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


@router.post("/api/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_customer_order(
    payload: OrderCreateRequest,
    background_tasks: BackgroundTasks = None,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a multi-vendor customer order with atomic inventory deduction and seller separation (BUYER only)."""
    if current_user.role != "BUYER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Order placement is restricted to customer accounts with the BUYER role.",
        )

    header_idem = idempotency_key if isinstance(idempotency_key, str) else ""
    raw_idem_key = (header_idem or payload.idempotency_key or "").strip()
    idem_key_str = raw_idem_key[:128] if raw_idem_key else None
    scoped_idem_key = f"{current_user.id}:{raw_idem_key}"[:128] if raw_idem_key else None
    now = datetime.now(timezone.utc)
    request_hash: str | None = None

    cart = None
    cart_items_for_hash: list[tuple[int, int | None, int]] | None = None
    if payload.direct_buy_item is None:
        cart = get_or_create_cart(current_user.id, db)
        if cart.items:
            cart_items_for_hash = [(ci.product_id, ci.variant_id, ci.quantity) for ci in cart.items]

    if idem_key_str:
        existing_idem = (
            db.query(IdempotencyKey)
            .filter(
                IdempotencyKey.user_id == current_user.id,
                IdempotencyKey.idempotency_key == idem_key_str,
            )
            .first()
        )
        if existing_idem:
            exp = existing_idem.expires_at
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp and exp <= now:
                db.delete(existing_idem)
                db.flush()
            else:
                replay_cart_items = cart_items_for_hash
                if payload.direct_buy_item is None and replay_cart_items is None and existing_idem.order:
                    replay_cart_items = [
                        (oi.product_id, oi.variant_id, oi.quantity)
                        for oi in existing_idem.order.items
                    ]
                request_hash = compute_checkout_request_hash(
                    payload.model_dump(mode="json"),
                    cart_items=replay_cart_items,
                )
                if existing_idem.request_hash != request_hash:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Idempotency-Key was already used with a different checkout payload.",
                    )
                return OrderResponse.model_validate(existing_idem.response_body)

        request_hash = compute_checkout_request_hash(
            payload.model_dump(mode="json"),
            cart_items=cart_items_for_hash,
        )

    # 1. Resolve Shipping Address
    formatted_address = ""
    phone = payload.shipping_phone or ""
    city = payload.shipping_city or ""
    state_str = payload.shipping_state or ""
    pincode = payload.shipping_pincode or ""
    customer_name = payload.customer_name or current_user.name

    if payload.address_id:
        addr = (
            db.query(UserAddress)
            .filter(UserAddress.id == payload.address_id, UserAddress.user_id == current_user.id)
            .first()
        )
        if addr:
            formatted_address = f"{addr.street_address}, {addr.apartment + ', ' if addr.apartment else ''}{addr.city}, {addr.state} - {addr.pincode}"
            phone = addr.phone
            city = addr.city
            state_str = addr.state
            pincode = addr.pincode
            customer_name = addr.full_name

    if not formatted_address:
        if payload.shipping_address:
            formatted_address = payload.shipping_address.strip()
        else:
            def_addr = (
                db.query(UserAddress)
                .filter(UserAddress.user_id == current_user.id)
                .order_by(UserAddress.is_default.desc(), UserAddress.id.desc())
                .first()
            )
            if def_addr:
                formatted_address = f"{def_addr.street_address}, {def_addr.apartment + ', ' if def_addr.apartment else ''}{def_addr.city}, {def_addr.state} - {def_addr.pincode}"
                phone = def_addr.phone
                city = def_addr.city
                state_str = def_addr.state
                pincode = def_addr.pincode
                customer_name = def_addr.full_name
            else:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Please select or provide a valid shipping address.")

    # 2. Collect Checkout Items
    items_to_process: list[tuple[int, int | None, int]] = []
    from_cart = False

    if payload.direct_buy_item:
        items_to_process.append(
            (payload.direct_buy_item.product_id, payload.direct_buy_item.variant_id, payload.direct_buy_item.quantity)
        )
    else:
        if cart is None:
            cart = get_or_create_cart(current_user.id, db)
        if not cart.items:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Your shopping cart is empty")
        for ci in cart.items:
            items_to_process.append((ci.product_id, ci.variant_id, ci.quantity))
        from_cart = True

    # Deduplicate identical (product_id, variant_id) pairs and sort deterministically
    aggregated_quantities: dict[tuple[int, int | None], int] = {}
    for pid, vid, qty in items_to_process:
        key = (pid, vid)
        aggregated_quantities[key] = aggregated_quantities.get(key, 0) + qty
    items_to_process = [
        (pid, vid, qty)
        for (pid, vid), qty in sorted(aggregated_quantities.items(), key=lambda entry: (entry[0][0], entry[0][1] or 0))
    ]

    # 3. Lock eligible products first (sorted by product_id asc), then variants (sorted by variant_id asc)
    now = datetime.now(timezone.utc)
    distinct_product_ids = sorted({pid for pid, _, _ in items_to_process})
    locked_products: dict[int, Product] = {}
    for pid in distinct_product_ids:
        prod = _get_sellable_product(db, pid, for_update=True)
        if not prod:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Product #{pid} is unavailable for purchase")
        if prod.seller_id == current_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Sellers are prohibited from purchasing their own products ({prod.name}).",
            )
        locked_products[pid] = prod

    explicit_variant_ids = sorted({vid for _, vid, _ in items_to_process if vid is not None})
    _, locked_variants = lock_products_and_variants_ordered(db, [], explicit_variant_ids)

    order_line_items_data: list[dict[str, Any]] = []
    grand_subtotal = Decimal("0.00")

    for pid, vid, qty in items_to_process:
        prod = locked_products[pid]

        var = None
        if vid:
            var = locked_variants.get(vid)
            if not var or var.product_id != prod.id or not var.is_active:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Variant #{vid} is unavailable")
        elif _has_product_variants(db, prod.id, active_only=False):
            var = _get_default_variant(db, prod.id, for_update=True)
            if not var:
                raise HTTPException(status_code=409, detail=f"Select an active variant for product #{prod.id}")

        available_stock = var.stock_quantity if var else prod.stock_quantity
        if available_stock < qty:
            item_name = f"{prod.name} ({var.title})" if var else prod.name
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Insufficient inventory for {item_name}. Only {available_stock} item(s) available.",
            )

        base_price, unit_price, active_offer, discount_pct = get_effective_pricing(db, prod, var, now=now)
        line_subtotal = unit_price * Decimal(str(qty))
        grand_subtotal += line_subtotal

        order_line_items_data.append({
            "product": prod,
            "variant": var,
            "quantity": qty,
            "unit_price": unit_price,
            "subtotal": line_subtotal,
        })

    payment_method = (payload.payment_method or "COD").upper()
    if payment_method == "COD" and any(not item["product"].is_cod_eligible for item in order_line_items_data):
        raise HTTPException(status_code=400, detail="Cash on Delivery is unavailable for one or more products in this order")
    if payment_method not in ("COD", "PREPAID_PENDING"):
        raise HTTPException(status_code=422, detail="Unsupported payment method")

    # 4. Generate Unique Order Number & Process Seller Discounts
    now = datetime.now(timezone.utc)
    order_num = f"MH-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    shipping_fee = Decimal("0.00")
    discount_amount = Decimal("0.00")
    total_amount = max(Decimal("0.00"), grand_subtotal + shipping_fee - discount_amount)

    # 5. Create Parent Order
    new_order = Order(
        order_number=order_num,
        idempotency_key=scoped_idem_key,
        buyer_id=current_user.id,
        customer_name=customer_name,
        customer_email=current_user.email,
        shipping_address=formatted_address,
        shipping_city=city,
        shipping_state=state_str,
        shipping_pincode=pincode,
        shipping_phone=phone,
        subtotal=grand_subtotal,
        shipping_fee=shipping_fee,
        discount_amount=discount_amount,
        total_amount=total_amount,
        payment_method=payment_method,
        payment_status="PENDING",
        status="PENDING" if payment_method == "PREPAID_PENDING" else "CONFIRMED",
    )
    db.add(new_order)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if idem_key_str:
            existing_idem = (
                db.query(IdempotencyKey)
                .filter(
                    IdempotencyKey.user_id == current_user.id,
                    IdempotencyKey.idempotency_key == idem_key_str,
                )
                .first()
            )
            if existing_idem:
                if request_hash and existing_idem.request_hash != request_hash:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Idempotency-Key was already used with a different checkout payload.",
                    )
                return OrderResponse.model_validate(existing_idem.response_body)
        if scoped_idem_key:
            existing_order = (
                db.query(Order)
                .filter(Order.idempotency_key == scoped_idem_key, Order.buyer_id == current_user.id)
                .first()
            )
            if existing_order:
                return format_order_response(existing_order, db)
        raise

    # 6. Create OrderItems & Deduct Inventory & Record Audit Adjustment
    created_items: list[OrderItem] = []
    changed_product_ids: set[int] = set()
    for item_data in order_line_items_data:
        p: Product = item_data["product"]
        v: ProductVariant | None = item_data["variant"]
        qty = item_data["quantity"]
        u_price = item_data["unit_price"]
        l_subtotal = item_data["subtotal"]

        if v:
            prev_var_stock = v.stock_quantity
            v.stock_quantity -= qty
            previous_stock = prev_var_stock
            new_stock = v.stock_quantity
            _sync_parent_stock_from_variants(db, p)
        else:
            previous_stock = p.stock_quantity
            p.stock_quantity -= qty
            new_stock = p.stock_quantity

        new_order_item = OrderItem(
            order_id=new_order.id,
            product_id=p.id,
            variant_id=v.id if v else None,
            seller_id=p.seller_id,
            quantity=qty,
            price_at_purchase=u_price,
            subtotal=l_subtotal,
            product_name_snapshot=p.name,
            variant_title_snapshot=v.title if v else None,
            sku_snapshot=v.sku if v else p.sku,
            fulfillment_status="PROCESSING",
        )
        db.add(new_order_item)
        created_items.append(new_order_item)

        # Audit Adjustment
        db.add(
            InventoryAdjustment(
                product_id=p.id,
                variant_id=v.id if v else None,
                seller_id=p.seller_id,
                change_quantity=-qty,
                previous_stock=previous_stock,
                new_stock=new_stock,
                reason="ORDER_PURCHASE",
                notes=f"Order #{order_num}",
            )
        )
        # Check for low stock notification
        if new_stock <= 5:
            item_label = f"{p.name} ({v.title})" if v else p.name
            create_seller_notification(
                db=db,
                seller_id=p.seller_id,
                category="STOCK",
                title="Low Stock Alert",
                message=f"Stock for '{item_label}' has fallen to {new_stock} units.",
                link="/seller/inventory",
            )
        changed_product_ids.add(p.id)

    # 7. Create Persistent In-App Notifications & Audit Logs for Sellers
    seller_item_counts: dict[int, int] = {}
    for it in created_items:
        seller_item_counts[it.seller_id] = seller_item_counts.get(it.seller_id, 0) + it.quantity

    for s_id, it_count in seller_item_counts.items():
        create_seller_notification(
            db=db,
            seller_id=s_id,
            category="ORDER",
            title="New Order Received",
            message=f"Order #{new_order.order_number} containing {it_count} item(s) has been placed.",
            link="/seller/orders",
        )
        log_seller_activity(
            db=db,
            seller_id=s_id,
            actor_id=current_user.id,
            category="ORDER",
            action="ORDER_RECEIVED",
            entity_type="Order",
            entity_id=new_order.id,
            entity_name=new_order.order_number,
            new_values={"item_count": it_count},
        )

    # 8. Clear Cart if checked out from cart
    if from_cart:
        cart = get_or_create_cart(current_user.id, db)
        db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()

    for product_id in sorted(changed_product_ids):
        search_sync.enqueue_product_sync(db, product_id)

    emit_after_commit(db, order_channel(new_order.id), "order.updated", new_order.id, {"status": new_order.status})
    for s_id, it_count in seller_item_counts.items():
        emit_after_commit(db, seller_channel(s_id), "order.item_updated", new_order.id, {"item_count": it_count})

    if idem_key_str and request_hash:
        response_obj = format_order_response(new_order, db)
        db.add(
            IdempotencyKey(
                user_id=current_user.id,
                idempotency_key=idem_key_str,
                request_hash=request_hash,
                response_status_code=status.HTTP_201_CREATED,
                response_body=response_obj.model_dump(mode="json"),
                order_id=new_order.id,
                expires_at=now + timedelta(hours=24),
            )
        )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if idem_key_str:
            existing_idem = (
                db.query(IdempotencyKey)
                .filter(
                    IdempotencyKey.user_id == current_user.id,
                    IdempotencyKey.idempotency_key == idem_key_str,
                )
                .first()
            )
            if existing_idem:
                if request_hash and existing_idem.request_hash != request_hash:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Idempotency-Key was already used with a different checkout payload.",
                    )
                return OrderResponse.model_validate(existing_idem.response_body)
        if scoped_idem_key:
            existing_order = (
                db.query(Order)
                .filter(Order.idempotency_key == scoped_idem_key, Order.buyer_id == current_user.id)
                .first()
            )
            if existing_order:
                return format_order_response(existing_order, db)
        raise
    db.refresh(new_order)

    # 9. Schedule Post-Commit Order Notifications (Buyer Confirmation & Seller Alerts)
    if background_tasks is not None:
        customer_name_snap = str(new_order.customer_name or (current_user.name if current_user else "Customer")).strip()
        customer_email_snap = str(new_order.customer_email or (current_user.email if current_user else "")).strip()
        order_num_snap = str(new_order.order_number)
        address_snap = str(new_order.shipping_address)
        subtotal_snap = Decimal(str(new_order.subtotal or 0))
        discount_snap = Decimal(str(new_order.discount_amount or 0))
        total_snap = Decimal(str(new_order.total_amount or 0))
        payment_snap = str(new_order.payment_method)

        buyer_items_snap = []
        seller_items_map: dict[int, list[dict[str, Any]]] = {}
        seller_subtotals_map: dict[int, Decimal] = {}

        for item in new_order.items:
            item_snap = {
                "product_name": str(item.product_name_snapshot or (item.product.name if item.product else "Product")),
                "variant_title": str(item.variant_title_snapshot) if item.variant_title_snapshot else None,
                "quantity": int(item.quantity),
                "unit_price": Decimal(str(item.price_at_purchase)),
                "subtotal": Decimal(str(item.subtotal or (item.quantity * item.price_at_purchase))),
            }
            buyer_items_snap.append(item_snap)
            seller_items_map.setdefault(item.seller_id, []).append(item_snap)
            seller_subtotals_map[item.seller_id] = (
                seller_subtotals_map.get(item.seller_id, Decimal("0.00")) + item_snap["subtotal"]
            )

        # Buyer confirmation receipt
        if customer_email_snap:
            background_tasks.add_task(
                send_order_confirmation_notification,
                customer_name=customer_name_snap,
                customer_email=customer_email_snap,
                order_number=order_num_snap,
                items=buyer_items_snap,
                subtotal=subtotal_snap,
                shipping_fee=shipping_fee,
                discount_amount=discount_snap,
                total_amount=total_snap,
                shipping_address=address_snap,
                payment_method=payment_snap,
                order_id=new_order.id,
            )

        # Multi-seller isolated notifications
        for s_id, s_items in seller_items_map.items():
            seller_user = db.query(User).filter(User.id == s_id).first()
            seller_app = (
                db.query(SellerApplication)
                .filter(SellerApplication.user_id == s_id)
                .order_by(SellerApplication.id.desc())
                .first()
            )
            seller_email = str((seller_app.business_email if seller_app and seller_app.business_email else (seller_user.email if seller_user else "")).strip())
            seller_name = str((seller_user.name if seller_user else "Merchant Partner").strip())
            shop_name = str((seller_app.shop_name if seller_app and seller_app.shop_name else "Your Store").strip())
            seller_subtotal = seller_subtotals_map.get(s_id, Decimal("0.00"))

            if seller_email:
                background_tasks.add_task(
                    send_seller_order_notification,
                    seller_email=seller_email,
                    seller_name=seller_name,
                    shop_name=shop_name,
                    order_number=order_num_snap,
                    items=s_items,
                    seller_subtotal=seller_subtotal,
                    shipping_address=address_snap,
                    order_id=new_order.id,
                )

    # 9. Build OrderResponse with seller groups
    return format_order_response(new_order, db)


@router.get("/api/orders", response_model=OrderListResponse)
def list_buyer_orders(
    page: int = Query(1, ge=1, description="1-based page number"),
    limit: int = Query(10, ge=1, le=10, description="Orders per page (fixed at 10)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve a page of order history for the authenticated buyer."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    buyer_orders = db.query(Order).filter(Order.buyer_id == current_user.id)
    total = buyer_orders.count()
    orders = buyer_orders.order_by(Order.created_at.desc(), Order.id.desc()).offset((page - 1) * limit).limit(limit).all()
    formatted = [format_order_response(o, db) for o in orders]
    return OrderListResponse(
        orders=formatted,
        total=total,
        page=page,
        limit=limit,
        total_pages=(total + limit - 1) // limit,
    )


@router.get("/api/orders/{order_id:int}", response_model=OrderResponse)
def get_order_detail(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve detailed order information (Author or Admin only)."""
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    if order.buyer_id != current_user.id and current_user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    return format_order_response(order, db)


@router.post("/api/orders/{order_id:int}/cancel", response_model=OrderResponse)
def cancel_buyer_order(
    order_id: int,
    payload: OrderCancelRequest,
    background_tasks: BackgroundTasks = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel an order before shipment and restock available inventory."""
    order = (
        db.query(Order)
        .filter(Order.id == order_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    if order.buyer_id != current_user.id and current_user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    items = (
        db.query(OrderItem)
        .filter(OrderItem.order_id == order.id)
        .order_by(OrderItem.id.asc())
        .with_for_update()
        .all()
    )
    if order.status == "CANCELLED" and (not items or all(item.fulfillment_status == "CANCELLED" for item in items)):
        return format_order_response(order, db)

    if order.status in ("SHIPPED", "DELIVERED") or any(
        item.fulfillment_status in ("SHIPPED", "DELIVERED") for item in items
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order cannot be cancelled in status {order.status}",
        )

    changed_product_ids: set[int] = set()
    seller_cancelled_items_map: dict[int, list[dict[str, Any]]] = {}

    non_cancelled_items = [item for item in items if item.fulfillment_status != "CANCELLED"]
    if non_cancelled_items:
        lock_products_and_variants_ordered(
            db,
            [item.product_id for item in non_cancelled_items],
            [item.variant_id for item in non_cancelled_items],
        )

    for item in sorted(non_cancelled_items, key=lambda row: (row.product_id, row.variant_id or 0, row.id)):
        validate_transition("OrderItem", item.fulfillment_status, "CANCELLED", ORDER_ITEM_TRANSITIONS)
        item.cancellation_reason = payload.reason.strip()
        changed_product_ids.add(
            _restore_order_item_inventory(db, item, order, "ORDER_CANCELLED")
        )
        item.fulfillment_status = "CANCELLED"

        prod = db.query(Product).filter(Product.id == item.product_id).first()
        p_name = item.product_name_snapshot or (prod.name if prod else f"Product #{item.product_id}")
        if item.seller_id not in seller_cancelled_items_map:
            seller_cancelled_items_map[item.seller_id] = []
        seller_cancelled_items_map[item.seller_id].append({
            "product_id": item.product_id,
            "product_name": p_name,
            "variant_title": item.variant_title_snapshot,
            "quantity": item.quantity,
            "unit_price": item.price_at_purchase,
            "subtotal": item.subtotal or (item.price_at_purchase * item.quantity),
        })

    order.status = "CANCELLED"
    if order.payment_status == "PAID":
        for item in items:
            existing_ref = db.query(RefundRequest).filter(RefundRequest.order_item_id == item.id).first()
            if not existing_ref:
                db.add(
                    RefundRequest(
                        order_item_id=item.id,
                        seller_id=item.seller_id,
                        buyer_id=order.buyer_id,
                        amount=item.subtotal or (item.price_at_purchase * item.quantity),
                        reason=f"Order cancelled: {payload.reason.strip()}",
                        status="REQUESTED",
                    )
                )
    for product_id in sorted(changed_product_ids):
        search_sync.enqueue_product_sync(db, product_id)
    emit_after_commit(db, order_channel(order.id), "order.updated", order.id, {"status": order.status})
    for s_id in seller_cancelled_items_map:
        emit_after_commit(db, seller_channel(s_id), "order.item_updated", order.id, {"status": "CANCELLED"})
    db.commit()
    db.refresh(order)

    # Schedule seller cancellation notifications strictly post-commit.
    # Note: Buyer initiated the cancellation, so the buyer is NOT notified;
    # each affected seller is notified separately with only their own items.
    if background_tasks is not None:
        customer_name_snap = str(order.customer_name or (current_user.name if current_user else "Customer")).strip()
        order_num_snap = str(order.order_number or f"MH-ORD-{order.id}")
        reason_snap = str(payload.reason.strip())

        for s_id, s_items in seller_cancelled_items_map.items():
            seller_user = db.query(User).filter(User.id == s_id).first()
            if not seller_user or not seller_user.email:
                continue
            seller_app = (
                db.query(SellerApplication)
                .filter(SellerApplication.user_id == s_id, SellerApplication.status == "APPROVED")
                .first()
            )
            shop_name = seller_app.shop_name if seller_app and seller_app.shop_name else (seller_user.name or "Your Store")
            background_tasks.add_task(
                send_seller_order_cancellation_notification,
                seller_email=seller_user.email,
                seller_name=seller_user.name or "Merchant",
                shop_name=shop_name,
                order_number=order_num_snap,
                customer_name=customer_name_snap,
                cancellation_reason=reason_snap,
                items=s_items,
                order_id=order.id,
            )

    return format_order_response(order, db)


@router.post("/api/orders/items/{order_item_id}/return")
def submit_order_item_return(
    order_item_id: int,
    payload: ReturnRequestCreate,
    background_tasks: BackgroundTasks = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a return, same-product exchange, or replacement request."""
    if current_user.role != "BUYER":
        raise HTTPException(status_code=403, detail="Only buyers can create return requests")

    item = (
        db.query(OrderItem)
        .filter(OrderItem.id == order_item_id)
        .with_for_update()
        .first()
    )
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order item not found")

    order = db.query(Order).filter(Order.id == item.order_id).first()
    if not order or order.buyer_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if item.fulfillment_status != "DELIVERED":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only delivered items can be returned")

    product = db.query(Product).filter(Product.id == item.product_id).first()
    if not product:
        raise HTTPException(status_code=409, detail="Purchased product no longer exists")
    if payload.request_type in ("RETURN", "EXCHANGE") and not product.is_returnable:
        raise HTTPException(status_code=400, detail="This product is not eligible for return or exchange")
    if not item.delivered_at:
        raise HTTPException(status_code=400, detail="Delivery date is unavailable; contact support to verify eligibility")
    delivered_at = item.delivered_at
    if delivered_at.tzinfo is None:
        delivered_at = delivered_at.replace(tzinfo=timezone.utc)
    if product.return_window_days <= 0 or datetime.now(timezone.utc) > delivered_at + timedelta(days=product.return_window_days):
        raise HTTPException(status_code=400, detail="The return window for this item has expired")

    if payload.request_type == "EXCHANGE":
        if not payload.requested_variant_id:
            raise HTTPException(status_code=422, detail="Choose a variant for an exchange")
        requested_variant = (
            db.query(ProductVariant)
            .filter(
                ProductVariant.id == payload.requested_variant_id,
                ProductVariant.product_id == item.product_id,
                ProductVariant.is_active.is_(True),
            )
            .first()
        )
        if not requested_variant:
            raise HTTPException(status_code=422, detail="Exchange variant must be an available variant of the same product")
        if requested_variant.id == item.variant_id:
            raise HTTPException(status_code=422, detail="Choose a different variant for an exchange")
        price_difference = (
            Decimal(str(requested_variant.price)) - Decimal(str(item.price_at_purchase))
        ) * payload.quantity
        price_difference_status = (
            "PAYMENT_REQUIRED" if price_difference > 0
            else "REFUND_ELIGIBLE" if price_difference < 0
            else "NONE"
        )
    else:
        if payload.requested_variant_id is not None:
            raise HTTPException(status_code=422, detail="A replacement variant is only valid for an exchange")
        requested_variant = None
        price_difference = None
        price_difference_status = None

    evidence_prefix = "/api/orders/returns/evidence/"
    if any(
        not url.startswith(evidence_prefix)
        or not re.fullmatch(r"return_[0-9a-f]{32}_\d+\.(?:jpg|jpeg|png|webp|gif)", url[len(evidence_prefix):])
        for url in payload.evidence_urls
    ):
        raise HTTPException(status_code=422, detail="Evidence must be uploaded through the authenticated evidence upload endpoint")

    existing_active = (
        db.query(ReturnRequest)
        .filter(
            ReturnRequest.order_item_id == item.id,
            ReturnRequest.status.in_(ACTIVE_RETURN_STATUSES),
        )
        .first()
    )
    if existing_active:
        raise HTTPException(status_code=409, detail="An active return workflow already exists for this order item")
    reserved_quantity = (
        db.query(func.coalesce(func.sum(ReturnRequest.quantity), 0))
        .filter(
            ReturnRequest.order_item_id == item.id,
            ReturnRequest.status.notin_(("REJECTED", "CANCELLED")),
        )
        .scalar()
    )
    if payload.quantity + int(reserved_quantity or 0) > item.quantity:
        raise HTTPException(
            status_code=422,
            detail=f"Requested quantity exceeds the {item.quantity - int(reserved_quantity or 0)} unit(s) still eligible",
        )
    if payload.request_type == "REPLACEMENT" and not payload.reason.strip():
        raise HTTPException(status_code=422, detail="A replacement reason is required")

    return_req = ReturnRequest(
        order_item_id=item.id,
        seller_id=item.seller_id,
        buyer_id=current_user.id,
        quantity=payload.quantity,
        reason=payload.reason.strip(),
        request_type=payload.request_type,
        requested_variant_id=requested_variant.id if requested_variant else None,
        price_difference_amount=price_difference,
        price_difference_status=price_difference_status,
        evidence_urls=json.dumps(payload.evidence_urls),
        status="PENDING",
    )
    try:
        db.add(return_req)
        db.flush()
        _record_return_event(
            db,
            return_req,
            "REQUESTED",
            f"Buyer submitted a {payload.request_type.lower()} request.",
            current_user.id,
        )
        create_seller_notification(
            db=db,
            seller_id=item.seller_id,
            category="RETURN",
            title="New Return Request",
            message=f"Return requested for order #{order.order_number if order else item.order_id} ({return_req.reason}).",
            link="/seller/returns",
        )
        log_seller_activity(
            db=db,
            seller_id=item.seller_id,
            actor_id=current_user.id,
            category="RETURN",
            action="RETURN_REQUESTED",
            entity_type="ReturnRequest",
            entity_id=return_req.id,
            entity_name=str(order.order_number if order else item.order_id),
            new_values={"reason": return_req.reason, "quantity": payload.quantity},
        )
        db.commit()
        db.refresh(return_req)

        # Schedule buyer return requested notification strictly post-commit
        if background_tasks is not None:
            customer_name_snap = str(current_user.name or (order.customer_name if order else "Customer")).strip()
            customer_email_snap = str(current_user.email or (order.customer_email if order else "")).strip()
            order_num_snap = str(order.order_number or f"MH-ORD-{order.id}")
            product_name_snap = str(item.product_name_snapshot or (product.name if product else "Product"))
            request_type_snap = str(payload.request_type)
            return_id_snap = return_req.id
            if customer_email_snap:
                background_tasks.add_task(
                    send_return_requested_notification,
                    customer_name=customer_name_snap,
                    customer_email=customer_email_snap,
                    order_number=order_num_snap,
                    product_name=product_name_snap,
                    request_type=request_type_snap,
                    return_id=return_id_snap,
                )
    except Exception:
        db.rollback()
        raise

    return {
        "message": f"{payload.request_type.title()} request submitted successfully",
        "request_id": return_req.id,
        "status": return_req.status,
        "price_difference_amount": float(price_difference) if price_difference is not None else None,
        "price_difference_status": price_difference_status,
    }


@router.get("/api/orders/items/{order_item_id}/return-options", response_model=list[ReturnVariantOption])
def get_order_item_exchange_options(
    order_item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    item = db.query(OrderItem).filter(OrderItem.id == order_item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Order item not found")
    order = db.query(Order).filter(Order.id == item.order_id).first()
    if not order or order.buyer_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    variant_query = (
        db.query(ProductVariant)
        .filter(
            ProductVariant.product_id == item.product_id,
            ProductVariant.is_active.is_(True),
            ProductVariant.stock_quantity > 0,
        )
    )
    if item.variant_id:
        variant_query = variant_query.filter(ProductVariant.id != item.variant_id)
    variants = variant_query.order_by(ProductVariant.id.asc()).all()
    return [
        {
            "id": variant.id,
            "title": variant.title,
            "sku": variant.sku,
            "price": variant.price,
            "stock_quantity": variant.stock_quantity,
            "attributes": variant.attributes or {},
        }
        for variant in variants
    ]


@router.post("/api/orders/returns/evidence", response_model=ImageUploadResponse)
async def upload_return_evidence(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "BUYER":
        raise HTTPException(status_code=403, detail="Only buyers can upload return evidence")
    contents = await file.read(MAX_IMAGE_UPLOAD_BYTES + 1)
    if not contents or len(contents) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="Evidence image must be between 1 byte and 5 MB")
    ext = detect_image_type(contents)
    if not ext:
        raise HTTPException(status_code=400, detail="Invalid image format. Use JPEG, PNG, WebP, or GIF.")
    safe_filename = f"return_{uuid.uuid4().hex}_{int(time.time())}.{ext}"
    dest_path = os.path.abspath(os.path.join(RETURN_UPLOAD_DIR, safe_filename))
    if not dest_path.startswith(os.path.abspath(RETURN_UPLOAD_DIR) + os.sep):
        raise HTTPException(status_code=400, detail="Illegal destination path")
    try:
        with open(dest_path, "wb") as file_handle:
            file_handle.write(contents)
    except OSError:
        logger.exception("Could not save uploaded return evidence")
        raise HTTPException(status_code=500, detail="Could not save evidence image")
    return ImageUploadResponse(
        image_url=f"/api/orders/returns/evidence/{safe_filename}",
        filename=safe_filename,
        message="Evidence uploaded successfully",
    )


@router.get("/api/orders/returns/evidence/{filename}")
def get_return_evidence(
    filename: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not re.fullmatch(r"return_[0-9a-f]{32}_\d+\.(?:jpg|jpeg|png|webp|gif)", filename):
        raise HTTPException(status_code=404, detail="Evidence file not found")

    evidence_urls_query = db.query(ReturnRequest.evidence_urls)
    if current_user.role == "BUYER":
        evidence_urls_query = evidence_urls_query.filter(ReturnRequest.buyer_id == current_user.id)
    elif current_user.role == "SELLER":
        approved_application = (
            db.query(SellerApplication.id)
            .filter(
                SellerApplication.user_id == current_user.id,
                SellerApplication.status == "APPROVED",
            )
            .exists()
        )
        if not db.query(User.id).filter(User.id == current_user.id, User.role == "SELLER", approved_application).first():
            raise HTTPException(status_code=403, detail="Approved seller access required")
        evidence_urls_query = evidence_urls_query.filter(ReturnRequest.seller_id == current_user.id)
    elif current_user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="Return evidence access denied")

    expected_urls = {
        f"/api/orders/returns/evidence/{filename}",
        f"/uploads/returns/{filename}",
    }
    is_authorized = False
    for (serialized_urls,) in evidence_urls_query.all():
        try:
            urls = json.loads(serialized_urls or "[]")
        except (TypeError, ValueError):
            continue
        if isinstance(urls, list) and any(url in expected_urls for url in urls):
            is_authorized = True
            break
    if not is_authorized:
        raise HTTPException(status_code=404, detail="Evidence file not found")

    main_mod = sys.modules.get("app.main") or sys.modules.get("main")
    private_root = getattr(main_mod, "RETURN_UPLOAD_DIR", RETURN_UPLOAD_DIR)
    legacy_root = getattr(main_mod, "LEGACY_RETURN_UPLOAD_DIR", LEGACY_RETURN_UPLOAD_DIR)
    private_path = os.path.join(private_root, filename)
    legacy_path = os.path.join(legacy_root, filename)
    file_path = private_path if os.path.isfile(private_path) else legacy_path
    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="Evidence file not found")
    return FileResponse(file_path)


@router.get("/api/orders/returns")
def list_buyer_return_requests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    requests = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.buyer_id == current_user.id)
        .order_by(ReturnRequest.created_at.desc(), ReturnRequest.id.desc())
        .all()
    )
    results = []
    for ret in requests:
        payload = _serialize_return(db, ret)
        payload["tracking_events"] = [
            {
                "status": event.status,
                "description": event.description,
                "location": event.location,
                "created_at": event.created_at,
            }
            for event in ret.tracking_events
        ]
        payload["refunds"] = [
            {
                "id": refund.id,
                "amount": refund.amount,
                "status": refund.status,
                "notes": refund.notes,
            }
            for refund in db.query(RefundRequest)
            .filter(RefundRequest.return_request_id == ret.id, RefundRequest.buyer_id == current_user.id)
            .all()
        ]
        results.append(payload)
    return {"total": len(results), "requests": results}


@router.get("/api/orders/returns/{return_id}")
def get_buyer_return_request(
    return_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ret = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.id == return_id, ReturnRequest.buyer_id == current_user.id)
        .first()
    )
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found")
    payload = _serialize_return(db, ret)
    payload["pickup"] = {
        "status": ret.pickup.status,
        "pickup_mode": ret.pickup.pickup_mode,
        "pickup_name": ret.pickup.pickup_name,
        "pickup_phone": ret.pickup.pickup_phone,
        "pickup_address": ret.pickup.pickup_address,
        "pickup_city": ret.pickup.pickup_city,
        "pickup_state": ret.pickup.pickup_state,
        "pickup_pincode": ret.pickup.pickup_pincode,
        "scheduled_at": ret.pickup.scheduled_at,
        "courier_name": ret.pickup.courier_name,
        "tracking_number": ret.pickup.tracking_number,
        "tracking_url": ret.pickup.tracking_url,
    } if ret.pickup else None
    payload["tracking_events"] = [
        {
            "status": event.status,
            "description": event.description,
            "location": event.location,
            "created_at": event.created_at,
        }
        for event in ret.tracking_events
    ]
    payload["refunds"] = [
        {
            "id": refund.id,
            "amount": refund.amount,
            "status": refund.status,
            "notes": refund.notes,
            "created_at": refund.created_at,
        }
        for refund in db.query(RefundRequest)
        .filter(RefundRequest.return_request_id == ret.id, RefundRequest.buyer_id == current_user.id)
        .all()
    ]
    return payload
