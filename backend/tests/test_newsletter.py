"""Tests for Task 1: Double opt-in newsletter subscription, confirmation, and unsubscribe."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base, get_db
from app.main import app
from app.models.newsletter import NewsletterSubscriber


def _make_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def test_newsletter_double_opt_in_confirm_unsubscribe_and_resubscribe():
    client, SessionLocal = _make_client()
    sent_emails: list[tuple[str, str, str]] = []

    def fake_send(email: str, confirm_url: str, unsub_url: str):
        sent_emails.append((email, confirm_url, unsub_url))
        return True, "sent"

    try:
        with patch("app.api.routes.newsletter.send_newsletter_confirmation_email", side_effect=fake_send):
            # 1. Subscribe creates PENDING row with hashed tokens (never plaintext)
            r1 = client.post("/api/newsletter/subscribe", json={"email": "  Reader@Example.com "})
            assert r1.status_code == 200, r1.text
            assert len(sent_emails) == 1
            _, confirm_url, unsub_url = sent_emails[0]
            raw_confirm = confirm_url.split("newsletter_confirm=", 1)[1]
            raw_unsub = unsub_url.split("token=", 1)[1]

            db = SessionLocal()
            try:
                sub = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.email == "reader@example.com").first()
                assert sub is not None
                assert sub.status == "PENDING"
                assert sub.confirm_token_hash is not None
                assert sub.confirm_token_hash != raw_confirm
                assert sub.unsubscribe_token_hash is not None
                assert sub.unsubscribe_token_hash != raw_unsub
            finally:
                db.close()

            # 2. Invalid confirm token rejected
            r_bad = client.get("/api/newsletter/confirm?token=not-a-valid-token")
            assert r_bad.status_code == 400

            # 3. Valid confirm transitions to ACTIVE and clears confirm_token_hash
            r_confirm = client.get(f"/api/newsletter/confirm?token={raw_confirm}")
            assert r_confirm.status_code == 200, r_confirm.text
            assert r_confirm.json()["status"] == "ACTIVE"

            db = SessionLocal()
            try:
                sub = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.email == "reader@example.com").first()
                assert sub is not None
                assert sub.status == "ACTIVE"
                assert sub.confirm_token_hash is None
                assert sub.confirmed_at is not None
            finally:
                db.close()

            # 4. Duplicate subscribe on ACTIVE does not downgrade or resend
            r_dup = client.post("/api/newsletter/subscribe", json={"email": "reader@example.com"})
            assert r_dup.status_code == 200
            assert len(sent_emails) == 1

            # 5. Unsubscribe transitions to UNSUBSCRIBED and clears unsubscribe_token_hash
            r_unsub = client.post("/api/newsletter/unsubscribe", json={"token": raw_unsub})
            assert r_unsub.status_code == 200, r_unsub.text
            assert r_unsub.json()["status"] == "UNSUBSCRIBED"

            # Replaying unsubscribe token fails cleanly
            r_unsub_again = client.post("/api/newsletter/unsubscribe", json={"token": raw_unsub})
            assert r_unsub_again.status_code == 400

            # 6. Re-subscribe after unsubscribe sets PENDING again with new token
            r_resub = client.post("/api/newsletter/subscribe", json={"email": "reader@example.com"})
            assert r_resub.status_code == 200
            assert len(sent_emails) == 2
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_newsletter_expired_confirmation_token_rejected():
    client, SessionLocal = _make_client()
    sent_emails: list[tuple[str, str, str]] = []

    try:
        with patch(
            "app.api.routes.newsletter.send_newsletter_confirmation_email",
            side_effect=lambda e, c, u: (sent_emails.append((e, c, u)) or (True, "sent")),
        ):
            r1 = client.post("/api/newsletter/subscribe", json={"email": "expired@example.com"})
            assert r1.status_code == 200
            raw_confirm = sent_emails[0][1].split("newsletter_confirm=", 1)[1]

            db = SessionLocal()
            try:
                sub = db.query(NewsletterSubscriber).filter(NewsletterSubscriber.email == "expired@example.com").first()
                assert sub is not None
                sub.confirm_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
                db.commit()
            finally:
                db.close()

            r_exp = client.get(f"/api/newsletter/confirm?token={raw_confirm}")
            assert r_exp.status_code == 400
            assert "expired" in r_exp.json()["detail"].lower()
    finally:
        app.dependency_overrides.pop(get_db, None)
