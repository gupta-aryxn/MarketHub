"""MarketHub API Route Handler."""

import os
import uuid
import time
import json
import hmac
import ipaddress
import re
import logging
from typing import Optional, List, Dict, Any, Literal
from decimal import Decimal
from datetime import datetime, timezone, timedelta, date, time as dt_time

from fastapi import APIRouter, Depends, HTTPException, status, Query, Header, UploadFile, File
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from starlette.requests import Request
from starlette.responses import Response, FileResponse
from sqlalchemy.orm import Session, aliased, joinedload, selectinload
from sqlalchemy import func, cast, Date, or_, desc, and_, case
import jwt

from app.core.config import *
from app.core.security import *
from app.core.dependencies import *
from app.core.dependencies import (
    _sellable_products_query,
    _get_sellable_product,
    _has_product_variants,
    _get_default_variant,
)
from app.services.product_service import (
    _sync_parent_stock_from_variants,
    detect_image_type,
    cleanup_orphaned_product_image,
)
from app.services.order_service import (
    _restore_order_item_inventory,
    _refresh_order_status,
    format_order_response,
)
from app.services.cart_service import (
    get_or_create_cart,
    build_cart_response,
)
from app.services.wishlist_service import (
    get_or_create_wishlist,
)
from app.services.seller_service import (
    PICKUP_STATUS_TRANSITIONS,
    _record_return_event,
    _return_payload,
    _serialize_return,
    _change_replacement_stock,
)
from app.services.homepage_service import (
    init_homepage_sections,
    serialize_public_product_model,
    serialize_category_model,
    serialize_homepage_section,
    check_has_unpublished_changes,
)
from app.db.session import get_db
from app.models import *
from app.schemas import *
from app.integrations.notifications import send_seller_notification, send_support_reply_notification
from app.search import search_sync
from app.search import search_service

logger = logging.getLogger(__name__)

router = APIRouter()



@router.post("/api/webhooks/returns/tracking")
def shiprocket_return_tracking_webhook(
    payload: ShiprocketTrackingWebhook,
    secret: str | None = Header(None, alias="X-API-Key"),
    db: Session = Depends(get_db),
):
    configured_secret = os.getenv("SHIPROCKET_WEBHOOK_SECRET")
    if not configured_secret:
        raise HTTPException(status_code=503, detail="Shiprocket webhook is not configured")
    if not secret or not hmac.compare_digest(secret, configured_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook authentication")
    if not payload.shipment_id and not payload.provider_order_id and not payload.awb:
        raise HTTPException(status_code=422, detail="Shipment ID, Shiprocket order ID, or AWB is required")

    identifiers = []
    if payload.shipment_id:
        identifiers.append(ReturnPickup.provider_shipment_id == payload.shipment_id)
    if payload.provider_order_id:
        identifiers.append(ReturnPickup.provider_order_id == str(payload.provider_order_id))
    if payload.awb:
        identifiers.extend(
            [
                ReturnPickup.provider_awb == payload.awb,
                ReturnPickup.tracking_number == payload.awb,
            ]
        )
    pickup_query = db.query(ReturnPickup).filter(or_(*identifiers))
    pickup = pickup_query.with_for_update().first()
    if not pickup or pickup.pickup_mode != "SHIPROCKET":
        raise HTTPException(status_code=404, detail="Shiprocket return shipment not found")

    status_map = {
        "PICKED UP": "PICKED_UP",
        "PICKED_UP": "PICKED_UP",
        "IN TRANSIT": "IN_TRANSIT",
        "IN_TRANSIT": "IN_TRANSIT",
        "DELIVERED": "DELIVERED_TO_SELLER",
        "DELIVERED TO SELLER": "DELIVERED_TO_SELLER",
        "FAILED": "FAILED",
        "CANCELLED": "CANCELLED",
    }
    latest_scan = payload.scans[-1] if payload.scans else {}
    source_status = (
        payload.status
        or latest_scan.get("sr-status-label")
        or latest_scan.get("status")
        or ""
    )
    mapped_status = status_map.get(str(source_status).strip().upper())
    if not mapped_status:
        raise HTTPException(status_code=422, detail="Unsupported Shiprocket pickup status")
    if mapped_status == pickup.status:
        return {"message": "Tracking status already recorded", "status": pickup.status}
    if mapped_status not in PICKUP_STATUS_TRANSITIONS.get(pickup.status, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Invalid pickup status transition from {pickup.status} to {mapped_status}",
        )

    ret = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.id == pickup.return_request_id)
        .with_for_update()
        .first()
    )
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found")
    pickup.status = mapped_status
    if mapped_status == "PICKED_UP":
        pickup.picked_up_at = datetime.now(timezone.utc)
    if payload.courier_name:
        pickup.courier_name = payload.courier_name
    if payload.awb:
        pickup.provider_awb = payload.awb
        pickup.tracking_number = payload.awb
    if mapped_status == "DELIVERED_TO_SELLER":
        pickup.received_at = datetime.now(timezone.utc)
        ret.status = "RECEIVED"
    elif mapped_status not in ("FAILED", "CANCELLED"):
        ret.status = "PICKUP_IN_PROGRESS"
    _record_return_event(
        db,
        ret,
        mapped_status,
        payload.description
        or latest_scan.get("activity")
        or f"Carrier tracking update: {source_status}",
        None,
        location=payload.location or latest_scan.get("location"),
        source="SHIPROCKET",
    )
    db.commit()
    return {"message": "Tracking status updated", "status": mapped_status}
