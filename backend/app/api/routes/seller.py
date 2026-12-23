"""MarketHub API Route Handler."""

import json
import logging
import os
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from datetime import time as dt_time
from decimal import Decimal
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import and_, case, desc, func, or_
from sqlalchemy.orm import Session, joinedload, selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import PRODUCT_UPLOAD_DIR
from app.core.dependencies import (
    SellerContext,
    _has_product_variants,
    get_current_approved_seller,
    get_current_user,
    get_seller_reapplication_cooldown_days,
)
from app.core.search import apply_search_with_encrypted_text, build_search_clause
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db.session import get_db
from app.integrations.notifications import (
    send_order_cancellation_notification,
    send_order_delivered_notification,
    send_order_shipped_notification,
    send_return_inspection_notification,
    send_return_status_update_notification,
    send_seller_application_submitted_notification,
    send_support_reply_notification,
)
from app.models import (
    CartItem,
    Category,
    InventoryAdjustment,
    Order,
    OrderItem,
    Product,
    ProductReview,
    ProductVariant,
    RefundRequest,
    ReturnPickup,
    ReturnRequest,
    ReturnTrackingEvent,
    SellerApplication,
    SellerAuditLog,
    SellerNotification,
    SellerOffer,
    SupportQuery,
    SupportQueryReply,
    User,
    WishlistItem,
)
from app.schemas import (
    CategoryResponse,
    ImageUploadResponse,
    InventoryAdjustmentCreate,
    InventoryAdjustmentResponse,
    MessageResponse,
    OrderItemFulfillmentUpdate,
    PickupScheduleUpdate,
    PickupStatusUpdate,
    ProductCreate,
    ProductInquiryReplyItem,
    ProductResponse,
    ProductUpdate,
    ProductVariantCreate,
    ProductVariantItem,
    ProductVariantUpdate,
    RefundStatusUpdate,
    ReplacementDispatchUpdate,
    ReturnInspectionUpdate,
    ReturnStatusUpdate,
    SellerApplicationCreate,
    SellerAuditLogItem,
    SellerAuditLogListResponse,
    SellerDraftResponse,
    SellerDraftSave,
    SellerInquiriesListResponse,
    SellerInquiryItem,
    SellerInquiryReplyCreate,
    SellerNotificationItem,
    SellerNotificationListResponse,
    SellerOrderItemResponse,
    SellerOrdersListResponse,
    SellerOverviewStatsResponse,
    SellerRefundResponse,
    SellerRegisterRequest,
    SellerRegisterResponse,
    SellerReturnResponse,
    SellerReviewReplyRequest,
)
from app.search import search_sync
from app.services.event_bus import emit_after_commit, order_channel, seller_channel
from app.services.order_service import (
    _refresh_order_status,
    _restore_order_item_inventory,
    lock_products_and_variants_ordered,
)
from app.services.product_service import (
    _sync_parent_price_from_variants,
    _sync_parent_stock_from_variants,
)
from app.services.seller_service import (
    log_seller_activity,
)
from app.services.state_machine import (
    ORDER_ITEM_TRANSITIONS,
    RETURN_REQUEST_TRANSITIONS,
    SELLER_APPLICATION_TRANSITIONS,
    validate_transition,
)

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_TYPES = {
    b"\xff\xd8\xff": ("image/jpeg", "jpg"),
    b"\x89PNG\r\n\x1a\n": ("image/png", "png"),
    b"GIF87a": ("image/gif", "gif"),
    b"GIF89a": ("image/gif", "gif"),
}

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



@router.post(
    "/api/seller/register",
    response_model=SellerRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_seller(
    data: SellerRegisterRequest,
    db: Session = Depends(get_db),
    auth_header: str | None = Header(None, alias="Authorization"),
    background_tasks: BackgroundTasks = None,
):
    """Register a new user account (or verify existing account) and submit seller application in one step."""
    clean_name = data.name.strip()
    clean_email = data.email.strip().lower()
    clean_shop_name = data.shop_name.strip()

    if len(clean_name) < 2 or len(clean_name) > 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Name must be between 2 and 100 characters.",
        )

    if len(clean_shop_name) < 2 or len(clean_shop_name) > 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Shop name must be between 2 and 100 characters.",
        )

    # 1. Resolve user from Authorization header if present
    auth_user: User | None = None
    if auth_header and auth_header.startswith("Bearer "):
        token_str = auth_header.split(" ", 1)[1].strip()
        try:
            payload = decode_access_token(token_str)
            user_id = payload.get("sub")
            if user_id:
                auth_user = db.query(User).filter(User.id == int(user_id)).first()
        except Exception:
            auth_user = None

    # Prepare categories list
    categories_list = None
    if isinstance(data.categories, list):
        categories_list = data.categories
    elif isinstance(data.categories, str):
        categories_list = [c.strip() for c in data.categories.split(",") if c.strip()]
    cats_str = ",".join(categories_list) if isinstance(categories_list, list) else categories_list

    user: User | None = None
    is_new_user = False

    if auth_user:
        user = auth_user
    else:
        existing_user = db.query(User).filter(User.email == clean_email).first()
        if existing_user:
            if not data.password or not verify_password(data.password, existing_user.hashed_password):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="An account with this email already exists. Please enter your existing account password to link your account, or log in first.",
                )
            user = existing_user
        else:
            if not data.password or len(data.password) < 8:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Password must be at least 8 characters long.",
                )
            new_user = User(
                name=clean_name,
                email=clean_email,
                hashed_password=hash_password(data.password),
                role="SELLER",
            )
            db.add(new_user)
            db.commit()
            db.refresh(new_user)
            user = new_user
            is_new_user = True

    # Check existing applications for this user
    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .first()
    )

    if latest_app:
        if latest_app.status == "APPROVED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This account is already an approved seller. Please log in to access your Seller Dashboard.",
            )
        if latest_app.status == "PENDING":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This account already has a seller application under review. Please wait for an administrator to review it.",
            )
        if latest_app.status == "REJECTED":
            eligible_at = latest_app.reapplication_eligible_at
            if not eligible_at:
                review_time = latest_app.reviewed_at or latest_app.created_at
                if review_time:
                    if review_time.tzinfo is None:
                        review_time = review_time.replace(tzinfo=timezone.utc)
                    cooldown_days = get_seller_reapplication_cooldown_days(db)
                    eligible_at = review_time + timedelta(days=cooldown_days)
            else:
                if eligible_at.tzinfo is None:
                    eligible_at = eligible_at.replace(tzinfo=timezone.utc)

            if eligible_at:
                now = datetime.now(timezone.utc)
                if now < eligible_at:
                    date_str = eligible_at.strftime("%B %d, %Y")
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"You cannot reapply yet. Reapplication will be available on {date_str}.",
                    )

    if user.role == "BUYER":
        user.role = "SELLER"

    if latest_app and latest_app.status == "DRAFT":
        validate_transition(
            "SellerApplication",
            latest_app.status,
            "PENDING",
            SELLER_APPLICATION_TRANSITIONS,
            status_code=status.HTTP_409_CONFLICT,
        )
        new_app = latest_app
        new_app.shop_name = clean_shop_name
        new_app.status = "PENDING"
        new_app.current_step = 4
        new_app.phone = data.phone
        new_app.business_type = data.business_type
        new_app.gstin = data.gstin
        new_app.pan_number = data.pan_number
        new_app.business_email = data.business_email
        new_app.business_phone = data.business_phone
        new_app.business_address = data.business_address
        new_app.city = data.city
        new_app.state = data.state
        new_app.pincode = data.pincode
        new_app.country = data.country or "India"
        new_app.pickup_address = data.pickup_address
        new_app.categories = cats_str
        new_app.business_description = data.business_description
        message = "Application submitted successfully! Your application is now under review."
    else:
        new_app = SellerApplication(
            user_id=user.id,
            shop_name=clean_shop_name,
            status="PENDING",
            current_step=4,
            phone=data.phone,
            business_type=data.business_type,
            gstin=data.gstin,
            pan_number=data.pan_number,
            business_email=data.business_email,
            business_phone=data.business_phone,
            business_address=data.business_address,
            city=data.city,
            state=data.state,
            pincode=data.pincode,
            country=data.country or "India",
            pickup_address=data.pickup_address,
            categories=cats_str,
            business_description=data.business_description,
        )
        db.add(new_app)
        if is_new_user:
            message = "Seller account created and application submitted! Your application is now under review."
        else:
            message = "Existing account verified! Your seller application has been submitted and is under review."

    db.commit()
    db.refresh(new_app)

    # Schedule application submission confirmation email strictly after DB commit
    if background_tasks is not None:
        target_email = data.business_email or user.email
        background_tasks.add_task(
            send_seller_application_submitted_notification,
            applicant_name=user.name,
            applicant_email=target_email,
            shop_name=new_app.shop_name or "Your Store",
            application_id=new_app.id,
            business_email=data.business_email,
        )

    token = create_access_token(user.id)

    return {
        "access_token": token,
        "token_type": "bearer",
        "message": message,
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role or "BUYER",
            "seller_approval_pending_ack": False,
            "has_seller_application": True,
            "seller_application_status": new_app.status,
            "seller_application_step": new_app.current_step or 4,
        },
        "application": {
            "id": new_app.id,
            "shop_name": new_app.shop_name,
            "status": new_app.status,
            "current_step": new_app.current_step or 4,
            "created_at": new_app.created_at.isoformat() if new_app.created_at else None,
            "notification_status": new_app.notification_status,
        },
    }


@router.post(
    "/api/seller/draft",
    response_model=SellerDraftResponse,
    status_code=status.HTTP_200_OK,
)
def save_seller_draft(
    data: SellerDraftSave,
    db: Session = Depends(get_db),
    auth_header: str | None = Header(None, alias="Authorization"),
):
    """Save incomplete seller application progress as draft to resume later."""
    user: User | None = None
    token: str | None = None

    # 1. Resolve user from Authorization header if present
    if auth_header and auth_header.startswith("Bearer "):
        token_str = auth_header.split(" ", 1)[1].strip()
        try:
            payload = decode_access_token(token_str)
            user_id = payload.get("sub")
            if user_id:
                user = db.query(User).filter(User.id == int(user_id)).first()
        except Exception:
            user = None

    # 2. If not authenticated, authenticate or create new user via provided email/password
    if not user:
        if not data.email or not data.password:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Valid email and password (min 8 characters) are required to create an account and save your draft.",
            )

        clean_email = str(data.email).strip().lower()
        existing_user = db.query(User).filter(User.email == clean_email).first()

        if existing_user:
            if not verify_password(data.password, existing_user.hashed_password):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="An account with this email already exists. Please enter your correct password to link your draft.",
                )
            existing_app = (
                db.query(SellerApplication)
                .filter(SellerApplication.user_id == existing_user.id)
                .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
                .first()
            )
            if existing_app and existing_app.status == "APPROVED":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This account is already an approved seller.",
                )
            if existing_user.role == "BUYER":
                existing_user.role = "SELLER"
                db.commit()
            user = existing_user
        else:
            clean_name = (data.name or "").strip() or clean_email.split("@")[0]
            if len(clean_name) < 2:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Full name must be at least 2 characters.",
                )
            if len(data.password) < 8:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Password must be at least 8 characters long.",
                )
            new_user = User(
                name=clean_name,
                email=clean_email,
                hashed_password=hash_password(data.password),
                role="SELLER",
            )
            db.add(new_user)
            db.commit()
            db.refresh(new_user)
            user = new_user

        token = create_access_token(user.id)
    else:
        if user.role == "BUYER":
            user.role = "SELLER"
            db.commit()

    # 3. Check existing applications
    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .first()
    )

    if latest_app and latest_app.status == "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your seller application has already been approved.",
        )
    if latest_app and latest_app.status == "PENDING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your seller application is already submitted and under review.",
        )
    if latest_app and latest_app.status == "REJECTED":
        eligible_at = latest_app.reapplication_eligible_at
        if not eligible_at:
            review_time = latest_app.reviewed_at or latest_app.created_at
            if review_time:
                if review_time.tzinfo is None:
                    review_time = review_time.replace(tzinfo=timezone.utc)
                cooldown_days = get_seller_reapplication_cooldown_days(db)
                eligible_at = review_time + timedelta(days=cooldown_days)
        else:
            if eligible_at.tzinfo is None:
                eligible_at = eligible_at.replace(tzinfo=timezone.utc)

        if eligible_at:
            now = datetime.now(timezone.utc)
            if now < eligible_at:
                date_str = eligible_at.strftime("%B %d, %Y")
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"You cannot reapply yet. Reapplication will be available on {date_str}.",
                )

    # Categories serialization
    categories_list = None
    if isinstance(data.categories, list):
        categories_list = data.categories
    elif isinstance(data.categories, str):
        categories_list = [c.strip() for c in data.categories.split(",") if c.strip()]

    clean_shop_name = data.shop_name.strip() if data.shop_name else None

    if latest_app and latest_app.status == "DRAFT":
        target_app = latest_app
        if clean_shop_name:
            target_app.shop_name = clean_shop_name
        target_app.current_step = data.current_step
        if data.phone:
            target_app.phone = data.phone
        if data.business_type:
            target_app.business_type = data.business_type
        if data.gstin is not None:
            target_app.gstin = data.gstin
        if data.pan_number is not None:
            target_app.pan_number = data.pan_number
        if data.business_email is not None:
            target_app.business_email = str(data.business_email)
        if data.business_phone is not None:
            target_app.business_phone = data.business_phone
        if data.business_address is not None:
            target_app.business_address = data.business_address
        if data.city is not None:
            target_app.city = data.city
        if data.state is not None:
            target_app.state = data.state
        if data.pincode is not None:
            target_app.pincode = data.pincode
        if data.country is not None:
            target_app.country = data.country
        if data.pickup_address is not None:
            target_app.pickup_address = data.pickup_address
        if categories_list is not None:
            target_app.categories = ",".join(categories_list) if isinstance(categories_list, list) else categories_list
        if data.business_description is not None:
            target_app.business_description = data.business_description
    else:
        target_app = SellerApplication(
            user_id=user.id,
            shop_name=clean_shop_name or "Draft Shop",
            status="DRAFT",
            current_step=data.current_step,
            phone=data.phone,
            business_type=data.business_type or "Individual",
            gstin=data.gstin,
            pan_number=data.pan_number,
            business_email=str(data.business_email) if data.business_email else None,
            business_phone=data.business_phone,
            business_address=data.business_address,
            city=data.city,
            state=data.state,
            pincode=data.pincode,
            country=data.country or "India",
            pickup_address=data.pickup_address,
            categories=",".join(categories_list) if isinstance(categories_list, list) else categories_list,
            business_description=data.business_description,
        )
        db.add(target_app)

    db.commit()
    db.refresh(target_app)

    # Categories list back
    stored_categories = []
    if isinstance(target_app.categories, list):
        stored_categories = target_app.categories
    elif isinstance(target_app.categories, str):
        cleaned = target_app.categories.strip("{}")
        stored_categories = [c.strip().strip('"').strip("'") for c in cleaned.split(",") if c.strip()]

    return {
        "has_draft": True,
        "current_step": target_app.current_step or 1,
        "application_id": target_app.id,
        "status": target_app.status,
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role or "BUYER",
            "seller_approval_pending_ack": False,
            "has_seller_application": True,
            "seller_application_status": target_app.status,
            "seller_application_step": target_app.current_step or 1,
        },
        "data": {
            "name": user.name,
            "email": user.email,
            "phone": target_app.phone,
            "shop_name": target_app.shop_name if target_app.shop_name != "Draft Shop" else "",
            "business_type": target_app.business_type,
            "gstin": target_app.gstin,
            "pan_number": target_app.pan_number,
            "business_email": target_app.business_email,
            "business_phone": target_app.business_phone,
            "business_address": target_app.business_address,
            "city": target_app.city,
            "state": target_app.state,
            "pincode": target_app.pincode,
            "country": target_app.country or "India",
            "pickup_address": target_app.pickup_address,
            "categories": stored_categories,
            "business_description": target_app.business_description,
        },
        "message": "Application draft saved successfully. You can resume at any time.",
    }


