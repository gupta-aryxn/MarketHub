"""Merchant and reverse-logistics seller business logic."""

import json
import logging

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.order import OrderItem, ReturnRequest, ReturnTrackingEvent
from app.models.product import InventoryAdjustment, Product
from app.models.user import User
from app.services.product_service import _sync_parent_stock_from_variants

logger = logging.getLogger(__name__)

ACTIVE_RETURN_STATUSES = {
    "PENDING",
    "ACCEPTED",
    "PICKUP_IN_PROGRESS",
    "RECEIVED",
    "INSPECTION",
    "APPROVED",
}

PICKUP_STATUS_TRANSITIONS = {
    "NOT_SCHEDULED": {"SCHEDULED", "CANCELLED"},
    "SCHEDULED": {"ASSIGNED", "PICKED_UP", "FAILED", "CANCELLED"},
    "ASSIGNED": {"PICKED_UP", "FAILED", "CANCELLED"},
    "PICKED_UP": {"IN_TRANSIT", "DELIVERED_TO_SELLER", "FAILED"},
    "IN_TRANSIT": {"DELIVERED_TO_SELLER", "FAILED"},
    "DELIVERED_TO_SELLER": set(),
    "FAILED": {"SCHEDULED", "CANCELLED"},
    "CANCELLED": set(),
}


def _record_return_event(
    db: Session,
    return_request: ReturnRequest,
    status_text: str,
    description: str,
    user_id: int | None,
    location: str | None = None,
    source: str = "MANUAL",
) -> None:
    db.add(
        ReturnTrackingEvent(
            return_request_id=return_request.id,
            status=status_text,
            description=description,
            location=location,
            source=source,
            created_by_user_id=user_id,
        )
    )
    try:
        from app.services.event_bus import emit_after_commit, order_channel, seller_channel

        ev_type = "return.tracking_updated" if source == "SHIPROCKET" else "return.updated"
        payload = {"status": status_text, "source": source}
        if return_request.seller_id:
            emit_after_commit(db, seller_channel(return_request.seller_id), ev_type, return_request.id, payload)
        if return_request.order_item and return_request.order_item.order_id:
            emit_after_commit(db, order_channel(return_request.order_item.order_id), ev_type, return_request.id, payload)
    except Exception as exc:
        logger.debug("Skipping seller SSE emit: %s", exc)


def _return_payload(
    ret: ReturnRequest,
    item: OrderItem,
    product: Product,
    buyer: User,
) -> dict:
    try:
        evidence_urls = json.loads(ret.evidence_urls or "[]")
    except (TypeError, ValueError):
        logger.exception("Invalid evidence URL data for return request %s", ret.id)
        evidence_urls = []
    return {
        "id": ret.id,
        "order_item_id": item.id,
        "order_id": item.order_id,
        "product_id": product.id,
        "product_name": item.product_name_snapshot or product.name,
        "quantity": ret.quantity,
        "reason": ret.reason,
        "status": ret.status,
        "request_type": ret.request_type or "RETURN",
        "requested_variant_id": ret.requested_variant_id,
        "price_difference_amount": ret.price_difference_amount,
        "price_difference_status": ret.price_difference_status,
        "evidence_urls": evidence_urls,
        "pickup_status": ret.pickup.status if ret.pickup else "NOT_SCHEDULED",
        "pickup": {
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
        } if ret.pickup else None,
        "inspection_passed": ret.inspection_passed,
        "inspection_notes": ret.inspection_notes,
        "replacement_carrier_name": ret.replacement_carrier_name,
        "replacement_tracking_number": ret.replacement_tracking_number,
        "replacement_tracking_url": ret.replacement_tracking_url,
        "replacement_dispatched_at": ret.replacement_dispatched_at,
        "seller_notes": ret.seller_notes,
        "customer_name": buyer.name,
        "created_at": ret.created_at.isoformat() if ret.created_at else None,
        "updated_at": ret.updated_at.isoformat() if ret.updated_at else None,
    }


def _serialize_return(
    db: Session,
    ret: ReturnRequest,
) -> dict:
    item = db.query(OrderItem).filter(OrderItem.id == ret.order_item_id).first()
    product = db.query(Product).filter(Product.id == item.product_id).first() if item else None
    buyer = db.query(User).filter(User.id == ret.buyer_id).first()
    if not item or not product or not buyer:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Return request is missing its order, product, or buyer record.",
        )
    return _return_payload(ret, item, product, buyer)


