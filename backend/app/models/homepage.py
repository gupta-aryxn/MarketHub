"""Precomputed algorithm ranking cache database model for automatic storefront sections."""

from sqlalchemy import (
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
from sqlalchemy.orm import relationship

from app.db.session import Base


class HomepageRankingsCache(Base):
    """Precomputed algorithm ranking cache for storefront sections (Trending, Popular, Featured)."""
    __tablename__ = "homepage_rankings_cache"

    id = Column(Integer, primary_key=True, index=True)
    section_key = Column(String(50), nullable=False, index=True)  # 'trending', 'popular', 'featured'
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    rank = Column(Integer, nullable=False)
    score = Column(Numeric(12, 4), nullable=False, default=0.0)
    version = Column(Integer, nullable=False, default=1)
    calculation_timestamp = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    metadata_json = Column(Text, nullable=True)

    product = relationship("Product")

    __table_args__ = (
        UniqueConstraint("section_key", "version", "product_id", name="uq_homepage_rankings_section_version_product"),
        UniqueConstraint("section_key", "version", "rank", name="uq_homepage_rankings_section_version_rank"),
        Index("ix_homepage_rankings_lookup", "section_key", "rank"),
        Index("ix_homepage_rankings_version", "section_key", "version"),
    )


__all__ = ["HomepageRankingsCache"]
