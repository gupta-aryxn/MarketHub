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

from fastapi import APIRouter, Depends, HTTPException, status, Query, Header, UploadFile, File, BackgroundTasks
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
from app.integrations.notifications import (
    send_seller_notification,
    send_support_reply_notification,
    send_support_query_acknowledgment_notification,
)
from app.search import search_sync
from app.search import search_service

logger = logging.getLogger(__name__)

router = APIRouter()



@router.post(
    "/api/support/queries",
    response_model=SupportQuerySubmitResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_support_query(
    query_data: SupportQueryCreate,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = None,
):
    """Submit a customer support ticket from the Contact Support modal.
    Accessible to both authenticated users and guests.
    """
    clean_name = query_data.name.strip()
    clean_email = str(query_data.email).strip().lower()
    clean_subject = query_data.subject.strip()
    clean_message = query_data.message.strip()

    if len(clean_name) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Full name must be at least 2 characters.",
        )
    if len(clean_subject) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Subject must be at least 3 characters.",
        )
    if len(clean_message) < 10:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please provide a detailed description of at least 10 characters.",
        )

    # Resolve authenticated user_id strictly from verified Bearer token; never trust client-supplied user_id
    resolved_user_id = None
    if credentials and hasattr(credentials, "credentials") and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials, db=db)
            user_id_raw = payload.get("sub")
            if user_id_raw:
                token_uid = int(user_id_raw)
                # Verify user exists
                user_record = db.query(User).filter(User.id == token_uid).first()
                if user_record:
                    resolved_user_id = user_record.id
        except Exception:
            # Continue as guest or fallback user_id without breaking submission
            pass

    # Associate inquiry with product and seller if product_id provided
    associated_prod_id = None
    associated_seller_id = None
    is_public = False
    if query_data.product_id:
        prod = db.query(Product).filter(Product.id == query_data.product_id).first()
        if prod:
            associated_prod_id = prod.id
            associated_seller_id = prod.seller_id
            is_public = True

    new_query = SupportQuery(
        user_id=resolved_user_id,
        product_id=associated_prod_id,
        seller_id=associated_seller_id,
        is_public=is_public,
        name=clean_name,
        email=clean_email,
        subject=clean_subject,
        message=clean_message,
        status="OPEN",
    )
    db.add(new_query)
    db.flush()
    if associated_seller_id:
        from app.services.seller_service import create_seller_notification, log_seller_activity
        create_seller_notification(
            db=db,
            seller_id=associated_seller_id,
            category="INQUIRY",
            title="New Customer Inquiry",
            message=f"Question on {prod.name if prod else 'your product'}: {clean_subject}",
            link="/seller/inquiries",
        )
        log_seller_activity(
            db=db,
            seller_id=associated_seller_id,
            actor_id=resolved_user_id,
            category="INQUIRY",
            action="INQUIRY_RECEIVED",
            entity_type="SupportQuery",
            entity_id=new_query.id,
            entity_name=f"Inquiry #{new_query.id}: {clean_subject[:100]}",
            new_values={
                "customer_name": clean_name,
                "product_id": associated_prod_id,
                "product_name": prod.name if prod else None,
                "subject": clean_subject,
                "message": clean_message[:500],
                "status": "OPEN",
            },
        )
    elif resolved_user_id:
        user_rec = db.query(User).filter(User.id == resolved_user_id).first()
        if user_rec and user_rec.role == "SELLER":
            from app.services.seller_service import log_seller_activity
            log_seller_activity(
                db=db,
                seller_id=user_rec.id,
                actor_id=user_rec.id,
                category="INQUIRY",
                action="SUBMIT_SUPPORT_TICKET",
                entity_type="SupportQuery",
                entity_id=new_query.id,
                entity_name=f"Support Ticket #{new_query.id}: {clean_subject[:100]}",
                new_values={
                    "subject": clean_subject,
                    "message": clean_message[:500],
                    "status": "OPEN",
                },
            )
    db.commit()
    db.refresh(new_query)

    # Schedule ticket acknowledgment email strictly after DB commit
    if background_tasks is not None:
        background_tasks.add_task(
            send_support_query_acknowledgment_notification,
            customer_name=new_query.name,
            customer_email=new_query.email,
            ticket_reference=new_query.id,
            subject_text=new_query.subject,
            message_snippet=new_query.message,
            query_id=new_query.id,
        )

    return {
        "id": new_query.id,
        "message": "Support query submitted successfully. Our team will review your inquiry shortly.",
        "query": {
            "id": new_query.id,
            "user_id": new_query.user_id,
            "product_id": new_query.product_id,
            "seller_id": new_query.seller_id,
            "is_public": new_query.is_public,
            "name": new_query.name,
            "email": new_query.email,
            "subject": new_query.subject,
            "message": new_query.message,
            "status": new_query.status,
            "admin_notes": new_query.admin_notes,
            "created_at": new_query.created_at.isoformat() if new_query.created_at else None,
            "updated_at": new_query.updated_at.isoformat() if new_query.updated_at else None,
        },
    }
