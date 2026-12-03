"""Domain Pydantic schemas for seller."""

from typing import Any

from pydantic import BaseModel

from app.schemas.base import (
    OrderItemFulfillmentUpdate,
    PublicStoreProfileResponse,
    SellerApplicationCreate,
    SellerApplicationItem,
    SellerApplicationReview,
    SellerDraftData,
    SellerDraftResponse,
    SellerDraftSave,
    SellerFulfillmentUpdateRequest,
    SellerInquiriesListResponse,
    SellerInquiryItem,
    SellerInquiryReplyCreate,
    SellerOrderItemDetail,
    SellerOrderItemResponse,
    SellerOrdersListResponse,
    SellerOverviewStatsResponse,
    SellerPublicInfo,
    SellerRefundResponse,
    SellerRegisterRequest,
    SellerRegisterResponse,
    SellerReturnResponse,
    SellerReviewReplyRequest,
)


class SellerNotificationItem(BaseModel):
    id: int
    seller_id: int
    category: str
    title: str
    message: str
    link: str | None = None
    is_read: bool
    created_at: str | None = None

    model_config = {"from_attributes": True}


class SellerNotificationListResponse(BaseModel):
    items: list[SellerNotificationItem]
    total: int
    unread_count: int
    page: int
    limit: int


class SellerAuditLogItem(BaseModel):
    id: int
    seller_id: int
    actor_id: int | None = None
    actor_name: str | None = None
    actor_role: str | None = None
    category: str
    action: str
    entity_type: str | None = None
    entity_id: str | None = None
    entity_name: str | None = None
    previous_values: dict[str, Any] | None = None
    new_values: dict[str, Any] | None = None
    status: str = "SUCCESS"
    reason: str | None = None
    ip_address: str | None = None
    created_at: str | None = None

    model_config = {"from_attributes": True}


class SellerAuditLogListResponse(BaseModel):
    items: list[SellerAuditLogItem]
    total: int
    page: int
    limit: int
    total_pages: int
    has_next: bool
    has_previous: bool
    page_size: int | None = None
    total_records: int | None = None
    has_prev: bool | None = None


__all__ = [
    "OrderItemFulfillmentUpdate",
    "PublicStoreProfileResponse",
    "SellerApplicationCreate",
    "SellerApplicationItem",
    "SellerApplicationReview",
    "SellerDraftData",
    "SellerDraftResponse",
    "SellerDraftSave",
    "SellerFulfillmentUpdateRequest",
    "SellerInquiriesListResponse",
    "SellerInquiryItem",
    "SellerInquiryReplyCreate",
    "SellerOrderItemDetail",
    "SellerOrderItemResponse",
    "SellerOrdersListResponse",
    "SellerOverviewStatsResponse",
    "SellerPublicInfo",
    "SellerRefundResponse",
    "SellerRegisterRequest",
    "SellerRegisterResponse",
    "SellerReturnResponse",
    "SellerReviewReplyRequest",
    "SellerNotificationItem",
    "SellerNotificationListResponse",
    "SellerAuditLogItem",
    "SellerAuditLogListResponse",
]