def _change_replacement_stock(
    db: Session,
    ret: ReturnRequest,
    item: OrderItem,
    adjustment: int,
    returning_original: bool = False,
) -> None:
    from app.services.order_service import lock_products_and_variants_ordered

    target_variant_id = ret.requested_variant_id if not returning_original else item.variant_id
    locked_products, locked_variants = lock_products_and_variants_ordered(
        db,
        [item.product_id],
        [target_variant_id] if target_variant_id is not None else (),
    )
    product = locked_products.get(item.product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    variant = None
    if target_variant_id is not None:
        variant = locked_variants.get(target_variant_id)
        if not variant or variant.product_id != product.id:
            raise HTTPException(status_code=404, detail="Target replacement variant not found")

    if variant:
        previous_stock = variant.stock_quantity
        if adjustment < 0 and variant.stock_quantity < abs(adjustment):
            raise HTTPException(
                status_code=409,
                detail=f"Insufficient inventory to reserve replacement item. Available: {variant.stock_quantity}",
            )
        variant.stock_quantity += adjustment
        new_stock = variant.stock_quantity
        _sync_parent_stock_from_variants(db, product)
    else:
        previous_stock = product.stock_quantity
        if adjustment < 0 and product.stock_quantity < abs(adjustment):
            raise HTTPException(
                status_code=409,
                detail=f"Insufficient inventory to reserve replacement item. Available: {product.stock_quantity}",
            )
        product.stock_quantity += adjustment
        new_stock = product.stock_quantity

    reason_str = "REPLACEMENT_RESERVE" if adjustment < 0 else "RETURN_RESTOCK"
    db.add(
        InventoryAdjustment(
            product_id=product.id,
            variant_id=variant.id if variant else None,
            seller_id=ret.seller_id,
            change_quantity=adjustment,
            previous_stock=previous_stock,
            new_stock=new_stock,
            reason=reason_str,
            notes=f"Return #{ret.id} {'reserved replacement' if adjustment < 0 else 'restocked inspect'}",
        )
    )


def create_seller_notification(
    db: Session,
    seller_id: int,
    category: str,
    title: str,
    message: str,
    link: str | None = None,
):
    from app.models.seller import SellerNotification
    notif = SellerNotification(
        seller_id=seller_id,
        category=category.upper(),
        title=title,
        message=message,
        link=link,
        is_read=False,
    )
    db.add(notif)
    try:
        from app.services.event_bus import emit_after_commit, seller_channel

        emit_after_commit(
            db,
            seller_channel(seller_id),
            "notification.created",
            seller_id,
            {"category": category.upper(), "title": title},
        )
    except Exception as exc:
        logger.debug("Skipping seller SSE emit: %s", exc)
    return notif


def _sanitize_audit_values(obj):
    from datetime import date, datetime
    from decimal import Decimal
    if isinstance(obj, dict):
        return {k: _sanitize_audit_values(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_sanitize_audit_values(v) for v in obj]
    elif isinstance(obj, (datetime, date)):
        return obj.isoformat()
    elif isinstance(obj, Decimal):
        return float(obj)
    return obj


def log_seller_activity(
    db: Session,
    seller_id: int,
    actor_id: int | None,
    category: str,
    action: str,
    entity_type: str | None = None,
    entity_id: str | int | None = None,
    entity_name: str | None = None,
    previous_values: dict | None = None,
    new_values: dict | None = None,
    status: str = "SUCCESS",
    reason: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
):
    from app.models.seller import SellerAuditLog

    safe_entity_id = None
    if entity_id is not None:
        try:
            safe_entity_id = int(entity_id)
        except (ValueError, TypeError):
            safe_entity_id = None

    safe_entity_name = str(entity_name)[:200] if entity_name is not None else None
    safe_prev = _sanitize_audit_values(previous_values) if previous_values else None
    safe_new = _sanitize_audit_values(new_values) if new_values else None

    entry = SellerAuditLog(
        seller_id=seller_id,
        actor_id=actor_id,
        category=category.upper(),
        action=action.upper(),
        entity_type=entity_type,
        entity_id=safe_entity_id,
        entity_name=safe_entity_name,
        previous_values=safe_prev,
        new_values=safe_new,
        status=status,
        reason=reason,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.add(entry)
    return entry