@router.get(
    "/api/seller/draft",
    response_model=SellerDraftResponse,
    status_code=status.HTTP_200_OK,
)
def get_seller_draft(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve existing seller application draft for the authenticated user."""
    latest_app = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == current_user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .first()
    )

    if not latest_app or latest_app.status not in ("DRAFT", "REJECTED"):
        return {
            "has_draft": False,
            "current_step": 1,
            "application_id": latest_app.id if latest_app else None,
            "status": latest_app.status if latest_app else None,
            "message": "No active draft found.",
        }

    stored_categories = []
    if latest_app.categories:
        if isinstance(latest_app.categories, list):
            stored_categories = latest_app.categories
        elif isinstance(latest_app.categories, str):
            cleaned = latest_app.categories.strip("{}")
            stored_categories = [c.strip().strip('"').strip("'") for c in cleaned.split(",") if c.strip()]

    is_draft = latest_app.status == "DRAFT"
    return {
        "has_draft": is_draft,
        "current_step": latest_app.current_step if is_draft else 1,
        "application_id": latest_app.id,
        "status": latest_app.status,
        "user": {
            "id": current_user.id,
            "name": current_user.name,
            "email": current_user.email,
            "role": current_user.role or "BUYER",
            "seller_approval_pending_ack": False,
            "has_seller_application": True,
            "seller_application_status": latest_app.status,
            "seller_application_step": latest_app.current_step or 1,
        },
        "data": {
            "name": current_user.name,
            "email": current_user.email,
            "phone": latest_app.phone,
            "shop_name": latest_app.shop_name if latest_app.shop_name != "Draft Shop" else "",
            "business_type": latest_app.business_type,
            "gstin": latest_app.gstin,
            "pan_number": latest_app.pan_number,
            "business_email": latest_app.business_email,
            "business_phone": latest_app.business_phone,
            "business_address": latest_app.business_address,
            "city": latest_app.city,
            "state": latest_app.state,
            "pincode": latest_app.pincode,
            "country": latest_app.country or "India",
            "pickup_address": latest_app.pickup_address,
            "categories": stored_categories,
            "business_description": latest_app.business_description,
        },
        "message": "Draft retrieved successfully." if is_draft else "Previous application details restored for reapplication.",
    }


def detect_image_type(data: bytes) -> str | None:
    """Detect image file format by inspecting file signatures (magic bytes)."""
    for sig, (_, ext) in ALLOWED_IMAGE_TYPES.items():
        if data.startswith(sig):
            return ext
    # WebP signature: RIFF????WEBP
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return "webp"
    return None


def cleanup_orphaned_product_image(db: Session, image_url: str | None, exclude_product_id: int | None = None) -> None:
    """Safely unlink and remove an unreferenced local uploaded product image file."""
    if not image_url or not isinstance(image_url, str):
        return
    if not image_url.startswith("/uploads/products/"):
        return

    filename = os.path.basename(image_url)
    if not filename or filename in (".", "..") or "/" in filename or "\\" in filename:
        return

    query = db.query(Product).filter(Product.image_url == image_url)
    if exclude_product_id is not None:
        query = query.filter(Product.id != exclude_product_id)
    if query.first():
        return

    dest_path = os.path.abspath(os.path.join(PRODUCT_UPLOAD_DIR, filename))
    if dest_path.startswith(os.path.abspath(PRODUCT_UPLOAD_DIR)) and os.path.isfile(dest_path):
        try:
            os.remove(dest_path)
        except OSError:
            pass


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
    if returning_original:
        variant_id = item.variant_id
    elif ret.request_type == "EXCHANGE":
        variant_id = ret.requested_variant_id
    else:
        variant_id = item.variant_id

    locked_products, locked_variants = lock_products_and_variants_ordered(
        db,
        [item.product_id],
        [variant_id] if variant_id is not None else (),
    )
    product = locked_products.get(item.product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product no longer exists")

    variant = None
    if variant_id is not None:
        variant = locked_variants.get(variant_id)
        if not variant or variant.product_id != product.id or (not returning_original and not variant.is_active):
            raise HTTPException(status_code=409, detail="Replacement variant is unavailable")

    if variant is None and _has_product_variants(db, product.id):
        raise HTTPException(status_code=409, detail="Inventory adjustment requires the original product variant")
    if adjustment < 0:
        quantity = -adjustment
        if variant and variant.stock_quantity < quantity:
            raise HTTPException(status_code=409, detail="Insufficient variant stock to reserve replacement")
        if not variant and product.stock_quantity < quantity:
            raise HTTPException(status_code=409, detail="Insufficient product stock to reserve replacement")

    if variant:
        previous_stock = variant.stock_quantity
        variant.stock_quantity += adjustment
        new_stock = variant.stock_quantity
        _sync_parent_stock_from_variants(db, product)
    else:
        previous_stock = product.stock_quantity
        product.stock_quantity += adjustment
        new_stock = product.stock_quantity
    if new_stock < 0:
        raise HTTPException(status_code=409, detail="Inventory reservation would make stock negative")

    db.add(
        InventoryAdjustment(
            product_id=product.id,
            variant_id=variant.id if variant else None,
            seller_id=ret.seller_id,
            change_quantity=adjustment,
            previous_stock=previous_stock,
            new_stock=new_stock,
            reason=(
                "RETURN_INSPECTION_RESTOCK"
                if returning_original
                else "EXCHANGE_RESERVATION"
                if ret.request_type == "EXCHANGE"
                else "REPLACEMENT_RESERVATION"
            ),
            notes=f"Return workflow request #{ret.id}",
        )
    )
    search_sync.enqueue_product_sync(db, product.id)


@router.post("/api/seller/apply", status_code=status.HTTP_201_CREATED)
def apply_as_seller(
    application_data: SellerApplicationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = None,
):
    """Submit a boutique merchant storefront application for administrative review."""
    # Check recent application history
    existing_applications = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == current_user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .all()
    )

    target_draft = None
    if existing_applications:
        latest_app = existing_applications[0]

        # Prevent duplicate active applications
        if latest_app.status == "PENDING":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="You already have a seller application under review. Please wait for an administrator to review it.",
            )

        if latest_app.status == "APPROVED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Your previous application was approved. You already have seller privileges.",
            )

        # Check rejection waiting period
        if latest_app.status == "REJECTED":
            eligible_at = latest_app.reapplication_eligible_at
            if not eligible_at:
                review_time = latest_app.reviewed_at or latest_app.created_at
                if review_time:
                    if review_time.tzinfo is None:
                        review_time = review_time.replace(tzinfo=timezone.utc)
                    cooldown_days = get_seller_reapplication_cooldown_days(db)
                    eligible_at = review_time + timedelta(days=cooldown_days)
            else:
                if eligible_at.tzinfo is None:
                    eligible_at = eligible_at.replace(tzinfo=timezone.utc)

            if eligible_at:
                now = datetime.now(timezone.utc)
                if now < eligible_at:
                    date_str = eligible_at.strftime("%B %d, %Y")
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"You cannot reapply yet. Reapplication will be available on {date_str}.",
                    )

        if latest_app.status == "DRAFT":
            target_draft = latest_app

    # Sanitize shop name
    clean_shop_name = application_data.shop_name.strip()
    if len(clean_shop_name) < 2 or len(clean_shop_name) > 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Shop name must be between 2 and 100 characters.",
        )

    # Prepare categories list
    categories_list = None
    if isinstance(application_data.categories, list):
        categories_list = application_data.categories
    elif isinstance(application_data.categories, str):
        categories_list = [c.strip() for c in application_data.categories.split(",") if c.strip()]

    cats_str = ",".join(categories_list) if isinstance(categories_list, list) else categories_list

    if target_draft:
        validate_transition(
            "SellerApplication",
            target_draft.status,
            "PENDING",
            SELLER_APPLICATION_TRANSITIONS,
            status_code=status.HTTP_409_CONFLICT,
        )
        new_application = target_draft
        new_application.shop_name = clean_shop_name
        new_application.status = "PENDING"
        new_application.current_step = 4
        new_application.phone = application_data.phone
        new_application.business_type = application_data.business_type
        new_application.gstin = application_data.gstin
        new_application.pan_number = application_data.pan_number
        new_application.business_email = application_data.business_email
        new_application.business_phone = application_data.business_phone
        new_application.business_address = application_data.business_address
        new_application.city = application_data.city
        new_application.state = application_data.state
        new_application.pincode = application_data.pincode
        new_application.country = application_data.country or "India"
        new_application.pickup_address = application_data.pickup_address
        new_application.categories = cats_str
        new_application.business_description = application_data.business_description
    else:
        new_application = SellerApplication(
            user_id=current_user.id,
            shop_name=clean_shop_name,
            status="PENDING",
            current_step=4,
            phone=application_data.phone,
            business_type=application_data.business_type,
            gstin=application_data.gstin,
            pan_number=application_data.pan_number,
            business_email=application_data.business_email,
            business_phone=application_data.business_phone,
            business_address=application_data.business_address,
            city=application_data.city,
            state=application_data.state,
            pincode=application_data.pincode,
            country=application_data.country or "India",
            pickup_address=application_data.pickup_address,
            categories=cats_str,
            business_description=application_data.business_description,
        )
        db.add(new_application)

    if current_user.role == "BUYER":
        current_user.role = "SELLER"

    log_seller_activity(
        db=db,
        seller_id=current_user.id,
        actor_id=current_user.id,
        category="PROFILE",
        action="SUBMIT_APPLICATION",
        entity_type="SellerApplication",
        entity_id=new_application.id,
        entity_name=new_application.shop_name or clean_shop_name,
        new_values={
            "shop_name": new_application.shop_name or clean_shop_name,
            "status": "PENDING",
            "business_type": new_application.business_type,
            "city": new_application.city,
            "state": new_application.state,
        },
    )

    db.commit()
    db.refresh(new_application)

    # Schedule application submission confirmation email strictly after DB commit
    if background_tasks is not None:
        target_email = application_data.business_email or current_user.email
        background_tasks.add_task(
            send_seller_application_submitted_notification,
            applicant_name=current_user.name,
            applicant_email=target_email,
            shop_name=new_application.shop_name or "Your Store",
            application_id=new_application.id,
            business_email=application_data.business_email,
        )

    return {
        "message": "Seller application submitted successfully! Your application is now under review.",
        "application": {
            "id": new_application.id,
            "shop_name": new_application.shop_name,
            "status": new_application.status,
            "created_at": new_application.created_at.isoformat() if new_application.created_at else None,
            "notification_status": new_application.notification_status,
        },
    }


@router.get("/api/seller/application-status")
def get_seller_application_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Check the status of the current user's seller application (if any)."""
    # Fetch the user's latest application
    application = (
        db.query(SellerApplication)
        .filter(SellerApplication.user_id == current_user.id)
        .order_by(SellerApplication.created_at.desc(), SellerApplication.id.desc())
        .first()
    )

    if not application:
        return {
            "has_applied": False,
            "status": None,
            "can_reapply": True,
            "message": "You have not submitted a seller application yet.",
        }

    # Evaluate reapplication eligibility if rejected
    can_reapply = False
    reapply_available_at = None
    days_remaining = 0
    cooldown_days = get_seller_reapplication_cooldown_days(db)

    if application.status == "REJECTED":
        eligible_at = application.reapplication_eligible_at
        if not eligible_at:
            review_time = application.reviewed_at or application.created_at
            if review_time:
                if review_time.tzinfo is None:
                    review_time = review_time.replace(tzinfo=timezone.utc)
                eligible_at = review_time + timedelta(days=cooldown_days)
        else:
            if eligible_at.tzinfo is None:
                eligible_at = eligible_at.replace(tzinfo=timezone.utc)

        if eligible_at:
            reapply_available_at = eligible_at.isoformat()
            now = datetime.now(timezone.utc)
            if now >= eligible_at:
                can_reapply = True
                days_remaining = 0
            else:
                can_reapply = False
                secs = (eligible_at - now).total_seconds()
                days_remaining = max(1, int(secs // 86400) + 1)
        else:
            can_reapply = True

    return {
        "has_applied": True,
        "application_id": application.id,
        "shop_name": application.shop_name,
        "status": application.status,
        "current_step": application.current_step or 1,
        "created_at": application.created_at.isoformat() if application.created_at else None,
        "reviewed_at": application.reviewed_at.isoformat() if application.reviewed_at else None,
        "approval_acknowledged_at": application.approval_acknowledged_at.isoformat() if application.approval_acknowledged_at else None,
        "is_approval_acknowledged": True,
        "needs_approval_ack": False,
        "rejection_reason": application.rejection_reason,
        "can_reapply": can_reapply,
        "reapply_available_at": reapply_available_at,
        "days_remaining": days_remaining,
        "cooldown_days": cooldown_days,
        "message": f"Your seller application is {application.status.lower()}",
    }


@router.get("/api/seller/dashboard")
def seller_dashboard(
    seller: SellerContext = Depends(get_current_approved_seller),
):
    """Protected seller dashboard base endpoint."""
    return {
        "message": "Welcome to the seller dashboard!",
        "seller_id": seller.seller_id,
        "seller_name": seller.user.name,
        "shop_name": seller.shop_name,
    }


@router.get("/api/seller/overview-stats", response_model=SellerOverviewStatsResponse)
def get_seller_overview_stats(
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Fetch live database metrics, recent orders, low-stock items, and inventory for the seller."""
    s_id = seller.seller_id

    # 1. Product & Catalog totals
    prod_stats = db.query(
        func.count(Product.id).label("total"),
        func.count(case((Product.is_active.is_(True), Product.id))).label("active"),
        func.count(case((Product.is_active.is_(False), Product.id))).label("inactive"),
        func.coalesce(func.sum(Product.stock_quantity), 0).label("total_inv"),
        func.count(case((and_(Product.stock_quantity <= 5, Product.stock_quantity > 0), Product.id))).label("low_stock"),
        func.count(case((Product.stock_quantity == 0, Product.id))).label("out_of_stock"),
    ).filter(Product.seller_id == s_id).first()

    total_products = prod_stats.total if prod_stats else 0
    active_products = prod_stats.active if prod_stats else 0
    inactive_products = prod_stats.inactive if prod_stats else 0
    total_inventory = int(prod_stats.total_inv if prod_stats else 0)
    low_stock_products = prod_stats.low_stock if prod_stats else 0
    out_of_stock_products = prod_stats.out_of_stock if prod_stats else 0

    # 2. Orders & Line Items (Database-side aggregation)
    item_amount = func.coalesce(OrderItem.subtotal, OrderItem.quantity * OrderItem.price_at_purchase)
    is_valid_item = and_(
        func.upper(func.coalesce(OrderItem.fulfillment_status, "")) != "CANCELLED",
        func.upper(func.coalesce(Order.status, "")) != "CANCELLED",
    )

    today_k = get_kolkata_today()
    first_of_month_k = date(today_k.year, today_k.month, 1)
    mtd_start_dt, _ = get_period_datetime_bounds(first_of_month_k, None)
    is_mtd_item = and_(is_valid_item, Order.created_at >= mtd_start_dt) if mtd_start_dt is not None else is_valid_item

    order_stats = (
        db.query(
            func.count(OrderItem.id).label("total_orders"),
            func.count(case((func.upper(func.coalesce(OrderItem.fulfillment_status, "")) == "PENDING", OrderItem.id))).label("new_orders"),
            func.count(case((func.upper(func.coalesce(OrderItem.fulfillment_status, "")) == "PROCESSING", OrderItem.id))).label("processing_orders"),
            func.count(case((func.upper(func.coalesce(OrderItem.fulfillment_status, "")) == "READY_TO_SHIP", OrderItem.id))).label("ready_to_ship_orders"),
            func.count(case((func.upper(func.coalesce(OrderItem.fulfillment_status, "")) == "SHIPPED", OrderItem.id))).label("shipped_orders"),
            func.count(case((func.upper(func.coalesce(OrderItem.fulfillment_status, "")) == "DELIVERED", OrderItem.id))).label("completed_orders"),
            func.count(case((func.upper(func.coalesce(OrderItem.fulfillment_status, "")) == "CANCELLED", OrderItem.id))).label("cancelled_orders"),
            func.coalesce(func.sum(case((is_valid_item, item_amount))), Decimal("0.00")).label("gross_sales"),
            func.coalesce(func.sum(case((and_(is_valid_item, Order.payment_status == "PAID"), item_amount))), Decimal("0.00")).label("paid_revenue"),
            func.coalesce(func.sum(case((is_mtd_item, item_amount))), Decimal("0.00")).label("gross_sales_mtd"),
            func.coalesce(func.sum(case((and_(is_mtd_item, Order.payment_status == "PAID"), item_amount))), Decimal("0.00")).label("paid_revenue_mtd"),
        )
        .select_from(OrderItem)
        .join(Order, OrderItem.order_id == Order.id)
        .filter(OrderItem.seller_id == s_id)
        .first()
    )

    total_orders = order_stats.total_orders if order_stats and order_stats.total_orders is not None else 0
    new_orders = order_stats.new_orders if order_stats and order_stats.new_orders is not None else 0
    processing_orders = order_stats.processing_orders if order_stats and order_stats.processing_orders is not None else 0
    ready_to_ship_orders = order_stats.ready_to_ship_orders if order_stats and order_stats.ready_to_ship_orders is not None else 0
    awaiting_shipment = new_orders + processing_orders + ready_to_ship_orders
    shipped_orders = order_stats.shipped_orders if order_stats and order_stats.shipped_orders is not None else 0
    completed_orders = order_stats.completed_orders if order_stats and order_stats.completed_orders is not None else 0
    cancelled_orders = order_stats.cancelled_orders if order_stats and order_stats.cancelled_orders is not None else 0
    gross_sales_all_time = order_stats.gross_sales if order_stats and order_stats.gross_sales is not None else Decimal("0.00")
    paid_revenue_all_time = order_stats.paid_revenue if order_stats and order_stats.paid_revenue is not None else Decimal("0.00")
    gross_sales_mtd = order_stats.gross_sales_mtd if order_stats and order_stats.gross_sales_mtd is not None else Decimal("0.00")
    paid_revenue_mtd = order_stats.paid_revenue_mtd if order_stats and order_stats.paid_revenue_mtd is not None else Decimal("0.00")
    paid_revenue = paid_revenue_mtd

    # 4. Returns & Refunds
    pending_returns = db.query(func.count(ReturnRequest.id)).filter(ReturnRequest.seller_id == s_id, ReturnRequest.status == "PENDING").scalar() or 0
    pending_refunds = db.query(func.count(RefundRequest.id)).filter(RefundRequest.seller_id == s_id, RefundRequest.status == "REQUESTED").scalar() or 0
    refunds_amount = db.query(func.coalesce(func.sum(RefundRequest.amount), Decimal("0.00"))).filter(
        RefundRequest.seller_id == s_id,
        RefundRequest.status.in_(["APPROVED", "PROCESSED"])
    ).scalar() or Decimal("0.00")

    net_earnings = max(Decimal("0.00"), paid_revenue - refunds_amount)

    # 5. Recent orders (top 5)
    recent_order_items = (
        db.query(OrderItem, Order, Product)
        .join(Order, OrderItem.order_id == Order.id)
        .join(Product, OrderItem.product_id == Product.id)
        .filter(OrderItem.seller_id == s_id)
        .order_by(desc(OrderItem.id))
        .limit(5)
        .all()
    )
    recent_orders_list = [
        SellerOrderItemResponse(
            id=item.id,
            order_id=order.id,
            product_id=product.id,
            product_name=product.name,
            product_image=product.image_url,
            quantity=item.quantity,
            price_at_purchase=item.price_at_purchase,
            total_item_price=Decimal(str(item.quantity)) * Decimal(str(item.price_at_purchase)),
            fulfillment_status=item.fulfillment_status,
            tracking_number=item.tracking_number,
            order_date=order.created_at.isoformat() if order.created_at else None,
            customer_name=order.customer_name,
            customer_email=order.customer_email,
            shipping_address=order.shipping_address,
            payment_status=order.payment_status,
            updated_at=item.updated_at.isoformat() if item.updated_at else None,
        )
        for item, order, product in recent_order_items
    ]

    # 6. Low stock items (top 5)
    low_stock_rows = (
        db.query(Product, Category.name.label("category_name"))
        .join(Category, Product.category_id == Category.id)
        .filter(Product.seller_id == s_id, Product.stock_quantity <= 5)
        .order_by(Product.stock_quantity.asc())
        .limit(5)
        .all()
    )
    low_stock_list = [
        ProductResponse(
            id=p.id,
            seller_id=p.seller_id,
            category_id=p.category_id,
            category_name=cat_name,
            name=p.name,
            description=p.description,
            price=p.price,
            sku=p.sku,
            image_url=p.image_url,
            stock_quantity=p.stock_quantity,
            is_active=p.is_active,
            created_at=p.created_at.isoformat() if p.created_at else None,
            updated_at=p.updated_at.isoformat() if p.updated_at else None,
        )
        for p, cat_name in low_stock_rows
    ]

    return SellerOverviewStatsResponse(
        shop_name=seller.shop_name,
        total_products=total_products,
        active_products=active_products,
        inactive_products=inactive_products,
        total_inventory=total_inventory,
        low_stock_products=low_stock_products,
        out_of_stock_products=out_of_stock_products,
        new_orders=new_orders,
        processing_orders=processing_orders,
        ready_to_ship_orders=ready_to_ship_orders,
        awaiting_shipment=awaiting_shipment,
        shipped_orders=shipped_orders,
        completed_orders=completed_orders,
        cancelled_orders=cancelled_orders,
        total_orders=total_orders,
        pending_returns=pending_returns,
        pending_refunds=pending_refunds,
        total_sales=gross_sales_mtd,
        gross_sales=gross_sales_mtd,
        gross_sales_mtd=gross_sales_mtd,
        gross_sales_all_time=gross_sales_all_time,
        paid_revenue=paid_revenue_mtd,
        paid_revenue_mtd=paid_revenue_mtd,
        paid_revenue_all_time=paid_revenue_all_time,
        refunds_amount=refunds_amount,
        net_earnings=net_earnings,
        recent_orders=recent_orders_list,
        low_stock_items=low_stock_list,
    )


@router.get("/api/seller/categories", response_model=list[CategoryResponse])
def get_seller_categories(
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Return all centrally managed product categories for product assignment."""
    return db.query(Category).order_by(Category.name.asc()).all()


@router.post("/api/seller/upload-image", response_model=ImageUploadResponse)
async def upload_seller_product_image(
    file: UploadFile = File(...),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Securely upload a product image. Validates magic bytes, file size, and generates safe filename."""
    contents = await file.read(MAX_IMAGE_UPLOAD_BYTES + 1)
    if len(contents) > MAX_IMAGE_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File size exceeds the maximum allowable limit of 5MB.",
        )
    if len(contents) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    ext = detect_image_type(contents)
    if not ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image format. Supported formats are JPEG, PNG, WebP, and GIF.",
        )

    unique_suffix = f"{uuid.uuid4().hex}_{int(time.time())}"
    safe_filename = f"prod_{unique_suffix}.{ext}"

    dest_path = os.path.abspath(os.path.join(PRODUCT_UPLOAD_DIR, safe_filename))
    if not dest_path.startswith(os.path.abspath(PRODUCT_UPLOAD_DIR)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Illegal filename or destination path.",
        )

    try:
        with open(dest_path, "wb") as f:
            f.write(contents)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save image to disk.",
        )

    relative_url = f"/uploads/products/{safe_filename}"
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="PRODUCT",
        action="UPLOAD_IMAGE",
        entity_type="Media",
        entity_id=None,
        entity_name=safe_filename,
        new_values={"image_url": relative_url, "filename": safe_filename, "size_bytes": len(contents)},
    )
    db.commit()
    return ImageUploadResponse(
        image_url=relative_url,
        filename=safe_filename,
        message="Image uploaded successfully",
    )


@router.get("/api/seller/products")
def list_seller_products(
    category_id: int | None = Query(None, description="Filter by category ID"),
    is_active: bool | None = Query(None, description="Filter by active status"),
    search: str | None = Query(None, description="Search by product name or SKU"),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """List products belonging exclusively to the authenticated seller's boutique."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    offset = max(offset, 0) if isinstance(offset, int) else 0
    query = (
        db.query(Product, Category.name.label("category_name"))
        .join(Category, Product.category_id == Category.id)
        .filter(Product.seller_id == seller.seller_id)
    )

    if isinstance(category_id, int):
        query = query.filter(Product.category_id == category_id)
    if isinstance(is_active, bool):
        query = query.filter(Product.is_active == is_active)
    if isinstance(search, str) and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[Product.id],
            code_cols=[Product.sku],
            text_cols=[Product.name],
        )
        if search_clause is not None:
            query = query.filter(search_clause)

    total = query.count()
    rows = query.order_by(desc(Product.id)).offset(offset).limit(limit).all()

    prod_ids = [p.id for p, _ in rows]
    variant_stats = {}
    if prod_ids:
        v_rows = (
            db.query(
                ProductVariant.product_id,
                func.count(ProductVariant.id).label("count"),
                func.min(case((ProductVariant.is_active.is_(True), ProductVariant.price), else_=None)).label("min_price"),
                func.max(case((ProductVariant.is_active.is_(True), ProductVariant.price), else_=None)).label("max_price"),
            )
            .filter(ProductVariant.product_id.in_(prod_ids))
            .group_by(ProductVariant.product_id)
            .all()
        )
        for r in v_rows:
            variant_stats[r.product_id] = {
                "count": r.count,
                "min_price": float(r.min_price) if r.min_price is not None else None,
                "max_price": float(r.max_price) if r.max_price is not None else None,
            }

    products = [
        {
            "id": p.id,
            "seller_id": p.seller_id,
            "category_id": p.category_id,
            "category_name": cat_name,
            "name": p.name,
            "description": p.description,
            "price": (
                variant_stats.get(p.id, {}).get("min_price")
                if variant_stats.get(p.id, {}).get("min_price") is not None
                else p.price
            ),
            "sku": p.sku,
            "image_url": p.image_url,
            "images": p.images or ([] if not p.image_url else [p.image_url]),
            "stock_quantity": p.stock_quantity,
            "is_active": p.is_active,
            "variants_count": variant_stats.get(p.id, {}).get("count", 0),
            "min_variant_price": variant_stats.get(p.id, {}).get("min_price"),
            "max_variant_price": variant_stats.get(p.id, {}).get("max_price"),
            "moderation_status": getattr(p, "moderation_status", "APPROVED") or "APPROVED",
            "moderation_reason": getattr(p, "moderation_reason", None),
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        }
        for p, cat_name in rows
    ]

    return {"total": total, "products": products}


@router.post("/api/seller/products", status_code=status.HTTP_201_CREATED, response_model=ProductResponse)
def create_seller_product(
    product_data: ProductCreate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Add a new product to the seller's storefront."""
    if product_data.price <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Price must be a positive number greater than 0",
        )
    if product_data.stock_quantity < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Stock quantity cannot be negative",
        )

    # Verify assigned category exists
    cat = db.query(Category).filter(Category.id == product_data.category_id).first()
    if not cat:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Category with ID {product_data.category_id} does not exist",
        )

    imgs = [img.strip() for img in (product_data.images or []) if img and img.strip()]
    primary_img = imgs[0] if imgs else product_data.image_url
    if not imgs and primary_img:
        imgs = [primary_img]

    new_prod = Product(
        seller_id=seller.seller_id,
        category_id=product_data.category_id,
        name=product_data.name,
        description=product_data.description,
        price=product_data.price,
        cost_price=product_data.cost_price,
        sku=product_data.sku,
        image_url=primary_img,
        images=imgs,
        stock_quantity=product_data.stock_quantity,
        specifications=product_data.specifications or {},
        is_cod_eligible=product_data.is_cod_eligible if product_data.is_cod_eligible is not None else True,
        is_returnable=product_data.is_returnable if product_data.is_returnable is not None else True,
        return_window_days=product_data.return_window_days or 7,
        warranty_duration=product_data.warranty_duration,
        warranty_details=product_data.warranty_details,
        is_active=product_data.is_active,
        moderation_status="APPROVED",
    )
    db.add(new_prod)
    db.flush()

    # Enqueue transactional outbox job before commit
    search_sync.enqueue_product_sync(db, new_prod.id)

    # If product initialized with stock, record an audit adjustment log
    if product_data.stock_quantity > 0:
        log_adj = InventoryAdjustment(
            product_id=new_prod.id,
            seller_id=seller.seller_id,
            change_quantity=product_data.stock_quantity,
            previous_stock=0,
            new_stock=product_data.stock_quantity,
            reason="INITIAL_STOCK",
            notes="Initial stock recorded on product creation",
        )
        db.add(log_adj)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="PRODUCT",
        action="CREATE_PRODUCT",
        entity_type="Product",
        entity_id=new_prod.id,
        entity_name=new_prod.name,
        new_values={
            "name": new_prod.name,
            "sku": new_prod.sku,
            "category_id": new_prod.category_id,
            "price": float(new_prod.price),
            "cost_price": float(new_prod.cost_price) if new_prod.cost_price is not None else None,
            "stock": new_prod.stock_quantity,
            "description": new_prod.description,
            "image_url": new_prod.image_url,
            "specifications": new_prod.specifications or {},
            "warranty_duration": new_prod.warranty_duration,
            "warranty_details": new_prod.warranty_details,
            "is_cod_eligible": new_prod.is_cod_eligible,
            "is_returnable": new_prod.is_returnable,
            "return_window_days": new_prod.return_window_days,
        },
    )

    db.commit()
    db.refresh(new_prod)

    return ProductResponse(
        id=new_prod.id,
        seller_id=new_prod.seller_id,
        category_id=new_prod.category_id,
        category_name=cat.name,
        name=new_prod.name,
        description=new_prod.description,
        price=new_prod.price,
        cost_price=new_prod.cost_price,
        sku=new_prod.sku,
        image_url=new_prod.image_url,
        images=new_prod.images or [],
        stock_quantity=new_prod.stock_quantity,
        specifications=new_prod.specifications or {},
        is_cod_eligible=new_prod.is_cod_eligible,
        is_returnable=new_prod.is_returnable,
        return_window_days=new_prod.return_window_days,
        warranty_duration=new_prod.warranty_duration,
        warranty_details=new_prod.warranty_details,
        is_active=new_prod.is_active,
        moderation_status=new_prod.moderation_status,
        moderation_reason=new_prod.moderation_reason,
        variants=[],
        created_at=new_prod.created_at.isoformat() if new_prod.created_at else None,
        updated_at=new_prod.updated_at.isoformat() if new_prod.updated_at else None,
    )


@router.get("/api/seller/products/{product_id}", response_model=ProductResponse)
def get_seller_product(
    product_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve details for a single product owned by the seller."""
    prod = (
        db.query(Product)
        .filter(Product.id == product_id, Product.seller_id == seller.seller_id)
        .first()
    )
    if not prod:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found or does not belong to your shop",
        )

    cat = db.query(Category).filter(Category.id == prod.category_id).first()
    db_variants = (
        db.query(ProductVariant)
        .filter(ProductVariant.product_id == prod.id)
        .order_by(ProductVariant.id.asc())
        .all()
    )
    variants_list = []
    for v in db_variants:
        v_imgs = list(v.attributes.get("images") or []) if isinstance(v.attributes, dict) else []
        if not v_imgs and isinstance(v.attributes, dict):
            single_v_img = v.attributes.get("image_url") or v.attributes.get("image")
            if single_v_img:
                v_imgs = [str(single_v_img)]
        variants_list.append(
            ProductVariantItem(
                id=v.id,
                product_id=v.product_id,
                sku=v.sku,
                title=v.title,
                attributes=v.attributes or {},
                price=v.price,
                cost_price=v.cost_price,
                stock_quantity=v.stock_quantity,
                is_active=v.is_active,
                is_in_stock=(v.stock_quantity > 0),
                images=v_imgs,
            )
        )

    active_v_prices = [Decimal(str(v.price)) for v in variants_list if v.is_active and v.price > 0]
    if active_v_prices:
        min_p = min(active_v_prices)
        max_p = max(active_v_prices)
        has_vars = len(active_v_prices) > 1
    else:
        min_p = prod.price
        max_p = prod.price
        has_vars = False

    return ProductResponse(
        id=prod.id,
        seller_id=prod.seller_id,
        category_id=prod.category_id,
        category_name=cat.name if cat else None,
        name=prod.name,
        description=prod.description,
        price=prod.price,
        cost_price=prod.cost_price,
        sku=prod.sku,
        image_url=prod.image_url,
        images=prod.images or [],
        stock_quantity=prod.stock_quantity,
        specifications=prod.specifications or {},
        is_cod_eligible=prod.is_cod_eligible if prod.is_cod_eligible is not None else True,
        is_returnable=prod.is_returnable if prod.is_returnable is not None else True,
        return_window_days=prod.return_window_days or 7,
        warranty_duration=prod.warranty_duration,
        warranty_details=prod.warranty_details,
        is_active=prod.is_active,
        moderation_status=getattr(prod, "moderation_status", "APPROVED") or "APPROVED",
        moderation_reason=getattr(prod, "moderation_reason", None),
        min_price=min_p,
        max_price=max_p,
        has_variants=has_vars,
        variant_count=len(variants_list),
        variants=variants_list,
        created_at=prod.created_at.isoformat() if prod.created_at else None,
        updated_at=prod.updated_at.isoformat() if prod.updated_at else None,
    )


@router.patch("/api/seller/products/{product_id}", response_model=ProductResponse)
def update_seller_product(
    product_id: int,
    update_data: ProductUpdate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Update details of a product owned by the seller."""
    prod = (
        db.query(Product)
        .filter(Product.id == product_id, Product.seller_id == seller.seller_id)
        .with_for_update()
        .first()
    )
    if not prod:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found or does not belong to your shop",
        )

    prev_snapshot = {
        "name": prod.name,
        "sku": prod.sku,
        "category_id": prod.category_id,
        "price": float(prod.price),
        "cost_price": float(prod.cost_price) if prod.cost_price is not None else None,
        "stock": prod.stock_quantity,
        "is_active": prod.is_active,
        "description": prod.description,
        "image_url": prod.image_url,
        "images": prod.images or [],
        "specifications": prod.specifications or {},
        "warranty_duration": prod.warranty_duration,
        "warranty_details": prod.warranty_details,
        "is_cod_eligible": prod.is_cod_eligible,
        "is_returnable": prod.is_returnable,
        "return_window_days": prod.return_window_days,
    }

    if update_data.category_id is not None:
        cat = db.query(Category).filter(Category.id == update_data.category_id).first()
        if not cat:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Category with ID {update_data.category_id} does not exist",
            )
        prod.category_id = update_data.category_id

    if update_data.name is not None:
        prod.name = update_data.name
    if update_data.description is not None:
        prod.description = update_data.description
    if update_data.price is not None:
        if update_data.price <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Price must be a positive number greater than 0",
            )
        prod.price = update_data.price
    if update_data.sku is not None:
        prod.sku = update_data.sku
    if update_data.image_url is not None:
        if update_data.image_url != prod.image_url:
            old_image = prod.image_url
            prod.image_url = update_data.image_url
            cleanup_orphaned_product_image(db, old_image, exclude_product_id=prod.id)
    if update_data.images is not None:
        valid_imgs = [img.strip() for img in update_data.images if img and img.strip()]
        prod.images = valid_imgs
        flag_modified(prod, "images")
        if valid_imgs:
            prod.image_url = valid_imgs[0]
        elif update_data.image_url is None:
            prod.image_url = None
    if update_data.specifications is not None:
        prod.specifications = update_data.specifications
    if update_data.is_cod_eligible is not None:
        prod.is_cod_eligible = update_data.is_cod_eligible
    if update_data.is_returnable is not None:
        prod.is_returnable = update_data.is_returnable
    if update_data.return_window_days is not None:
        prod.return_window_days = update_data.return_window_days
    if update_data.warranty_duration is not None:
        prod.warranty_duration = update_data.warranty_duration
    if update_data.warranty_details is not None:
        prod.warranty_details = update_data.warranty_details
    if update_data.is_active is not None:
        prod.is_active = update_data.is_active
    if update_data.cost_price is not None:
        prod.cost_price = update_data.cost_price

    if _has_product_variants(db, prod.id, active_only=False):
        if update_data.stock_quantity is not None and update_data.stock_quantity != prod.stock_quantity:
            raise HTTPException(
                status_code=409,
                detail="This product uses variant inventory; adjust stock on its variants instead",
            )
        _sync_parent_stock_from_variants(db, prod)
        _sync_parent_price_from_variants(db, prod)
    elif update_data.stock_quantity is not None:
        if update_data.stock_quantity < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Stock quantity cannot be negative",
            )
        if update_data.stock_quantity != prod.stock_quantity:
            diff = update_data.stock_quantity - prod.stock_quantity
            prev = prod.stock_quantity
            prod.stock_quantity = update_data.stock_quantity
            log_adj = InventoryAdjustment(
                product_id=prod.id,
                seller_id=seller.seller_id,
                change_quantity=diff,
                previous_stock=prev,
                new_stock=update_data.stock_quantity,
                reason="MANUAL_EDIT",
                notes="Direct stock edit in product details",
            )
            db.add(log_adj)

    new_snapshot = {
        "name": prod.name,
        "sku": prod.sku,
        "category_id": prod.category_id,
        "price": float(prod.price),
        "cost_price": float(prod.cost_price) if prod.cost_price is not None else None,
        "stock": prod.stock_quantity,
        "is_active": prod.is_active,
        "description": prod.description,
        "image_url": prod.image_url,
        "images": prod.images or [],
        "specifications": prod.specifications or {},
        "warranty_duration": prod.warranty_duration,
        "warranty_details": prod.warranty_details,
        "is_cod_eligible": prod.is_cod_eligible,
        "is_returnable": prod.is_returnable,
        "return_window_days": prod.return_window_days,
    }

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="PRODUCT",
        action="UPDATE_PRODUCT",
        entity_type="Product",
        entity_id=prod.id,
        entity_name=prod.name,
        previous_values=prev_snapshot,
        new_values=new_snapshot,
    )

    # Enqueue transactional outbox job before commit
    search_sync.enqueue_product_sync(db, prod.id)

    db.commit()
    db.refresh(prod)

    cat = db.query(Category).filter(Category.id == prod.category_id).first()
    db_variants = (
        db.query(ProductVariant)
        .filter(ProductVariant.product_id == prod.id)
        .order_by(ProductVariant.id.asc())
        .all()
    )
    variants_list = []
    for v in db_variants:
        v_imgs = list(v.attributes.get("images") or []) if isinstance(v.attributes, dict) else []
        if not v_imgs and isinstance(v.attributes, dict):
            single_v_img = v.attributes.get("image_url") or v.attributes.get("image")
            if single_v_img:
                v_imgs = [str(single_v_img)]
        variants_list.append(
            ProductVariantItem(
                id=v.id,
                product_id=v.product_id,
                sku=v.sku,
                title=v.title,
                attributes=v.attributes or {},
                price=v.price,
                cost_price=v.cost_price,
                stock_quantity=v.stock_quantity,
                is_active=v.is_active,
                is_in_stock=(v.stock_quantity > 0),
                images=v_imgs,
            )
        )

    active_v_prices = [Decimal(str(v.price)) for v in variants_list if v.is_active and v.price > 0]
    if active_v_prices:
        min_p = min(active_v_prices)
        max_p = max(active_v_prices)
        has_vars = len(active_v_prices) > 1
    else:
        min_p = prod.price
        max_p = prod.price
        has_vars = False

    return ProductResponse(
        id=prod.id,
        seller_id=prod.seller_id,
        category_id=prod.category_id,
        category_name=cat.name if cat else None,
        name=prod.name,
        description=prod.description,
        price=prod.price,
        cost_price=prod.cost_price,
        sku=prod.sku,
        image_url=prod.image_url,
        images=prod.images or [],
        stock_quantity=prod.stock_quantity,
        specifications=prod.specifications or {},
        is_cod_eligible=prod.is_cod_eligible if prod.is_cod_eligible is not None else True,
        is_returnable=prod.is_returnable if prod.is_returnable is not None else True,
        return_window_days=prod.return_window_days or 7,
        warranty_duration=prod.warranty_duration,
        warranty_details=prod.warranty_details,
        is_active=prod.is_active,
        moderation_status=getattr(prod, "moderation_status", "APPROVED") or "APPROVED",
        moderation_reason=getattr(prod, "moderation_reason", None),
        min_price=min_p,
        max_price=max_p,
        has_variants=has_vars,
        variant_count=len(variants_list),
        variants=variants_list,
        created_at=prod.created_at.isoformat() if prod.created_at else None,
        updated_at=prod.updated_at.isoformat() if prod.updated_at else None,
    )


