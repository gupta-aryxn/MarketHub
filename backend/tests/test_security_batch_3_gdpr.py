"""Regression tests for GDPR/DPDP erasure cascade (MH-07), data export (MH-08), and retention (MH-25)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.core.auth import create_access_token, hash_password
from app.core.security import compute_token_hash, issue_refresh_token
from app.db.session import Base, get_db
from app.main import app
from app.services.privacy_service import purge_expired_auth_tokens


@pytest.fixture
def gdpr_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app), SessionLocal
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_mh08_user_export_scoped_and_excludes_secrets(gdpr_client):
    client, SessionLocal = gdpr_client
    db = SessionLocal()

    user1 = models.User(
        name="Alice Export",
        email="alice_export@example.com",
        hashed_password=hash_password("SecretPass123!"),
        google_sub="google-sub-secret-123",
        phone="+919876543210",
        role="BUYER",
        account_status="ACTIVE",
    )
    user2 = models.User(
        name="Bob Other",
        email="bob_other@example.com",
        hashed_password=hash_password("SecretPass123!"),
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add_all([user1, user2])
    db.commit()
    db.refresh(user1)
    db.refresh(user2)

    db.add(
        models.UserAddress(
            user_id=user1.id,
            full_name="Alice Export",
            phone="+919876543210",
            street_address="10 MG Road",
            city="Bengaluru",
            state="KA",
            pincode="560001",
        )
    )
    db.add(
        models.UserAddress(
            user_id=user2.id,
            full_name="Bob Other",
            phone="+919999999999",
            street_address="Secret Bob Address",
            city="Mumbai",
            state="MH",
            pincode="400001",
        )
    )
    db.add(
        models.Order(
            order_number="ORD-ALICE-1",
            buyer_id=user1.id,
            customer_name="Alice Export",
            customer_email="alice_export@example.com",
            shipping_address="10 MG Road",
            total_amount=Decimal("250.00"),
            status="DELIVERED",
        )
    )
    db.add(
        models.Order(
            order_number="ORD-BOB-1",
            buyer_id=user2.id,
            customer_name="Bob Other",
            customer_email="bob_other@example.com",
            shipping_address="Secret Bob Address",
            total_amount=Decimal("999.00"),
            status="DELIVERED",
        )
    )
    db.add(
        models.SupportQuery(
            user_id=user1.id,
            name="Alice Export",
            email="alice_export@example.com",
            subject="Order help",
            message="Where is my receipt?",
        )
    )
    db.add(
        models.NewsletterSubscriber(
            email="alice_export@example.com",
            status="ACTIVE",
            confirm_token_hash="secret-confirm-hash",
            unsubscribe_token_hash="secret-unsub-hash",
        )
    )
    db.add(
        models.VerificationCode(
            user_id=user1.id,
            target="alice_export@example.com",
            code="secret-otp-hash",
            verification_type="EMAIL_UPDATE",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
    )
    db.commit()
    token1 = create_access_token(user1.id)
    db.close()

    # Unauthenticated request rejected
    assert client.get("/api/user/export").status_code == 401

    resp = client.get("/api/user/export", headers={"Authorization": f"Bearer {token1}"})
    assert resp.status_code == 200
    assert resp.headers.get("content-disposition") == 'attachment; filename="markethub-user-export.json"'
    assert resp.headers.get("cache-control") == "no-store"

    body_text = resp.text
    data = resp.json()
    assert data["profile"]["email"] == "alice_export@example.com"
    assert len(data["addresses"]) == 1
    assert len(data["orders"]) == 1
    assert data["orders"][0]["order_number"] == "ORD-ALICE-1"
    assert len(data["support_queries"]) == 1
    assert data["newsletter"]["status"] == "ACTIVE"

    # Strictly exclude secrets and other users' data
    assert "SecretPass123!" not in body_text
    assert "hashed_password" not in body_text
    assert "google-sub-secret-123" not in body_text
    assert "secret-otp-hash" not in body_text
    assert "secret-confirm-hash" not in body_text
    assert "secret-unsub-hash" not in body_text
    assert "ORD-BOB-1" not in body_text
    assert "Secret Bob Address" not in body_text


def test_mh07_delete_account_cascades_across_orders_support_newsletter_and_outbox(gdpr_client):
    client, SessionLocal = gdpr_client
    db = SessionLocal()

    seller = models.User(
        name="Seller Erase",
        email="seller_erase@example.com",
        phone="+919800000001",
        hashed_password=hash_password("Pass1234!"),
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(seller)
    db.commit()
    db.refresh(seller)

    db.add(
        models.SellerApplication(
            user_id=seller.id,
            shop_name="Erase Shop",
            status="APPROVED",
            phone="+919800000001",
            business_email="biz_erase@example.com",
            pickup_address="42 Warehouse Lane",
            gstin="29ABCDE1234F1Z5",
            pan_number="ABCDE1234F",
        )
    )
    db.add(
        models.Order(
            order_number="ORD-ERASE-1",
            buyer_id=seller.id,
            customer_name="Seller Erase",
            customer_email="seller_erase@example.com",
            shipping_address="42 Warehouse Lane",
            shipping_phone="+919800000001",
            total_amount=Decimal("450.00"),
            status="DELIVERED",
        )
    )
    db.add(
        models.SupportQuery(
            user_id=seller.id,
            name="Seller Erase",
            email="seller_erase@example.com",
            subject="Account question",
            message="Need invoice copy",
        )
    )
    db.add(
        models.NewsletterSubscriber(
            email="seller_erase@example.com",
            status="ACTIVE",
            unsubscribe_token_hash="unsub-hash-123",
        )
    )
    db.commit()
    token = create_access_token(seller.id)
    db.close()

    res = client.post(
        "/api/user/delete-account",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "Pass1234!", "confirmation": "DELETE"},
    )
    assert res.status_code == 200, res.text

    db = SessionLocal()
    order = db.query(models.Order).filter(models.Order.order_number == "ORD-ERASE-1").first()
    assert order is not None
    assert order.total_amount == Decimal("450.00")
    assert order.customer_name == "Deleted User"
    assert order.customer_email == f"deleted-{seller.id}@anonymized.local"
    assert order.shipping_address == "Anonymized"
    assert order.shipping_phone is None

    sq = db.query(models.SupportQuery).filter(models.SupportQuery.user_id == seller.id).first()
    assert sq.name == "Deleted User"
    assert sq.email == f"deleted-{seller.id}@anonymized.local"

    nl = db.query(models.NewsletterSubscriber).first()
    assert nl.status == "UNSUBSCRIBED"
    assert nl.unsubscribe_token_hash is None
    assert "seller_erase@example.com" not in nl.email

    s_app = db.query(models.SellerApplication).filter(models.SellerApplication.user_id == seller.id).first()
    assert s_app.status == "DEACTIVATED"
    assert s_app.business_email is None
    assert s_app.phone is None
    assert s_app.pickup_address is None
    assert s_app.gstin == "29ABCDE1234F1Z5"

    outbox = (
        db.query(models.SearchSyncOutbox)
        .filter(
            models.SearchSyncOutbox.entity_id == seller.id,
            models.SearchSyncOutbox.action == "SYNC_SELLER",
        )
        .all()
    )
    assert len(outbox) >= 1
    db.close()


def test_mh25_admin_soft_deactivation_anonymizes_and_token_retention_purges(gdpr_client):
    client, SessionLocal = gdpr_client
    db = SessionLocal()

    admin = models.User(
        name="Adm",
        email="adm_gdpr@example.com",
        hashed_password=hash_password("Pass1234!"),
        role="ADMIN",
        account_status="ACTIVE",
    )
    target = models.User(
        name="Target Seller",
        email="target_seller@example.com",
        phone="+919811112222",
        hashed_password=hash_password("Pass1234!"),
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add_all([admin, target])
    db.commit()
    db.refresh(admin)
    db.refresh(target)

    db.add(
        models.UserAddress(
            user_id=target.id,
            full_name="Target Seller",
            phone="+919811112222",
            street_address="99 Market St",
            city="Pune",
            state="MH",
            pincode="411001",
        )
    )
    db.add(
        models.Order(
            order_number="ORD-TARGET-1",
            buyer_id=target.id,
            customer_name="Target Seller",
            customer_email="target_seller@example.com",
            shipping_address="99 Market St",
            total_amount=Decimal("100.00"),
            status="DELIVERED",
        )
    )
    _, rt_row = issue_refresh_token(db, target.id)
    db.commit()
    rt_id = rt_row.id

    adm_token = create_access_token(admin.id)
    res = client.delete(
        f"/api/admin/users/{target.id}",
        headers={"Authorization": f"Bearer {adm_token}"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["action"] == "DEACTIVATED"

    db.expire_all()
    db.refresh(target)
    assert target.account_status == "DEACTIVATED"
    assert target.name == "Deactivated User"
    assert target.phone is None
    assert "deleted_" in target.email
    assert db.query(models.UserAddress).filter(models.UserAddress.user_id == target.id).count() == 0
    rt_after = db.query(models.RefreshToken).filter(models.RefreshToken.id == rt_id).first()
    assert rt_after.revoked_at is not None

    # Retention cleanup helper purges expired/used tokens older than retention window while keeping active ones
    old_ts = datetime.now(timezone.utc) - timedelta(days=45)
    fresh_ts = datetime.now(timezone.utc) + timedelta(minutes=15)
    db.add(
        models.VerificationCode(
            user_id=admin.id,
            target="adm_gdpr@example.com",
            code=compute_token_hash("111111"),
            verification_type="EMAIL_UPDATE",
            expires_at=old_ts,
        )
    )
    db.add(
        models.VerificationCode(
            user_id=admin.id,
            target="adm_gdpr@example.com",
            code=compute_token_hash("222222"),
            verification_type="EMAIL_UPDATE",
            expires_at=fresh_ts,
        )
    )
    db.add(
        models.PasswordResetToken(
            user_id=admin.id,
            token_hash=compute_token_hash("old-reset"),
            expires_at=old_ts,
        )
    )
    db.add(
        models.PasswordResetToken(
            user_id=admin.id,
            token_hash=compute_token_hash("fresh-reset"),
            expires_at=fresh_ts,
        )
    )
    db.commit()

    purged = purge_expired_auth_tokens(db, retention_days=30)
    assert purged["verification_codes_deleted"] == 1
    assert purged["password_reset_tokens_deleted"] == 1
    assert db.query(models.VerificationCode).count() == 1
    assert db.query(models.PasswordResetToken).count() == 1
    db.close()


def test_worker_runner_privacy_maintenance_runs_and_isolates_errors(gdpr_client, tmp_path):
    from unittest.mock import patch

    from app.workers.runner import WorkerRunner

    _, SessionLocal = gdpr_client
    db = SessionLocal()
    admin = models.User(
        name="Adm Worker",
        email="adm_worker@example.com",
        hashed_password=hash_password("Pass1234!"),
        role="ADMIN",
        account_status="ACTIVE",
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)

    old_ts = datetime.now(timezone.utc) - timedelta(days=120)
    db.add(
        models.VerificationCode(
            user_id=admin.id,
            target="adm_worker@example.com",
            code=compute_token_hash("123456"),
            verification_type="EMAIL_UPDATE",
            expires_at=old_ts,
        )
    )
    db.add(
        models.AdminAuditLog(
            admin_user_id=admin.id,
            admin_name="Adm Worker",
            action="ADMIN_LOGIN",
            entity_type="AUTH",
            entity_id=str(admin.id),
            request_ip="203.0.113.77",
            user_agent="Mozilla/5.0",
            created_at=old_ts,
        )
    )
    db.commit()
    db.close()

    runner = WorkerRunner(
        heartbeat_file=str(tmp_path / "hb.txt"),
        privacy_cleanup_interval_seconds=86400.0,
        token_retention_days=30,
        audit_retention_days=90,
        db_factory=SessionLocal,
    )

    res = runner.run_privacy_maintenance()
    assert res["verification_codes_deleted"] == 1
    assert res["password_reset_tokens_deleted"] == 0
    assert res["admin_audit_logs_anonymized"] == 1

    # Error isolation: if token purge raises, audit log anonymization still runs without crashing
    with patch("app.workers.runner.purge_expired_auth_tokens", side_effect=RuntimeError("boom")):
        res_err = runner.run_privacy_maintenance()
    assert res_err["verification_codes_deleted"] == 0
    assert res_err["admin_audit_logs_anonymized"] == 0

