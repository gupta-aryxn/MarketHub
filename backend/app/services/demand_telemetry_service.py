"""MarketHub Demand Telemetry Service (Phase 3B).

Handles ingestion, validation, query sanitization, idempotency,
product visibility verification, rate limiting, and retention pruning
for market-level demand signals.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Literal, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.demand_telemetry import ProductDemandEvent, SearchDemandEvent
from app.models.product import Product
from app.search.product_visibility import public_product_filters

logger = logging.getLogger(__name__)

# Supported event types
ProductDemandEventType = Literal[
    "PRODUCT_VIEW",
    "PRODUCT_IMPRESSION",
    "PRODUCT_CLICK",
    "CART_ADD",
    "CART_REMOVE",
    "WISHLIST_ADD",
    "WISHLIST_REMOVE",
]

# Supported sources
DemandEventSource = Literal[
    "PDP",
    "SEARCH",
    "HOMEPAGE",
    "CATEGORY",
    "CART",
    "WISHLIST",
]

# Regex patterns for sanitization
EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
CREDIT_CARD_REGEX = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
PHONE_REGEX = re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")
CONTROL_CHARS_REGEX = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class ProductEventCreate(BaseModel):
    product_id: int = Field(..., gt=0, description="Target product ID")
    event_type: ProductDemandEventType = Field(..., description="Telemetry event type")
    source: DemandEventSource = Field(..., description="Originating UI context")
    anonymous_session_id: str = Field(
        ...,
        min_length=8,
        max_length=64,
        description="Ephemeral client session identifier (no account binding)",
    )
    idempotency_key: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Unique event idempotency key for deduplication",
    )

    @field_validator("anonymous_session_id")
    @classmethod
    def validate_session_id(cls, v: str) -> str:
        cleaned = v.strip()
        if not re.match(r"^[A-Za-z0-9_\-\.:]+$", cleaned):
            raise ValueError("anonymous_session_id contains invalid characters")
        return cleaned

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, v: str) -> str:
        cleaned = v.strip()
        if not re.match(r"^[A-Za-z0-9_\-\.:]+$", cleaned):
            raise ValueError("idempotency_key contains invalid characters")
        return cleaned


class SearchEventCreate(BaseModel):
    query: str = Field(..., min_length=1, max_length=255, description="Search query string")
    result_count: int = Field(0, ge=0, description="Number of results returned for the query")
    source: DemandEventSource = Field("SEARCH", description="Originating UI context")
    anonymous_session_id: str = Field(
        ...,
        min_length=8,
        max_length=64,
        description="Ephemeral client session identifier",
    )
    idempotency_key: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Unique event idempotency key",
    )

    @field_validator("anonymous_session_id")
    @classmethod
    def validate_session_id(cls, v: str) -> str:
        cleaned = v.strip()
        if not re.match(r"^[A-Za-z0-9_\-\.:]+$", cleaned):
            raise ValueError("anonymous_session_id contains invalid characters")
        return cleaned

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, v: str) -> str:
        cleaned = v.strip()
        if not re.match(r"^[A-Za-z0-9_\-\.:]+$", cleaned):
            raise ValueError("idempotency_key contains invalid characters")
        return cleaned


def sanitize_search_query(raw_query: str) -> str:
    """Normalize, strip PII, and sanitize raw search queries.
    
    - Normalizes unicode (NFKC) and trims whitespace.
    - Converts to lowercase.
    - Redacts email addresses, phone numbers, and credit card sequences.
    - Strips non-printable and control characters.
    - Truncates to max 255 characters.
    """
    if not raw_query or not raw_query.strip():
        raise ValueError("Search query cannot be empty")

    normalized = unicodedata.normalize("NFKC", raw_query).strip().lower()
    
    # Strip control characters
    sanitized = CONTROL_CHARS_REGEX.sub("", normalized)

    # Redact sensitive PII patterns
    sanitized = EMAIL_REGEX.sub("[REDACTED]", sanitized)
    sanitized = CREDIT_CARD_REGEX.sub("[REDACTED]", sanitized)
    sanitized = PHONE_REGEX.sub("[REDACTED]", sanitized)

    sanitized = re.sub(r"\s+", " ", sanitized).strip()
    if not sanitized:
        raise ValueError("Search query cannot be empty after sanitization")

    return sanitized[:255]


def verify_product_public_visibility(db: Session, product_id: int) -> bool:
    """Check whether a product is approved, sellable, and in-stock.
    
    Uses standard public storefront filters:
    - Product is active and approved
    - Seller is approved and active
    - In-stock (either parent stock > 0 or at least one active variant with stock > 0)
    """
    filters = public_product_filters(require_available_stock=True)
    product_exists = (
        db.query(Product.id)
        .filter(Product.id == product_id)
        .filter(*filters)
        .first()
    )
    return product_exists is not None


class DemandTelemetryService:
    """Service handling telemetry validation, ingestion, and retention."""

    def record_product_event(
        self,
        db: Session,
        event: ProductEventCreate,
    ) -> Dict[str, Any]:
        """Ingest a product demand event with idempotency and visibility checks."""
        # 1. Check idempotency
        existing = (
            db.query(ProductDemandEvent.id)
            .filter(ProductDemandEvent.idempotency_key == event.idempotency_key)
            .first()
        )
        if existing:
            return {
                "status": "duplicate_ignored",
                "idempotency_key": event.idempotency_key,
                "event_type": event.event_type,
            }

        # 2. Verify product visibility and stock
        if not verify_product_public_visibility(db, event.product_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Product is not available or does not meet public visibility criteria",
            )

        # 3. Create event record
        db_event = ProductDemandEvent(
            product_id=event.product_id,
            event_type=event.event_type,
            source=event.source,
            anonymous_session_id=event.anonymous_session_id,
            idempotency_key=event.idempotency_key,
            created_at=datetime.now(timezone.utc),
        )

        try:
            db.add(db_event)
            db.commit()
            db.refresh(db_event)
            return {
                "status": "recorded",
                "id": db_event.id,
                "event_type": db_event.event_type,
                "idempotency_key": db_event.idempotency_key,
            }
        except IntegrityError:
            db.rollback()
            # Race condition on idempotency key - safely treat as duplicate
            return {
                "status": "duplicate_ignored",
                "idempotency_key": event.idempotency_key,
                "event_type": event.event_type,
            }
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Database error recording product demand event: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to process telemetry event",
            )

    def record_search_event(
        self,
        db: Session,
        event: SearchEventCreate,
    ) -> Dict[str, Any]:
        """Ingest a search demand event with idempotency and query sanitization."""
        # 1. Check idempotency
        existing = (
            db.query(SearchDemandEvent.id)
            .filter(SearchDemandEvent.idempotency_key == event.idempotency_key)
            .first()
        )
        if existing:
            return {
                "status": "duplicate_ignored",
                "idempotency_key": event.idempotency_key,
            }

        # 2. Sanitize search query
        try:
            sanitized_query = sanitize_search_query(event.query)
        except ValueError as val_err:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(val_err),
            )

        # 3. Create event record
        is_zero_result = (event.result_count == 0)
        db_event = SearchDemandEvent(
            query=sanitized_query,
            result_count=event.result_count,
            is_zero_result=is_zero_result,
            source=event.source,
            anonymous_session_id=event.anonymous_session_id,
            idempotency_key=event.idempotency_key,
            created_at=datetime.now(timezone.utc),
        )

        try:
            db.add(db_event)
            db.commit()
            db.refresh(db_event)
            return {
                "status": "recorded",
                "id": db_event.id,
                "query": db_event.query,
                "is_zero_result": db_event.is_zero_result,
                "idempotency_key": db_event.idempotency_key,
            }
        except IntegrityError:
            db.rollback()
            return {
                "status": "duplicate_ignored",
                "idempotency_key": event.idempotency_key,
            }
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Database error recording search demand event: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to process search telemetry event",
            )

    def prune_expired_events(
        self,
        db: Session,
        retention_days: int = 14,
    ) -> Dict[str, Any]:
        """Prune product and search events older than retention_days."""
        if retention_days < 1:
            raise ValueError("retention_days must be at least 1")

        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        try:
            del_prod = (
                db.query(ProductDemandEvent)
                .filter(ProductDemandEvent.created_at < cutoff)
                .delete(synchronize_session=False)
            )
            del_search = (
                db.query(SearchDemandEvent)
                .filter(SearchDemandEvent.created_at < cutoff)
                .delete(synchronize_session=False)
            )
            db.commit()
            return {
                "deleted_product_events": del_prod,
                "deleted_search_events": del_search,
                "retention_days": retention_days,
                "cutoff": cutoff.isoformat(),
            }
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Failed to prune expired telemetry events: %s", exc)
            raise


demand_telemetry_service = DemandTelemetryService()
