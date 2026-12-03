"""Pydantic request and response schemas for MarketHub."""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

# Monetary type: maintains Decimal in backend logic, serializes to float with 2 decimal places for JSON API compatibility
Money = Annotated[
    Decimal,
    PlainSerializer(
        lambda v: float(round(v, 2)) if v is not None else None,
        return_type=float,
        when_used="json",
    ),
]


# --- Validation Regex Patterns ---
GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
PAN_REGEX = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$")
PINCODE_REGEX = re.compile(r"^[1-9][0-9]{5}$")
PHONE_REGEX = re.compile(r"^\+?[0-9]{10,15}$")


def validate_gstin_format(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip().upper()
    if not cleaned:
        return None
    if not GSTIN_REGEX.match(cleaned):
        raise ValueError("Invalid GSTIN format. Expected 15-character format, e.g., 22AAAAA0000A1Z5")
    return cleaned


def validate_pan_format(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip().upper()
    if not cleaned:
        return None
    if not PAN_REGEX.match(cleaned):
        raise ValueError("Invalid PAN format. Expected 10-character format, e.g., ABCDE1234F")
    return cleaned


def validate_phone_format(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = re.sub(r"[\s\-]", "", v.strip())
    if not cleaned:
        return None
    if not PHONE_REGEX.match(cleaned):
        raise ValueError("Invalid phone number format. Must contain 10-15 digits.")
    return cleaned


def validate_pincode_format(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        return None
    if not PINCODE_REGEX.match(cleaned):
        raise ValueError("Invalid PIN code. Expected 6 digits (Indian postal code), e.g., 560001")
    return cleaned

# --- 1. User & Authentication Schemas ---

class UserCreate(BaseModel):
    """Payload required to register a new user account."""
    name: str = Field(min_length=2, max_length=100, description="Full name of the user")
    email: EmailStr = Field(description="Unique email address")
    password: str = Field(min_length=8, max_length=128, description="Plaintext password (hashed before save)")


class UserLogin(BaseModel):
    """Credentials required to log into an existing account."""
    email: EmailStr
    password: str
    context: str | None = Field(default="home", description="Authentication entry point: 'home' or 'seller'")


class PasswordResetRequest(BaseModel):
    """Payload to initiate a password reset."""
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    """Payload to complete a password reset."""
    token: str = Field(min_length=1, max_length=255, description="Secret single-use reset token")
    new_password: str = Field(min_length=8, max_length=128, description="New account password (min 8 characters)")


class PasswordResetVerify(BaseModel):
    """Payload to verify token validity before presenting reset form."""
    token: str = Field(min_length=1, max_length=255, description="Secret single-use reset token")


class GoogleAuthRequest(BaseModel):
    """Payload for Google Identity Services authentication."""
    id_token: str = Field(description="Google OpenID Connect ID token credential")
    context: str | None = Field(default="home", description="Authentication entry point: 'home' or 'seller'")
    password: str | None = Field(default=None, description="Optional password for reauthenticating and linking an existing account")


class UserResponse(BaseModel):
    """Safe public representation of a user (excludes hashed_password)."""
    id: int
    name: str
    email: str
    role: str = "BUYER"
    profile_picture_url: str | None = None
    seller_approval_pending_ack: bool = False
    has_seller_application: bool = False
    seller_application_status: str | None = None
    seller_application_step: int | None = None
    phone: str | None = None
    gender: str | None = None
    date_of_birth: str | None = None
    order_emails_enabled: bool = True
    promotional_emails_enabled: bool = False
    account_status: str = "ACTIVE"
    has_password: bool = True
    has_google_linked: bool = False
    created_at: str | datetime | None = None

    model_config = {"from_attributes": True}


class UserProfileUpdate(BaseModel):
    """Payload to update personal profile information."""
    name: str | None = Field(default=None, min_length=2, max_length=100)
    gender: str | None = Field(default=None, max_length=20)
    date_of_birth: str | None = None


class EmailUpdateRequest(BaseModel):
    """Request code to verify and bind a new email address."""
    new_email: EmailStr


class EmailUpdateVerify(BaseModel):
    """Verify code and update account email."""
    new_email: EmailStr
    code: str = Field(min_length=4, max_length=10)


class PhoneUpdateRequest(BaseModel):
    """Request OTP to update account phone number."""
    new_phone: str = Field(min_length=10, max_length=20)


class PhoneUpdateVerify(BaseModel):
    """Verify OTP and save updated phone number."""
    new_phone: str = Field(min_length=10, max_length=20)
    code: str = Field(min_length=4, max_length=10)


class ChangePasswordRequest(BaseModel):
    """Payload to change account password."""
    current_password: str | None = Field(default=None, description="Current password (required if account has password set)")
    new_password: str = Field(min_length=8, max_length=128, description="New secure password")


class NotificationPreferencesUpdate(BaseModel):
    """Payload to update email notification preferences."""
    order_emails_enabled: bool
    promotional_emails_enabled: bool


class NotificationPreferencesResponse(BaseModel):
    """Response containing email notification preferences."""
    order_emails_enabled: bool
    promotional_emails_enabled: bool


class AccountDeletePrecheckResponse(BaseModel):
    """Response containing pre-flight checks before account deletion."""
    can_delete: bool
    blockers: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    pending_orders_count: int = 0
    active_returns_count: int = 0
    requires_password: bool = True


class AccountDeleteRequest(BaseModel):
    """Payload to safely deactivate and anonymize an account."""
    password: str | None = None
    confirmation: str = Field(description="Must match 'DELETE' or account email")
    code: str | None = None


class AuthResponse(BaseModel):
    """Successful authentication response containing JWT token and user info."""
    access_token: str
    token_type: str = "bearer"
    message: str
    user: UserResponse


class LoginResponse(BaseModel):
    """Successful login response containing JWT token and user info."""
    access_token: str
    token_type: str = "bearer"
    message: str
    user: UserResponse


class MessageResponse(BaseModel):
    """Generic status/acknowledgment response."""
    message: str


# --- 2. Seller Application Schemas ---

class SellerApplicationCreate(BaseModel):
    """Payload to apply for a boutique storefront from an existing user account."""
    shop_name: str = Field(min_length=2, max_length=100, description="Name of the prospective shop")
    phone: str | None = Field(None, max_length=20)
    business_type: str | None = Field(default="Individual", max_length=50)
    gstin: str | None = Field(None, max_length=15)
    pan_number: str | None = Field(None, max_length=10)
    business_email: EmailStr | None = None
    business_phone: str | None = Field(None, max_length=20)
    business_address: str | None = Field(None, max_length=300)
    city: str | None = Field(None, max_length=100)
    state: str | None = Field(None, max_length=100)
    pincode: str | None = Field(None, max_length=10)
    country: str | None = Field(default="India", max_length=50)
    pickup_address: str | None = Field(None, max_length=300)
    categories: list[str] | str | None = None
    business_description: str | None = Field(None, max_length=1000)

    @field_validator("gstin")
    @classmethod
    def check_gstin(cls, v: str | None) -> str | None:
        return validate_gstin_format(v)

    @field_validator("pan_number")
    @classmethod
    def check_pan(cls, v: str | None) -> str | None:
        return validate_pan_format(v)

    @field_validator("phone", "business_phone")
    @classmethod
    def check_phone(cls, v: str | None) -> str | None:
        return validate_phone_format(v)

    @field_validator("pincode")
    @classmethod
    def check_pincode(cls, v: str | None) -> str | None:
        return validate_pincode_format(v)


class SellerRegisterRequest(BaseModel):
    """Payload to register a new user account and submit seller application in one step."""
    name: str = Field(min_length=2, max_length=100, description="Full name of the applicant")
    email: EmailStr = Field(description="Unique email address")
    password: str | None = Field(None, max_length=128, description="Account password")
    phone: str = Field(min_length=10, max_length=20, description="Mobile number")

    shop_name: str = Field(min_length=2, max_length=100, description="Name of the prospective shop")
    business_type: str = Field(default="Individual", max_length=50, description="Individual, Proprietorship, Partnership, Company")
    gstin: str | None = Field(None, max_length=15, description="GSTIN optional where legally not required")
    pan_number: str | None = Field(None, max_length=10, description="PAN Number where applicable")
    business_email: EmailStr | None = Field(None, description="Business email address")
    business_phone: str | None = Field(None, max_length=20, description="Business phone number")

    business_address: str = Field(min_length=5, max_length=300, description="Office / Business address")
    city: str = Field(min_length=2, max_length=100, description="City")
    state: str = Field(min_length=2, max_length=100, description="State")
    pincode: str = Field(min_length=6, max_length=10, description="PIN Code")
    country: str = Field(default="India", max_length=50, description="Country")
    pickup_address: str | None = Field(None, max_length=300, description="Pickup / Warehouse address")

    categories: list[str] | str = Field(default_factory=list, description="Product categories to sell")
    business_description: str | None = Field(None, max_length=1000, description="Short business description")
    agree_terms: bool = Field(default=True, description="Accept Seller Agreement & Privacy Policy")

    @field_validator("password", mode="before")
    @classmethod
    def clean_password(cls, v: str | None) -> str | None:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("gstin")
    @classmethod
    def check_gstin(cls, v: str | None) -> str | None:
        return validate_gstin_format(v)

    @field_validator("pan_number")
    @classmethod
    def check_pan(cls, v: str | None) -> str | None:
        return validate_pan_format(v)

    @field_validator("phone", "business_phone")
    @classmethod
    def check_phone(cls, v: str | None) -> str | None:
        return validate_phone_format(v)

    @field_validator("pincode")
    @classmethod
    def check_pincode(cls, v: str | None) -> str | None:
        return validate_pincode_format(v)


class SellerApplicationItem(BaseModel):
    id: int
    shop_name: str | None = None
    status: str
    current_step: int = 1
    created_at: str | None = None
    notification_status: str | None = None


class SellerDraftSave(BaseModel):
    """Payload to save incomplete seller application progress as draft."""
    name: str | None = None
    email: EmailStr | None = None
    password: str | None = None
    phone: str | None = None

    shop_name: str | None = None
    business_type: str | None = None
    gstin: str | None = None
    pan_number: str | None = None
    business_email: EmailStr | None = None
    business_phone: str | None = None

    business_address: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = None
    country: str | None = "India"
    pickup_address: str | None = None

    categories: list[str] | str | None = None
    business_description: str | None = None
    current_step: int = Field(default=1, ge=1, le=4)


class SellerDraftData(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    shop_name: str | None = None
    business_type: str | None = None
    gstin: str | None = None
    pan_number: str | None = None
    business_email: str | None = None
    business_phone: str | None = None
    business_address: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = None
    country: str | None = "India"
    pickup_address: str | None = None
    categories: list[str] | None = None
    business_description: str | None = None


class SellerDraftResponse(BaseModel):
    has_draft: bool
    current_step: int = 1
    application_id: int | None = None
    status: str | None = None
    access_token: str | None = None
    token_type: str = "bearer"
    user: UserResponse | None = None
    data: SellerDraftData | None = None
    message: str | None = None


class SellerRegisterResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    message: str
    user: UserResponse
    application: SellerApplicationItem


class SellerApplicationReview(BaseModel):
    """Administrative decision on a pending seller application."""
    status: Literal["APPROVED", "REJECTED"]
    rejection_reason: str | None = Field(None, max_length=1000, description="Reason for rejection (mandatory if status is REJECTED)")

    @model_validator(mode="after")
    def validate_rejection_reason(self) -> "SellerApplicationReview":
        if self.status == "REJECTED":
            if not self.rejection_reason or len(self.rejection_reason.strip()) < 5:
                raise ValueError("A clear rejection reason (at least 5 characters) is required when rejecting an application.")
            self.rejection_reason = self.rejection_reason.strip()
        return self


# --- 3. Admin Dashboard & Metrics Schemas ---

class AdminOverviewStats(BaseModel):
    """Aggregated marketplace statistics for the Admin Overview tab."""
    total_users: int
    total_buyers: int
    total_sellers: int
    active_sellers: int = 0
    approved_sellers: int = 0
    total_admins: int
    total_applications: int
    pending_applications: int
    approved_applications: int
    rejected_applications: int
    draft_applications: int = 0
    total_products: int = 0
    active_products: int = 0
    inactive_products: int = 0
    products_supported: bool = False
    products_note: str = "Product catalog module pending backend implementation"
    total_orders: int = 0
    pending_orders: int = 0
    completed_orders: int = 0
    cancelled_orders: int = 0
    orders_supported: bool = False
    orders_note: str = "Order metrics are unavailable"
    gross_sales: Money = Decimal("0.00")
    pending_payments: int = 0
    completed_payments: int = 0
    failed_payments: int = 0
    refunded_payments: int = 0
    payment_totals_supported: bool = False
    total_revenue: Money = Decimal("0.00")
    revenue_supported: bool = False
    return_requests: int = 0
    refund_requests: int = 0
    customer_queries: int = 0
    period_start: str | None = None
    period_end: str | None = None


class AdminTrendItem(BaseModel):
    date: str
    users: int = 0
    orders: int = 0
    gross_sales: Money = Decimal("0.00")


class AdminDistributionItem(BaseModel):
    label: str
    count: int


class AdminTopProduct(BaseModel):
    product_id: int
    product_name: str
    seller_id: int
    seller_name: str
    units_sold: int
    gross_sales: Money


class AdminTopSeller(BaseModel):
    seller_id: int
    seller_name: str
    shop_name: str
    orders: int
    gross_sales: Money


class RegistrationTrendItem(BaseModel):
    """Daily signup count for SVG bar chart scaling."""
    date: str
    count: int


class ApplicationDistributionItem(BaseModel):
    """Application count and percentage breakdown across review statuses."""
    status: str
    count: int
    percentage: float


class AdminRecentUser(BaseModel):
    """Summary record of a recently registered member."""
    id: int
    name: str
    email: str
    role: str
    created_at: str | None = None


class AdminRecentApplication(BaseModel):
    """Summary record of a recently submitted merchant application."""
    id: int
    user_id: int
    applicant_name: str | None = None
    applicant_email: str | None = None
    shop_name: str | None = None
    status: str
    created_at: str | None = None


class AdminStatsResponse(BaseModel):
    """Complete payload returned by GET /api/admin/stats."""
    overview: AdminOverviewStats
    registration_trends: list[RegistrationTrendItem]
    seller_registration_trends: list[RegistrationTrendItem] = []
    application_distribution: list[ApplicationDistributionItem]
    activity_trends: list[AdminTrendItem] = []
    order_status_distribution: list[AdminDistributionItem] = []
    payment_status_distribution: list[AdminDistributionItem] = []
    product_category_distribution: list[AdminDistributionItem] = []
    top_products: list[AdminTopProduct] = []
    top_sellers: list[AdminTopSeller] = []
    recent_users: list[AdminRecentUser]
    recent_applications: list[AdminRecentApplication]


# --- 4. Admin User Management Schemas ---

class AdminUserDetail(BaseModel):
    """User account details enriched with optional boutique shop status."""
    id: int
    name: str
    email: str
    phone: str | None = None
    role: str
    account_status: str = "ACTIVE"
    created_at: str | None = None
    shop_name: str | None = None
    application_status: str | None = None
    application_id: int | None = None
    application_created_at: str | None = None
    business_type: str | None = None
    business_description: str | None = None
    business_address: str | None = None
    business_phone: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = None
    rejection_reason: str | None = None
    product_count: int = 0
    active_product_count: int = 0
    inactive_product_count: int = 0
    order_count: int = 0
    completed_order_count: int = 0
    pending_order_count: int = 0
    sales_total: Money = Decimal("0.00")
    return_count: int = 0
    refund_count: int = 0
    query_count: int = 0


class AdminUsersListResponse(BaseModel):
    """Paginated user directory response returned by GET /api/admin/users."""
    total: int
    users: list[AdminUserDetail]


# --- 5. Admin Seller Applications Schemas ---

class AdminApplicationDetail(BaseModel):
    """Seller application record with applicant user information."""
    id: int
    user_id: int
    applicant_name: str | None = None
    applicant_email: str | None = None
    shop_name: str | None = None
    status: str
    phone: str | None = None
    business_type: str | None = None
    gstin: str | None = None
    pan_number: str | None = None
    business_email: str | None = None
    business_phone: str | None = None
    business_address: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = None
    country: str | None = None
    pickup_address: str | None = None
    categories: list[str] | str | None = None
    business_description: str | None = None
    created_at: str | None = None
    reviewed_at: str | None = None
    rejection_reason: str | None = None
    reapplication_eligible_at: str | None = None
    notification_status: str | None = None
    notification_sent_at: str | None = None
    notification_error: str | None = None
    notification_type: str | None = None


class AdminApplicationsListResponse(BaseModel):
    """Paginated seller applications returned by GET /api/admin/seller-applications."""
    count: int
    total: int = 0
    limit: int = 20
    offset: int = 0
    applications: list[AdminApplicationDetail]


# --- 6. Seller Dashboard Schemas ---

class CategoryResponse(BaseModel):
    """Marketplace category details."""
    id: int
    name: str
    slug: str
    description: str | None = None
    image_url: str | None = None
    product_count: int = 0

    model_config = {"from_attributes": True}


class AdminCategoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    slug: str = Field(min_length=2, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    description: str | None = Field(default=None, max_length=255)
    image_url: str | None = Field(default=None, max_length=500)


class AdminCategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    slug: str | None = Field(default=None, min_length=2, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    description: str | None = Field(default=None, max_length=255)
    image_url: str | None = Field(default=None, max_length=500)


class AdminAccountStatusUpdate(BaseModel):
    account_status: Literal["ACTIVE", "SUSPENDED"]
    reason: str = Field(min_length=5, max_length=500)


class AdminUserUpdatePayload(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=100)
    email: EmailStr | None = None
    phone: str | None = None
    role: Literal["BUYER", "SELLER", "ADMIN"] | None = None
    account_status: Literal["ACTIVE", "SUSPENDED", "DEACTIVATED"] | None = None
    reason: str | None = Field(None, max_length=500)


class ProductVariantItem(BaseModel):
    """Database-backed product variant representing a distinct SKU option (size, color, storage, etc.)."""
    id: int
    product_id: int
    sku: str
    title: str
    attributes: dict[str, Any] = Field(default_factory=dict)
    price: Money
    cost_price: Money | None = None
    stock_quantity: int
    is_active: bool = True
    is_in_stock: bool = True
    mrp: Money | None = None
    images: list[str] = Field(default_factory=list, description="Ordered multiple images for this variant")

    model_config = {"from_attributes": True}


class ProductVariantCreate(BaseModel):
    """Payload to create a new product variant."""
    sku: str = Field(..., min_length=2, max_length=100, description="Unique variant SKU")
    title: str = Field(..., min_length=2, max_length=150, description="Variant display title")
    attributes: dict[str, Any] = Field(default_factory=dict, description="Variant attributes e.g. {'size': 'M', 'color': 'Navy'}")
    price: Decimal = Field(gt=Decimal("0"), decimal_places=2, description="Variant selling price")
    cost_price: Decimal | None = Field(None, ge=Decimal("0"), decimal_places=2, description="Variant cost price")
    stock_quantity: int = Field(default=0, ge=0, description="Stock available for this variant")
    is_active: bool = Field(default=True, description="Whether variant is active")
    images: list[str] | None = Field(default=None, description="Variant-specific images list")

    @field_validator("images", mode="before")
    def validate_variant_images(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("images must be a list of URL strings.")
        sanitized: list[str] = []
        for img in value:
            if not isinstance(img, str):
                continue
            cleaned = img.strip()
            if not cleaned:
                continue
            # Validate protocol: only relative /uploads/ or absolute http:// and https:// allowed
            lower = cleaned.lower()
            if lower.startswith("/uploads/"):
                sanitized.append(cleaned)
            elif lower.startswith("http://") or lower.startswith("https://"):
                # Disallow javascript:, data:, file:, etc. or arbitrary HTML
                if any(x in lower for x in ["<script", "<html", "<iframe", "javascript:", "vbscript:"]):
                    raise ValueError(f"Dangerous or invalid image URL: {cleaned}")
                sanitized.append(cleaned)
            else:
                raise ValueError(f"Image URL must start with http://, https://, or /uploads/. Received: {cleaned}")
        return sanitized


class ProductVariantUpdate(BaseModel):
    """Payload to update an existing variant."""
    sku: str | None = Field(None, min_length=2, max_length=100)
    title: str | None = Field(None, min_length=2, max_length=150)
    attributes: dict[str, Any] | None = None
    price: Decimal | None = Field(None, gt=Decimal("0"), decimal_places=2)
    cost_price: Decimal | None = Field(None, ge=Decimal("0"), decimal_places=2)
    stock_quantity: int | None = Field(None, ge=0)
    is_active: bool | None = None
    images: list[str] | None = Field(None, description="Updated ordered list of variant images")

    @field_validator("images", mode="before")
    def validate_variant_images(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("images must be a list of URL strings.")
        sanitized: list[str] = []
        for img in value:
            if not isinstance(img, str):
                continue
            cleaned = img.strip()
            if not cleaned:
                continue
            lower = cleaned.lower()
            if lower.startswith("/uploads/"):
                sanitized.append(cleaned)
            elif lower.startswith("http://") or lower.startswith("https://"):
                if any(x in lower for x in ["<script", "<html", "<iframe", "javascript:", "vbscript:"]):
                    raise ValueError(f"Dangerous or invalid image URL: {cleaned}")
                sanitized.append(cleaned)
            else:
                raise ValueError(f"Image URL must start with http://, https://, or /uploads/. Received: {cleaned}")
        return sanitized


class SellerPublicInfo(BaseModel):
    """Safe public store and seller profile data for Product Detail Page."""
    seller_id: int
    shop_name: str
    slug: str | None = None
    business_description: str | None = None
    city: str | None = None
    state: str | None = None
    is_verified: bool = True
    member_since: str | None = None
    average_rating: float | None = None
    total_reviews: int = 0
    has_sufficient_ratings: bool = False
    other_products: list[PublicProductItem] = Field(default_factory=list)


class ProductCreate(BaseModel):
    """Payload to create a new product in the seller's shop."""
    name: str = Field(min_length=2, max_length=200, description="Product title")
    description: str | None = Field(None, max_length=1000)
    price: Decimal = Field(gt=Decimal("0"), decimal_places=2, description="Product price (must be greater than 0)")
    cost_price: Decimal | None = Field(None, ge=Decimal("0"), decimal_places=2, description="Product unit cost price")
    category_id: int = Field(description="Assigned category ID")
    sku: str | None = Field(None, max_length=100, description="Stock Keeping Unit")
    image_url: str | None = Field(None, max_length=500, description="Primary product image URL")
    images: list[str] = Field(default_factory=list, description="Multiple gallery image URLs")
    stock_quantity: int = Field(default=0, ge=0, description="Available inventory count (cannot be negative)")
    specifications: dict[str, Any] = Field(default_factory=dict, description="Dynamic product specifications")
    is_cod_eligible: bool = Field(default=True, description="Whether Cash on Delivery is eligible")
    is_returnable: bool = Field(default=True, description="Whether product is eligible for return")
    return_window_days: int = Field(default=7, ge=0, le=30, description="Return window in days")
    warranty_duration: str | None = Field(None, max_length=100, description="Warranty duration e.g. '1 Year'")
    warranty_details: str | None = Field(None, max_length=500, description="Warranty coverage details")
    is_active: bool = Field(default=True, description="Whether the product is published and active")

    @field_validator("images", mode="before")
    def validate_parent_images(cls, value: object) -> object:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("images must be a list of URL strings.")
        if len(value) > 10:
            raise ValueError("A product can have a maximum of 10 images.")
        sanitized: list[str] = []
        for img in value:
            if not isinstance(img, str):
                continue
            cleaned = img.strip()
            if not cleaned:
                continue
            lower = cleaned.lower()
            if lower.startswith("/uploads/"):
                sanitized.append(cleaned)
            elif lower.startswith("http://") or lower.startswith("https://"):
                if any(x in lower for x in ["<script", "<html", "<iframe", "javascript:", "vbscript:"]):
                    raise ValueError(f"Dangerous or invalid image URL: {cleaned}")
                sanitized.append(cleaned)
            else:
                raise ValueError(f"Image URL must start with http://, https://, or /uploads/. Received: {cleaned}")
        return sanitized


class ProductUpdate(BaseModel):
    """Payload to modify an existing product."""
    name: str | None = Field(None, min_length=2, max_length=200)
    description: str | None = Field(None, max_length=1000)
    price: Decimal | None = Field(None, gt=Decimal("0"), decimal_places=2, description="Product price (must be greater than 0)")
    cost_price: Decimal | None = Field(None, ge=Decimal("0"), decimal_places=2)
    category_id: int | None = None
    sku: str | None = Field(None, max_length=100)
    image_url: str | None = Field(None, max_length=500)
    images: list[str] | None = None
    stock_quantity: int | None = Field(None, ge=0)
    specifications: dict[str, Any] | None = None
    is_cod_eligible: bool | None = None
    is_returnable: bool | None = None
    return_window_days: int | None = Field(None, ge=0, le=30)
    warranty_duration: str | None = Field(None, max_length=100)
    warranty_details: str | None = Field(None, max_length=500)
    is_active: bool | None = None

    @field_validator("images", mode="before")
    def validate_update_images(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("images must be a list of URL strings.")
        if len(value) > 10:
            raise ValueError("A product can have a maximum of 10 images.")
        sanitized: list[str] = []
        for img in value:
            if not isinstance(img, str):
                continue
            cleaned = img.strip()
            if not cleaned:
                continue
            lower = cleaned.lower()
            if lower.startswith("/uploads/"):
                sanitized.append(cleaned)
            elif lower.startswith("http://") or lower.startswith("https://"):
                if any(x in lower for x in ["<script", "<html", "<iframe", "javascript:", "vbscript:"]):
                    raise ValueError(f"Dangerous or invalid image URL: {cleaned}")
                sanitized.append(cleaned)
            else:
                raise ValueError(f"Image URL must start with http://, https://, or /uploads/. Received: {cleaned}")
        return sanitized


class ProductResponse(BaseModel):
    """Full product details returned to the seller."""
    id: int
    seller_id: int
    category_id: int
    category_name: str | None = None
    name: str
    description: str | None = None
    price: Money
    cost_price: Money | None = None
    sku: str | None = None
    image_url: str | None = None
    images: list[str] = Field(default_factory=list)
    stock_quantity: int
    specifications: dict[str, Any] = Field(default_factory=dict)
    is_cod_eligible: bool = True
    is_returnable: bool = True
    return_window_days: int = 7
    warranty_duration: str | None = None
    warranty_details: str | None = None
    is_active: bool
    moderation_status: str = "APPROVED"
    moderation_reason: str | None = None
    min_price: Money | None = None
    max_price: Money | None = None
    has_variants: bool = False
    variant_count: int = 0
    variants: list[ProductVariantItem] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None

    model_config = {"from_attributes": True}


class PublicProductItem(BaseModel):
    """Safe, minimal product representation for public storefront visitors (no private seller data)."""
    id: int
    name: str
    description: str | None = None
    price: Money
    category_id: int
    category_name: str | None = None
    category: str | None = None
    image_url: str | None = None
    images: list[str] = Field(default_factory=list)
    stock_quantity: int
    is_in_stock: bool
    availability_status: str = "IN_STOCK"
    store_name: str | None = None
    store_slug: str | None = None
    seller_id: int | None = None
    specifications: dict[str, Any] = Field(default_factory=dict)
    is_cod_eligible: bool = True
    is_returnable: bool = True
    return_window_days: int = 7
    warranty_duration: str | None = None
    warranty_details: str | None = None
    min_price: Money | None = None
    max_price: Money | None = None
    has_variants: bool = False
    variant_count: int = 0
    variants: list[ProductVariantItem] = Field(default_factory=list)
    seller_info: SellerPublicInfo | None = None
    similarity_score: float | None = None
    created_at: datetime | float | int | None = None

    model_config = {"from_attributes": True}


class SimilarProductsResponse(BaseModel):
    """List of similar products returned by GET /api/products/{id}/similar."""
    items: list[PublicProductItem]
    total: int
    is_semantic: bool = True
    model_config = {"from_attributes": True}


class PublicProductsListResponse(BaseModel):
    """Paginated collection of publicly visible marketplace products."""
    total: int
    total_count: int | None = None
    current_page: int = 1
    page_size: int = 20
    total_pages: int = 1
    products: list[PublicProductItem]


class SearchProductsResponse(BaseModel):
    """Paginated collection of marketplace search results returned by GET /api/search/products."""
    total: int
    page: int
    limit: int
    total_pages: int
    products: list[PublicProductItem]
    original_query: str | None = None
    normalized_query: str | None = None
    category_facets: dict[str, int] = Field(
        default_factory=dict,
        description="Dynamic distribution of matching product counts per category_id",
    )
    search_mode: str = Field(
        default="keyword",
        description="Retrieval strategy: hybrid, keyword, semantic_fallback, or postgresql_fallback",
    )
    search_diagnostics: dict[str, Any] | None = Field(
        default=None,
        description="Safe AI search diagnostics (provider, latency_ms, confidence, fallback_used, cache_hit)",
    )


class ImageUploadResponse(BaseModel):
    """Result of a successful product image upload."""
    image_url: str
    filename: str
    message: str = "Image uploaded successfully"


class AdminProductItem(BaseModel):
    """Detailed product listing with merchant details for administrator review."""
    id: int
    seller_id: int
    seller_name: str | None = None
    shop_name: str | None = None
    category_id: int
    category_name: str | None = None
    name: str
    description: str | None = None
    price: Money
    sku: str | None = None
    image_url: str | None = None
    images: list[str] = Field(default_factory=list)
    discount: float | None = None
    stock_quantity: int
    is_active: bool
    moderation_status: str = "APPROVED"
    moderation_reason: str | None = None
    variants_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None

    model_config = {"from_attributes": True}


class AdminProductsListResponse(BaseModel):
    """Paginated list of platform products for the Admin Dashboard."""
    total: int
    total_count: int
    current_page: int = 1
    page_size: int = 20
    total_pages: int = 1
    products: list[AdminProductItem]


class AdminProductModerationPayload(BaseModel):
    """Administrator moderation action for a merchant listing."""
    moderation_status: Literal["APPROVED", "SUSPENDED"]
    moderation_reason: str | None = Field(None, max_length=500)


class InventoryAdjustmentCreate(BaseModel):
    """Request payload to manually restock or deduct product inventory."""
    change_quantity: int = Field(description="Stock delta (positive to restock, negative to deduct)")
    reason: str = Field(min_length=2, max_length=100, description="RESTOCK, DAMAGE, AUDIT_CORRECTION, SALE, etc.")
    notes: str | None = Field(None, max_length=255)


class InventoryAdjustmentResponse(BaseModel):
    """Audit log entry for an inventory adjustment."""
    id: int
    product_id: int
    product_name: str | None = None
    seller_id: int
    seller_name: str | None = None
    change_quantity: int
    previous_stock: int
    new_stock: int
    reason: str
    notes: str | None = None
    created_at: str | None = None

    model_config = {"from_attributes": True}


class AdminProductCreatePayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    description: str | None = None
    price: float = Field(..., gt=0)
    category_id: int
    seller_id: int | None = None
    stock_quantity: int = Field(default=0, ge=0)
    sku: str | None = None
    image_url: str | None = None
    images: list[str] = Field(default_factory=list)
    discount: float | None = None
    is_active: bool = True
    specifications: dict[str, Any] = Field(default_factory=dict)


class AdminProductUpdatePayload(BaseModel):
    name: str | None = None
    description: str | None = None
    price: float | None = Field(default=None, gt=0)
    category_id: int | None = None
    seller_id: int | None = None
    stock_quantity: int | None = Field(default=None, ge=0)
    sku: str | None = None
    image_url: str | None = None
    images: list[str] | None = None
    discount: float | None = None
    is_active: bool | None = None
    moderation_status: str | None = None
    moderation_reason: str | None = None
    specifications: dict[str, Any] | None = None


class AdminInventoryAdjustRequest(BaseModel):
    mode: Literal["ADJUST", "SET"] = "ADJUST"
    quantity: int
    reason: str = Field("MANUAL", min_length=2, max_length=100)
    notes: str | None = Field(None, max_length=255)


class AdminOrderStatusUpdatePayload(BaseModel):
    status: Literal["PENDING", "CONFIRMED", "PROCESSING", "SHIPPED", "DELIVERED", "CANCELLED"]
    reason: str | None = None
    restock: bool = True


class AdminPaymentItem(BaseModel):
    id: int
    order_id: int
    order_number: str | None = None
    buyer_id: int | None = None
    buyer_name: str
    buyer_email: str
    amount: float
    payment_method: str
    payment_status: str
    created_at: str | None = None


class AdminPaymentsListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    total_pages: int
    payments: list[AdminPaymentItem]


class AdminReviewItem(BaseModel):
    id: int
    product_id: int
    product_name: str
    user_id: int
    user_name: str
    user_email: str
    rating: int
    comment: str | None = None
    is_verified_purchase: bool = False
    verified_purchase: bool = False
    created_at: str | None = None
    helpful_count: int = 0
    seller_response: str | None = None
    seller_response_at: str | None = None


class AdminReviewsListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    total_pages: int
    reviews: list[AdminReviewItem]


class AdminReviewModerationPayload(BaseModel):
    action: Literal["APPROVE", "HIDE", "DELETE"]
    reason: str | None = None


class OrderItemFulfillmentUpdate(BaseModel):
    """Update fulfillment status of an order item belonging to the seller."""
    fulfillment_status: Literal["PENDING", "PROCESSING", "READY_TO_SHIP", "SHIPPED", "DELIVERED", "CANCELLED"]
    tracking_number: str | None = Field(None, max_length=100)
    carrier_name: str | None = Field(None, max_length=100)
    cancellation_reason: str | None = Field(None, max_length=255)


class SellerOrderItemResponse(BaseModel):
    """Line item belonging to the seller within a customer order."""
    id: int
    order_id: int
    product_id: int
    product_name: str
    product_image: str | None = None
    quantity: int
    price_at_purchase: Money
    total_item_price: Money
    fulfillment_status: str
    tracking_number: str | None = None
    carrier_name: str | None = None
    order_date: str | None = None
    customer_name: str
    customer_email: str
    shipping_address: str
    payment_status: str
    updated_at: str | None = None


class ReturnStatusUpdate(BaseModel):
    """Seller decision on a return request."""
    status: Literal["ACCEPTED", "REJECTED"]
    seller_notes: str | None = Field(None, max_length=500)
    restock_inventory: bool = Field(
        default=False,
        description="Deprecated; inventory is restocked only after receipt and passed inspection.",
    )


class SellerReturnResponse(BaseModel):
    """Customer return request for a seller's item."""
    id: int
    order_item_id: int
    order_id: int
    product_id: int
    product_name: str
    quantity: int
    reason: str
    status: str
    request_type: str = "RETURN"
    requested_variant_id: int | None = None
    price_difference_amount: Money | None = None
    price_difference_status: str | None = None
    evidence_urls: list[str] = Field(default_factory=list)
    pickup_status: str = "NOT_SCHEDULED"
    inspection_passed: bool | None = None
    inspection_notes: str | None = None
    replacement_carrier_name: str | None = None
    replacement_tracking_number: str | None = None
    replacement_tracking_url: str | None = None
    replacement_dispatched_at: datetime | None = None
    seller_notes: str | None = None
    customer_name: str
    created_at: str | None = None
    updated_at: str | None = None


class RefundStatusUpdate(BaseModel):
    """Seller or Admin decision/note on a customer refund request."""
    status: str | None = None
    notes: str | None = Field(None, max_length=500)


class SellerRefundResponse(BaseModel):
    """Financial refund request associated with an order item."""
    id: int
    return_request_id: int | None = None
    order_item_id: int
    order_id: int
    product_name: str
    amount: Money
    reason: str
    status: str
    notes: str | None = None
    customer_name: str
    created_at: str | None = None
    updated_at: str | None = None


class SellerOverviewStatsResponse(BaseModel):
    """Real database statistics and recent activity for the Seller Dashboard overview."""
    shop_name: str
    total_products: int
    active_products: int
    inactive_products: int
    low_stock_products: int
    out_of_stock_products: int
    total_inventory: int = 0
    new_orders: int
    processing_orders: int
    ready_to_ship_orders: int = 0
    awaiting_shipment: int
    shipped_orders: int = 0
    completed_orders: int
    cancelled_orders: int = 0
    total_orders: int = 0
    pending_returns: int
    pending_refunds: int
    total_sales: Money
    gross_sales: Money = Decimal("0.00")
    gross_sales_mtd: Money = Decimal("0.00")
    gross_sales_all_time: Money = Decimal("0.00")
    paid_revenue: Money = Decimal("0.00")
    paid_revenue_mtd: Money = Decimal("0.00")
    paid_revenue_all_time: Money = Decimal("0.00")
    refunds_amount: Money = Decimal("0.00")
    net_earnings: Money = Decimal("0.00")
    recent_orders: list[SellerOrderItemResponse]
    low_stock_items: list[ProductResponse]


# --- Platform Support Query Schemas ---

class SupportQueryCreate(BaseModel):
    """Request payload for submitting a platform support inquiry via Contact Support."""
    name: str = Field(..., min_length=2, max_length=100, description="Submitter's full name")
    email: EmailStr = Field(..., description="Submitter's valid email address")
    subject: str = Field(..., min_length=3, max_length=200, description="Inquiry subject line")
    message: str = Field(..., min_length=10, description="Detailed description of the issue or inquiry")
    user_id: int | None = Field(default=None, description="Optional ID of authenticated user")
    product_id: int | None = Field(default=None, description="Optional associated product ID")


class SupportQueryStatusUpdate(BaseModel):
    """Payload for administrators updating ticket status and resolution notes."""
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"]
    admin_notes: str | None = Field(default=None, max_length=2000, description="Optional internal administrative notes")


class SupportQueryReplyCreate(BaseModel):
    """Customer-facing reply submitted by an admin for a support ticket."""
    message: str = Field(min_length=2, max_length=5000)
    status: str | None = None


class SupportQueryReplyResponse(BaseModel):
    """Customer-facing support ticket reply."""
    id: int
    query_id: int
    admin_id: int | None = None
    admin_name: str | None = None
    sender_id: int | None = None
    sender_role: str = "ADMIN"
    sender_name: str | None = None
    message: str
    email_sent: bool = False
    delivery_status: str = "SAVED_TO_HISTORY"
    delivery_error: str | None = None
    created_at: str | None = None

    model_config = {"from_attributes": True}


class SupportQueryResponse(BaseModel):
    """Complete representation of a customer support query ticket."""
    id: int
    user_id: int | None = None
    product_id: int | None = None
    seller_id: int | None = None
    is_public: bool = False
    name: str
    email: str
    subject: str
    message: str
    status: str
    admin_notes: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    replies: list[SupportQueryReplyResponse] = []

    model_config = {"from_attributes": True}


class SupportQuerySummary(BaseModel):
    """Aggregate statistics for support tickets in the database."""
    total: int = 0
    open: int = 0
    in_progress: int = 0
    resolved: int = 0
    closed: int = 0


class SupportQueryListResponse(BaseModel):
    """Paginated list of support queries for the Admin Dashboard."""
    total: int
    queries: list[SupportQueryResponse]
    summary: SupportQuerySummary | None = None


class SupportQuerySubmitResponse(BaseModel):
    """Response returned upon successfully saving a customer support query."""
    message: str
    query: SupportQueryResponse


# --- 13. Delivery & Pincode Checker Schemas ---

class ProductDeliveryCheckRequest(BaseModel):
    """Request to verify delivery serviceability and COD eligibility for a product."""
    pincode: str = Field(..., min_length=6, max_length=6, description="6-digit Indian postal code")

    @field_validator("pincode")
    @classmethod
    def validate_indian_pincode(cls, v: str) -> str:
        cleaned = v.strip()
        if not PINCODE_REGEX.match(cleaned):
            raise ValueError("Invalid Indian postal code. Must be 6 digits starting with 1-9.")
        return cleaned


class ProductDeliveryCheckResponse(BaseModel):
    """Delivery calculation response for a specific product and pincode."""
    pincode: str
    is_serviceable: bool
    estimated_delivery_days: int
    estimated_delivery_date: str
    shipping_fee: float = 0.0
    cod_available: bool = True
    city: str | None = None
    state: str | None = None
    message: str


# --- 14. Product Q&A and Customer Inquiry Schemas ---

class ProductInquiryReplyItem(BaseModel):
    """Customer-facing reply in Product Q&A."""
    id: int
    query_id: int
    sender_id: int | None = None
    sender_role: str = "ADMIN"  # "ADMIN" or "SELLER"
    sender_name: str | None = None
    message: str
    created_at: str | None = None

    model_config = {"from_attributes": True}


class ProductInquiryItem(BaseModel):
    """Customer question and store answers displayed on PDP."""
    id: int
    product_id: int
    user_id: int | None = None
    name: str
    question: str
    subject: str
    status: str
    created_at: str | None = None
    replies: list[ProductInquiryReplyItem] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ProductInquiriesResponse(BaseModel):
    """Collection of product questions and answers for PDP."""
    product_id: int
    total: int
    inquiries: list[ProductInquiryItem]


class SellerInquiryReplyCreate(BaseModel):
    """Seller response to a product inquiry."""
    message: str = Field(..., min_length=2, max_length=2000, description="Store reply message")


class SellerInquiryItem(BaseModel):
    """Product inquiry presented to the seller in the Seller Dashboard."""
    id: int
    product_id: int
    product_name: str | None = None
    product_title: str | None = None
    user_id: int | None = None
    customer_name: str
    user_name: str | None = None
    customer_email: str
    subject: str
    question: str
    message: str | None = None
    status: str
    created_at: str | None = None
    replies: list[ProductInquiryReplyItem] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class SellerInquiriesListResponse(BaseModel):
    """List of product inquiries for a seller."""
    total: int
    inquiries: list[SellerInquiryItem]


# --- 15. Product Ratings & Reviews Schemas ---

class ProductReviewCreate(BaseModel):
    """Request payload to submit a rating and review for a product."""
    rating: int = Field(..., ge=1, le=5, description="Star rating from 1 to 5")
    title: str = Field(..., min_length=2, max_length=200, description="Review headline")
    comment: str = Field(..., min_length=5, max_length=2000, description="Review body text")


class ProductReviewUpdate(BaseModel):
    """Request payload to edit an existing review."""
    rating: int | None = Field(None, ge=1, le=5, description="Updated star rating (1-5)")
    title: str | None = Field(None, min_length=2, max_length=200, description="Updated review headline")
    comment: str | None = Field(None, min_length=5, max_length=2000, description="Updated review body text")


class ProductReviewItem(BaseModel):
    """Public customer review item for storefront display."""
    id: int
    product_id: int
    user_id: int | None = None
    user_name: str
    rating: int
    title: str
    comment: str
    verified_purchase: bool = False
    helpful_count: int = 0
    has_voted_helpful: bool = False
    seller_response: str | None = None
    seller_response_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None

    model_config = {"from_attributes": True}


class SellerReviewReplyRequest(BaseModel):
    """Payload for an authenticated merchant posting a reply to a customer review."""
    response: str = Field(..., min_length=2, max_length=2000, description="Merchant's response to customer feedback")


class ProductReviewsSummaryResponse(BaseModel):
    """Aggregated ratings summary and customer reviews for a product."""
    product_id: int
    average_rating: float
    total_reviews: int
    rating_distribution: dict[int, int]
    user_review: ProductReviewItem | None = None
    can_review: bool = True
    is_verified_purchaser: bool = False
    reviews: list[ProductReviewItem]


class ReviewHelpfulVoteResponse(BaseModel):
    """Response returned upon voting on a review."""
    message: str
    helpful_count: int
    voted: bool
    has_voted: bool = False


# =============================================================================
# 16. User Address Schemas
# =============================================================================

class AddressCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=100)
    phone: str = Field(..., min_length=8, max_length=20)
    street_address: str = Field(..., min_length=3, max_length=255)
    apartment: str | None = Field(default=None, max_length=100)
    city: str = Field(..., min_length=2, max_length=100)
    state: str = Field(..., min_length=2, max_length=100)
    pincode: str = Field(..., pattern=r"^[1-9][0-9]{5}$", description="6-digit Indian PIN code")
    country: str = Field(default="India", max_length=100)
    is_default: bool = False
    address_type: str = Field(default="HOME", description="HOME, WORK, or OTHER")


class AddressUpdate(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    street_address: str | None = None
    apartment: str | None = None
    city: str | None = None
    state: str | None = None
    pincode: str | None = None
    country: str | None = None
    is_default: bool | None = None
    address_type: str | None = None


class AddressResponse(BaseModel):
    id: int
    user_id: int
    full_name: str
    phone: str
    street_address: str
    apartment: str | None = None
    city: str
    state: str
    pincode: str
    country: str
    is_default: bool
    address_type: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =============================================================================
# 17. Persistent Cart Schemas
# =============================================================================

class CartItemAddRequest(BaseModel):
    product_id: int
    variant_id: int | None = None
    quantity: int = Field(default=1, ge=1)


class CartItemUpdateRequest(BaseModel):
    quantity: int = Field(..., ge=0)


class CartSyncItem(BaseModel):
    productId: int | None = None
    product_id: int | None = None
    variantId: int | None = None
    variant_id: int | None = None
    quantity: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def populate_aliases(self):
        if self.productId is None and self.product_id is not None:
            self.productId = self.product_id
        elif self.product_id is None and self.productId is not None:
            self.product_id = self.productId
        if self.variantId is None and self.variant_id is not None:
            self.variantId = self.variant_id
        elif self.variant_id is None and self.variantId is not None:
            self.variant_id = self.variantId
        if self.productId is None:
            raise ValueError("product_id or productId is required")
        return self


class CartSyncRequest(BaseModel):
    items: list[CartSyncItem] = []


class CartItemDetail(BaseModel):
    id: int
    product_id: int
    product_name: str
    price: float
    image_url: str | None = None
    variant_id: int | None = None
    variant_title: str | None = None
    sku: str | None = None
    quantity: int
    max_stock: int
    seller_id: int
    store_name: str | None = None
    subtotal: float
    is_available: bool = True


class CartResponse(BaseModel):
    id: int
    items: list[CartItemDetail]
    item_count: int
    subtotal: float
    shipping_estimate: float
    discount_amount: float
    total: float


# =============================================================================
# 18. Persistent Wishlist Schemas
# =============================================================================

class WishlistAddRequest(BaseModel):
    product_id: int


class WishlistItemDetail(BaseModel):
    id: int
    product_id: int
    name: str
    price: float
    image_url: str | None = None
    category_name: str | None = None
    is_in_stock: bool
    added_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WishlistResponse(BaseModel):
    items: list[WishlistItemDetail]
    total: int


# =============================================================================
# 19. Multi-Seller Checkout & Order Schemas
# =============================================================================

class DirectBuyItem(BaseModel):
    product_id: int
    variant_id: int | None = None
    quantity: int = Field(default=1, ge=1)


class CheckoutSummaryRequest(BaseModel):
    direct_buy_item: DirectBuyItem | None = None
    shipping_pincode: str | None = None


class CheckoutLineItem(BaseModel):
    product_id: int
    product_name: str
    variant_id: int | None = None
    variant_title: str | None = None
    sku: str | None = None
    image_url: str | None = None
    unit_price: float
    quantity: int
    subtotal: float
    is_available: bool = True
    seller_id: int
    store_name: str | None = None


class CheckoutSellerGroup(BaseModel):
    seller_id: int
    store_name: str
    items: list[CheckoutLineItem]
    group_subtotal: float
    group_shipping: float = 0.0
    group_discount: float = 0.0


class CheckoutSummaryResponse(BaseModel):
    groups: list[CheckoutSellerGroup]
    item_count: int
    subtotal: float
    shipping_fee: float
    discount_amount: float
    total: float
    cod_eligible_all: bool = True


class OrderCreateRequest(BaseModel):
    address_id: int | None = None
    shipping_address: str | None = None
    shipping_city: str | None = None
    shipping_state: str | None = None
    shipping_pincode: str | None = None
    shipping_phone: str | None = None
    customer_name: str | None = None
    payment_method: Literal["COD", "PREPAID_PENDING"] = Field(
        default="COD",
        description="COD or PREPAID_PENDING; prepaid orders remain pending without provider confirmation",
    )
    direct_buy_item: DirectBuyItem | None = None

    @field_validator("payment_method", mode="before")
    @classmethod
    def normalize_payment_method(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value


class OrderItemPublic(BaseModel):
    id: int
    order_id: int
    product_id: int
    product_name: str
    variant_id: int | None = None
    variant_title: str | None = None
    sku: str | None = None
    image_url: str | None = None
    seller_id: int
    store_name: str | None = None
    quantity: int
    price_at_purchase: float
    subtotal: float
    fulfillment_status: str
    carrier_name: str | None = None
    tracking_number: str | None = None
    shipped_at: datetime | None = None
    delivered_at: datetime | None = None
    return_request_id: int | None = None
    return_status: str | None = None
    return_request_type: str | None = None
    return_pickup_status: str | None = None
    return_reason: str | None = None
    return_requested_at: datetime | None = None
    return_seller_notes: str | None = None


class OrderSellerFulfillmentGroup(BaseModel):
    seller_id: int
    store_name: str
    fulfillment_status: str
    items: list[OrderItemPublic]
    group_subtotal: float


class OrderResponse(BaseModel):
    id: int
    order_number: str
    buyer_id: int | None = None
    customer_name: str
    customer_email: str
    shipping_address: str
    shipping_phone: str | None = None
    shipping_city: str | None = None
    shipping_state: str | None = None
    shipping_pincode: str | None = None
    subtotal: float
    shipping_fee: float
    discount_amount: float
    total_amount: float
    payment_status: str
    payment_method: str
    status: str
    created_at: datetime
    items: list[OrderItemPublic]
    seller_groups: list[OrderSellerFulfillmentGroup]


class OrderListResponse(BaseModel):
    orders: list[OrderResponse]
    total: int
    page: int = 1
    limit: int = 20
    total_pages: int = 0


class OrderCancelRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=255)


class OrderReturnRequestCreate(BaseModel):
    reason: str = Field(..., min_length=5, max_length=255)
    quantity: int = Field(default=1, ge=1)


class ReturnRequestCreate(BaseModel):
    request_type: Literal["RETURN", "EXCHANGE", "REPLACEMENT"] = "RETURN"
    reason: str = Field(..., min_length=5, max_length=255)
    quantity: int = Field(default=1, ge=1)
    requested_variant_id: int | None = Field(None, gt=0)
    evidence_urls: list[str] = Field(default_factory=list, max_length=5)


class ReturnVariantOption(BaseModel):
    id: int
    title: str
    sku: str
    price: Money
    stock_quantity: int
    attributes: dict[str, Any] = Field(default_factory=dict)


class PickupScheduleUpdate(BaseModel):
    pickup_mode: Literal["MANUAL", "SHIPROCKET"] = "MANUAL"
    scheduled_at: datetime
    pickup_name: str | None = Field(None, max_length=100)
    pickup_phone: str | None = Field(None, max_length=20)
    pickup_address: str | None = Field(None, max_length=500)
    pickup_city: str | None = Field(None, max_length=100)
    pickup_state: str | None = Field(None, max_length=100)
    pickup_pincode: str | None = Field(None, max_length=20)
    courier_name: str | None = Field(None, max_length=100)
    tracking_number: str | None = Field(None, max_length=100)
    tracking_url: str | None = Field(None, max_length=500)


class PickupStatusUpdate(BaseModel):
    status: Literal[
        "ASSIGNED",
        "PICKED_UP",
        "IN_TRANSIT",
        "DELIVERED_TO_SELLER",
        "FAILED",
        "CANCELLED",
    ]
    description: str | None = Field(None, max_length=1000)
    location: str | None = Field(None, max_length=255)
    courier_name: str | None = Field(None, max_length=100)
    tracking_number: str | None = Field(None, max_length=100)
    tracking_url: str | None = Field(None, max_length=500)
    failure_reason: str | None = Field(None, max_length=1000)


class ReturnInspectionUpdate(BaseModel):
    passed: bool
    notes: str = Field(..., min_length=3, max_length=2000)


class ReplacementDispatchUpdate(BaseModel):
    carrier_name: str = Field(..., min_length=2, max_length=100)
    tracking_number: str = Field(..., min_length=3, max_length=100)
    tracking_url: str | None = Field(None, max_length=500)


class ShiprocketTrackingWebhook(BaseModel):
    shipment_id: str | None = None
    provider_order_id: str | int | None = Field(
        None,
        validation_alias=AliasChoices("provider_order_id", "sr_order_id"),
    )
    order_reference: str | int | None = Field(
        None,
        validation_alias=AliasChoices("order_reference", "order_id"),
    )
    awb: str | None = None
    status: str | None = Field(
        None,
        min_length=2,
        max_length=100,
        validation_alias=AliasChoices("status", "current_status", "shipment_status"),
    )
    courier_name: str | None = Field(None, max_length=100)
    description: str | None = Field(None, max_length=1000)
    location: str | None = Field(None, max_length=255)
    scans: list[dict[str, Any]] = Field(default_factory=list)


# =============================================================================
# 20. Seller Fulfilment & Store Profile Schemas
# =============================================================================

class SellerFulfillmentUpdateRequest(BaseModel):
    status: str = Field(..., description="PROCESSING, READY_TO_SHIP, SHIPPED, DELIVERED, or CANCELLED")
    carrier_name: str | None = None
    tracking_number: str | None = None


class SellerOrderItemDetail(BaseModel):
    id: int
    order_id: int
    order_number: str | None = None
    order_date: datetime | str | None = None
    customer_name: str
    customer_email: str
    shipping_address: str
    shipping_phone: str | None = None
    shipping_city: str | None = None
    shipping_state: str | None = None
    shipping_pincode: str | None = None
    product_id: int
    product_name: str
    product_image: str | None = None
    variant_id: int | None = None
    variant_title: str | None = None
    sku: str | None = None
    quantity: int
    price_at_purchase: float
    total_item_price: float | None = None
    subtotal: float | None = None
    fulfillment_status: str
    carrier_name: str | None = None
    tracking_number: str | None = None
    payment_status: str | None = None
    updated_at: datetime | str | None = None


class SellerOrdersListResponse(BaseModel):
    orders: list[SellerOrderItemDetail]
    total: int


class PublicStoreProfileResponse(BaseModel):
    seller_id: int
    shop_name: str
    slug: str | None = None
    business_type: str | None = None
    business_description: str | None = None
    city: str | None = None
    state: str | None = None
    logo_url: str | None = None
    banner_url: str | None = None
    is_verified: bool = True
    member_since: str | None = None
    product_count: int
    rating: float | None = None
    average_rating: float | None = None
    total_reviews: int = 0
    has_sufficient_ratings: bool = False
    categories: list[str] = []
    products: list[PublicProductItem] = []


# =============================================================================
# 21. Platform Configuration Settings Schemas
# =============================================================================

class PlatformSettingResponse(BaseModel):
    """Public representation of a single platform configuration setting."""
    key: str
    value: str
    description: str | None = None
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class PlatformSettingUpdate(BaseModel):
    """Payload to update a single platform setting value."""
    value: str = Field(..., min_length=1, max_length=200)


# =============================================================================
# 22. Homepage Management & Storefront Dynamic Sections Schemas
# =============================================================================

class HomepageItemResponse(BaseModel):
    """Curated product or category item belonging to a homepage section."""
    id: int
    section_id: int
    product_id: int | None = None
    category_id: int | None = None
    display_order: int
    badge_text: str | None = None
    original_price: float | None = None
    deal_price: float | None = None
    discount_percentage: int | None = None
    start_date: datetime | None = None
    end_date: datetime | None = None
    is_active: bool = True
    product: PublicProductItem | None = None
    category: CategoryResponse | None = None

    model_config = {"from_attributes": True}


class HomepageSectionResponse(BaseModel):
    """Homepage section with settings and populated items."""
    id: int
    section_key: str
    title: str
    subtitle: str | None = None
    is_enabled: bool = True
    display_order: int = 0
    mode: str = "MANUAL"
    max_items: int = 10
    is_published: bool = False
    updated_at: datetime | None = None
    items: list[HomepageItemResponse] = Field(default_factory=list)
    products: list[PublicProductItem] = Field(default_factory=list)
    categories: list[CategoryResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class HomepageConfigResponse(BaseModel):
    """Full homepage configuration including sections, status, and published metadata."""
    sections: list[HomepageSectionResponse]
    is_published: bool = True
    has_unpublished_changes: bool = False
    published_at: datetime | None = None


class HomepageSectionUpdatePayload(BaseModel):
    """Admin payload to update section-level settings."""
    title: str | None = Field(None, max_length=100)
    subtitle: str | None = Field(None, max_length=255)
    is_enabled: bool | None = None
    display_order: int | None = Field(None, ge=0)
    mode: Literal["MANUAL", "AUTOMATIC"] | None = None
    max_items: int | None = Field(None, ge=1, le=50)


class HomepageItemCreatePayload(BaseModel):
    """Admin payload to associate a product or category with a homepage section."""
    product_id: int | None = None
    category_id: int | None = None
    display_order: int | None = None
    badge_text: str | None = Field(None, max_length=50)
    original_price: float | None = None
    deal_price: float | None = None
    discount_percentage: int | None = Field(None, ge=1, le=99)
    start_date: datetime | None = None
    end_date: datetime | None = None


class HomepageItemUpdatePayload(BaseModel):
    """Admin payload to edit an existing homepage section item."""
    display_order: int | None = None
    badge_text: str | None = Field(None, max_length=50)
    original_price: float | None = None
    deal_price: float | None = None
    discount_percentage: int | None = Field(None, ge=1, le=99)
    start_date: datetime | None = None
    end_date: datetime | None = None
    is_active: bool | None = None


class HomepageReorderSectionsPayload(BaseModel):
    """Admin payload to reorder multiple homepage sections at once."""
    section_orders: list[dict[str, Any]]


class HomepageReorderItemsPayload(BaseModel):
    """Admin payload to reorder items within a section."""
    item_orders: list[dict[str, Any]]


# =============================================================================
# 23. Product Detail Page (PDP) AI Features Schemas
# =============================================================================

class AICompareProductItem(BaseModel):
    """Product snapshot with AI winner tag for side-by-side PDP comparison."""
    id: int
    name: str
    image_url: str | None = None
    price: Money
    original_price: Money | None = None
    deal_percentage: int | None = None
    average_rating: float = 0.0
    review_count: int = 0
    stock_quantity: int = 0
    is_in_stock: bool = True
    warranty_duration: str | None = None
    return_window_days: int = 7
    is_cod_eligible: bool = True
    store_name: str | None = None
    specifications: dict[str, Any] = Field(default_factory=dict)
    winner_tag: str | None = None
    is_current: bool = False


class AICompareResponse(BaseModel):
    """Response payload for GET /api/products/{product_id}/ai-compare."""
    source_product_id: int
    source_category_id: int | None = None
    source_category_name: str | None = None
    items: list[AICompareProductItem] = Field(default_factory=list)
    comparison_summary: str
    spec_keys: list[str] = Field(default_factory=list)
    provider: str = "deterministic"
    is_fallback: bool = False


class ProductAskAIRequest(BaseModel):
    """Request payload for POST /api/products/{product_id}/ask-ai."""
    question: str = Field(..., min_length=2, max_length=500, description="Customer question about this product")


class ProductAskAIResponse(BaseModel):
    """Grounded AI answer for a product question."""
    product_id: int
    question: str
    answer: str
    grounded_sources: list[str] = Field(default_factory=list)
    provider: str = "deterministic"
    is_fallback: bool = False


class SellerAIListingRequest(BaseModel):
    """Request payload for POST /api/seller/ai/generate-listing."""
    title: str = Field(..., min_length=2, max_length=200, description="Product title")
    category_id: int | None = Field(None, description="Optional category ID for context")
    category_name: str | None = Field(None, max_length=120, description="Optional category name override")
    brand_or_material: str | None = Field(None, max_length=200, description="Optional brand or material details")
    notes: str | None = Field(None, max_length=1000, description="Optional rough seller notes or bullet points")
    existing_description: str | None = Field(None, max_length=1000, description="Existing draft description to polish/improve")
    tone: str = Field("balanced", max_length=32, description="Copy tone: balanced, premium, concise, or technical")
    existing_specifications: dict[str, Any] = Field(default_factory=dict, description="Existing specs for grounding")


class SellerAIListingResponse(BaseModel):
    """Grounded AI product listing draft returned to the Seller Console."""
    description: str
    specifications: dict[str, str] = Field(default_factory=dict)
    validation_status: str = "PASSED"
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    provider: str = "fallback"
    model: str = "deterministic"
    is_fallback: bool = False


class SellerAIDraftReplyRequest(BaseModel):
    """Request payload for POST /api/seller/ai/draft-reply."""
    target_type: Literal["inquiry", "review"]
    target_id: int = Field(..., ge=1)
    tone: Literal["professional", "friendly", "apologetic"] = "professional"
    existing_draft: str | None = Field(None, max_length=1000, description="Optional rough seller reply to polish")


class SellerAIDraftReplyResponse(BaseModel):
    """Grounded AI reply draft for a seller inquiry or customer review."""
    draft_reply: str
    grounded_sources: list[str] = Field(default_factory=list)
    provider: str = "fallback"
    model: str = "deterministic"
    is_fallback: bool = False




