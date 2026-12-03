"""Wishlist domain business logic and helper functions."""

from sqlalchemy.orm import Session

from app.models.wishlist import Wishlist


def get_or_create_wishlist(user_id: int, db: Session) -> Wishlist:
    """Retrieve existing wishlist or create a new wishlist record for user."""
    wl = db.query(Wishlist).filter(Wishlist.user_id == user_id).first()
    if not wl:
        wl = Wishlist(user_id=user_id)
        db.add(wl)
        db.commit()
        db.refresh(wl)
    return wl
