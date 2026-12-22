"""Catalog, product, variant, review, and search index database models."""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from app.db.session import Base


class Category(Base):
    """Centrally managed marketplace product categories."""
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)
    slug = Column(String(100), unique=True, nullable=False)
    description = Column(String(255), nullable=True)
    image_url = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Product(Base):
    """Products created and sold by an approved boutique merchant."""
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, index=True)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    price = Column(Numeric(10, 2), nullable=False)
    cost_price = Column(Numeric(10, 2), nullable=True)
    sku = Column(String(100), nullable=True, index=True)
    image_url = Column(String(500), nullable=True)
    images = Column(JSONB().with_variant(JSON, "sqlite"), nullable=True, default=list)
    stock_quantity = Column(Integer, nullable=False, default=0)
    specifications = Column(JSONB().with_variant(JSON, "sqlite"), nullable=True, default=dict)
    is_cod_eligible = Column(Boolean, nullable=False, default=True)
    is_returnable = Column(Boolean, nullable=False, default=True)
    return_window_days = Column(Integer, nullable=False, default=7)
    warranty_duration = Column(String(100), nullable=True)
    warranty_details = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    moderation_status = Column(String(20), nullable=False, default="APPROVED")
    moderation_reason = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    embedding = relationship(
        "ProductEmbedding",
        back_populates="product",
        uselist=False,
        cascade="all, delete-orphan",
    )
    category = relationship("Category")
    reviews = relationship(
        "ProductReview",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductReview.created_at.desc()",
    )
    variants = relationship(
        "ProductVariant",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductVariant.id.asc()",
    )
    enrichment_drafts = relationship(
        "ProductEnrichmentDraft",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductEnrichmentDraft.created_at.desc()",
    )


class ProductVariant(Base):
    """Database-backed product variants with individual SKU, price, stock, and attributes."""
    __tablename__ = "product_variants"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(
        Integer,
        ForeignKey("products.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    sku = Column(String(100), unique=True, index=True, nullable=False)
    title = Column(String(150), nullable=False)
    attributes = Column(JSONB().with_variant(JSON, "sqlite"), nullable=False, default=dict)
    price = Column(Numeric(10, 2), nullable=False)
    cost_price = Column(Numeric(10, 2), nullable=True)
    stock_quantity = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    product = relationship("Product", back_populates="variants")


class ProductReview(Base):
    """Customer ratings and reviews for marketplace products."""
    __tablename__ = "product_reviews"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(
        Integer,
        ForeignKey("products.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    user_name = Column(String(100), nullable=False)
    rating = Column(Integer, nullable=False)
    title = Column(String(200), nullable=False)
    comment = Column(Text, nullable=False)
    verified_purchase = Column(Boolean, nullable=False, default=False)
    helpful_count = Column(Integer, nullable=False, default=0)
    seller_response = Column(Text, nullable=True)
    seller_response_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)

    __table_args__ = (
        UniqueConstraint("product_id", "user_id", name="uq_product_user_review"),
    )

    product = relationship("Product", back_populates="reviews")
    user = relationship("User")
    votes = relationship("ProductReviewVote", back_populates="review", cascade="all, delete-orphan")


class ProductReviewVote(Base):
    """Helpful votes cast by authenticated users on customer product reviews."""
    __tablename__ = "product_review_votes"

    id = Column(Integer, primary_key=True, index=True)
    review_id = Column(
        Integer,
        ForeignKey("product_reviews.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("review_id", "user_id", name="uq_review_user_vote"),
    )

    review = relationship("ProductReview", back_populates="votes")
    user = relationship("User")


class InventoryAdjustment(Base):
    """Audit log tracking all inventory changes for stock integrity and transparency."""
    __tablename__ = "inventory_adjustments"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    variant_id = Column(Integer, ForeignKey("product_variants.id", ondelete="SET NULL"), nullable=True, index=True)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    change_quantity = Column(Integer, nullable=False)
    previous_stock = Column(Integer, nullable=False)
    new_stock = Column(Integer, nullable=False)
    reason = Column(String(100), nullable=False)
    notes = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    product = relationship("Product")
    variant = relationship("ProductVariant")
    seller = relationship("User")


class ProductEmbedding(Base):
    """Persistent product vector embeddings for semantic vector search."""
    __tablename__ = "product_embeddings"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(
        Integer,
        ForeignKey("products.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    embedding = Column(JSONB().with_variant(JSON, "sqlite"), nullable=False)
    dimensions = Column(Integer, nullable=False)
    model_name = Column(String(100), nullable=False)
    content_hash = Column(String(64), nullable=True, index=True)
    status = Column(String(20), nullable=True, default="COMPLETED")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    product = relationship("Product", back_populates="embedding")


class SearchSyncOutbox(Base):
    """Persistent transactional outbox buffer for Meilisearch product synchronization."""
    __tablename__ = "search_sync_outbox"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(String(64), unique=True, index=True, nullable=False)
    action = Column(String(50), nullable=False, index=True)
    entity_id = Column(Integer, nullable=True, index=True)
    status = Column(String(20), default="PENDING", nullable=False, index=True)
    retry_count = Column(Integer, default=0, nullable=False)
    max_retries = Column(Integer, default=5, nullable=False)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    next_retry_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    locked_at = Column(DateTime(timezone=True), nullable=True)
    failed_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_search_sync_outbox_poll", "status", "next_retry_at"),
    )


class ProductEnrichmentDraft(Base):
    """Staging drafts for AI-generated product descriptions and enriched catalog specifications."""
    __tablename__ = "product_enrichment_drafts"

    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(
        Integer,
        ForeignKey("products.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    original_description_snapshot = Column(Text, nullable=True)
    generated_description = Column(Text, nullable=False)
    generated_feature_bullets = Column(JSONB().with_variant(JSON, "sqlite"), nullable=False, default=list)
    extracted_specifications = Column(JSONB().with_variant(JSON, "sqlite"), nullable=False, default=dict)
    source_citations = Column(JSONB().with_variant(JSON, "sqlite"), nullable=False, default=list)
    generation_type = Column(String(50), nullable=False)  # EXTERNAL_RESEARCH, CATALOG_BASED_AI
    generation_model = Column(String(100), nullable=False)
    confidence_score = Column(Numeric(4, 2), nullable=False, default=1.0)
    validation_status = Column(String(20), nullable=False, default="PASSED")  # PASSED, WARNING, FAILED
    validation_errors = Column(JSONB().with_variant(JSON, "sqlite"), nullable=False, default=list)
    review_status = Column(String(20), nullable=False, default="PENDING_REVIEW")  # PENDING_REVIEW, APPROVED, REJECTED
    processing_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        Index(
            "uq_product_pending_draft",
            "product_id",
            unique=True,
            postgresql_where=(Column("review_status") == "PENDING_REVIEW"),
            sqlite_where=(Column("review_status") == "PENDING_REVIEW"),
        ),
        Index("ix_product_enrichment_drafts_review_status", "review_status"),
        Index("ix_product_enrichment_drafts_validation_status", "validation_status"),
        Index("ix_product_enrichment_drafts_created_at", "created_at"),
    )

    product = relationship("Product", back_populates="enrichment_drafts")
    reviewer = relationship("User", foreign_keys=[reviewed_by])

