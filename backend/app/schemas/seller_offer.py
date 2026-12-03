"""Pydantic schemas for Seller Offers and Admin Approval workflow."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class SellerOfferCreate(BaseModel):
    """Payload to create a new seller offer."""
    product_id: int = Field(..., gt=0, description="Product ID to which the offer applies")
    variant_id: Optional[int] = Field(None, gt=0, description="Optional variant ID")
    title: Optional[str] = Field(None, max_length=150, description="Offer display title e.g. Flash Deal")
    discount_type: str = Field(default="FIXED_PRICE", description="Discount calculation mode (FIXED_PRICE or PERCENTAGE)")
    discount_value: Optional[Decimal] = Field(None, ge=Decimal("0"), description="Percentage value if discount_type is PERCENTAGE")
    offer_price: Decimal = Field(..., gt=Decimal("0"), decimal_places=2, description="Target discounted selling price")
    start_date: datetime = Field(..., description="Offer validity start timestamp (ISO 8601 with timezone)")
    end_date: datetime = Field(..., description="Offer validity expiry timestamp (ISO 8601 with timezone)")
    submit_for_approval: bool = Field(default=False, description="Whether to publish immediately without Admin review (legacy alias)")
    publish: Optional[bool] = Field(None, description="Whether to publish deal immediately")

    @field_validator("discount_type")
    @classmethod
    def validate_discount_type(cls, v: str) -> str:
        clean = (v or "").upper().strip()
        if clean not in ("FIXED_PRICE", "PERCENTAGE"):
            raise ValueError("discount_type must be either FIXED_PRICE or PERCENTAGE")
        return clean


class SellerOfferUpdate(BaseModel):
    """Payload to edit an existing seller offer."""
    title: Optional[str] = Field(None, max_length=150)
    discount_type: Optional[str] = None
    discount_value: Optional[Decimal] = Field(None, ge=Decimal("0"))
    offer_price: Optional[Decimal] = Field(None, gt=Decimal("0"), decimal_places=2)
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    submit_for_approval: Optional[bool] = None
    publish: Optional[bool] = None

    @field_validator("discount_type")
    @classmethod
    def validate_discount_type(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        clean = v.upper().strip()
        if clean not in ("FIXED_PRICE", "PERCENTAGE"):
            raise ValueError("discount_type must be either FIXED_PRICE or PERCENTAGE")
        return clean


class AdminOfferReviewRequest(BaseModel):
    """Admin decision payload to approve or reject a pending offer."""
    action: Literal["APPROVE", "REJECT"] = Field(..., description="Decision action: APPROVE or REJECT")
    rejection_reason: Optional[str] = Field(None, max_length=500, description="Mandatory explanation if rejected")


class AdminOfferActionRequest(BaseModel):
    """Admin action payload to pause or terminate an offer with a mandatory reason."""
    reason: str = Field(..., min_length=3, max_length=500, description="Mandatory explanation reason for this action")


class SellerOfferResponse(BaseModel):
    """Full serialization of a Seller Offer."""
    id: int
    seller_id: int
    product_id: int
    product_name: str
    product_sku: Optional[str] = None
    product_category: Optional[str] = None
    product_image_url: Optional[str] = None
    available_stock: Optional[int] = None
    variant_id: Optional[int] = None
    variant_title: Optional[str] = None
    variant_sku: Optional[str] = None
    title: Optional[str] = None
    discount_type: str
    discount_value: Optional[float] = None
    offer_price: float
    original_price: float
    discount_percentage: float
    start_date: datetime
    end_date: datetime
    status: str
    rejection_reason: Optional[str] = None
    reviewed_by: Optional[int] = None
    reviewed_at: Optional[datetime] = None
    reviewer_name: Optional[str] = None
    admin_action_reason: Optional[str] = None
    paused_by_admin: bool = False
    ended_at: Optional[datetime] = None
    ended_by: Optional[int] = None
    ended_by_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    seller_name: Optional[str] = None
    seller_shop_name: Optional[str] = None
    seller_email: Optional[str] = None
    audit_logs: Optional[List[Dict[str, Any]]] = None

    model_config = {"from_attributes": True}


class SellerOfferListResponse(BaseModel):
    """Paginated collection of seller offers."""
    total: int
    items: List[SellerOfferResponse]
