"""Authenticated Server-Sent Events (SSE) endpoints for seller and buyer real-time updates."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.dependencies import (
    SellerContext,
    get_current_approved_seller,
    get_current_user,
)
from app.db.session import get_db
from app.models.order import Order
from app.models.user import User
from app.services.event_bus import (
    order_channel,
    seller_channel,
    stream_channel_events,
)

router = APIRouter(tags=["Events"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.get("/api/seller/events/stream")
async def stream_seller_events(
    request: Request,
    max_events: int | None = Query(None, ge=1, le=100),
    seller: SellerContext = Depends(get_current_approved_seller),
):
    """Stream real-time seller notifications, order item updates, and return updates."""
    channel = seller_channel(seller.seller_id)
    return StreamingResponse(
        stream_channel_events(request, channel, max_events=max_events),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.get("/api/orders/{order_id:int}/events/stream")
async def stream_order_events(
    order_id: int,
    request: Request,
    max_events: int | None = Query(None, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stream real-time order and return tracking updates for the owning buyer or admin."""
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    if order.buyer_id != current_user.id and current_user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    channel = order_channel(order_id)
    return StreamingResponse(
        stream_channel_events(request, channel, max_events=max_events),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
