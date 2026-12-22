"""MarketHub API Route Handler."""

import hmac
import logging
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import (
    ReturnPickup,
    ReturnRequest,
)
from app.schemas import ShiprocketTrackingWebhook
from app.services.seller_service import (
    PICKUP_STATUS_TRANSITIONS,
    _record_return_event,
)
from app.services.state_machine import (
    RETURN_REQUEST_TRANSITIONS,
    validate_transition,
)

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
        validate_transition(
            "ReturnRequest",
            ret.status,
            "RECEIVED",
            RETURN_REQUEST_TRANSITIONS,
            allow_same_state=True,
            status_code=409,
        )
        pickup.received_at = datetime.now(timezone.utc)
        ret.status = "RECEIVED"
    elif mapped_status not in ("FAILED", "CANCELLED"):
        validate_transition(
            "ReturnRequest",
            ret.status,
            "PICKUP_IN_PROGRESS",
            RETURN_REQUEST_TRANSITIONS,
            allow_same_state=True,
            status_code=409,
        )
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