@router.delete("/api/seller/products/{product_id}", response_model=MessageResponse)
def delete_seller_product(
    product_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Safely delete or deactivate a product owned by the seller.

    Ensures the deletion transaction is atomic and cleans up uploaded media files
    only after successful database deletion.
    """
    prod = (
        db.query(Product)
        .filter(Product.id == product_id, Product.seller_id == seller.seller_id)
        .first()
    )
    if not prod:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found or does not belong to your shop",
        )

    # Check if product is referenced in order items or returns
    has_orders = db.query(OrderItem).filter(OrderItem.product_id == prod.id).first()
    if has_orders:
        prod.is_active = False
        search_sync.enqueue_product_removal(db, prod.id)
        log_seller_activity(
            db=db,
            seller_id=seller.seller_id,
            actor_id=seller.user.id,
            category="PRODUCT",
            action="DEACTIVATE_PRODUCT",
            entity_type="Product",
            entity_id=prod.id,
            entity_name=prod.name,
            previous_values={"is_active": True},
            new_values={"is_active": False, "reason": "Deactivated due to existing order history"},
        )
        db.commit()
        return {"message": "Product has existing order history; successfully deactivated rather than hard-deleted."}

    old_img = prod.image_url
    prod_id = prod.id
    prod_name_snap = prod.name
    prod_sku_snap = prod.sku
    prod_price_snap = float(prod.price)

    try:
        # 1. Clean up associated inventory adjustment logs
        db.query(InventoryAdjustment).filter(InventoryAdjustment.product_id == prod_id).delete()
        log_seller_activity(
            db=db,
            seller_id=seller.seller_id,
            actor_id=seller.user.id,
            category="PRODUCT",
            action="DELETE_PRODUCT",
            entity_type="Product",
            entity_id=prod_id,
            entity_name=prod_name_snap,
            previous_values={"name": prod_name_snap, "sku": prod_sku_snap, "price": prod_price_snap},
        )
        # 2. Delete product entity
        db.delete(prod)
        # 3. Enqueue transactional outbox job before commit
        search_sync.enqueue_product_removal(db, prod_id)
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete product: {str(e)}",
        )

    # 4. Clean up orphaned media file strictly after successful database deletion
    cleanup_orphaned_product_image(db, old_img, exclude_product_id=prod_id)
    return {"message": "Product deleted successfully"}


class BulkPriceUpdatePayload(BaseModel):
    category_id: int | None = None
    percentage_change: float | None = None
    fixed_change: float | None = None


@router.post("/api/seller/products/bulk-price-preview")
def bulk_price_update_preview(
    payload: BulkPriceUpdatePayload,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Preview all products and variants affected by bulk price update across full seller catalog."""
    query = (
        db.query(Product, Category.name.label("category_name"))
        .outerjoin(Category, Product.category_id == Category.id)
        .filter(Product.seller_id == seller.seller_id)
    )
    if payload.category_id is not None:
        query = query.filter(Product.category_id == payload.category_id)

    products = query.order_by(Product.name.asc()).all()

    items = []
    has_invalid_price = False
    invalid_count = 0

    pct = payload.percentage_change
    fix = payload.fixed_change
    has_change = (pct is not None and pct != 0) or (fix is not None and fix != 0)

    for prod, cat_name in products:
        current_price = float(prod.price)
        if pct is not None and pct != 0:
            new_price = round(current_price * (1 + pct / 100.0), 2)
        elif fix is not None and fix != 0:
            new_price = round(current_price + fix, 2)
        else:
            new_price = current_price

        diff = round(new_price - current_price, 2) if has_change else 0.0
        is_invalid = bool(has_change and new_price <= 0)

        variants = db.query(ProductVariant).filter(ProductVariant.product_id == prod.id).all()
        active_vars = [v for v in variants if v.is_active and v.price is not None and v.price > 0]
        if active_vars:
            current_price = min(float(v.price) for v in active_vars)
            if pct is not None and pct != 0:
                new_price = round(current_price * (1 + pct / 100.0), 2)
            elif fix is not None and fix != 0:
                new_price = round(current_price + fix, 2)
            else:
                new_price = current_price
            diff = round(new_price - current_price, 2) if has_change else 0.0
            is_invalid = bool(has_change and new_price <= 0)

        for var in variants:
            if var.price is not None and has_change:
                v_curr = float(var.price)
                if pct is not None and pct != 0:
                    v_new = round(v_curr * (1 + pct / 100.0), 2)
                else:
                    v_new = round(v_curr + (fix or 0.0), 2)
                if v_new <= 0:
                    is_invalid = True
                    break

        if is_invalid:
            has_invalid_price = True
            invalid_count += 1

        items.append({
            "id": prod.id,
            "name": prod.name,
            "sku": prod.sku,
            "image_url": prod.image_url,
            "category_name": cat_name or "",
            "category_id": prod.category_id,
            "current_price": current_price,
            "new_price": new_price,
            "diff": diff,
            "is_invalid": is_invalid,
            "variants_count": len(variants),
        })

    return {
        "total_affected": len(items),
        "items": items,
        "has_invalid_price": has_invalid_price,
        "invalid_count": invalid_count,
    }


@router.post("/api/seller/products/bulk-price-update")
def bulk_update_product_prices(
    payload: BulkPriceUpdatePayload,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Bulk update prices for seller's products by percentage or fixed amount with strict validation."""
    if payload.percentage_change is None and payload.fixed_change is None:
        raise HTTPException(status_code=400, detail="Must provide percentage_change or fixed_change.")
    if payload.percentage_change == 0 or payload.fixed_change == 0:
        raise HTTPException(status_code=400, detail="Adjustment value must be non-zero.")

    # Scope strictly to authenticated seller
    query = db.query(Product).filter(Product.seller_id == seller.seller_id)
    if payload.category_id is not None:
        query = query.filter(Product.category_id == payload.category_id)
    products = query.all()

    if not products:
        return {"message": "No eligible products found matching criteria.", "updated_count": 0}

    # Pre-validate all affected products and their variants before making any changes
    validated_updates = []
    for prod in products:
        current_price = float(prod.price)
        if payload.percentage_change is not None:
            new_price = round(current_price * (1 + payload.percentage_change / 100.0), 2)
        elif payload.fixed_change is not None:
            new_price = round(current_price + payload.fixed_change, 2)
        else:
            continue

        if new_price <= 0:
            raise HTTPException(
                status_code=400,
                detail=f"Adjustment results in zero or negative price (₹{new_price:.2f}) for '{prod.name}'. Operation cancelled.",
            )

        # Check variants
        variants = db.query(ProductVariant).filter(ProductVariant.product_id == prod.id).all()
        variant_updates = []
        for var in variants:
            if var.price is not None:
                v_curr = float(var.price)
                if payload.percentage_change is not None:
                    v_new = round(v_curr * (1 + payload.percentage_change / 100.0), 2)
                else:
                    v_new = round(v_curr + (payload.fixed_change or 0.0), 2)
                if v_new <= 0:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Adjustment results in zero or negative price (₹{v_new:.2f}) for variant '{var.title or var.sku}'. Operation cancelled.",
                    )
                variant_updates.append((var, v_new))

        # For variant-backed products, parent price must represent the minimum active variant price
        if variant_updates:
            active_v_prices = [v_new for var, v_new in variant_updates if var.is_active and v_new > 0]
            if active_v_prices:
                new_price = min(active_v_prices)

        validated_updates.append((prod, new_price, variant_updates))

    # Apply all updates in a single atomic database transaction
    try:
        updated_count = 0
        for prod, new_price, var_updates in validated_updates:
            prod.price = new_price
            for var, v_new in var_updates:
                var.price = v_new
            search_sync.enqueue_product_sync(db, prod.id)
            updated_count += 1

        if updated_count > 0:
            log_seller_activity(
                db=db,
                seller_id=seller.seller_id,
                actor_id=seller.user.id,
                category="PRODUCT",
                action="BULK_PRICE_UPDATE",
                entity_type="Product",
                entity_id=None,
                entity_name=f"{updated_count} products",
                new_values={
                    "category_id": payload.category_id,
                    "pct": payload.percentage_change,
                    "fixed": payload.fixed_change,
                    "updated_count": updated_count,
                },
            )

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Bulk price update transaction failure: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="Failed to update product prices due to a database error. All changes were rolled back.",
        )

    return {"message": f"Successfully updated prices for {updated_count} products.", "updated_count": updated_count}


@router.get("/api/seller/inventory")
def list_seller_inventory(
    page: int = Query(1, ge=1, description="1-based page number"),
    limit: int = Query(10, ge=1, le=10, description="Inventory items per page (fixed at 10)"),
    search: str | None = Query(None, description="Search product name or SKU"),
    stock_status: str | None = Query(None, description="ALL, LOW_STOCK, or OUT_OF_STOCK"),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve a filtered page of inventory belonging to the authenticated seller."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    page = max(page, 1) if isinstance(page, int) else 1
    query = (
        db.query(Product, Category.name.label("category_name"))
        .join(Category, Product.category_id == Category.id)
        .filter(Product.seller_id == seller.seller_id)
    )
    if search and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[Product.id],
            code_cols=[Product.sku],
            text_cols=[Product.name],
        )
        if search_clause is not None:
            query = query.filter(search_clause)
    if stock_status and stock_status.upper() != "ALL":
        normalized_stock_status = stock_status.upper()
        if normalized_stock_status == "LOW_STOCK":
            query = query.filter(Product.stock_quantity.between(1, 5))
        elif normalized_stock_status == "OUT_OF_STOCK":
            query = query.filter(Product.stock_quantity == 0)
        else:
            raise HTTPException(status_code=400, detail="Invalid stock_status. Allowed values: ALL, LOW_STOCK, OUT_OF_STOCK")

    total = query.count()
    all_total, low_stock_total, out_of_stock_total = (
        db.query(
            func.count(Product.id),
            func.coalesce(func.sum(case((Product.stock_quantity.between(1, 5), 1), else_=0)), 0),
            func.coalesce(func.sum(case((Product.stock_quantity == 0, 1), else_=0)), 0),
        )
        .filter(Product.seller_id == seller.seller_id)
        .one()
    )
    rows = query.order_by(Product.stock_quantity.asc(), Product.id.asc()).offset((page - 1) * limit).limit(limit).all()

    prod_ids = [p.id for p, _ in rows]
    variant_counts = {}
    if prod_ids:
        variant_counts = dict(
            db.query(ProductVariant.product_id, func.count(ProductVariant.id))
            .filter(ProductVariant.product_id.in_(prod_ids))
            .group_by(ProductVariant.product_id)
            .all()
        )

    inventory_items = []
    for p, cat_name in rows:
        v_count = variant_counts.get(p.id, 0)
        inventory_items.append({
            "id": p.id,
            "name": p.name,
            "sku": p.sku or "N/A",
            "category_name": cat_name,
            "price": float(round(p.price, 2)) if p.price is not None else 0.0,
            "stock_quantity": p.stock_quantity,
            "is_active": p.is_active,
            "has_variants": v_count > 0,
            "variants_count": v_count,
            "is_low_stock": p.stock_quantity <= 5 and p.stock_quantity > 0,
            "is_out_of_stock": p.stock_quantity == 0,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        })

    return {
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": (total + limit - 1) // limit,
        "all_total": all_total,
        "low_stock_total": low_stock_total,
        "out_of_stock_total": out_of_stock_total,
        "inventory": inventory_items,
    }


