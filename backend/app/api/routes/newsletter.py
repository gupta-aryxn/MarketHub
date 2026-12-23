"""Double opt-in newsletter subscription, confirmation, and unsubscribe routes."""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.core.config import RATE_LIMIT_SIGNUP
from app.core.dependencies import rate_limit_auth
from app.db.session import get_db
from app.integrations.notifications import send_newsletter_confirmation_email
from app.models.newsletter import NewsletterSubscriber

router = APIRouter(tags=["Newsletter"])

CONFIRM_TOKEN_TTL_HOURS = 24


class NewsletterSubscribeRequest(BaseModel):
    email: EmailStr


class NewsletterUnsubscribeRequest(BaseModel):
    token: str


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@router.post("/api/newsletter/subscribe", status_code=status.HTTP_200_OK)
@rate_limit_auth(RATE_LIMIT_SIGNUP)
def subscribe_newsletter(
    request: Request = None,
    payload: NewsletterSubscribeRequest = None,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
):
    """Register or re-trigger a double opt-in newsletter subscription."""
    normalized_email = payload.email.strip().lower()
    now = datetime.now(timezone.utc)

    existing = (
        db.query(NewsletterSubscriber)
        .filter(NewsletterSubscriber.email == normalized_email)
        .first()
    )

    if existing and existing.status == "ACTIVE":
        # Do not leak subscriber existence or downgrade an active subscription
        return {
            "message": "If this email is eligible, a confirmation link has been sent to your inbox.",
        }

    raw_confirm = secrets.token_urlsafe(32)
    raw_unsub = secrets.token_urlsafe(32)
    confirm_hash = _hash_token(raw_confirm)
    unsub_hash = _hash_token(raw_unsub)
    expires_at = now + timedelta(hours=CONFIRM_TOKEN_TTL_HOURS)

    if existing:
        existing.status = "PENDING"
        existing.confirm_token_hash = confirm_hash
        existing.confirm_expires_at = expires_at
        existing.unsubscribe_token_hash = unsub_hash
        existing.unsubscribed_at = None
    else:
        db.add(
            NewsletterSubscriber(
                email=normalized_email,
                status="PENDING",
                confirm_token_hash=confirm_hash,
                confirm_expires_at=expires_at,
                unsubscribe_token_hash=unsub_hash,
            )
        )

    db.commit()

    frontend_base = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
    api_base = os.getenv("PUBLIC_API_URL", "http://localhost:8000").rstrip("/")
    confirm_url = f"{frontend_base}/?newsletter_confirm={raw_confirm}"
    unsubscribe_url = f"{api_base}/api/newsletter/unsubscribe?token={raw_unsub}"

    if background_tasks is not None:
        background_tasks.add_task(
            send_newsletter_confirmation_email,
            normalized_email,
            confirm_url,
            unsubscribe_url,
        )
    else:
        send_newsletter_confirmation_email(normalized_email, confirm_url, unsubscribe_url)

    return {
        "message": "If this email is eligible, a confirmation link has been sent to your inbox.",
    }


@router.get("/api/newsletter/confirm")
def confirm_newsletter(
    token: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
):
    """Confirm a pending double opt-in newsletter subscription."""
    token_hash = _hash_token(token.strip())
    sub = (
        db.query(NewsletterSubscriber)
        .filter(NewsletterSubscriber.confirm_token_hash == token_hash)
        .first()
    )
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used confirmation token.",
        )

    now = datetime.now(timezone.utc)
    exp = sub.confirm_expires_at
    if exp is not None:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Confirmation token has expired. Please subscribe again.",
            )

    sub.status = "ACTIVE"
    sub.confirm_token_hash = None
    sub.confirm_expires_at = None
    sub.confirmed_at = now
    db.commit()

    return {
        "message": "Your newsletter subscription is now confirmed.",
        "status": "ACTIVE",
    }


def _perform_unsubscribe(raw_token: str, db: Session) -> dict[str, str]:
    token_hash = _hash_token(raw_token.strip())
    sub = (
        db.query(NewsletterSubscriber)
        .filter(NewsletterSubscriber.unsubscribe_token_hash == token_hash)
        .first()
    )
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already used unsubscribe token.",
        )

    now = datetime.now(timezone.utc)
    sub.status = "UNSUBSCRIBED"
    sub.unsubscribe_token_hash = None
    sub.confirm_token_hash = None
    sub.confirm_expires_at = None
    sub.unsubscribed_at = now
    db.commit()

    return {
        "message": "You have been unsubscribed from MarketHub updates.",
        "status": "UNSUBSCRIBED",
    }


@router.post("/api/newsletter/unsubscribe")
def unsubscribe_newsletter_post(
    token: str | None = Query(None),
    payload: NewsletterUnsubscribeRequest | None = Body(None),
    db: Session = Depends(get_db),
):
    """Unsubscribe via token in query string or JSON body."""
    raw = (token or (payload.token if payload else "") or "").strip()
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsubscribe token is required.")
    return _perform_unsubscribe(raw, db)


@router.get("/api/newsletter/unsubscribe")
def unsubscribe_newsletter_get(
    token: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
):
    """Unsubscribe via link click in email."""
    return _perform_unsubscribe(token, db)
