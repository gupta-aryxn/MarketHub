"""Newsletter subscriber model for double opt-in mailing list."""

from sqlalchemy import Column, DateTime, Integer, String, func

from app.db.session import Base


class NewsletterSubscriber(Base):
    """Stores newsletter subscribers with hashed double opt-in and unsubscribe tokens."""

    __tablename__ = "newsletter_subscribers"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    status = Column(String(20), nullable=False, default="PENDING", index=True)
    confirm_token_hash = Column(String(64), unique=True, index=True, nullable=True)
    confirm_expires_at = Column(DateTime(timezone=True), nullable=True)
    unsubscribe_token_hash = Column(String(64), unique=True, index=True, nullable=True)
    confirmed_at = Column(DateTime(timezone=True), nullable=True)
    unsubscribed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