@router.post("/api/seller/inventory/{product_id}/adjust", response_model=InventoryAdjustmentResponse)
def adjust_inventory_stock(
    product_id: int,
    adj_data: InventoryAdjustmentCreate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Adjust product inventory count (restock or deduction) and log an audit trail."""
    locked_products, _ = lock_products_and_variants_ordered(db, [product_id])
    prod = locked_products.get(product_id)
    if not prod or prod.seller_id != seller.seller_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found or does not belong to your shop",
        )

    if _has_product_variants(db, prod.id):
        raise HTTPException(
            status_code=409,
            detail="This product uses variant inventory; adjust stock on its variants instead",
        )
    if adj_data.change_quantity == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Adjustment quantity cannot be zero",
        )

    new_stock = prod.stock_quantity + adj_data.change_quantity
    if new_stock < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Insufficient inventory. Current stock is {prod.stock_quantity}, deduction of {-adj_data.change_quantity} would result in negative stock.",
        )

    previous_stock = prod.stock_quantity
    prod.stock_quantity = new_stock

    log_entry = InventoryAdjustment(
        product_id=prod.id,
        seller_id=seller.seller_id,
        change_quantity=adj_data.change_quantity,
        previous_stock=previous_stock,
        new_stock=new_stock,
        reason=adj_data.reason.upper(),
        notes=adj_data.notes,
    )
    db.add(log_entry)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="INVENTORY",
        action="ADJUST_STOCK",
        entity_type="Product",
        entity_id=prod.id,
        entity_name=prod.name,
        previous_values={"stock": previous_stock},
        new_values={"stock": new_stock, "change": adj_data.change_quantity},
        reason=adj_data.reason.upper(),
    )

    # Enqueue transactional outbox job before commit
    search_sync.enqueue_product_sync(db, prod.id)

    db.commit()
    db.refresh(log_entry)

    return InventoryAdjustmentResponse(
        id=log_entry.id,
        product_id=log_entry.product_id,
        product_name=prod.name,
        seller_id=log_entry.seller_id,
        change_quantity=log_entry.change_quantity,
        previous_stock=log_entry.previous_stock,
        new_stock=log_entry.new_stock,
        reason=log_entry.reason,
        notes=log_entry.notes,
        created_at=log_entry.created_at.isoformat() if log_entry.created_at else None,
    )


@router.get("/api/seller/inventory/adjustments", response_model=list[InventoryAdjustmentResponse])
def get_inventory_adjustments(
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve audit trail of past stock adjustments for the seller's catalog."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    rows = (
        db.query(InventoryAdjustment, Product.name.label("product_name"))
        .join(Product, InventoryAdjustment.product_id == Product.id)
        .filter(InventoryAdjustment.seller_id == seller.seller_id)
        .order_by(desc(InventoryAdjustment.id))
        .offset(offset)
        .limit(limit)
        .all()
    )

    return [
        InventoryAdjustmentResponse(
            id=adj.id,
            product_id=adj.product_id,
            product_name=prod_name,
            seller_id=adj.seller_id,
            change_quantity=adj.change_quantity,
            previous_stock=adj.previous_stock,
            new_stock=adj.new_stock,
            reason=adj.reason,
            notes=adj.notes,
            created_at=adj.created_at.isoformat() if adj.created_at else None,
        )
        for adj, prod_name in rows
    ]


@router.get("/api/seller/orders", response_model=SellerOrdersListResponse)
def list_seller_orders(
    status: str | None = Query(None, description="Filter by fulfillment status"),
    payment_status: str | None = Query(None, description="Filter by payment status"),
    search: str | None = Query(None, description="Search by customer name, email, or product"),
    start_date: str | None = Query(None, description="Filter orders created on or after date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Filter orders created on or before date (YYYY-MM-DD)"),
    order_date: str | None = Query(None, description="Filter orders created on a specific date (YYYY-MM-DD)"),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve orders containing line items belonging to the authenticated seller."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    offset = max(offset, 0) if isinstance(offset, int) else 0
    query = (
        db.query(OrderItem, Order, Product)
        .join(Order, OrderItem.order_id == Order.id)
        .outerjoin(Product, OrderItem.product_id == Product.id)
        .filter(OrderItem.seller_id == seller.seller_id)
    )

    if isinstance(status, str) and status.upper() != "ALL":
        normalized = status.upper().strip()
        if normalized in ("AWAITING_FULFILLMENT", "UNFULFILLED", "ACTION_REQUIRED"):
            query = query.filter(OrderItem.fulfillment_status.in_(["PENDING", "PROCESSING", "READY_TO_SHIP"]))
        elif normalized == "NON_CANCELLED":
            query = query.filter(
                func.coalesce(OrderItem.fulfillment_status, "").notin_(["CANCELLED", "cancelled"]),
                func.coalesce(Order.status, "").notin_(["CANCELLED", "cancelled"])
            )
        elif "," in normalized:
            statuses = [s.strip() for s in normalized.split(",") if s.strip()]
            query = query.filter(OrderItem.fulfillment_status.in_(statuses))
        else:
            query = query.filter(OrderItem.fulfillment_status == normalized)

    if isinstance(payment_status, str) and payment_status.upper() != "ALL":
        query = query.filter(Order.payment_status == payment_status.upper().strip())

    effective_start = order_date if isinstance(order_date, str) and order_date.strip() else (start_date if isinstance(start_date, str) and start_date.strip() else None)
    effective_end = order_date if isinstance(order_date, str) and order_date.strip() else (end_date if isinstance(end_date, str) and end_date.strip() else None)

    if isinstance(effective_start, str) and effective_start.strip():
        s_d = _parse_date_input(effective_start)
        if s_d is not None:
            s_dt, _ = get_period_datetime_bounds(s_d, s_d)
            if s_dt is not None:
                query = query.filter(Order.created_at >= s_dt)

    if isinstance(effective_end, str) and effective_end.strip():
        e_d = _parse_date_input(effective_end)
        if e_d is not None:
            _, e_dt = get_period_datetime_bounds(e_d, e_d)
            if e_dt is not None:
                query = query.filter(Order.created_at <= e_dt)

    if isinstance(search, str) and search.strip():
        query = apply_search_with_encrypted_text(
            query,
            search,
            id_col=OrderItem.id,
            id_cols=[Order.id, OrderItem.id],
            code_cols=[Order.order_number, Product.sku, OrderItem.tracking_number],
            text_cols=[
                Order.customer_email,
                Order.shipping_city,
                Order.shipping_state,
                Product.name,
                OrderItem.carrier_name,
            ],
            encrypted_text_cols=[Order.customer_name],
        )

    limit_val = limit if isinstance(limit, int) else 50
    offset_val = offset if isinstance(offset, int) else 0

    total = query.count()
    rows = query.order_by(desc(OrderItem.id)).offset(offset_val).limit(limit_val).all()

    orders_list = [
        {
            "id": item.id,
            "order_id": order.id,
            "order_number": order.order_number,
            "product_id": product.id if product else item.product_id,
            "product_name": product.name if product else (item.product_name_snapshot or "Unknown Product"),
            "product_image": product.image_url if product else None,
            "quantity": item.quantity,
            "price_at_purchase": float(round(item.price_at_purchase, 2)) if item.price_at_purchase is not None else 0.0,
            "total_item_price": float(round(Decimal(str(item.quantity)) * Decimal(str(item.price_at_purchase)), 2)) if item.price_at_purchase is not None else 0.0,
            "fulfillment_status": item.fulfillment_status,
            "tracking_number": item.tracking_number,
            "order_date": order.created_at.isoformat() if order.created_at else None,
            "customer_name": order.customer_name,
            "customer_email": order.customer_email,
            "shipping_address": order.shipping_address,
            "shipping_city": order.shipping_city,
            "shipping_state": order.shipping_state,
            "payment_status": order.payment_status,
            "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        }
        for item, order, product in rows
    ]

    return {"total": total, "orders": orders_list}


@router.patch("/api/seller/orders/{order_item_id}/fulfillment", response_model=SellerOrderItemResponse)
def update_order_fulfillment(
    order_item_id: int,
    fulfillment_data: OrderItemFulfillmentUpdate,
    background_tasks: BackgroundTasks = None,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Update fulfillment progression for an item owned by the seller."""
    item = (
        db.query(OrderItem)
        .filter(OrderItem.id == order_item_id, OrderItem.seller_id == seller.seller_id)
        .first()
    )
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order item not found or does not belong to your shop",
        )

    target = fulfillment_data.fulfillment_status
    current = item.fulfillment_status

    validate_transition(
        "OrderItem",
        current,
        target,
        ORDER_ITEM_TRANSITIONS,
        allow_same_state=True,
        status_code=status.HTTP_400_BAD_REQUEST,
    )

    order = (
        db.query(Order)
        .filter(Order.id == item.order_id)
        .with_for_update()
        .first()
    )
    if not order:
        raise HTTPException(status_code=409, detail="Order no longer exists")
    if (
        order.payment_method == "PREPAID_PENDING"
        and order.payment_status != "PAID"
        and target != "CANCELLED"
    ):
        raise HTTPException(status_code=409, detail="This order is awaiting verified prepaid payment and cannot be fulfilled")
    item = (
        db.query(OrderItem)
        .filter(OrderItem.id == order_item_id, OrderItem.seller_id == seller.seller_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Order item not found")
    current = item.fulfillment_status
    validate_transition(
        "OrderItem",
        current,
        target,
        ORDER_ITEM_TRANSITIONS,
        allow_same_state=True,
        status_code=status.HTTP_400_BAD_REQUEST,
    )

    sync_product_id = None
    is_cancelled_transition = (target == "CANCELLED" and current != "CANCELLED")
    if is_cancelled_transition:
        raw_reason = getattr(fulfillment_data, "cancellation_reason", None)
        reason_clean = (
            raw_reason.strip()
            if raw_reason and isinstance(raw_reason, str) and raw_reason.strip()
            else "Item cancelled by seller (unable to fulfill)"
        )
        item.cancellation_reason = reason_clean
        sync_product_id = _restore_order_item_inventory(db, item, order, "ORDER_CANCELLED")
        if order.payment_status == "PAID":
            existing_ref = db.query(RefundRequest).filter(RefundRequest.order_item_id == item.id).first()
            if not existing_ref:
                db.add(
                    RefundRequest(
                        order_item_id=item.id,
                        seller_id=item.seller_id,
                        buyer_id=order.buyer_id,
                        amount=item.subtotal or (item.price_at_purchase * item.quantity),
                        reason=f"Item cancelled by seller: {reason_clean}",
                        status="REQUESTED",
                    )
                )

    is_shipped_transition = (target == "SHIPPED" and current != "SHIPPED")
    is_delivered_transition = (target == "DELIVERED" and current != "DELIVERED")
    now = datetime.now(timezone.utc)
    if target == "SHIPPED" and current != "SHIPPED" and item.shipped_at is None:
        item.shipped_at = now
    if target == "DELIVERED" and current != "DELIVERED" and item.delivered_at is None:
        item.delivered_at = now
    prev_tracking = item.tracking_number
    prev_carrier = item.carrier_name
    item.fulfillment_status = target
    if fulfillment_data.tracking_number is not None:
        item.tracking_number = fulfillment_data.tracking_number
    if fulfillment_data.carrier_name is not None:
        item.carrier_name = fulfillment_data.carrier_name

    order_items = (
        db.query(OrderItem)
        .filter(OrderItem.order_id == order.id)
        .order_by(OrderItem.id.asc())
        .all()
    )
    _refresh_order_status(order, order_items)
    if sync_product_id is not None:
        search_sync.enqueue_product_sync(db, sync_product_id)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="ORDER",
        action="UPDATE_FULFILLMENT",
        entity_type="OrderItem",
        entity_id=item.id,
        entity_name=f"Order #{order.order_number}",
        previous_values={"status": current, "tracking": prev_tracking, "carrier": prev_carrier},
        new_values={"status": target, "tracking": item.tracking_number, "carrier": item.carrier_name},
    )

    emit_after_commit(
        db,
        order_channel(order.id),
        "order.updated",
        order.id,
        {"status": order.status, "order_item_id": item.id, "item_status": target},
    )
    emit_after_commit(
        db,
        seller_channel(seller.seller_id),
        "order.item_updated",
        item.id,
        {"order_id": order.id, "status": target},
    )
    db.commit()
    db.refresh(item)

    product = db.query(Product).filter(Product.id == item.product_id).first()

    # Schedule buyer notification strictly post-commit when seller cancels an item
    if is_cancelled_transition and background_tasks is not None:
        buyer = db.query(User).filter(User.id == order.buyer_id).first() if order.buyer_id else None
        customer_name_snap = str(order.customer_name or (buyer.name if buyer else "Customer")).strip()
        customer_email_snap = str(order.customer_email or (buyer.email if buyer else "")).strip()
        order_num_snap = str(order.order_number or f"MH-ORD-{order.id}")
        item_name_snap = str(item.product_name_snapshot or (product.name if product else "Ordered Item"))
        shop_name_snap = str(seller.shop_name or "Merchant")
        reason_snap = str(item.cancellation_reason or "Item cancelled by seller (unable to fulfill)")
        if customer_email_snap:
            background_tasks.add_task(
                send_order_cancellation_notification,
                customer_name=customer_name_snap,
                customer_email=customer_email_snap,
                order_number=order_num_snap,
                cancellation_reason=reason_snap,
                order_id=order.id,
                order_item_id=item.id,
                item_name=item_name_snap,
                quantity=item.quantity,
                shop_name=shop_name_snap,
            )

    # Schedule buyer shipping notification strictly post-commit on genuine transition to SHIPPED
    if is_shipped_transition and background_tasks is not None:
        buyer = db.query(User).filter(User.id == order.buyer_id).first() if order.buyer_id else None
        customer_name_snap = str(order.customer_name or (buyer.name if buyer else "Customer")).strip()
        customer_email_snap = str(order.customer_email or (buyer.email if buyer else "")).strip()
        order_num_snap = str(order.order_number or f"MH-ORD-{order.id}")
        item_name_snap = str(item.product_name_snapshot or (product.name if product else "Ordered Item"))
        carrier_name_snap = str(item.carrier_name or "Standard Courier")
        tracking_number_snap = str(item.tracking_number or "Pending")
        if customer_email_snap:
            background_tasks.add_task(
                send_order_shipped_notification,
                customer_name=customer_name_snap,
                customer_email=customer_email_snap,
                order_number=order_num_snap,
                item_name=item_name_snap,
                carrier_name=carrier_name_snap,
                tracking_number=tracking_number_snap,
                order_item_id=item.id,
                order_id=order.id,
            )

    # Schedule buyer delivery notification strictly post-commit on genuine transition to DELIVERED
    if is_delivered_transition and background_tasks is not None:
        buyer = db.query(User).filter(User.id == order.buyer_id).first() if order.buyer_id else None
        customer_name_snap = str(order.customer_name or (buyer.name if buyer else "Customer")).strip()
        customer_email_snap = str(order.customer_email or (buyer.email if buyer else "")).strip()
        order_num_snap = str(order.order_number or f"MH-ORD-{order.id}")
        item_name_snap = str(item.product_name_snapshot or (product.name if product else "Ordered Item"))
        carrier_name_snap = str(item.carrier_name or "Standard Courier")
        tracking_number_snap = str(item.tracking_number or "Pending")
        delivery_date_snap = (item.delivered_at or now).strftime("%B %d, %Y")
        if customer_email_snap:
            background_tasks.add_task(
                send_order_delivered_notification,
                customer_name=customer_name_snap,
                customer_email=customer_email_snap,
                order_number=order_num_snap,
                item_name=item_name_snap,
                delivery_date=delivery_date_snap,
                carrier_name=carrier_name_snap,
                tracking_number=tracking_number_snap,
                order_item_id=item.id,
                order_id=order.id,
            )

    return SellerOrderItemResponse(
        id=item.id,
        order_id=order.id,
        product_id=product.id if product else item.product_id,
        product_name=product.name if product else "Unknown Product",
        product_image=product.image_url if product else None,
        quantity=item.quantity,
        price_at_purchase=item.price_at_purchase,
        total_item_price=Decimal(str(item.quantity)) * Decimal(str(item.price_at_purchase)),
        fulfillment_status=item.fulfillment_status,
        tracking_number=item.tracking_number,
        carrier_name=item.carrier_name,
        order_date=order.created_at.isoformat() if order.created_at else None,
        customer_name=order.customer_name,
        customer_email=order.customer_email,
        shipping_address=order.shipping_address,
        payment_status=order.payment_status,
        updated_at=item.updated_at.isoformat() if item.updated_at else None,
    )


@router.get("/api/seller/returns")
def list_seller_returns(
    status: str | None = Query(None, description="Status filter: ALL, PENDING, ACCEPTED, REJECTED, COMPLETED"),
    request_type: str | None = Query(None, description="RETURN, EXCHANGE, or REPLACEMENT"),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve the seller's return, exchange, and replacement requests."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    offset = max(offset, 0) if isinstance(offset, int) else 0
    query = (
        db.query(ReturnRequest, OrderItem, Product, User)
        .join(OrderItem, ReturnRequest.order_item_id == OrderItem.id)
        .join(Product, OrderItem.product_id == Product.id)
        .join(User, ReturnRequest.buyer_id == User.id)
        .options(joinedload(ReturnRequest.pickup))
        .filter(ReturnRequest.seller_id == seller.seller_id)
    )

    if isinstance(status, str) and status.upper() != "ALL":
        query = query.filter(ReturnRequest.status == status.upper())
    if isinstance(request_type, str) and request_type.upper() != "ALL":
        if request_type.upper() not in ("RETURN", "EXCHANGE", "REPLACEMENT"):
            raise HTTPException(status_code=422, detail="Unsupported request type")
        query = query.filter(ReturnRequest.request_type == request_type.upper())

    total = query.count()
    rows = query.order_by(desc(ReturnRequest.id)).offset(offset).limit(limit).all()
    returns_list = [_return_payload(ret, item, product, buyer) for ret, item, product, buyer in rows]

    return {"total": total, "returns": returns_list}


@router.patch("/api/seller/returns/{return_id}", response_model=SellerReturnResponse)
def review_return_request(
    return_id: int,
    decision: ReturnStatusUpdate,
    background_tasks: BackgroundTasks = None,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Accept or reject a request without prematurely restocking returned goods."""
    ret = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.id == return_id, ReturnRequest.seller_id == seller.seller_id)
        .with_for_update()
        .first()
    )
    if not ret:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Return request not found or does not belong to your shop",
        )

    validate_transition(
        "ReturnRequest",
        ret.status,
        decision.status,
        RETURN_REQUEST_TRANSITIONS,
        status_code=409,
    )
    if decision.status == "REJECTED" and not (decision.seller_notes or "").strip():
        raise HTTPException(status_code=422, detail="A rejection note is required")

    item = (
        db.query(OrderItem)
        .filter(OrderItem.id == ret.order_item_id)
        .with_for_update()
        .first()
    )
    if not item:
        raise HTTPException(status_code=409, detail="Original order item no longer exists")

    order = db.query(Order).filter(Order.id == item.order_id).first()
    buyer = db.query(User).filter(User.id == ret.buyer_id).first()
    product = db.query(Product).filter(Product.id == item.product_id).first()

    try:
        if decision.status == "ACCEPTED":
            if ret.request_type in ("EXCHANGE", "REPLACEMENT"):
                _change_replacement_stock(db, ret, item, -ret.quantity)
                ret.inventory_reserved = True
            if not order:
                raise HTTPException(status_code=409, detail="Original order no longer exists")
            existing_pickup = (
                db.query(ReturnPickup)
                .filter(ReturnPickup.return_request_id == ret.id)
                .with_for_update()
                .first()
            )
            if existing_pickup:
                existing_pickup.pickup_mode = "MANUAL"
                existing_pickup.status = "NOT_SCHEDULED"
                existing_pickup.pickup_name = order.customer_name
                existing_pickup.pickup_phone = order.shipping_phone
                existing_pickup.pickup_address = order.shipping_address
                existing_pickup.pickup_city = order.shipping_city
                existing_pickup.pickup_state = order.shipping_state
                existing_pickup.pickup_pincode = order.shipping_pincode
                ret.pickup = existing_pickup
            else:
                ret.pickup = ReturnPickup(
                    return_request_id=ret.id,
                    pickup_mode="MANUAL",
                    status="NOT_SCHEDULED",
                    pickup_name=order.customer_name,
                    pickup_phone=order.shipping_phone,
                    pickup_address=order.shipping_address,
                    pickup_city=order.shipping_city,
                    pickup_state=order.shipping_state,
                    pickup_pincode=order.shipping_pincode,
                )
            ret.status = "ACCEPTED"
        else:
            ret.status = "REJECTED"
        ret.seller_notes = (decision.seller_notes or "").strip() or None
        _record_return_event(
            db,
            ret,
            ret.status,
            "Seller accepted the request." if ret.status == "ACCEPTED" else f"Seller rejected the request: {ret.seller_notes}",
            seller.seller_id,
        )
        log_seller_activity(
            db=db,
            seller_id=seller.seller_id,
            actor_id=seller.user.id,
            category="RETURN",
            action="REVIEW_RETURN",
            entity_type="ReturnRequest",
            entity_id=ret.id,
            entity_name=f"Return #{ret.id}",
            previous_values={"status": "PENDING"},
            new_values={"status": ret.status, "notes": ret.seller_notes},
        )
        db.commit()
        db.refresh(ret)

        # Schedule customer notification strictly post-commit
        if background_tasks is not None:
            c_name = str(buyer.name if buyer else (order.customer_name if order else "Customer")).strip()
            c_email = str(buyer.email if buyer else (order.customer_email if order else "")).strip()
            ord_num = str(order.order_number if order and order.order_number else (f"MH-ORD-{order.id}" if order else ""))
            prod_name = str(item.product_name_snapshot or (product.name if product else "Product"))
            ret_status = str(ret.status)
            notes_val = ret.seller_notes
            if c_email:
                background_tasks.add_task(
                    send_return_status_update_notification,
                    customer_name=c_name,
                    customer_email=c_email,
                    order_number=ord_num,
                    product_name=prod_name,
                    status=ret_status,
                    seller_notes=notes_val,
                    return_id=ret.id,
                )
    except Exception:
        db.rollback()
        raise

    return _serialize_return(db, ret)


@router.post("/api/seller/returns/{return_id}/pickup/schedule")
def schedule_return_pickup(
    return_id: int,
    payload: PickupScheduleUpdate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    if payload.pickup_mode == "SHIPROCKET":
        raise HTTPException(
            status_code=501,
            detail="Shiprocket reverse-pickup operations are not enabled or verified. Use manual pickup scheduling.",
        )
    ret = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.id == return_id, ReturnRequest.seller_id == seller.seller_id)
        .with_for_update()
        .first()
    )
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found")
    validate_transition(
        "ReturnRequest",
        ret.status,
        "PICKUP_IN_PROGRESS",
        RETURN_REQUEST_TRANSITIONS,
        allow_same_state=True,
        status_code=409,
    )
    pickup = (
        db.query(ReturnPickup)
        .filter(ReturnPickup.return_request_id == ret.id)
        .with_for_update()
        .first()
    )
    if pickup and pickup.status not in ("NOT_SCHEDULED", "FAILED"):
        raise HTTPException(status_code=409, detail=f"Pickup cannot be scheduled from {pickup.status}")
    scheduled_at = payload.scheduled_at
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
    if scheduled_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Pickup time cannot be in the past")

    required_fields = (
        "pickup_name",
        "pickup_phone",
        "pickup_address",
        "pickup_city",
        "pickup_state",
        "pickup_pincode",
    )
    fields = (
        *required_fields,
        "courier_name",
        "tracking_number",
        "tracking_url",
    )
    values = {}
    for field in fields:
        value = getattr(payload, field)
        if value is not None:
            values[field] = value.strip()
    if not all(
        values.get(field, getattr(pickup, field) if pickup else None)
        for field in required_fields
    ):
        raise HTTPException(status_code=422, detail="Pickup name, phone, full address, city, state, and pincode are required")

    if not pickup:
        pickup = ReturnPickup(
            return_request_id=ret.id,
            pickup_mode="MANUAL",
            status="NOT_SCHEDULED",
        )
        ret.pickup = pickup
        db.add(pickup)
    for field, value in values.items():
        setattr(pickup, field, value)

    pickup.scheduled_at = scheduled_at
    pickup.pickup_mode = "MANUAL"
    pickup.status = "SCHEDULED"
    ret.status = "PICKUP_IN_PROGRESS"
    _record_return_event(
        db,
        ret,
        "PICKUP_SCHEDULED",
        f"Manual pickup scheduled for {scheduled_at.isoformat()}.",
        seller.seller_id,
    )
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="RETURN",
        action="SCHEDULE_RETURN_PICKUP",
        entity_type="ReturnRequest",
        entity_id=ret.id,
        entity_name=f"Return #{ret.id}",
        new_values={
            "pickup_status": pickup.status,
            "scheduled_at": pickup.scheduled_at.isoformat() if pickup.scheduled_at else None,
            "courier_name": pickup.courier_name,
            "tracking_number": pickup.tracking_number,
        },
    )
    db.commit()
    db.refresh(ret)
    return _serialize_return(db, ret)


@router.patch("/api/seller/returns/{return_id}/pickup")
def update_return_pickup_status(
    return_id: int,
    payload: PickupStatusUpdate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    ret = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.id == return_id, ReturnRequest.seller_id == seller.seller_id)
        .with_for_update()
        .first()
    )
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found")
    pickup = (
        db.query(ReturnPickup)
        .filter(ReturnPickup.return_request_id == ret.id)
        .with_for_update()
        .first()
    )
    if not pickup:
        raise HTTPException(status_code=409, detail="Pickup has not been scheduled")
    if payload.status not in PICKUP_STATUS_TRANSITIONS.get(pickup.status, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Invalid pickup status transition from {pickup.status} to {payload.status}",
        )
    if payload.status == "FAILED" and not (payload.failure_reason or "").strip():
        raise HTTPException(status_code=422, detail="A failure reason is required")

    if payload.status == "CANCELLED" and ret.inventory_reserved:
        item = (
            db.query(OrderItem)
            .filter(OrderItem.id == ret.order_item_id)
            .with_for_update()
            .first()
        )
        if not item:
            raise HTTPException(status_code=409, detail="Original order item no longer exists")
        _change_replacement_stock(db, ret, item, ret.quantity)
        ret.inventory_reserved = False

    prev_pickup_status = pickup.status
    pickup.status = payload.status
    if payload.courier_name is not None:
        pickup.courier_name = payload.courier_name.strip()
    if payload.tracking_number is not None:
        pickup.tracking_number = payload.tracking_number.strip()
    if payload.tracking_url is not None:
        pickup.tracking_url = payload.tracking_url.strip()
    if payload.failure_reason is not None:
        pickup.failure_reason = payload.failure_reason.strip()
    if payload.status == "PICKED_UP":
        pickup.picked_up_at = datetime.now(timezone.utc)
    if payload.status == "DELIVERED_TO_SELLER":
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
    elif payload.status == "CANCELLED":
        validate_transition(
            "ReturnRequest",
            ret.status,
            "CANCELLED",
            RETURN_REQUEST_TRANSITIONS,
            allow_same_state=True,
            status_code=409,
        )
        ret.status = "CANCELLED"
    elif payload.status not in ("FAILED", "CANCELLED"):
        validate_transition(
            "ReturnRequest",
            ret.status,
            "PICKUP_IN_PROGRESS",
            RETURN_REQUEST_TRANSITIONS,
            allow_same_state=True,
            status_code=409,
        )
        ret.status = "PICKUP_IN_PROGRESS"
    description = (payload.description or "").strip() or f"Pickup status updated to {payload.status}."
    _record_return_event(
        db,
        ret,
        payload.status,
        description,
        seller.seller_id,
        location=payload.location,
    )
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="RETURN",
        action="UPDATE_PICKUP_STATUS",
        entity_type="ReturnRequest",
        entity_id=ret.id,
        entity_name=f"Return #{ret.id}",
        previous_values={"pickup_status": prev_pickup_status},
        new_values={
            "pickup_status": pickup.status,
            "return_status": ret.status,
            "courier_name": pickup.courier_name,
            "tracking_number": pickup.tracking_number,
            "failure_reason": pickup.failure_reason,
        },
    )
    db.commit()
    db.refresh(ret)
    return _serialize_return(db, ret)


@router.get("/api/seller/returns/{return_id}/tracking")
def get_seller_return_tracking(
    return_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    ret = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.id == return_id, ReturnRequest.seller_id == seller.seller_id)
        .first()
    )
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found")
    return {
        "pickup": {
            "status": ret.pickup.status,
            "scheduled_at": ret.pickup.scheduled_at,
            "courier_name": ret.pickup.courier_name,
            "tracking_number": ret.pickup.tracking_number,
            "tracking_url": ret.pickup.tracking_url,
            "provider_shipment_id": ret.pickup.provider_shipment_id,
            "provider_awb": ret.pickup.provider_awb,
        } if ret.pickup else None,
        "events": [
            {
                "status": event.status,
                "description": event.description,
                "location": event.location,
                "source": event.source,
                "created_at": event.created_at,
            }
            for event in ret.tracking_events
        ],
    }


@router.post("/api/seller/returns/{return_id}/inspection")
def inspect_returned_item(
    return_id: int,
    payload: ReturnInspectionUpdate,
    background_tasks: BackgroundTasks = None,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    ret = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.id == return_id, ReturnRequest.seller_id == seller.seller_id)
        .with_for_update()
        .first()
    )
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found")
    if ret.status != "RECEIVED" or not ret.pickup or ret.pickup.status != "DELIVERED_TO_SELLER":
        raise HTTPException(status_code=409, detail="Inspection is only allowed after the item is delivered to the seller")
    if ret.inspection_passed is not None:
        raise HTTPException(status_code=409, detail="This item has already been inspected")
    item = (
        db.query(OrderItem)
        .filter(OrderItem.id == ret.order_item_id)
        .with_for_update()
        .first()
    )
    if not item:
        raise HTTPException(status_code=409, detail="Original order item no longer exists")

    order = db.query(Order).filter(Order.id == item.order_id).first()
    buyer = db.query(User).filter(User.id == ret.buyer_id).first()
    product = db.query(Product).filter(Product.id == item.product_id).first()
    prev_status = ret.status

    try:
        validate_transition("ReturnRequest", ret.status, "INSPECTION", RETURN_REQUEST_TRANSITIONS, status_code=409)
        ret.status = "INSPECTION"
        _record_return_event(db, ret, "INSPECTION", "Seller inspection started.", seller.seller_id)
        ret.inspection_passed = payload.passed
        ret.inspection_notes = payload.notes.strip()
        if payload.passed:
            if ret.request_type in ("RETURN", "EXCHANGE"):
                _change_replacement_stock(db, ret, item, ret.quantity, returning_original=True)
            validate_transition("ReturnRequest", ret.status, "APPROVED", RETURN_REQUEST_TRANSITIONS, status_code=409)
            ret.status = "APPROVED"
            refund_amount = Decimal("0.00")
            refund_reason = ""
            if ret.request_type == "RETURN":
                refund_amount = Decimal(str(item.price_at_purchase)) * ret.quantity
                refund_reason = f"Approved return #{ret.id}"
            elif ret.request_type == "EXCHANGE" and ret.price_difference_amount is not None and ret.price_difference_amount < 0:
                refund_amount = abs(Decimal(str(ret.price_difference_amount)))
                refund_reason = f"Exchange price difference for request #{ret.id}"
            if refund_amount > 0:
                existing_refund = (
                    db.query(RefundRequest)
                    .filter(RefundRequest.return_request_id == ret.id)
                    .with_for_update()
                    .first()
                )
                if existing_refund:
                    raise HTTPException(status_code=409, detail="A refund is already linked to this request")
                db.add(
                    RefundRequest(
                        order_item_id=item.id,
                        seller_id=ret.seller_id,
                        buyer_id=ret.buyer_id,
                        return_request_id=ret.id,
                        amount=refund_amount,
                        reason=refund_reason,
                        status="REQUESTED",
                    )
                )
                db.flush()
                ret.price_difference_status = "REFUND_REQUESTED" if ret.request_type == "EXCHANGE" else ret.price_difference_status
            _record_return_event(db, ret, "INSPECTION_PASSED", payload.notes.strip(), seller.seller_id)
        else:
            if ret.inventory_reserved:
                _change_replacement_stock(db, ret, item, ret.quantity)
                ret.inventory_reserved = False
            validate_transition("ReturnRequest", ret.status, "REJECTED", RETURN_REQUEST_TRANSITIONS, status_code=409)
            ret.status = "REJECTED"
            ret.seller_notes = f"Inspection failed: {payload.notes.strip()}"
            _record_return_event(db, ret, "INSPECTION_FAILED", payload.notes.strip(), seller.seller_id)
        log_seller_activity(
            db=db,
            seller_id=seller.seller_id,
            actor_id=seller.user.id,
            category="RETURN",
            action="INSPECT_RETURN",
            entity_type="ReturnRequest",
            entity_id=ret.id,
            entity_name=f"Return #{ret.id}",
            previous_values={"status": prev_status},
            new_values={
                "status": ret.status,
                "passed": bool(payload.passed),
                "notes": payload.notes.strip(),
            },
        )
        db.commit()
        db.refresh(ret)

        # Schedule inspection outcome notification strictly post-commit
        if background_tasks is not None:
            c_name = str(buyer.name if buyer else (order.customer_name if order else "Customer")).strip()
            c_email = str(buyer.email if buyer else (order.customer_email if order else "")).strip()
            ord_num = str(order.order_number if order and order.order_number else (f"MH-ORD-{order.id}" if order else ""))
            prod_name = str(item.product_name_snapshot or (product.name if product else "Product"))
            passed_val = bool(payload.passed)
            notes_val = str(payload.notes.strip()) if payload.notes else None
            if c_email:
                background_tasks.add_task(
                    send_return_inspection_notification,
                    customer_name=c_name,
                    customer_email=c_email,
                    order_number=ord_num,
                    product_name=prod_name,
                    passed=passed_val,
                    notes=notes_val,
                    return_id=ret.id,
                )
    except Exception:
        db.rollback()
        raise
    return _serialize_return(db, ret)


@router.post("/api/seller/returns/{return_id}/replacement-dispatch")
def dispatch_replacement(
    return_id: int,
    payload: ReplacementDispatchUpdate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    ret = (
        db.query(ReturnRequest)
        .filter(ReturnRequest.id == return_id, ReturnRequest.seller_id == seller.seller_id)
        .with_for_update()
        .first()
    )
    if not ret:
        raise HTTPException(status_code=404, detail="Return request not found")
    if ret.request_type not in ("EXCHANGE", "REPLACEMENT") or ret.status != "APPROVED":
        raise HTTPException(status_code=409, detail="Only inspected and approved exchanges or replacements can be dispatched")
    if ret.replacement_dispatched_at:
        raise HTTPException(status_code=409, detail="Replacement shipment has already been recorded")
    if not ret.inventory_reserved:
        raise HTTPException(status_code=409, detail="Replacement inventory is not reserved")
    if ret.request_type == "EXCHANGE" and ret.price_difference_amount and ret.price_difference_amount > 0:
        raise HTTPException(
            status_code=409,
            detail="Additional payment is required before dispatch; no payment gateway is connected to confirm it.",
        )
    ret.replacement_carrier_name = payload.carrier_name.strip()
    ret.replacement_tracking_number = payload.tracking_number.strip()
    ret.replacement_tracking_url = payload.tracking_url.strip() if payload.tracking_url else None
    ret.replacement_dispatched_at = datetime.now(timezone.utc)
    ret.inventory_reserved = False
    _record_return_event(
        db,
        ret,
        "REPLACEMENT_DISPATCHED",
        f"Replacement shipped via {ret.replacement_carrier_name}, tracking {ret.replacement_tracking_number}.",
        seller.seller_id,
    )
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="RETURN",
        action="DISPATCH_REPLACEMENT",
        entity_type="ReturnRequest",
        entity_id=ret.id,
        entity_name=f"Return #{ret.id}",
        new_values={
            "carrier_name": ret.replacement_carrier_name,
            "tracking_number": ret.replacement_tracking_number,
            "dispatched_at": ret.replacement_dispatched_at.isoformat() if ret.replacement_dispatched_at else None,
        },
    )
    db.commit()
    db.refresh(ret)
    return _serialize_return(db, ret)


@router.get("/api/seller/refunds")
def list_seller_refunds(
    status: str | None = Query(None, description="Status filter: ALL, REQUESTED, APPROVED, PROCESSED, REJECTED"),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve refund requests linked to the seller's sales."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    offset = max(offset, 0) if isinstance(offset, int) else 0
    query = (
        db.query(RefundRequest, OrderItem, Product, User)
        .join(OrderItem, RefundRequest.order_item_id == OrderItem.id)
        .join(Product, OrderItem.product_id == Product.id)
        .join(User, RefundRequest.buyer_id == User.id)
        .filter(RefundRequest.seller_id == seller.seller_id)
    )

    if isinstance(status, str) and status.upper() != "ALL":
        query = query.filter(RefundRequest.status == status.upper())

    total = query.count()
    rows = query.order_by(desc(RefundRequest.id)).offset(offset).limit(limit).all()

    refunds_list = [
        {
            "id": ref.id,
            "return_request_id": ref.return_request_id,
            "order_item_id": ref.order_item_id,
            "order_id": item.order_id,
            "product_name": prod.name,
            "amount": ref.amount,
            "reason": ref.reason,
            "status": ref.status,
            "notes": ref.notes,
            "customer_name": buyer.name,
            "created_at": ref.created_at.isoformat() if ref.created_at else None,
            "updated_at": ref.updated_at.isoformat() if ref.updated_at else None,
        }
        for ref, item, prod, buyer in rows
    ]

    return {"total": total, "refunds": refunds_list}


@router.patch("/api/seller/refunds/{refund_id}", response_model=SellerRefundResponse)
def review_refund_request(
    refund_id: int,
    decision: RefundStatusUpdate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Sellers can inspect refunds linked to their sales and submit recommendations/notes, while financial disbursement remains reserved for Platform Administrators."""
    ref = (
        db.query(RefundRequest)
        .filter(RefundRequest.id == refund_id, RefundRequest.seller_id == seller.seller_id)
        .with_for_update()
        .first()
    )
    if not ref:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Refund request not found or does not belong to your shop",
        )
    if decision.status in ("APPROVED", "REJECTED", "PROCESSED"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Merchants cannot authorize, approve, reject, or disburse financial refunds. Financial refund review and disbursement is strictly reserved for Platform Administrators. Sellers may only submit return inspection recommendations.",
        )

    prev_notes = ref.notes
    if decision.notes is not None:
        ref.notes = decision.notes.strip()

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="RETURN",
        action="UPDATE_REFUND_NOTES",
        entity_type="RefundRequest",
        entity_id=ref.id,
        entity_name=f"Refund #{ref.id}",
        previous_values={"notes": prev_notes},
        new_values={"notes": ref.notes},
    )

    db.commit()
    db.refresh(ref)

    item = db.query(OrderItem).filter(OrderItem.id == ref.order_item_id).first()
    prod = db.query(Product).filter(Product.id == item.product_id).first() if item else None
    buyer = db.query(User).filter(User.id == ref.buyer_id).first()

    return SellerRefundResponse(
        id=ref.id,
        return_request_id=ref.return_request_id,
        order_item_id=ref.order_item_id,
        order_id=item.order_id if item else 0,
        product_name=prod.name if prod else "Unknown",
        amount=ref.amount,
        reason=ref.reason,
        status=ref.status,
        notes=ref.notes,
        customer_name=buyer.name if buyer else "Customer",
        created_at=ref.created_at.isoformat() if ref.created_at else None,
        updated_at=ref.updated_at.isoformat() if ref.updated_at else None,
    )


@router.get("/api/seller/profile")
def get_seller_profile(
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve seller's verified shop profile and metadata."""
    product_count = db.query(func.count(Product.id)).filter(Product.seller_id == seller.seller_id).scalar() or 0
    orders_count = db.query(func.count(OrderItem.id)).filter(OrderItem.seller_id == seller.seller_id).scalar() or 0

    return {
        "seller_id": seller.seller_id,
        "seller_name": seller.user.name,
        "seller_email": seller.user.email,
        "shop_name": seller.shop_name,
        "logo_url": seller.application.logo_url,
        "banner_url": seller.application.banner_url,
        "business_description": seller.application.business_description,
        "business_type": seller.application.business_type,
        "city": seller.application.city,
        "state": seller.application.state,
        "application_status": seller.application.status,
        "member_since": seller.user.created_at.isoformat() if seller.user.created_at else None,
        "approved_at": seller.application.created_at.isoformat() if seller.application.created_at else None,
        "total_products": product_count,
        "total_orders": orders_count,
    }


@router.patch("/api/seller/profile")
def update_seller_profile(
    profile_data: SellerApplicationCreate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Update seller's shop name."""
    old_name = seller.application.shop_name
    seller.application.shop_name = profile_data.shop_name
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="PROFILE",
        action="UPDATE_PROFILE",
        entity_type="SellerApplication",
        entity_id=seller.application.id,
        entity_name=seller.application.shop_name,
        previous_values={"shop_name": old_name},
        new_values={"shop_name": seller.application.shop_name},
    )
    db.commit()
    db.refresh(seller.application)
    return {
        "message": "Shop name updated successfully",
        "shop_name": seller.application.shop_name,
    }


@router.get("/api/seller/reviews")
def get_seller_reviews(
    rating: int | None = Query(None, ge=1, le=5),
    search: str | None = Query(None),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve all customer reviews for products published by this merchant with pagination."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    offset = max(offset, 0) if isinstance(offset, int) else 0
    visible_review_filter = or_(
        ProductReview.comment.is_(None),
        ~ProductReview.comment.startswith("[This review has been removed"),
    )
    query = (
        db.query(
            ProductReview,
            Product.name.label("product_name"),
        )
        .join(Product, Product.id == ProductReview.product_id)
        .filter(Product.seller_id == seller.seller_id, visible_review_filter)
    )

    if rating is not None:
        query = query.filter(ProductReview.rating == rating)
    if search and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[ProductReview.id],
            text_cols=[
                ProductReview.user_name,
                ProductReview.title,
                ProductReview.comment,
                Product.name,
            ],
        )
        if search_clause is not None:
            query = query.filter(search_clause)

    total = query.count()
    reviews_query = (
        query.order_by(ProductReview.created_at.desc(), desc(ProductReview.id))
        .offset(offset)
        .limit(limit)
        .all()
    )

    result = []
    for r, prod_name in reviews_query:
        result.append({
            "id": r.id,
            "product_id": r.product_id,
            "product_name": prod_name,
            "buyer_id": r.user_id,
            "customer_name": r.user_name,
            "rating": r.rating,
            "review_title": r.title,
            "review_text": r.comment,
            "verified_purchase": r.verified_purchase,
            "helpful_count": r.helpful_count,
            "seller_response": r.seller_response,
            "seller_response_at": r.seller_response_at.isoformat() if r.seller_response_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })

    # Overall review statistics across ALL products for this seller (independent of page/rating filter)
    overall_stats = (
        db.query(
            func.count(ProductReview.id).label("total_reviews"),
            func.coalesce(func.avg(ProductReview.rating), 0.0).label("average_rating"),
            func.count(case((ProductReview.rating == 5, ProductReview.id))).label("stars_5"),
            func.count(case((ProductReview.rating == 4, ProductReview.id))).label("stars_4"),
            func.count(case((ProductReview.rating == 3, ProductReview.id))).label("stars_3"),
            func.count(case((ProductReview.rating == 2, ProductReview.id))).label("stars_2"),
            func.count(case((ProductReview.rating == 1, ProductReview.id))).label("stars_1"),
        )
        .join(Product, Product.id == ProductReview.product_id)
        .filter(Product.seller_id == seller.seller_id, visible_review_filter)
        .first()
    )

    tot_rev = overall_stats.total_reviews if overall_stats else 0
    avg_rat = float(round(overall_stats.average_rating, 1)) if overall_stats and overall_stats.average_rating else 0.0
    dist = [
        {
            "stars": s,
            "count": int(getattr(overall_stats, f"stars_{s}", 0) or 0) if overall_stats else 0,
            "percentage": int(round(((getattr(overall_stats, f"stars_{s}", 0) or 0) / tot_rev * 100))) if tot_rev > 0 else 0,
        }
        for s in [5, 4, 3, 2, 1]
    ]

    summary_data = {
        "average_rating": avg_rat,
        "total_reviews": tot_rev,
        "rating_distribution": dist,
    }

    return {"total": total, "reviews": result, "summary": summary_data}


@router.post("/api/seller/reviews/{review_id}/reply")
def reply_to_seller_review(
    review_id: int,
    payload: SellerReviewReplyRequest,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Post an official merchant response to a customer review for a product owned by the seller."""
    review = (
        db.query(ProductReview)
        .join(Product, ProductReview.product_id == Product.id)
        .filter(ProductReview.id == review_id)
        .first()
    )
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    product = db.query(Product).filter(Product.id == review.product_id).first()
    if not product or (product.seller_id != seller.seller_id and seller.user.role != "ADMIN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to respond to reviews for other merchants' listings",
        )

    had_previous = bool(review.seller_response)
    prev_response = review.seller_response
    review.seller_response = payload.response.strip()
    review.seller_response_at = datetime.now(timezone.utc)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="REVIEW",
        action="UPDATE_REVIEW_REPLY" if had_previous else "REPLY_REVIEW",
        entity_type="ProductReview",
        entity_id=review.id,
        entity_name=f"Review #{review.id} for {product.name}",
        previous_values={"seller_response": prev_response} if had_previous else None,
        new_values={"seller_response": review.seller_response},
    )

    db.commit()
    db.refresh(review)

    return {
        "message": "Seller reply posted successfully",
        "review_id": review.id,
        "seller_response": review.seller_response,
        "seller_response_at": review.seller_response_at.isoformat() if review.seller_response_at else None,
    }


@router.delete("/api/seller/reviews/{review_id}/reply")
def delete_seller_review_reply(
    review_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Delete a previously posted merchant response to a customer review."""
    review = (
        db.query(ProductReview)
        .join(Product, ProductReview.product_id == Product.id)
        .filter(ProductReview.id == review_id)
        .first()
    )
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    product = db.query(Product).filter(Product.id == review.product_id).first()
    if not product or (product.seller_id != seller.seller_id and seller.user.role != "ADMIN"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to manage reviews for other merchants' listings",
        )

    if not review.seller_response:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No seller response found for this review")

    prev_response = review.seller_response
    review.seller_response = None
    review.seller_response_at = None

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="REVIEW",
        action="DELETE_REVIEW_REPLY",
        entity_type="ProductReview",
        entity_id=review.id,
        entity_name=f"Review #{review.id} for {product.name}",
        previous_values={"seller_response": prev_response},
        new_values={"seller_response": None},
    )

    db.commit()
    db.refresh(review)
    return {"message": "Seller reply deleted successfully", "review_id": review.id}


@router.get("/api/seller/inquiries", response_model=SellerInquiriesListResponse)
def get_seller_inquiries(
    status: str | None = Query(None),
    search: str | None = Query(None),
    limit: int = Query(10, ge=1, le=10),
    offset: int = Query(0, ge=0),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve customer product inquiries directed to this merchant's boutique."""
    limit = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    offset = max(offset, 0) if isinstance(offset, int) else 0
    query = (
        db.query(SupportQuery)
        .options(
            joinedload(SupportQuery.product),
            selectinload(SupportQuery.replies).joinedload(SupportQueryReply.admin),
        )
        .filter(SupportQuery.seller_id == seller.seller_id)
    )

    if isinstance(status, str) and status.upper() != "ALL":
        if status.upper() == "UNANSWERED":
            query = query.filter(
                SupportQuery.status != "RESOLVED",
                ~SupportQuery.replies.any(),
            )
        else:
            query = query.filter(SupportQuery.status == status.upper())

    if isinstance(search, str) and search.strip():
        cleaned_search = search.strip()
        s_upper = cleaned_search.upper()
        if s_upper.startswith("#SQ-"):
            cleaned_search = "#" + cleaned_search[4:]
        elif s_upper.startswith("SQ-"):
            cleaned_search = "#" + cleaned_search[3:]
        search_clause = build_search_clause(
            cleaned_search,
            id_cols=[SupportQuery.id],
            text_cols=[
                SupportQuery.subject,
                SupportQuery.message,
                SupportQuery.name,
                SupportQuery.email,
                Product.name,
            ],
        )
        if search_clause is not None:
            query = query.outerjoin(SupportQuery.product).filter(search_clause)

    limit_val = min(max(limit, 1), 10) if isinstance(limit, int) else 10
    offset_val = max(offset, 0) if isinstance(offset, int) else 0

    total = query.count()
    queries = (
        query.order_by(SupportQuery.created_at.desc())
        .offset(offset_val)
        .limit(limit_val)
        .all()
    )

    inquiry_items = []
    for q in queries:
        prod_name = q.product.name if q.product else None
        reply_items = []
        for rep in q.replies:
            sender_name = "Merchant Partner"
            if rep.sender_role == "SELLER":
                sender_name = f"{seller.shop_name or 'Store'} (Seller)"
            elif rep.admin:
                sender_name = f"{rep.admin.name} (MarketHub Support)"

            reply_items.append(
                ProductInquiryReplyItem(
                    id=rep.id,
                    query_id=rep.query_id,
                    sender_id=rep.sender_id or rep.admin_id,
                    sender_role=rep.sender_role,
                    sender_name=sender_name,
                    message=rep.message,
                    created_at=rep.created_at.isoformat() if rep.created_at else None,
                )
            )

        inquiry_items.append(
            SellerInquiryItem(
                id=q.id,
                product_id=q.product_id or 0,
                product_name=prod_name,
                product_title=prod_name,
                user_id=q.user_id,
                customer_name=q.name,
                user_name=q.name,
                customer_email=q.email,
                subject=q.subject,
                question=q.message,
                message=q.message,
                status=q.status,
                created_at=q.created_at.isoformat() if q.created_at else None,
                replies=reply_items,
            )
        )

    return SellerInquiriesListResponse(
        total=total,
        inquiries=inquiry_items,
    )


@router.post("/api/seller/inquiries/{query_id}/replies", response_model=ProductInquiryReplyItem, status_code=status.HTTP_201_CREATED)
def reply_to_seller_inquiry(
    query_id: int,
    reply_data: SellerInquiryReplyCreate,
    background_tasks: BackgroundTasks = None,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Post a merchant response to a customer product inquiry."""
    inquiry = db.query(SupportQuery).filter(SupportQuery.id == query_id).first()
    if not inquiry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")

    if inquiry.seller_id != seller.seller_id and seller.user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to respond to inquiries for other merchants",
        )

    clean_message = reply_data.message.strip()
    new_reply = SupportQueryReply(
        query_id=query_id,
        sender_id=seller.seller_id,
        sender_role="SELLER",
        message=clean_message,
        delivery_status="SAVED_TO_HISTORY",
    )
    inquiry.status = "RESOLVED"
    db.add(new_reply)
    db.flush()

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="INQUIRY",
        action="REPLY_INQUIRY",
        entity_type="SupportQuery",
        entity_id=inquiry.id,
        entity_name=inquiry.subject or f"Inquiry #{inquiry.id}",
        new_values={
            "reply_id": new_reply.id,
            "reply_message": clean_message,
            "status": inquiry.status,
        },
    )

    db.commit()
    db.refresh(new_reply)

    shop_name = seller.shop_name or "Merchant"
    if background_tasks is not None:
        background_tasks.add_task(
            send_support_reply_notification,
            query=inquiry,
            reply_text=clean_message,
            admin_name=f"{shop_name} (Seller)",
        )
    else:
        try:
            success, delivery_status, _ = send_support_reply_notification(
                query=inquiry,
                reply_text=clean_message,
                admin_name=f"{shop_name} (Seller)",
            )
            new_reply.delivery_status = delivery_status
            db.commit()
        except Exception as exc:
            logger.warning("Failed to send seller inquiry reply notification: %s", exc)

    return ProductInquiryReplyItem(
        id=new_reply.id,
        query_id=new_reply.query_id,
        sender_id=new_reply.sender_id,
        sender_role="SELLER",
        sender_name=f"{shop_name} (Seller)",
        message=new_reply.message,
        created_at=new_reply.created_at.isoformat() if new_reply.created_at else None,
    )


@router.patch("/api/seller/inquiries/{query_id}/status")
def update_seller_inquiry_status(
    query_id: int,
    payload: dict,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Update support inquiry status (e.g. RESOLVED, OPEN, CLOSED)."""
    inquiry = db.query(SupportQuery).filter(SupportQuery.id == query_id).first()
    if not inquiry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")

    if inquiry.seller_id != seller.seller_id and seller.user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to update inquiries for other merchants",
        )

    new_status = str(payload.get("status", "")).strip().upper()
    if new_status not in ("OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid inquiry status")

    prev_status = inquiry.status
    inquiry.status = new_status
    action_name = "RESOLVE_INQUIRY" if new_status == "RESOLVED" else ("REOPEN_INQUIRY" if new_status == "OPEN" else "UPDATE_INQUIRY_STATUS")

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="INQUIRY",
        action=action_name,
        entity_type="SupportQuery",
        entity_id=inquiry.id,
        entity_name=inquiry.subject or f"Inquiry #{inquiry.id}",
        previous_values={"status": prev_status},
        new_values={"status": new_status},
    )
    db.commit()
    db.refresh(inquiry)
    return {"message": "Inquiry status updated successfully", "id": inquiry.id, "status": inquiry.status}


@router.put("/api/seller/inquiries/{query_id}/replies/{reply_id}")
def update_seller_inquiry_reply(
    query_id: int,
    reply_id: int,
    reply_data: SellerInquiryReplyCreate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Edit an existing merchant reply to a customer inquiry."""
    inquiry = db.query(SupportQuery).filter(SupportQuery.id == query_id).first()
    if not inquiry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry not found")

    if inquiry.seller_id != seller.seller_id and seller.user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to update inquiries for other merchants",
        )

    reply = (
        db.query(SupportQueryReply)
        .filter(SupportQueryReply.id == reply_id, SupportQueryReply.query_id == query_id)
        .first()
    )
    if not reply:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inquiry reply not found")

    if reply.sender_role != "SELLER" or (reply.sender_id != seller.seller_id and seller.user.role != "ADMIN"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to edit this reply")

    prev_message = reply.message
    reply.message = reply_data.message.strip()

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="INQUIRY",
        action="UPDATE_INQUIRY_REPLY",
        entity_type="SupportQueryReply",
        entity_id=reply.id,
        entity_name=f"Reply on {inquiry.subject or f'Inquiry #{inquiry.id}'}",
        previous_values={"message": prev_message},
        new_values={"message": reply.message},
    )
    db.commit()
    db.refresh(reply)
    return {"id": reply.id, "message": reply.message}


@router.get("/api/seller/products/{product_id}/variants", response_model=list[ProductVariantItem])
def list_seller_product_variants(
    product_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve all SKU variants for a product owned by the seller."""
    prod = db.query(Product).filter(Product.id == product_id).first()
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    if prod.seller_id != seller.seller_id and seller.user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this product")
    variants = (
        db.query(ProductVariant)
        .filter(ProductVariant.product_id == product_id)
        .order_by(ProductVariant.id.asc())
        .all()
    )
    result = []
    for v in variants:
        v_imgs = list(v.attributes.get("images") or []) if isinstance(v.attributes, dict) else []
        if not v_imgs and isinstance(v.attributes, dict):
            s_img = v.attributes.get("image_url") or v.attributes.get("image")
            if s_img:
                v_imgs = [str(s_img)]
        result.append(
            ProductVariantItem(
                id=v.id,
                product_id=v.product_id,
                sku=v.sku,
                title=v.title,
                attributes=v.attributes or {},
                price=v.price,
                cost_price=v.cost_price,
                stock_quantity=v.stock_quantity,
                is_active=v.is_active,
                is_in_stock=(v.stock_quantity > 0),
                images=v_imgs,
            )
        )
    return result


@router.post("/api/seller/products/{product_id}/variants", response_model=ProductVariantItem, status_code=status.HTTP_201_CREATED)
def create_product_variant(
    product_id: int,
    variant_data: ProductVariantCreate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Create a database-backed product variant (size, color, storage, style, etc.) for a listing."""
    prod = db.query(Product).filter(Product.id == product_id).first()
    if not prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    if prod.seller_id != seller.seller_id and seller.user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to edit this product")
    if not _has_product_variants(db, prod.id, active_only=False) and prod.stock_quantity > 0:
        raise HTTPException(
            status_code=409,
            detail="Set legacy product stock to zero before creating its first variant, then assign stock to variants",
        )

    existing_sku = db.query(ProductVariant).filter(ProductVariant.sku == variant_data.sku.strip()).first()
    if existing_sku:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Variant SKU '{variant_data.sku}' already exists.")

    var_attrs = dict(variant_data.attributes or {})
    if variant_data.images is not None:
        var_attrs["images"] = [img.strip() for img in variant_data.images if img and img.strip()]
        if var_attrs["images"]:
            var_attrs["image_url"] = var_attrs["images"][0]
        else:
            var_attrs.pop("image_url", None)

    new_var = ProductVariant(
        product_id=product_id,
        sku=variant_data.sku.strip(),
        title=variant_data.title.strip(),
        attributes=var_attrs,
        price=variant_data.price,
        stock_quantity=variant_data.stock_quantity,
        is_active=variant_data.is_active,
    )
    db.add(new_var)
    _sync_parent_stock_from_variants(db, prod)
    _sync_parent_price_from_variants(db, prod)
    if new_var.stock_quantity:
        db.add(
            InventoryAdjustment(
                product_id=prod.id,
                variant_id=new_var.id,
                seller_id=prod.seller_id,
                change_quantity=new_var.stock_quantity,
                previous_stock=0,
                new_stock=new_var.stock_quantity,
                reason="INITIAL_STOCK",
                notes="Initial variant stock recorded on variant creation",
            )
        )
    db.flush()
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="PRODUCT",
        action="CREATE_VARIANT",
        entity_type="ProductVariant",
        entity_id=new_var.id,
        entity_name=f"{prod.name} - {new_var.title}",
        new_values={
            "title": new_var.title,
            "sku": new_var.sku,
            "price": float(new_var.price),
            "stock_quantity": new_var.stock_quantity,
            "attributes": new_var.attributes,
        },
    )
    search_sync.enqueue_product_sync(db, prod.id)
    db.commit()
    db.refresh(new_var)

    new_var_imgs = list(new_var.attributes.get("images") or []) if isinstance(new_var.attributes, dict) else []
    if not new_var_imgs and isinstance(new_var.attributes, dict):
        s_img = new_var.attributes.get("image_url") or new_var.attributes.get("image")
        if s_img:
            new_var_imgs = [str(s_img)]

    return ProductVariantItem(
        id=new_var.id,
        product_id=new_var.product_id,
        sku=new_var.sku,
        title=new_var.title,
        attributes=new_var.attributes,
        price=new_var.price,
        stock_quantity=new_var.stock_quantity,
        is_active=new_var.is_active,
        is_in_stock=(new_var.stock_quantity > 0),
        images=new_var_imgs,
    )


@router.put("/api/seller/variants/{variant_id}", response_model=ProductVariantItem)
def update_product_variant(
    variant_id: int,
    variant_data: ProductVariantUpdate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Update variant details, price, inventory stock, or attributes."""
    initial_variant = db.query(ProductVariant).filter(ProductVariant.id == variant_id).first()
    if not initial_variant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Variant not found")
    product = (
        db.query(Product)
        .filter(Product.id == initial_variant.product_id)
        .with_for_update()
        .first()
    )
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    var = (
        db.query(ProductVariant)
        .filter(ProductVariant.id == variant_id, ProductVariant.product_id == product.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not var:
        raise HTTPException(status_code=404, detail="Variant not found")
    if product.seller_id != seller.seller_id and seller.user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    prev_snapshot = {
        "title": var.title,
        "sku": var.sku,
        "price": float(var.price),
        "stock_quantity": var.stock_quantity,
        "is_active": var.is_active,
        "attributes": dict(var.attributes) if isinstance(var.attributes, dict) else var.attributes,
    }

    if variant_data.sku is not None and variant_data.sku.strip():
        new_sku = variant_data.sku.strip()
        if new_sku != var.sku:
            existing_sku = (
                db.query(ProductVariant.id)
                .filter(ProductVariant.sku == new_sku, ProductVariant.id != var.id)
                .first()
            )
            if existing_sku:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Variant SKU '{new_sku}' already exists.",
                )
            var.sku = new_sku

    if variant_data.title is not None and variant_data.title.strip():
        var.title = variant_data.title.strip()
    updated_attrs = dict(var.attributes or {})
    if variant_data.attributes is not None:
        updated_attrs.update(variant_data.attributes)

    if variant_data.images is not None:
        valid_imgs = [img.strip() for img in variant_data.images if img and img.strip()]
        updated_attrs["images"] = valid_imgs
        if valid_imgs:
            updated_attrs["image_url"] = valid_imgs[0]
        else:
            updated_attrs.pop("image_url", None)

    var.attributes = updated_attrs
    flag_modified(var, "attributes")
    if variant_data.price is not None:
        if variant_data.price <= 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Price must be positive")
        var.price = variant_data.price
    if variant_data.cost_price is not None:
        if variant_data.cost_price < 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cost price cannot be negative")
        var.cost_price = variant_data.cost_price
    previous_stock = var.stock_quantity
    was_active = var.is_active
    if variant_data.stock_quantity is not None:
        if variant_data.stock_quantity < 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stock cannot be negative")
        var.stock_quantity = variant_data.stock_quantity
    if variant_data.is_active is not None:
        var.is_active = variant_data.is_active

    stock_changed = var.stock_quantity != previous_stock
    active_changed = var.is_active != was_active
    if stock_changed or active_changed:
        previous_available = previous_stock if was_active else 0
        new_available = var.stock_quantity if var.is_active else 0
        db.add(
            InventoryAdjustment(
                product_id=product.id,
                variant_id=var.id,
                seller_id=product.seller_id,
                change_quantity=new_available - previous_available,
                previous_stock=previous_available,
                new_stock=new_available,
                reason="VARIANT_AVAILABILITY" if active_changed else "VARIANT_STOCK_EDIT",
                notes="Variant inventory or availability updated",
            )
        )
    _sync_parent_stock_from_variants(db, product)
    _sync_parent_price_from_variants(db, product)
    search_sync.enqueue_product_sync(db, product.id)
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="PRODUCT",
        action="UPDATE_VARIANT",
        entity_type="ProductVariant",
        entity_id=var.id,
        entity_name=f"{product.name} - {var.title}",
        previous_values=prev_snapshot,
        new_values={
            "title": var.title,
            "sku": var.sku,
            "price": float(var.price),
            "stock_quantity": var.stock_quantity,
            "is_active": var.is_active,
            "attributes": dict(var.attributes) if isinstance(var.attributes, dict) else var.attributes,
        },
    )
    db.commit()
    db.refresh(var)

    var_imgs = list(var.attributes.get("images") or []) if isinstance(var.attributes, dict) else []
    if not var_imgs and isinstance(var.attributes, dict):
        s_img = var.attributes.get("image_url") or var.attributes.get("image")
        if s_img:
            var_imgs = [str(s_img)]

    return ProductVariantItem(
        id=var.id,
        product_id=var.product_id,
        sku=var.sku,
        title=var.title,
        attributes=var.attributes or {},
        price=var.price,
        cost_price=var.cost_price,
        stock_quantity=var.stock_quantity,
        is_active=var.is_active,
        is_in_stock=(var.stock_quantity > 0),
        images=var_imgs,
    )


@router.delete("/api/seller/variants/{variant_id}")
def delete_product_variant(
    variant_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Delete a product variant."""
    initial_variant = db.query(ProductVariant).filter(ProductVariant.id == variant_id).first()
    if not initial_variant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Variant not found")
    product = (
        db.query(Product)
        .filter(Product.id == initial_variant.product_id)
        .with_for_update()
        .first()
    )
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    var = (
        db.query(ProductVariant)
        .filter(ProductVariant.id == variant_id, ProductVariant.product_id == product.id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if not var:
        raise HTTPException(status_code=404, detail="Variant not found")
    if product.seller_id != seller.seller_id and seller.user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    if db.query(OrderItem.id).filter(OrderItem.variant_id == var.id).first():
        raise HTTPException(status_code=409, detail="A variant referenced by an order cannot be deleted")

    product_id = product.id
    var_snapshot = {
        "title": var.title,
        "sku": var.sku,
        "price": float(var.price),
        "stock_quantity": var.stock_quantity,
        "attributes": dict(var.attributes) if isinstance(var.attributes, dict) else var.attributes,
    }
    var_title = var.title
    var_id = var.id
    if var.is_active and var.stock_quantity:
        db.add(
            InventoryAdjustment(
                product_id=product.id,
                variant_id=var.id,
                seller_id=product.seller_id,
                change_quantity=-var.stock_quantity,
                previous_stock=var.stock_quantity,
                new_stock=0,
                reason="VARIANT_DELETED",
                notes="Available variant stock removed with variant",
            )
        )
    db.delete(var)
    db.flush()
    remaining = _sync_parent_stock_from_variants(db, product)
    if remaining is None:
        product.stock_quantity = 0
    _sync_parent_price_from_variants(db, product)
    search_sync.enqueue_product_sync(db, product_id)
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="PRODUCT",
        action="DELETE_VARIANT",
        entity_type="ProductVariant",
        entity_id=var_id,
        entity_name=f"{product.name} - {var_title}",
        previous_values=var_snapshot,
        new_values=None,
    )
    db.commit()
    return {"message": "Variant deleted successfully"}


@router.patch("/api/seller/store")
def update_seller_store(
    payload: dict,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Update seller store branding (shop_name, logo_url, banner_url, business_description)."""
    app_rec = seller.application
    if not app_rec or app_rec.status != "APPROVED":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Seller profile not found")

    prev_branding = {
        "shop_name": app_rec.shop_name,
        "logo_url": app_rec.logo_url,
        "banner_url": app_rec.banner_url,
        "business_description": app_rec.business_description,
        "business_type": app_rec.business_type,
        "city": app_rec.city,
        "state": app_rec.state,
    }

    if "shop_name" in payload and payload["shop_name"]:
        app_rec.shop_name = str(payload["shop_name"]).strip()
    if "logo_url" in payload:
        app_rec.logo_url = payload["logo_url"]
    if "banner_url" in payload:
        app_rec.banner_url = payload["banner_url"]
    if "business_description" in payload:
        app_rec.business_description = payload["business_description"]
    elif "description" in payload:
        app_rec.business_description = payload["description"]
    if "business_type" in payload:
        app_rec.business_type = payload["business_type"]
    if "city" in payload:
        app_rec.city = payload["city"]
    if "state" in payload:
        app_rec.state = payload["state"]

    new_branding = {
        "shop_name": app_rec.shop_name,
        "logo_url": app_rec.logo_url,
        "banner_url": app_rec.banner_url,
        "business_description": app_rec.business_description,
        "business_type": app_rec.business_type,
        "city": app_rec.city,
        "state": app_rec.state,
    }

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="PROFILE",
        action="UPDATE_STORE_BRANDING",
        entity_type="SellerApplication",
        entity_id=app_rec.id,
        entity_name=app_rec.shop_name,
        previous_values=prev_branding,
        new_values=new_branding,
    )

    db.commit()
    db.refresh(app_rec)
    return {
        "message": "Store profile updated successfully",
        "shop_name": app_rec.shop_name,
        "logo_url": app_rec.logo_url,
        "banner_url": app_rec.banner_url,
        "business_description": app_rec.business_description,
        "business_type": app_rec.business_type,
        "city": app_rec.city,
        "state": app_rec.state,
    }



KOLKATA_TZ = ZoneInfo("Asia/Kolkata")


def get_kolkata_today() -> date:
    """Return the current calendar date in Asia/Kolkata (IST)."""
    return datetime.now(KOLKATA_TZ).date()


def _parse_date_input(val: Any) -> Optional[date]:
    """Safely parse ISO date or datetime string to Asia/Kolkata calendar date."""
    if not val or not isinstance(val, str) or not val.strip():
        return None
    val_clean = val.strip()
    try:
        if "T" in val_clean:
            return datetime.fromisoformat(val_clean.replace("Z", "+00:00")).astimezone(KOLKATA_TZ).date()
        return date.fromisoformat(val_clean)
    except Exception:
        return None


def to_kolkata_date(dt: Optional[datetime | date]) -> Optional[date]:
    """Convert any database timestamp to Asia/Kolkata calendar date."""
    if dt is None:
        return None
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(KOLKATA_TZ).date()
    if isinstance(dt, date):
        return dt
    return None


def to_kolkata_datetime_str(dt: Optional[datetime]) -> str:
    """Format datetime string in Asia/Kolkata for reports and CSV exports."""
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(KOLKATA_TZ).strftime("%Y-%m-%d %H:%M:%S")


def get_period_datetime_bounds(
    start_d: Optional[date],
    end_d: Optional[date],
) -> tuple[Optional[datetime], Optional[datetime]]:
    """Convert inclusive Kolkata dates (start_d, end_d) into UTC datetimes for database filtering.
    Returns (start_dt, end_dt) where:
    - start_dt is 00:00:00.000000 IST in UTC (or None for unbounded all-time history).
    - end_dt is 23:59:59.999999 IST in UTC (or None).
    """
    start_dt = None
    end_dt = None
    if start_d is not None:
        start_dt = datetime.combine(start_d, dt_time.min, tzinfo=KOLKATA_TZ).astimezone(timezone.utc)
    if end_d is not None:
        end_dt = datetime.combine(end_d, dt_time.max, tzinfo=KOLKATA_TZ).astimezone(timezone.utc)
    return start_dt, end_dt


def resolve_analytics_period_bounds(
    period: Any = "30d",
    start_date: Any = None,
    end_date: Any = None,
    db: Optional[Session] = None,
    seller_id: Optional[int] = None,
) -> tuple[Optional[date], Optional[date]]:
    """Uniform date boundary resolver for all merchant analytics dashboards.
    Returns inclusive (start_d: Optional[date], end_d: Optional[date]) in Asia/Kolkata timezone.
    """
    if hasattr(period, "default"):
        period = getattr(period, "default", "30d")
    if hasattr(start_date, "default"):
        start_date = getattr(start_date, "default", None)
    if hasattr(end_date, "default"):
        end_date = getattr(end_date, "default", None)

    if not isinstance(period, str):
        period = "30d"

    today = get_kolkata_today()
    parsed_end = _parse_date_input(end_date)
    parsed_start = _parse_date_input(start_date)

    period_lower = (period or "30d").lower()
    if period_lower == "today":
        start_d = today
        end_d = today
    elif period_lower == "7d":
        end_d = today
        start_d = end_d - timedelta(days=6)
    elif period_lower == "30d":
        end_d = today
        start_d = end_d - timedelta(days=29)
    elif period_lower == "90d":
        end_d = today
        start_d = end_d - timedelta(days=89)
    elif period_lower == "year":
        end_d = today
        start_d = date(end_d.year, 1, 1)
    elif period_lower == "all":
        start_d = None
        end_d = today
    elif period_lower == "custom":
        end_d = parsed_end or today
        start_d = parsed_start or (end_d - timedelta(days=29))
    else:
        end_d = parsed_end or today
        start_d = end_d - timedelta(days=29)

    if start_d is not None and end_d is not None and start_d > end_d:
        start_d, end_d = end_d, start_d

    return start_d, end_d


@router.get("/api/seller/analytics")
def get_seller_analytics(
    period: str = Query("30d", description="Time period: today, 7d, 30d, 90d, year, all, custom"),
    start_date: str | None = Query(None, description="Start date YYYY-MM-DD"),
    end_date: str | None = Query(None, description="End date YYYY-MM-DD"),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Calculate live database analytics, sales trends, orders trends, and product performance for the authenticated merchant."""
    s_id = seller.seller_id
    start_d, end_d = resolve_analytics_period_bounds(period, start_date, end_date, db, s_id)

    start_str = start_d.isoformat() if start_d else None
    end_str = end_d.isoformat() if end_d else None

    start_dt, end_dt = get_period_datetime_bounds(start_d, end_d)

    # Query all order items for this seller within the time period
    items_query = (
        db.query(OrderItem, Order)
        .join(Order, OrderItem.order_id == Order.id)
        .filter(OrderItem.seller_id == s_id)
    )
    if start_dt:
        items_query = items_query.filter(Order.created_at >= start_dt)
    if end_dt:
        items_query = items_query.filter(Order.created_at <= end_dt)
    items_in_period = items_query.all()

    # Financials
    valid_items = [
        it for it, ord in items_in_period
        if (it.fulfillment_status or "").upper() != "CANCELLED" and (ord.status or "").upper() != "CANCELLED"
    ]
    gross_sales = float(round(sum(
        Decimal(str(it.subtotal if it.subtotal is not None else (it.quantity * it.price_at_purchase)))
        for it in valid_items
    ), 2))

    paid_items = [
        it for it, ord in items_in_period
        if (it.fulfillment_status or "").upper() != "CANCELLED" and (ord.status or "").upper() != "CANCELLED" and ord.payment_status == "PAID"
    ]
    paid_revenue = float(round(sum(
        Decimal(str(it.subtotal if it.subtotal is not None else (it.quantity * it.price_at_purchase)))
        for it in paid_items
    ), 2))

    total_orders = len(valid_items)
    aov = float(round(gross_sales / total_orders, 2)) if total_orders > 0 else 0.0

    # Fulfillment Breakdown
    status_counts = {"pending": 0, "processing": 0, "ready_to_ship": 0, "shipped": 0, "delivered": 0, "cancelled": 0}
    for it, ord in items_in_period:
        st = (it.fulfillment_status or "PENDING").lower()
        if st in status_counts:
            status_counts[st] += 1

    # Returns & Refunds in period
    returns_query = db.query(ReturnRequest).filter(ReturnRequest.seller_id == s_id)
    if start_dt:
        returns_query = returns_query.filter(ReturnRequest.created_at >= start_dt)
    if end_dt:
        returns_query = returns_query.filter(ReturnRequest.created_at <= end_dt)
    total_returns = returns_query.count()
    pending_returns = returns_query.filter(ReturnRequest.status == "PENDING").count()

    refunds_query = db.query(RefundRequest).filter(RefundRequest.seller_id == s_id)
    if start_dt:
        refunds_query = refunds_query.filter(RefundRequest.created_at >= start_dt)
    if end_dt:
        refunds_query = refunds_query.filter(RefundRequest.created_at <= end_dt)
    total_refunds = refunds_query.count()
    pending_refunds = refunds_query.filter(RefundRequest.status == "REQUESTED").count()
    refunds_amount = float(round(
        refunds_query.filter(RefundRequest.status.in_(["APPROVED", "PROCESSED"]))
        .with_entities(func.coalesce(func.sum(RefundRequest.amount), Decimal("0.00")))
        .scalar() or Decimal("0.00"),
        2
    ))
    seller_earnings = float(round(max(0.0, paid_revenue - refunds_amount), 2))

    # Product Metrics (storefront inventory catalog)
    total_products = db.query(Product).filter(Product.seller_id == s_id).count()
    active_products = db.query(Product).filter(Product.seller_id == s_id, Product.is_active.is_(True)).count()
    inactive_products = max(0, total_products - active_products)
    total_inventory = int(db.query(func.coalesce(func.sum(Product.stock_quantity), 0)).filter(Product.seller_id == s_id).scalar() or 0)
    low_stock_products = db.query(Product).filter(Product.seller_id == s_id, Product.stock_quantity <= 5, Product.stock_quantity > 0).count()
    out_of_stock_products = db.query(Product).filter(Product.seller_id == s_id, Product.stock_quantity == 0).count()

    # Daily trend buckets for Sales and Orders
    period_lower = (period or "30d").lower()
    if period_lower == "all":
        earliest_order_ts = (
            db.query(func.min(Order.created_at))
            .join(OrderItem, OrderItem.order_id == Order.id)
            .filter(OrderItem.seller_id == s_id)
            .scalar()
        )
        earliest_d = to_kolkata_date(earliest_order_ts)
        chart_start = earliest_d or (end_d - timedelta(days=29) if end_d else get_kolkata_today() - timedelta(days=29))
        if end_d and (end_d - chart_start).days > 730:
            chart_start = end_d - timedelta(days=730)
    else:
        chart_start = start_d or (end_d - timedelta(days=29) if end_d else get_kolkata_today() - timedelta(days=29))
    chart_end = end_d or get_kolkata_today()
    num_days = max(1, (chart_end - chart_start).days + 1)
    trend_buckets: dict[str, dict[str, Any]] = {}
    day_orders = {}
    day_all_orders = {}

    max_buckets = min(num_days, 730)
    for i in range(max_buckets):
        dt = chart_start + timedelta(days=i)
        dt_str = dt.isoformat()
        trend_buckets[dt_str] = {
            "date": dt_str,
            "sales": 0.0,
            "paid_sales": 0.0,
            "orders": 0,
            "total_orders": 0,
            "units": 0,
            "delivered": 0,
            "in_progress": 0,
            "cancelled": 0,
        }
        day_orders[dt_str] = set()
        day_all_orders[dt_str] = set()

    for it, ord in items_in_period:
        if ord.created_at:
            d_val = to_kolkata_date(ord.created_at)
            d_str = d_val.isoformat() if d_val else None
            if d_str and d_str in trend_buckets:
                sub = float(it.subtotal if it.subtotal is not None else (it.quantity * it.price_at_purchase))
                st_upper = (it.fulfillment_status or "").upper()
                ord_st = (ord.status or "").upper()
                day_all_orders[d_str].add(it.id)
                if st_upper != "CANCELLED" and ord_st != "CANCELLED":
                    day_orders[d_str].add(it.id)
                    trend_buckets[d_str]["sales"] = round(trend_buckets[d_str]["sales"] + sub, 2)
                    trend_buckets[d_str]["units"] += it.quantity
                    if ord.payment_status == "PAID":
                        trend_buckets[d_str]["paid_sales"] = round(trend_buckets[d_str]["paid_sales"] + sub, 2)
                if st_upper == "DELIVERED":
                    trend_buckets[d_str]["delivered"] += 1
                elif st_upper == "CANCELLED":
                    trend_buckets[d_str]["cancelled"] += 1
                else:
                    trend_buckets[d_str]["in_progress"] += 1

    for d_str, oset in day_orders.items():
        if d_str in trend_buckets:
            trend_buckets[d_str]["orders"] = len(oset)
    for d_str, oset in day_all_orders.items():
        if d_str in trend_buckets:
            trend_buckets[d_str]["total_orders"] = len(oset)

    sales_trend = [
        {
            "date": v["date"],
            "sales": v["sales"],
            "paid_sales": v["paid_sales"],
            "orders": v["orders"],
            "units": v["units"],
        }
        for v in trend_buckets.values()
    ]

    orders_trend = [
        {
            "date": v["date"],
            "orders": v["total_orders"],
            "delivered": v["delivered"],
            "in_progress": v["in_progress"],
            "cancelled": v["cancelled"],
        }
        for v in trend_buckets.values()
    ]

    # Top selling products
    prod_perf = {}
    for it, ord in items_in_period:
        if (it.fulfillment_status or "").upper() != "CANCELLED":
            pid = it.product_id
            if pid not in prod_perf:
                prod = db.query(Product).filter(Product.id == pid).first()
                prod_perf[pid] = {
                    "product_id": pid,
                    "name": prod.name if prod else (it.product_name_snapshot or f"Product #{pid}"),
                    "image_url": prod.image_url if prod else None,
                    "sku": prod.sku if prod else (it.sku_snapshot or None),
                    "current_stock": prod.stock_quantity if prod else 0,
                    "is_active": prod.is_active if prod else True,
                    "units_sold": 0,
                    "revenue": 0.0,
                }
            prod_perf[pid]["units_sold"] += it.quantity
            sub = float(it.subtotal if it.subtotal is not None else (it.quantity * it.price_at_purchase))
            prod_perf[pid]["revenue"] = round(prod_perf[pid]["revenue"] + sub, 2)

    top_products = sorted(prod_perf.values(), key=lambda x: x["revenue"], reverse=True)[:5]

    return {
        "period": period,
        "period_start": start_str,
        "period_end": end_str,
        "gross_sales": gross_sales,
        "total_sales": gross_sales,
        "paid_revenue": paid_revenue,
        "refunds_amount": refunds_amount,
        "seller_earnings": seller_earnings,
        "total_orders": total_orders,
        "average_order_value": aov,
        "total_products": total_products,
        "active_products": active_products,
        "inactive_products": inactive_products,
        "total_inventory": total_inventory,
        "low_stock_products": low_stock_products,
        "out_of_stock_products": out_of_stock_products,
        "pending_orders": status_counts.get("pending", 0),
        "processing_orders": status_counts.get("processing", 0),
        "ready_to_ship_orders": status_counts.get("ready_to_ship", 0),
        "shipped_orders": status_counts.get("shipped", 0),
        "delivered_orders": status_counts.get("delivered", 0),
        "cancelled_orders": status_counts.get("cancelled", 0),
        "total_returns": total_returns,
        "pending_returns": pending_returns,
        "total_refunds": total_refunds,
        "pending_refunds": pending_refunds,
        "sales_trend": sales_trend,
        "orders_trend": orders_trend,
        "top_products": top_products,
    }


# ==========================================
# PHASE 4: NOTIFICATION CENTER
# ==========================================

@router.get("/api/seller/notifications", response_model=SellerNotificationListResponse)
def get_seller_notifications(
    category: Optional[str] = Query(None, description="ALL, ORDER, STOCK, RETURN, INQUIRY, SYSTEM"),
    unread_only: bool = Query(False),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve seller-isolated notifications with category and unread filtering."""
    limit = min(max(int(limit), 1), 100) if isinstance(limit, (int, str)) else 10
    query = db.query(SellerNotification).filter(SellerNotification.seller_id == seller.seller_id)
    if isinstance(category, str) and category.strip().upper() != "ALL":
        query = query.filter(func.upper(SellerNotification.category) == category.strip().upper())
    if unread_only is True:
        query = query.filter(SellerNotification.is_read.is_(False))

    total = query.count()
    unread_count = (
        db.query(SellerNotification)
        .filter(SellerNotification.seller_id == seller.seller_id, SellerNotification.is_read.is_(False))
        .count()
    )
    items = (
        query.order_by(SellerNotification.created_at.desc(), SellerNotification.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    return SellerNotificationListResponse(
        items=[
            SellerNotificationItem(
                id=n.id,
                seller_id=n.seller_id,
                category=n.category,
                title=n.title,
                message=n.message,
                link=n.link,
                is_read=n.is_read,
                created_at=n.created_at.isoformat() if n.created_at else None,
            )
            for n in items
        ],
        total=total,
        unread_count=unread_count,
        page=page,
        limit=limit,
    )


@router.patch("/api/seller/notifications/{notification_id}/read")
def mark_seller_notification_read(
    notification_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Mark an individual notification as read."""
    notif = (
        db.query(SellerNotification)
        .filter(SellerNotification.id == notification_id, SellerNotification.seller_id == seller.seller_id)
        .first()
    )
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")
    notif.is_read = True
    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="NOTIFICATION",
        action="MARK_NOTIFICATION_READ",
        entity_type="SellerNotification",
        entity_id=notif.id,
        entity_name=notif.title[:100],
        previous_values={"is_read": False},
        new_values={"is_read": True},
    )
    db.commit()
    return {"success": True, "id": notif.id, "is_read": True}


@router.post("/api/seller/notifications/mark-all-read")
def mark_all_seller_notifications_read(
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Mark all unread notifications for the seller as read."""
    count = (
        db.query(SellerNotification)
        .filter(SellerNotification.seller_id == seller.seller_id, SellerNotification.is_read.is_(False))
        .update({"is_read": True}, synchronize_session=False)
    )
    if count > 0:
        log_seller_activity(
            db=db,
            seller_id=seller.seller_id,
            actor_id=seller.user.id,
            category="NOTIFICATION",
            action="MARK_ALL_NOTIFICATIONS_READ",
            entity_type="SellerNotification",
            entity_id=None,
            entity_name="All Notifications",
            previous_values={"unread_count": count},
            new_values={"unread_count": 0, "updated_count": count},
        )
    db.commit()
    return {"success": True, "updated_count": count}


# ==========================================
# PHASE 4: INVENTORY FORECASTING
# ==========================================

@router.get("/api/seller/inventory/forecast")
def get_inventory_forecast(
    status_filter: Optional[str] = Query(None, description="ALL, CRITICAL, WARNING, HEALTHY, SLOW_MOVING"),
    search: Optional[str] = Query(None),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Calculates 7d, 30d, 90d sales velocity, days remaining, projected stockout, and restock recommendation."""
    now = datetime.now(timezone.utc)
    d7 = now - timedelta(days=7)
    d30 = now - timedelta(days=30)
    d90 = now - timedelta(days=90)

    # All products owned by this seller
    prod_q = db.query(Product).filter(Product.seller_id == seller.seller_id)
    if isinstance(search, str) and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[Product.id],
            code_cols=[Product.sku],
            text_cols=[Product.name],
        )
        if search_clause is not None:
            prod_q = prod_q.filter(search_clause)
    products = prod_q.order_by(Product.stock_quantity.asc()).all()

    sales_q = (
        db.query(
            OrderItem.product_id,
            func.sum(case((Order.created_at >= d7, OrderItem.quantity), else_=0)).label("qty_7d"),
            func.sum(case((Order.created_at >= d30, OrderItem.quantity), else_=0)).label("qty_30d"),
            func.sum(case((Order.created_at >= d90, OrderItem.quantity), else_=0)).label("qty_90d"),
        )
        .join(Order, OrderItem.order_id == Order.id)
        .filter(
            OrderItem.seller_id == seller.seller_id,
            Order.created_at >= d90,
            OrderItem.fulfillment_status != "CANCELLED",
        )
        .group_by(OrderItem.product_id)
        .all()
    )
    sales_map = {
        row.product_id: {
            "7d": int(row.qty_7d or 0),
            "30d": int(row.qty_30d or 0),
            "90d": int(row.qty_90d or 0),
        }
        for row in sales_q
    }

    results = []
    status_counts = {"CRITICAL": 0, "WARNING": 0, "HEALTHY": 0, "SLOW_MOVING": 0}

    for p in products:
        p_sales = sales_map.get(p.id, {"7d": 0, "30d": 0, "90d": 0})
        u7 = p_sales["7d"]
        u30 = p_sales["30d"]
        u90 = p_sales["90d"]

        if u30 > 0:
            daily_velocity = round(u30 / 30.0, 2)
        elif u7 > 0:
            daily_velocity = round(u7 / 7.0, 2)
        elif u90 > 0:
            daily_velocity = round(u90 / 90.0, 2)
        else:
            daily_velocity = 0.0

        current_stock = p.stock_quantity or 0

        if current_stock == 0:
            days_remaining = 0.0
            stockout_date = "Out of stock"
            classification = "CRITICAL"
        elif daily_velocity > 0:
            days_remaining = round(current_stock / daily_velocity, 1)
            projected_dt = now + timedelta(days=days_remaining)
            stockout_date = projected_dt.strftime("%Y-%m-%d")
            if days_remaining <= 7:
                classification = "CRITICAL"
            elif days_remaining <= 21:
                classification = "WARNING"
            elif days_remaining <= 90:
                classification = "HEALTHY"
            else:
                classification = "SLOW_MOVING"
        else:
            days_remaining = None
            stockout_date = None
            classification = "SLOW_MOVING"

        status_counts[classification] = status_counts.get(classification, 0) + 1

        if daily_velocity > 0:
            target_stock = int(daily_velocity * 30)
            suggested_reorder = max(0, target_stock - current_stock)
        else:
            suggested_reorder = 10 if current_stock == 0 else 0

        item = {
            "product_id": p.id,
            "name": p.name,
            "sku": p.sku,
            "image_url": p.image_url,
            "current_stock": current_stock,
            "units_sold_7d": u7,
            "units_sold_30d": u30,
            "units_sold_90d": u90,
            "daily_velocity": daily_velocity,
            "days_remaining": days_remaining,
            "projected_stockout_date": stockout_date,
            "classification": classification,
            "suggested_reorder_qty": suggested_reorder,
        }

        if isinstance(status_filter, str) and status_filter.upper() != "ALL":
            if classification == status_filter.upper():
                results.append(item)
        else:
            results.append(item)

    priority_order = {"CRITICAL": 0, "WARNING": 1, "HEALTHY": 2, "SLOW_MOVING": 3}
    results.sort(key=lambda x: (priority_order.get(x["classification"], 4), x["days_remaining"] or 9999))

    return {
        "status_counts": status_counts,
        "total_products": len(products),
        "items": results,
    }


# ==========================================
# PHASE 4: PRODUCT PROFITABILITY ANALYSIS
# ==========================================

@router.get("/api/seller/analytics/profitability")
def get_product_profitability(
    period: str = Query("30d", description="today, 7d, 30d, 90d, year, all, custom"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Profitability metrics per product using authentic cost_price without fabrication."""
    start_d, end_d = resolve_analytics_period_bounds(period, start_date, end_date, db, seller.seller_id)

    products = db.query(Product).filter(Product.seller_id == seller.seller_id).all()

    start_dt, end_dt = get_period_datetime_bounds(start_d, end_d)
    sales_q = (
        db.query(
            OrderItem.product_id,
            func.sum(OrderItem.quantity).label("units_sold"),
            func.sum(func.coalesce(OrderItem.subtotal, OrderItem.quantity * OrderItem.price_at_purchase)).label("revenue"),
        )
        .join(Order, OrderItem.order_id == Order.id)
        .filter(
            OrderItem.seller_id == seller.seller_id,
            OrderItem.fulfillment_status != "CANCELLED",
            Order.status != "CANCELLED",
        )
    )
    if start_dt:
        sales_q = sales_q.filter(Order.created_at >= start_dt)
    if end_dt:
        sales_q = sales_q.filter(Order.created_at <= end_dt)
    sales_rows = sales_q.group_by(OrderItem.product_id).all()
    sales_map = {r.product_id: (int(r.units_sold or 0), float(r.revenue or 0.0)) for r in sales_rows}

    items = []
    total_revenue = 0.0
    total_cogs = 0.0
    configured_count = 0
    unconfigured_count = 0
    margin_sum = 0.0

    for p in products:
        u_sold, rev = sales_map.get(p.id, (0, 0.0))
        selling_price = float(p.price)
        cost_price = float(p.cost_price) if p.cost_price is not None else None

        if cost_price is not None:
            configured_count += 1
            unit_profit = round(selling_price - cost_price, 2)
            margin_pct = round(((selling_price - cost_price) / selling_price) * 100, 2) if selling_price > 0 else 0.0
            margin_sum += margin_pct
            cogs = round(u_sold * cost_price, 2)
            gross_profit = round(rev - cogs, 2)
            total_cogs += cogs
        else:
            unconfigured_count += 1
            unit_profit = None
            margin_pct = None
            cogs = None
            gross_profit = None

        total_revenue += rev

        items.append({
            "product_id": p.id,
            "name": p.name,
            "sku": p.sku,
            "image_url": p.image_url,
            "selling_price": selling_price,
            "cost_price": cost_price,
            "has_cost_price": cost_price is not None,
            "unit_profit": unit_profit,
            "gross_margin_percent": margin_pct,
            "units_sold": u_sold,
            "revenue": rev,
            "total_cogs": cogs,
            "gross_profit": gross_profit,
            "stock_quantity": p.stock_quantity,
        })

    items.sort(key=lambda x: ((x["units_sold"] or 0) > 0, x["gross_profit"] is not None, x["gross_profit"] or 0.0, x["revenue"]), reverse=True)

    total_gross_profit = round(total_revenue - total_cogs, 2) if configured_count > 0 else 0.0
    avg_margin = round(margin_sum / configured_count, 2) if configured_count > 0 else 0.0

    return {
        "period": period,
        "total_revenue": round(total_revenue, 2),
        "total_cogs": round(total_cogs, 2),
        "total_gross_profit": total_gross_profit,
        "average_margin_percent": avg_margin,
        "configured_count": configured_count,
        "unconfigured_count": unconfigured_count,
        "products": items,
    }


# ==========================================
# PHASE 4: PRODUCT DEMAND INSIGHTS
# ==========================================

@router.get("/api/seller/analytics/demand")
def get_product_demand_insights(
    period: str = Query("30d", description="today, 7d, 30d, 90d, year, all, custom"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Correlate wishlists, cart adds, sales velocity, inquiries and reviews to measure consumer demand."""
    start_d, end_d = resolve_analytics_period_bounds(period, start_date, end_date, db, seller.seller_id)

    products = db.query(Product).filter(Product.seller_id == seller.seller_id).all()
    p_ids = [p.id for p in products]

    if not p_ids:
        return {"items": [], "total_products": 0, "high_interest_low_stock_count": 0, "high_wishlist_low_sales_count": 0, "category_demand": []}

    wishlist_counts = dict(
        db.query(WishlistItem.product_id, func.count(WishlistItem.id))
        .filter(WishlistItem.product_id.in_(p_ids))
        .group_by(WishlistItem.product_id)
        .all()
    )

    cart_counts = dict(
        db.query(CartItem.product_id, func.coalesce(func.sum(CartItem.quantity), 0))
        .filter(CartItem.product_id.in_(p_ids))
        .group_by(CartItem.product_id)
        .all()
    )

    start_dt, end_dt = get_period_datetime_bounds(start_d, end_d)
    sales_filters = [
        OrderItem.product_id.in_(p_ids),
        OrderItem.seller_id == seller.seller_id,
        OrderItem.fulfillment_status != "CANCELLED",
        Order.status != "CANCELLED",
    ]
    if start_dt:
        sales_filters.append(Order.created_at >= start_dt)
    if end_dt:
        sales_filters.append(Order.created_at <= end_dt)

    sales_counts = dict(
        db.query(OrderItem.product_id, func.coalesce(func.sum(OrderItem.quantity), 0))
        .join(Order, OrderItem.order_id == Order.id)
        .filter(*sales_filters)
        .group_by(OrderItem.product_id)
        .all()
    )

    inq_q = (
        db.query(SupportQuery.product_id, func.count(SupportQuery.id))
        .filter(SupportQuery.product_id.in_(p_ids))
    )
    if start_dt:
        inq_q = inq_q.filter(SupportQuery.created_at >= start_dt)
    if end_dt:
        inq_q = inq_q.filter(SupportQuery.created_at <= end_dt)
    inquiry_counts = dict(inq_q.group_by(SupportQuery.product_id).all())

    review_stats = {
        row[0]: (row[1], float(row[2] or 0.0))
        for row in (
            db.query(
                ProductReview.product_id,
                func.count(ProductReview.id).label("count"),
                func.coalesce(func.avg(ProductReview.rating), 0.0).label("avg_rating"),
            )
            .filter(
                ProductReview.product_id.in_(p_ids),
                or_(
                    ProductReview.comment.is_(None),
                    ~ProductReview.comment.startswith("[This review has been removed"),
                ),
            )
            .group_by(ProductReview.product_id)
            .all()
        )
    }

    items = []
    high_demand_count = 0
    missed_sales_count = 0
    cat_sales: dict[str, dict[str, Any]] = {}

    for p in products:
        wl = int(wishlist_counts.get(p.id, 0))
        crt = int(cart_counts.get(p.id, 0))
        sls = int(sales_counts.get(p.id, 0))
        inq = int(inquiry_counts.get(p.id, 0))
        rev_count, rev_avg = review_stats.get(p.id, (0, 0.0))

        cat_name = p.category.name if p.category else "General"
        if cat_name not in cat_sales:
            cat_sales[cat_name] = {"category": cat_name, "units_sold": 0, "product_count": 0}
        cat_sales[cat_name]["units_sold"] += sls
        cat_sales[cat_name]["product_count"] += 1

        demand_score = round((crt * 3.0) + (wl * 2.0) + (sls * 1.5) + (inq * 1.0), 1)

        is_high_interest_low_stock = (demand_score >= 5 and (p.stock_quantity or 0) <= 5)
        is_high_wishlist_low_sales = (wl >= 3 and sls == 0)

        if is_high_interest_low_stock:
            high_demand_count += 1
        if is_high_wishlist_low_sales:
            missed_sales_count += 1

        items.append({
            "product_id": p.id,
            "name": p.name,
            "sku": p.sku,
            "image_url": p.image_url,
            "price": float(p.price),
            "stock_quantity": p.stock_quantity or 0,
            "wishlist_count": wl,
            "cart_quantity": crt,
            "sales_30d": sls,
            "units_sold": sls,
            "inquiries_count": inq,
            "reviews_count": rev_count,
            "average_rating": round(float(rev_avg), 1),
            "demand_score": demand_score,
            "is_high_interest_low_stock": is_high_interest_low_stock,
            "is_high_wishlist_low_sales": is_high_wishlist_low_sales,
        })

    items.sort(key=lambda x: x["demand_score"], reverse=True)
    category_demand = sorted(cat_sales.values(), key=lambda x: x["units_sold"], reverse=True)

    return {
        "period": period,
        "total_products": len(products),
        "high_interest_low_stock_count": high_demand_count,
        "high_wishlist_low_sales_count": missed_sales_count,
        "category_demand": category_demand,
        "items": items,
    }


# ==========================================
# PHASE 4: SHIPPING PERFORMANCE ANALYTICS
# ==========================================

@router.get("/api/seller/analytics/shipping")
def get_shipping_performance_analytics(
    period: str = Query("30d", description="today, 7d, 30d, 90d, year, all, custom"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Dispatch latency, transit duration, fulfillment success, and regional distribution."""
    start_d, end_d = resolve_analytics_period_bounds(period, start_date, end_date, db, seller.seller_id)
    start_dt, end_dt = get_period_datetime_bounds(start_d, end_d)
    query = (
        db.query(OrderItem, Order)
        .join(Order, OrderItem.order_id == Order.id)
        .filter(OrderItem.seller_id == seller.seller_id)
    )
    if start_dt:
        query = query.filter(Order.created_at >= start_dt)
    if end_dt:
        query = query.filter(Order.created_at <= end_dt)

    rows = query.all()

    total_orders = len(rows)
    status_counts = {
        "PROCESSING": 0,
        "READY_TO_SHIP": 0,
        "SHIPPED": 0,
        "DELIVERED": 0,
        "CANCELLED": 0,
    }
    dispatch_hours_list = []
    transit_days_list = []
    regional_counts = {}

    for item, order in rows:
        st = (item.fulfillment_status or "PROCESSING").upper()
        status_counts[st] = status_counts.get(st, 0) + 1

        dispatch_ts = item.shipped_at or getattr(item, "updated_at", None)
        if st in ("SHIPPED", "DELIVERED") and order.created_at and dispatch_ts:
            c_at = order.created_at.replace(tzinfo=timezone.utc) if order.created_at.tzinfo is None else order.created_at
            s_at = dispatch_ts.replace(tzinfo=timezone.utc) if dispatch_ts.tzinfo is None else dispatch_ts
            delta = (s_at - c_at).total_seconds() / 3600.0
            if delta >= 0:
                dispatch_hours_list.append(delta)

        deliv_ts = getattr(item, "delivered_at", None)
        ship_ts = getattr(item, "shipped_at", None)
        if st == "DELIVERED" and deliv_ts and ship_ts:
            s_ts = ship_ts.replace(tzinfo=timezone.utc) if ship_ts.tzinfo is None else ship_ts
            d_ts = deliv_ts.replace(tzinfo=timezone.utc) if deliv_ts.tzinfo is None else deliv_ts
            t_delta = (d_ts - s_ts).total_seconds() / 86400.0
            if t_delta >= 0:
                transit_days_list.append(t_delta)

        state_key = (order.shipping_state or "Other").strip()
        regional_counts[state_key] = regional_counts.get(state_key, 0) + 1

    delivered = status_counts.get("DELIVERED", 0)
    cancelled = status_counts.get("CANCELLED", 0)
    resolved = delivered + cancelled
    delivery_success_rate = round((delivered / resolved) * 100, 1) if resolved > 0 else 0.0
    cancellation_rate = round((cancelled / total_orders) * 100, 1) if total_orders > 0 else 0.0

    avg_dispatch_hours = round(sum(dispatch_hours_list) / len(dispatch_hours_list), 1) if dispatch_hours_list else 0.0
    avg_transit_days = round(sum(transit_days_list) / len(transit_days_list), 1) if transit_days_list else 0.0

    top_regions = [
        {"state": k, "orders_count": v, "share_percent": round((v / total_orders) * 100, 1) if total_orders > 0 else 0.0}
        for k, v in sorted(regional_counts.items(), key=lambda x: x[1], reverse=True)[:6]
    ]

    return {
        "period": period,
        "total_packages": total_orders,
        "status_breakdown": status_counts,
        "delivery_success_rate": delivery_success_rate,
        "cancellation_rate": cancellation_rate,
        "average_dispatch_latency_hours": avg_dispatch_hours,
        "estimated_transit_days": avg_transit_days,
        "top_regions": top_regions,
    }


# ==========================================
# PHASE 4: CUSTOMER INSIGHTS
# ==========================================

@router.get("/api/seller/analytics/customers")
def get_seller_customer_insights(
    period: str = Query("30d", description="today, 7d, 30d, 90d, year, all, custom"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Strictly merchant-isolated repeat buyer statistics, customer LTV, and geography."""
    start_d, end_d = resolve_analytics_period_bounds(period, start_date, end_date, db, seller.seller_id)
    start_dt, end_dt = get_period_datetime_bounds(start_d, end_d)
    orders_filters = [
        OrderItem.seller_id == seller.seller_id,
        OrderItem.fulfillment_status != "CANCELLED",
        Order.status != "CANCELLED",
    ]
    if start_dt:
        orders_filters.append(Order.created_at >= start_dt)
    if end_dt:
        orders_filters.append(Order.created_at <= end_dt)

    orders_q = (
        db.query(
            Order.buyer_id,
            Order.customer_name,
            Order.customer_email,
            Order.shipping_city,
            Order.shipping_state,
            Order.id.label("order_id"),
            Order.created_at,
            func.sum(func.coalesce(OrderItem.subtotal, OrderItem.quantity * OrderItem.price_at_purchase)).label("seller_subtotal"),
        )
        .join(OrderItem, Order.id == OrderItem.order_id)
        .filter(*orders_filters)
        .group_by(
            Order.buyer_id,
            Order.customer_name,
            Order.customer_email,
            Order.shipping_city,
            Order.shipping_state,
            Order.id,
            Order.created_at,
        )
        .all()
    )

    customers_map: dict[str, dict] = {}
    for row in orders_q:
        c_key = str(row.buyer_id or row.customer_email)
        sub = float(row.seller_subtotal or 0.0)
        if c_key not in customers_map:
            customers_map[c_key] = {
                "buyer_id": row.buyer_id,
                "customer_name": row.customer_name or "Valued Customer",
                "customer_email": row.customer_email,
                "city": row.shipping_city,
                "state": row.shipping_state,
                "orders_count": 0,
                "total_spend": 0.0,
                "first_order_date": row.created_at.isoformat() if row.created_at else None,
                "latest_order_date": row.created_at.isoformat() if row.created_at else None,
            }
        c_data = customers_map[c_key]
        c_data["orders_count"] += 1
        c_data["total_spend"] = round(c_data["total_spend"] + sub, 2)
        if row.created_at and row.created_at.isoformat() > (c_data["latest_order_date"] or ""):
            c_data["latest_order_date"] = row.created_at.isoformat()

    all_customers = list(customers_map.values())
    total_customers = len(all_customers)

    prior_buyer_ids = set()
    prior_emails = set()
    if start_d and all_customers:

        prior_q = (
            db.query(Order.buyer_id, Order.customer_email)
            .join(OrderItem, Order.id == OrderItem.order_id)
            .filter(
                OrderItem.seller_id == seller.seller_id,
                OrderItem.fulfillment_status != "CANCELLED",
                Order.status != "CANCELLED",
                Order.created_at < start_dt,
            )
        )
        for p_bid, p_email in prior_q.all():
            if p_bid:
                prior_buyer_ids.add(p_bid)
            if p_email:
                prior_emails.add(p_email.strip().lower())

    repeat_customers = []
    first_time_customers = []

    for c in all_customers:
        is_prior = (
            (c.get("buyer_id") and c["buyer_id"] in prior_buyer_ids) or
            (c.get("customer_email") and c["customer_email"].strip().lower() in prior_emails) or
            (c["orders_count"] > 1)
        )
        if is_prior:
            repeat_customers.append(c)
        else:
            first_time_customers.append(c)

    repeat_rate = round((len(repeat_customers) / total_customers) * 100, 1) if total_customers > 0 else 0.0
    total_revenue = sum(c["total_spend"] for c in all_customers)
    average_ltv = round(total_revenue / total_customers, 2) if total_customers > 0 else 0.0

    all_customers.sort(key=lambda x: x["total_spend"], reverse=True)
    top_customers = all_customers[:10]

    geo_distribution = {}
    for c in all_customers:
        loc = f"{c['city'] or 'Unknown'}, {c['state'] or 'Unknown'}"
        geo_distribution[loc] = geo_distribution.get(loc, 0) + 1

    geo_list = [
        {"location": loc, "customer_count": count}
        for loc, count in sorted(geo_distribution.items(), key=lambda x: x[1], reverse=True)[:8]
    ]

    return {
        "period": period,
        "total_unique_customers": total_customers,
        "first_time_customers": len(first_time_customers),
        "repeat_customers": len(repeat_customers),
        "repeat_customer_rate": repeat_rate,
        "average_customer_ltv": average_ltv,
        "total_customer_spend": round(total_revenue, 2),
        "top_customers": top_customers,
        "geographic_distribution": geo_list,
    }


# ==========================================
# PHASE 4: SELLER AUDIT & ACTIVITY HISTORY
# ==========================================

@router.get("/api/seller/audit-logs", response_model=SellerAuditLogListResponse)
def get_seller_audit_logs(
    category: Optional[str] = Query(None, description="PRODUCT, INVENTORY, ORDER, RETURN, SETTINGS, AUTH"),
    action: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve immutable chronological audit records for the seller's storefront."""
    # Enforce a strict server-side maximum limit of 10
    limit = min(max(int(limit), 1), 10)
    page = max(int(page), 1)

    query = (
        db.query(
            SellerAuditLog,
            User.name.label("actor_name"),
            User.role.label("actor_role"),
        )
        .outerjoin(User, SellerAuditLog.actor_id == User.id)
        .filter(SellerAuditLog.seller_id == seller.seller_id)
        .filter(
            ~func.upper(func.coalesce(SellerAuditLog.category, "")).like("%DISCOUNT%"),
            ~func.upper(func.coalesce(SellerAuditLog.category, "")).like("%COUPON%"),
            ~func.upper(func.coalesce(SellerAuditLog.action, "")).like("%DISCOUNT%"),
            ~func.upper(func.coalesce(SellerAuditLog.action, "")).like("%COUPON%"),
            ~func.upper(func.coalesce(SellerAuditLog.entity_type, "")).like("%COUPON%"),
            ~func.upper(func.coalesce(SellerAuditLog.entity_type, "")).like("%DISCOUNT%"),
        )
    )

    if isinstance(category, str) and category.strip().upper() not in ("ALL", ""):
        cat_clean = category.strip().upper()
        cat_variants = [cat_clean]
        if cat_clean.endswith("S"):
            cat_variants.append(cat_clean[:-1])
        else:
            cat_variants.append(f"{cat_clean}S")
        if cat_clean == "RETURN":
            cat_variants.extend(["RETURNS", "RETURNS_REFUNDS", "RETURN_REQUEST"])
        elif cat_clean in ("SETTINGS", "PROFILE", "SHOP_PROFILE", "SECURITY"):
            cat_variants.extend(["SETTINGS", "SETTING", "PROFILE", "SHOP_PROFILE", "SECURITY"])
        elif cat_clean in ("INQUIRY", "INQUIRIES"):
            cat_variants.extend(["INQUIRY", "INQUIRIES", "SUPPORT"])
        elif cat_clean in ("REVIEW", "REVIEWS"):
            cat_variants.extend(["REVIEW", "REVIEWS", "CUSTOMER_REVIEW"])
        elif cat_clean in ("OFFER", "OFFERS", "DEAL", "DEALS"):
            cat_variants.extend(["OFFER", "OFFERS", "DEAL", "DEALS"])
        elif cat_clean in ("NOTIFICATION", "NOTIFICATIONS"):
            cat_variants.extend(["NOTIFICATION", "NOTIFICATIONS"])
        query = query.filter(func.upper(SellerAuditLog.category).in_(cat_variants))
    if isinstance(action, str) and action.strip().upper() not in ("ALL", ""):
        query = query.filter(func.upper(SellerAuditLog.action) == action.strip().upper())
    if isinstance(search, str) and search.strip():
        search_clause = build_search_clause(
            search,
            id_cols=[SellerAuditLog.id],
            code_cols=[SellerAuditLog.entity_id],
            text_cols=[SellerAuditLog.entity_name, SellerAuditLog.action],
        )
        if search_clause is not None:
            query = query.filter(search_clause)

    total = query.count()
    total_pages = max(1, (total + limit - 1) // limit) if total > 0 else 1
    has_next = (page * limit) < total
    has_previous = page > 1

    rows = (
        query.order_by(SellerAuditLog.created_at.desc(), SellerAuditLog.id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    items = [
        SellerAuditLogItem(
            id=log.id,
            seller_id=log.seller_id,
            actor_id=log.actor_id,
            actor_name=actor_name or "System",
            actor_role=actor_role or ("ADMIN" if log.actor_id != log.seller_id else "SELLER"),
            category=log.category,
            action=log.action,
            entity_type=log.entity_type,
            entity_id=str(log.entity_id) if log.entity_id is not None else None,
            entity_name=log.entity_name,
            previous_values=log.previous_values,
            new_values=log.new_values,
            status=log.status or "SUCCESS",
            reason=log.reason,
            ip_address=log.ip_address,
            created_at=log.created_at.isoformat() if log.created_at else None,
        )
        for log, actor_name, actor_role in rows
    ]

    return SellerAuditLogListResponse(
        items=items,
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        has_next=has_next,
        has_previous=has_previous,
        page_size=limit,
        total_records=total,
        has_prev=has_previous,
    )


# =============================================================================
# Phase 3: Seller Offers & Promotional Pricing Endpoints
# =============================================================================

from app.schemas.seller_offer import (  # noqa: E402
    SellerOfferCreate,
    SellerOfferListResponse,
    SellerOfferResponse,
    SellerOfferUpdate,
)
from app.services.offer_service import (  # noqa: E402
    ensure_utc,
    evaluate_offer_status,
    format_offer_response,
    get_current_utc_time,
    validate_offer_parameters,
)


@router.post("/api/seller/offers", response_model=SellerOfferResponse, status_code=status.HTTP_201_CREATED)
def create_seller_offer(
    payload: SellerOfferCreate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Create a new promotional offer for an individual product or specific variant.
    
    If submitted for publishing (publish=True or submit_for_approval=True), validates parameters
    and automatically publishes:
    - ACTIVE if start_date <= now
    - SCHEDULED if start_date > now
    No Admin approval required!
    """
    product, variant, base_price = validate_offer_parameters(
        db=db,
        seller_id=seller.seller_id,
        product_id=payload.product_id,
        variant_id=payload.variant_id,
        offer_price=payload.offer_price,
        start_date=payload.start_date,
        end_date=payload.end_date,
    )

    should_publish = bool(payload.publish or payload.submit_for_approval)
    now = get_current_utc_time()
    start_dt = ensure_utc(payload.start_date)

    if should_publish:
        initial_status = "ACTIVE" if (start_dt is None or now >= start_dt) else "SCHEDULED"
    else:
        initial_status = "DRAFT"

    offer = SellerOffer(
        seller_id=seller.seller_id,
        product_id=payload.product_id,
        variant_id=payload.variant_id,
        title=payload.title.strip() if payload.title else None,
        discount_type=payload.discount_type,
        discount_value=payload.discount_value,
        offer_price=payload.offer_price,
        original_price=base_price,
        start_date=ensure_utc(payload.start_date),
        end_date=ensure_utc(payload.end_date),
        status=initial_status,
    )

    db.add(offer)
    db.flush()

    if initial_status == "ACTIVE":
        search_sync.enqueue_product_sync(db, offer.product_id)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="OFFER",
        action="CREATE_OFFER",
        entity_type="SellerOffer",
        entity_id=offer.id,
        entity_name=offer.title or f"Offer #{offer.id}",
        new_values={
            "offer_id": offer.id,
            "title": offer.title,
            "product_id": offer.product_id,
            "product_name": product.name if product else None,
            "variant_id": offer.variant_id,
            "variant_title": variant.title if variant else None,
            "original_price": float(base_price),
            "offer_price": float(offer.offer_price),
            "discount_type": offer.discount_type,
            "discount_value": float(offer.discount_value) if offer.discount_value is not None else None,
            "start_date": offer.start_date.isoformat() if offer.start_date else None,
            "end_date": offer.end_date.isoformat() if offer.end_date else None,
            "status": offer.status,
            "description": f"Created {offer.status.lower()} deal '{offer.title or f'Offer #{offer.id}'}' for {product.name}" + (f" ({variant.title})" if variant else "") + f" at ₹{float(offer.offer_price):.2f} (original: ₹{float(base_price):.2f})",
        },
        reason=f"Created {offer.status.lower()} deal for product #{offer.product_id}",
    )

    db.commit()
    db.refresh(offer)

    return format_offer_response(offer, now)


@router.get("/api/seller/offers", response_model=SellerOfferListResponse)
def list_seller_offers(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status: DRAFT, PENDING, APPROVED, ACTIVE, PAUSED, REJECTED, EXPIRED, ALL"),
    product_id: Optional[int] = Query(None, description="Filter by product ID"),
    search: Optional[str] = Query(None, description="Search by title or product name"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve all promotional offers managed by the authenticated seller."""
    now = get_current_utc_time()
    query = db.query(SellerOffer).join(Product, Product.id == SellerOffer.product_id).filter(
        SellerOffer.seller_id == seller.seller_id
    )

    if product_id is not None:
        query = query.filter(SellerOffer.product_id == product_id)

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                SellerOffer.title.ilike(term),
                Product.name.ilike(term),
            )
        )

    # Fetch all matching offers to evaluate dynamic status
    all_offers = query.order_by(desc(SellerOffer.created_at), desc(SellerOffer.id)).all()

    # Apply request-time status evaluation
    evaluated_offers = []
    for off in all_offers:
        dyn_status = evaluate_offer_status(off, now, auto_commit=True, db=db)
        if status_filter and status_filter.upper() != "ALL":
            if dyn_status != status_filter.upper():
                continue
        evaluated_offers.append(off)

    total = len(evaluated_offers)
    paged_offers = evaluated_offers[offset : offset + limit]

    return SellerOfferListResponse(
        total=total,
        items=[format_offer_response(off, now) for off in paged_offers],
    )


@router.get("/api/seller/offers/{offer_id}", response_model=SellerOfferResponse)
def get_seller_offer_detail(
    offer_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Retrieve detailed metadata for an individual seller offer."""
    offer = db.query(SellerOffer).filter(
        SellerOffer.id == offer_id,
        SellerOffer.seller_id == seller.seller_id,
    ).first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found or not owned by your merchant account.")

    now = get_current_utc_time()
    evaluate_offer_status(offer, now, auto_commit=True, db=db)
    return format_offer_response(offer, now)


@router.put("/api/seller/offers/{offer_id}", response_model=SellerOfferResponse)
def update_seller_offer(
    offer_id: int,
    payload: SellerOfferUpdate,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Update an offer. Material changes to approved/active offers reset status to PENDING."""
    offer = db.query(SellerOffer).filter(
        SellerOffer.id == offer_id,
        SellerOffer.seller_id == seller.seller_id,
    ).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found or not owned by your merchant account.")

    if offer.status == "ENDED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An ended offer cannot be modified.",
        )

    prev_status = offer.status
    now = get_current_utc_time()

    # Determine proposed values
    proposed_price = payload.offer_price if payload.offer_price is not None else Decimal(str(offer.offer_price))
    proposed_start = payload.start_date if payload.start_date is not None else offer.start_date
    proposed_end = payload.end_date if payload.end_date is not None else offer.end_date

    # Validate parameters
    product, variant, base_price = validate_offer_parameters(
        db=db,
        seller_id=seller.seller_id,
        product_id=offer.product_id,
        variant_id=offer.variant_id,
        offer_price=proposed_price,
        start_date=proposed_start,
        end_date=proposed_end,
        exclude_offer_id=offer.id,
    )

    prev_snapshot = {
        "title": offer.title,
        "offer_price": float(offer.offer_price),
        "discount_type": offer.discount_type,
        "discount_value": float(offer.discount_value) if offer.discount_value is not None else None,
        "start_date": offer.start_date.isoformat() if offer.start_date else None,
        "end_date": offer.end_date.isoformat() if offer.end_date else None,
        "status": prev_status,
    }

    if payload.title is not None:
        offer.title = payload.title.strip() if payload.title.strip() else None
    if payload.discount_type is not None:
        offer.discount_type = payload.discount_type
    if payload.discount_value is not None:
        offer.discount_value = payload.discount_value
    if payload.offer_price is not None:
        offer.offer_price = payload.offer_price
    if payload.start_date is not None:
        offer.start_date = ensure_utc(payload.start_date)
    if payload.end_date is not None:
        offer.end_date = ensure_utc(payload.end_date)

    offer.original_price = base_price

    should_publish = bool(payload.publish or payload.submit_for_approval)
    start_dt = ensure_utc(offer.start_date)

    # Lifecycle status transition
    if prev_status in ("APPROVED", "ACTIVE", "SCHEDULED"):
        # Validated updates to an active/scheduled offer stay published without Admin approval
        offer.status = "ACTIVE" if (start_dt is None or now >= start_dt) else "SCHEDULED"
        search_sync.enqueue_product_sync(db, offer.product_id)
    elif should_publish:
        offer.status = "ACTIVE" if (start_dt is None or now >= start_dt) else "SCHEDULED"
        offer.rejection_reason = None
        offer.admin_action_reason = None
        offer.reviewed_by = None
        offer.reviewed_at = None
        search_sync.enqueue_product_sync(db, offer.product_id)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="OFFER",
        action="UPDATE_OFFER",
        entity_type="SellerOffer",
        entity_id=offer.id,
        entity_name=offer.title or f"Offer #{offer.id}",
        previous_values=prev_snapshot,
        new_values={
            "title": offer.title,
            "offer_price": float(offer.offer_price),
            "discount_type": offer.discount_type,
            "discount_value": float(offer.discount_value) if offer.discount_value is not None else None,
            "start_date": offer.start_date.isoformat() if offer.start_date else None,
            "end_date": offer.end_date.isoformat() if offer.end_date else None,
            "status": offer.status,
        },
    )

    db.commit()
    db.refresh(offer)

    return format_offer_response(offer, now)


@router.post("/api/seller/offers/{offer_id}/publish", response_model=SellerOfferResponse)
@router.post("/api/seller/offers/{offer_id}/submit", response_model=SellerOfferResponse)
def publish_seller_offer(
    offer_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Publish a draft or rejected offer directly without Admin approval."""
    offer = db.query(SellerOffer).filter(
        SellerOffer.id == offer_id,
        SellerOffer.seller_id == seller.seller_id,
    ).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found or not owned by your merchant account.")

    if offer.status == "ENDED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An ended offer cannot be republished.",
        )

    now = get_current_utc_time()
    start_dt = ensure_utc(offer.start_date)
    end_dt = ensure_utc(offer.end_date)

    if end_dt is not None and end_dt <= now:
        offer.status = "EXPIRED"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot publish an offer whose validity period has already expired.",
        )

    # Re-validate
    product, variant, base_price = validate_offer_parameters(
        db=db,
        seller_id=seller.seller_id,
        product_id=offer.product_id,
        variant_id=offer.variant_id,
        offer_price=Decimal(str(offer.offer_price)),
        start_date=offer.start_date,
        end_date=offer.end_date,
        exclude_offer_id=offer.id,
    )

    offer.original_price = base_price
    offer.status = "ACTIVE" if (start_dt is None or now >= start_dt) else "SCHEDULED"
    offer.rejection_reason = None
    offer.admin_action_reason = None
    offer.reviewed_by = None
    offer.reviewed_at = None

    search_sync.enqueue_product_sync(db, offer.product_id)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="OFFER",
        action="PUBLISH_OFFER",
        entity_type="SellerOffer",
        entity_id=offer.id,
        entity_name=offer.title or f"Offer #{offer.id}",
        new_values={"status": offer.status},
    )

    db.commit()
    db.refresh(offer)

    return format_offer_response(offer, now)


submit_seller_offer_for_approval = publish_seller_offer


@router.post("/api/seller/offers/{offer_id}/pause", response_model=SellerOfferResponse)
def pause_seller_offer(
    offer_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Pause an approved or active offer temporarily."""
    offer = db.query(SellerOffer).filter(
        SellerOffer.id == offer_id,
        SellerOffer.seller_id == seller.seller_id,
    ).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found or not owned by your merchant account.")

    if offer.status == "ENDED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An ended offer cannot be paused.",
        )

    now = get_current_utc_time()
    dyn_status = evaluate_offer_status(offer, now)

    if dyn_status not in ("APPROVED", "ACTIVE", "SCHEDULED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only ACTIVE or SCHEDULED offers can be paused (current status: {dyn_status}).",
        )

    offer.status = "PAUSED"
    offer.paused_by_admin = False

    search_sync.enqueue_product_sync(db, offer.product_id)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="OFFER",
        action="PAUSE_OFFER",
        entity_type="SellerOffer",
        entity_id=offer.id,
        entity_name=offer.title or f"Offer #{offer.id}",
        previous_values={"status": "ACTIVE"},
        new_values={"status": "PAUSED"},
    )

    db.commit()
    db.refresh(offer)

    return format_offer_response(offer, now)


@router.post("/api/seller/offers/{offer_id}/resume", response_model=SellerOfferResponse)
def resume_seller_offer(
    offer_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Resume a previously paused offer."""
    offer = db.query(SellerOffer).filter(
        SellerOffer.id == offer_id,
        SellerOffer.seller_id == seller.seller_id,
    ).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found or not owned by your merchant account.")

    if offer.status == "ENDED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This offer was terminated by an administrator and can never be resumed.",
        )

    if offer.status != "PAUSED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only PAUSED offers can be resumed (current status: {offer.status}).",
        )

    if getattr(offer, "paused_by_admin", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This offer was paused by an administrator (Reason: {offer.admin_action_reason or 'Administrative hold'}). It cannot be resumed by the merchant.",
        )

    now = get_current_utc_time()
    end_dt = ensure_utc(offer.end_date)
    if end_dt is not None and now > end_dt:
        offer.status = "EXPIRED"
        db.commit()
        db.refresh(offer)
        search_sync.enqueue_product_sync(db, offer.product_id)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot resume offer because its validity period has already expired.",
        )

    start_dt = ensure_utc(offer.start_date)
    offer.status = "ACTIVE" if (start_dt is None or now >= start_dt) else "SCHEDULED"
    offer.paused_by_admin = False
    offer.admin_action_reason = None

    search_sync.enqueue_product_sync(db, offer.product_id)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="OFFER",
        action="RESUME_OFFER",
        entity_type="SellerOffer",
        entity_id=offer.id,
        entity_name=offer.title or f"Offer #{offer.id}",
        previous_values={"status": "PAUSED"},
        new_values={"status": offer.status},
    )

    db.commit()
    db.refresh(offer)

    return format_offer_response(offer, now)


@router.post("/api/seller/offers/{offer_id}/end", response_model=SellerOfferResponse)
def end_seller_offer(
    offer_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Permanently end an active, scheduled, or paused offer (Seller-initiated)."""
    offer = db.query(SellerOffer).filter(
        SellerOffer.id == offer_id,
        SellerOffer.seller_id == seller.seller_id,
    ).with_for_update().first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found or not owned by your merchant account.")

    if offer.status == "ENDED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Offer has already been ended.",
        )

    now = get_current_utc_time()
    prev_status = offer.status
    offer.status = "ENDED"

    search_sync.enqueue_product_sync(db, offer.product_id)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="OFFER",
        action="END_OFFER",
        entity_type="SellerOffer",
        entity_id=offer.id,
        entity_name=offer.title or f"Offer #{offer.id}",
        previous_values={"status": prev_status},
        new_values={"status": "ENDED"},
    )

    db.commit()
    db.refresh(offer)

    return format_offer_response(offer, now)


@router.delete("/api/seller/offers/{offer_id}", response_model=MessageResponse)
def delete_seller_offer(
    offer_id: int,
    seller: SellerContext = Depends(get_current_approved_seller),
    db: Session = Depends(get_db),
):
    """Delete a draft or rejected offer."""
    offer = db.query(SellerOffer).filter(
        SellerOffer.id == offer_id,
        SellerOffer.seller_id == seller.seller_id,
    ).first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found or not owned by your merchant account.")

    if offer.status not in ("DRAFT", "REJECTED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot delete an offer in '{offer.status}' status. Only DRAFT or REJECTED offers can be removed.",
        )

    del_prev = {
        "title": offer.title,
        "offer_price": float(offer.offer_price),
        "status": offer.status,
    }
    db.delete(offer)

    log_seller_activity(
        db=db,
        seller_id=seller.seller_id,
        actor_id=seller.user.id,
        category="OFFER",
        action="DELETE_OFFER",
        entity_type="SellerOffer",
        entity_id=offer_id,
        entity_name=offer.title or f"Offer #{offer_id}",
        previous_values=del_prev,
    )

    db.commit()

    return MessageResponse(message=f"Offer #{offer_id} successfully deleted.")
