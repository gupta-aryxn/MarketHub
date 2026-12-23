"""User, authentication, address, and merchant application database models."""

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import relationship

from app.core.crypto import EncryptedString
from app.db.session import Base


class User(Base):
    """Platform user account model.

    Roles supported:
    - BUYER: Standard consumer (default).
    - SELLER: Boutique merchant (access governed by seller_applications.status: DRAFT, PENDING, REJECTED, APPROVED).
    - ADMIN: Marketplace administrator with portal access (/admin).
    """
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=True)
    google_sub = Column(String(255), unique=True, index=True, nullable=True)
    profile_picture_url = Column(String(500), nullable=True)
    role = Column(String(20), nullable=False, default="BUYER")
    account_status = Column(String(20), nullable=False, default="ACTIVE", server_default="ACTIVE")
    phone = Column(EncryptedString("users.phone"), nullable=True)
    gender = Column(String(20), nullable=True)
    date_of_birth = Column(Date, nullable=True)
    order_emails_enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    promotional_emails_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    password_changed_at = Column(DateTime(timezone=True), nullable=True)
    tokens_revoked_at = Column(DateTime(timezone=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)

    addresses = relationship("UserAddress", back_populates="user", cascade="all, delete-orphan")
    cart = relationship("Cart", back_populates="user", uselist=False, cascade="all, delete-orphan")
    wishlist = relationship("Wishlist", back_populates="user", uselist=False, cascade="all, delete-orphan")
    orders = relationship("Order", back_populates="buyer", cascade="all, delete-orphan")


class SellerApplication(Base):
    """Merchant boutique application submitted by a registered user.

    Statuses:
    - DRAFT: Incomplete application saved by applicant to resume later.
    - PENDING: Awaiting review by platform administrator.
    - APPROVED: Approved; user role is promoted to SELLER.
    - REJECTED: Declined by administrator.
    """
    __tablename__ = "seller_applications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    shop_name = Column(String(100), nullable=True)
    status = Column(String(20), default="PENDING", nullable=False)
    current_step = Column(Integer, default=1, nullable=True)
    rejection_reason = Column(Text, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    approval_acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    reapplication_eligible_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    phone = Column(EncryptedString("seller_applications.phone"), nullable=True)
    business_type = Column(String(50), nullable=True)
    gstin = Column(EncryptedString("seller_applications.gstin"), nullable=True)
    pan_number = Column(EncryptedString("seller_applications.pan_number"), nullable=True)
    business_email = Column(EncryptedString("seller_applications.business_email"), nullable=True)
    business_phone = Column(EncryptedString("seller_applications.business_phone"), nullable=True)

    business_address = Column(EncryptedString("seller_applications.business_address"), nullable=True)
    city = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    pincode = Column(String(20), nullable=True)
    country = Column(String(100), default="India", nullable=False)
    pickup_address = Column(EncryptedString("seller_applications.pickup_address"), nullable=True)

    categories = Column(Text, nullable=True)
    business_description = Column(Text, nullable=True)
    logo_url = Column(String(500), nullable=True)
    banner_url = Column(String(500), nullable=True)

    notification_status = Column(String(20), default="PENDING", nullable=False)
    notification_sent_at = Column(DateTime(timezone=True), nullable=True)
    notification_error = Column(Text, nullable=True)
    notification_type = Column(String(20), nullable=True)


class RevokedToken(Base):
    """Persistent blocklist for revoked JWT access tokens."""
    __tablename__ = "revoked_tokens"

    id = Column(Integer, primary_key=True, index=True)
    jti = Column(String(64), unique=True, index=True, nullable=True)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PasswordResetToken(Base):
    """Cryptographically secure, single-use password reset tokens."""
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")


class VerificationCode(Base):
    """Temporary OTP/token storage for email/phone verification and account deletion."""
    __tablename__ = "verification_codes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    target = Column(String(255), nullable=False)
    code = Column(String(64), nullable=False)
    verification_type = Column(String(50), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User")


class UserAddress(Base):
    """Saved delivery and billing addresses for customer accounts."""
    __tablename__ = "user_addresses"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    full_name = Column(String(100), nullable=False)
    phone = Column(EncryptedString("user_addresses.phone"), nullable=False)
    street_address = Column(EncryptedString("user_addresses.street_address"), nullable=False)
    apartment = Column(EncryptedString("user_addresses.apartment"), nullable=True)
    city = Column(String(100), nullable=False)
    state = Column(String(100), nullable=False)
    pincode = Column(String(10), nullable=False)
    country = Column(String(100), nullable=False, default="India")
    is_default = Column(Boolean, nullable=False, default=False)
    address_type = Column(String(20), nullable=False, default="HOME")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("User", back_populates="addresses")


class RefreshToken(Base):
    """Stores hashed opaque refresh tokens with family-based rotation & reuse detection."""

    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    family_id = Column(String(64), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    parent_id = Column(Integer, ForeignKey("refresh_tokens.id", ondelete="SET NULL"), nullable=True)
    replaced_by_id = Column(Integer, nullable=True)
    user_agent = Column(String(255), nullable=True)
    ip_address = Column(String(64), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_reason = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
