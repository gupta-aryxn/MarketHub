"""Tests for application-level AEAD PII/KYC encryption, key rotation, and GDPR compatibility."""

import base64
import os
from decimal import Decimal

import pytest
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.core.auth import create_access_token, hash_password
from app.core.crypto import decrypt_value, encrypt_value
from app.db.session import Base, get_db
from app.main import app, startup_environment_validation
from cli.encrypt_existing_pii import backfill_encrypted_pii


@pytest.fixture
def enc_db_client():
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
        yield TestClient(app), SessionLocal, engine
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_aead_roundtrip_randomized_nonces_and_tamper_detection(monkeypatch):
    k1 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{k1}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1")

    c1 = encrypt_value("+919876543210")
    c2 = encrypt_value("+919876543210")
    assert c1.startswith("enc:v1:")
    assert c2.startswith("enc:v1:")
    assert c1 != c2  # Random 96-bit nonce per encryption
    assert decrypt_value(c1) == "+919876543210"
    assert decrypt_value(c2) == "+919876543210"

    # Tampered ciphertext must fail authentication tag verification
    prefix, key_id, b64 = c1.split(":", 2)
    raw = bytearray(base64.urlsafe_b64decode(b64.encode("ascii")))
    raw[-1] ^= 0xFF
    tampered = f"{prefix}:{key_id}:{base64.urlsafe_b64encode(bytes(raw)).decode('ascii')}"
    with pytest.raises((InvalidTag, ValueError)):
        decrypt_value(tampered)


def test_key_rotation_and_legacy_plaintext_backfill(enc_db_client, monkeypatch):
    _, SessionLocal, engine = enc_db_client
    k1 = "01" * 32
    k2 = "02" * 32
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{k1}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1")

    db = SessionLocal()
    u = models.User(
        name="Enc User",
        email="enc_rot@example.com",
        phone="+919811111111",
        hashed_password=hash_password("Pass1234!"),
        role="BUYER",
    )
    db.add(u)
    db.commit()
    db.refresh(u)

    # Confirm raw DB column holds enc:v1: ciphertext, not plaintext
    raw_phone = db.execute(text("SELECT phone FROM users WHERE id = :uid"), {"uid": u.id}).scalar()
    assert raw_phone.startswith("enc:v1:")
    assert "9811111111" not in raw_phone

    # Insert a legacy plaintext row directly via SQL
    db.execute(
        text(
            "INSERT INTO users (name, email, phone, role, account_status, order_emails_enabled, promotional_emails_enabled) "
            "VALUES ('Legacy', 'legacy_plain@example.com', '+919822222222', 'BUYER', 'ACTIVE', 1, 0)"
        )
    )
    db.commit()

    # Rotate active key to v2 while keeping v1 in keyring
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{k1},v2:{k2}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v2")

    # Both v1 and legacy plaintext rows remain readable via ORM
    db.expire_all()
    assert db.query(models.User).filter(models.User.id == u.id).first().phone == "+919811111111"
    legacy_u = db.query(models.User).filter(models.User.email == "legacy_plain@example.com").first()
    assert legacy_u.phone == "+919822222222"

    # Backfill CLI encrypts legacy plaintext and rotates v1 -> v2
    res = backfill_encrypted_pii(db, dry_run=False, rotate_to_active_key=True)
    assert res["rows_updated"] == 2
    raw_u1 = db.execute(text("SELECT phone FROM users WHERE id = :uid"), {"uid": u.id}).scalar()
    raw_u2 = db.execute(text("SELECT phone FROM users WHERE id = :uid"), {"uid": legacy_u.id}).scalar()
    assert raw_u1.startswith("enc:v2:")
    assert raw_u2.startswith("enc:v2:")
    db.close()


def test_production_startup_fails_closed_without_encryption_keys(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./test_temp.db")
    monkeypatch.setenv("JWT_SECRET_KEY", "a_very_secure_32_character_production_key_00")
    monkeypatch.setenv("SECRET_KEY", "a_very_secure_32_character_production_key_00")
    monkeypatch.delenv("APP_ENCRYPTION_KEYS", raising=False)

    with pytest.raises(RuntimeError, match="APP_ENCRYPTION_KEYS"):
        startup_environment_validation()


def test_gdpr_export_and_erasure_work_with_encrypted_columns(enc_db_client, monkeypatch):
    client, SessionLocal, _ = enc_db_client
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{'0a' * 32}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1")

    db = SessionLocal()
    u = models.User(
        name="GDPR Enc",
        email="gdpr_enc@example.com",
        phone="+919833333333",
        hashed_password=hash_password("Pass1234!"),
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add(u)
    db.commit()
    db.refresh(u)

    db.add(
        models.UserAddress(
            user_id=u.id,
            full_name="GDPR Enc",
            phone="+919833333333",
            street_address="12 Encryption Lane",
            city="Bengaluru",
            state="KA",
            pincode="560001",
        )
    )
    db.add(
        models.Order(
            order_number="ORD-ENC-1",
            buyer_id=u.id,
            customer_name="GDPR Enc",
            customer_email="gdpr_enc@example.com",
            shipping_address="12 Encryption Lane",
            shipping_phone="+919833333333",
            total_amount=Decimal("199.00"),
            status="DELIVERED",
        )
    )
    db.commit()
    token = create_access_token(u.id)
    db.close()

    # Export returns decrypted values
    exp = client.get("/api/user/export", headers={"Authorization": f"Bearer {token}"})
    assert exp.status_code == 200
    exp_json = exp.json()
    assert exp_json["profile"]["phone"] == "+919833333333"
    assert exp_json["addresses"][0]["street_address"] == "12 Encryption Lane"
    assert exp_json["orders"][0]["shipping_phone"] == "+919833333333"

    # Erasure anonymizes encrypted columns cleanly
    del_res = client.post(
        "/api/user/delete-account",
        headers={"Authorization": f"Bearer {token}"},
        json={"password": "Pass1234!", "confirmation": "DELETE"},
    )
    assert del_res.status_code == 200

    db = SessionLocal()
    order = db.query(models.Order).filter(models.Order.order_number == "ORD-ENC-1").first()
    assert order.customer_name == "Deleted User"
    assert order.shipping_address == "Anonymized"
    assert order.shipping_phone is None
    db.close()


def test_user_plaintext_starting_with_enc_prefix_roundtrips_safely(enc_db_client, monkeypatch):
    _, SessionLocal, _ = enc_db_client
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{'0b' * 32}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1")

    db = SessionLocal()
    u = models.User(
        name="Prefix User",
        email="enc_prefix@example.com",
        phone="enc:fake:123",
        hashed_password=hash_password("Pass1234!"),
        role="BUYER",
    )
    db.add(u)
    db.commit()
    db.refresh(u)

    raw_phone = db.execute(text("SELECT phone FROM users WHERE id = :uid"), {"uid": u.id}).scalar()
    assert raw_phone.startswith("enc:v1:")
    assert raw_phone != "enc:fake:123"

    db.expire_all()
    assert db.query(models.User).filter(models.User.id == u.id).first().phone == "enc:fake:123"
    db.close()


def test_cross_column_aad_tamper_rejected(enc_db_client, monkeypatch):
    _, SessionLocal, _ = enc_db_client
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{'0c' * 32}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1")

    db = SessionLocal()
    u = models.User(
        name="AAD User",
        email="aad_user@example.com",
        phone="+919844444444",
        hashed_password=hash_password("Pass1234!"),
        role="BUYER",
    )
    db.add(u)
    db.commit()
    db.refresh(u)

    # Transplant ciphertext encrypted under users.phone AAD into orders.shipping_phone
    raw_phone_ct = db.execute(text("SELECT phone FROM users WHERE id = :uid"), {"uid": u.id}).scalar()
    db.execute(
        text(
            "INSERT INTO orders (order_number, buyer_id, customer_name, customer_email, shipping_address, "
            "shipping_phone, total_amount, shipping_fee, discount_amount, payment_status, payment_method, status) "
            "VALUES ('ORD-AAD-1', :uid, 'AAD User', 'aad_user@example.com', '123 Street', :ct, 100.00, 0, 0, 'PENDING', 'COD', 'CONFIRMED')"
        ),
        {"uid": u.id, "ct": raw_phone_ct},
    )
    db.commit()
    db.expire_all()

    with pytest.raises(InvalidTag):
        _ = db.query(models.Order).filter(models.Order.order_number == "ORD-AAD-1").first()
    db.close()


@pytest.mark.parametrize("env_val", ["staging", "Production", "prod", "qa"])
def test_non_dev_environments_fail_closed_without_encryption_keys(monkeypatch, env_val):
    from app.core.crypto import validate_encryption_config

    monkeypatch.setenv("ENVIRONMENT", env_val)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./test_temp.db")
    monkeypatch.setenv("JWT_SECRET_KEY", "a_very_secure_32_character_production_key_00")
    monkeypatch.setenv("SECRET_KEY", "a_very_secure_32_character_production_key_00")
    monkeypatch.delenv("APP_ENCRYPTION_KEYS", raising=False)
    with pytest.raises(RuntimeError, match="APP_ENCRYPTION_KEYS"):
        validate_encryption_config()
    with pytest.raises(RuntimeError, match="APP_ENCRYPTION_KEYS"):
        startup_environment_validation()


def test_invalid_key_length_and_colon_in_key_id_rejected(monkeypatch):
    from app.core.crypto import parse_encryption_keys

    with pytest.raises(ValueError, match="32 bytes"):
        parse_encryption_keys("v1:tooshort")

    # Colon inside key_id splits into key_id="v1" and invalid key "bad:..."
    with pytest.raises(ValueError):
        parse_encryption_keys("v1:bad:0000000000000000000000000000000000000000000000000000000000000000")

    with pytest.raises(ValueError, match="key_id"):
        parse_encryption_keys("v1$bad:" + ("00" * 32))


def test_strict_decrypt_flag_modes(enc_db_client, monkeypatch):
    _, SessionLocal, _ = enc_db_client
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{'0d' * 32}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1")

    db = SessionLocal()
    # Insert legacy unprefixed plaintext row and a literal "enc:fake:123" encrypted row
    db.execute(
        text(
            "INSERT INTO users (name, email, phone, role, account_status, order_emails_enabled, promotional_emails_enabled) "
            "VALUES ('Plain', 'strict_plain@example.com', '+919855555555', 'BUYER', 'ACTIVE', 1, 0)"
        )
    )
    u_enc = models.User(
        name="Prefix Strict",
        email="strict_prefix@example.com",
        phone="enc:fake:123",
        hashed_password=hash_password("Pass1234!"),
        role="BUYER",
    )
    db.add(u_enc)
    db.commit()

    # Default (False): legacy plaintext reads back as-is and encrypted "enc:fake:123" round-trips cleanly
    monkeypatch.delenv("APP_ENCRYPTION_STRICT_DECRYPT", raising=False)
    db.expire_all()
    assert db.query(models.User).filter(models.User.email == "strict_plain@example.com").first().phone == "+919855555555"
    assert db.query(models.User).filter(models.User.email == "strict_prefix@example.com").first().phone == "enc:fake:123"

    # Strict (True): unprefixed plaintext raises ValueError, while encrypted "enc:fake:123" still decrypts
    monkeypatch.setenv("APP_ENCRYPTION_STRICT_DECRYPT", "true")
    db.expire_all()
    assert db.query(models.User).filter(models.User.email == "strict_prefix@example.com").first().phone == "enc:fake:123"
    with pytest.raises(ValueError, match="strict decrypt"):
        _ = db.query(models.User).filter(models.User.email == "strict_plain@example.com").first()
    db.close()


def test_dual_key_rotation_drill_v1_to_v2_and_retire_v1(enc_db_client, monkeypatch):
    _, SessionLocal, _ = enc_db_client
    k1 = "11" * 32
    k2 = "22" * 32
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{k1}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1")

    db = SessionLocal()
    u = models.User(
        name="Rotate User",
        email="rotate_drill@example.com",
        phone="+919866666666",
        hashed_password=hash_password("Pass1234!"),
        role="BUYER",
    )
    db.add(u)
    db.commit()
    db.refresh(u)

    o = models.Order(
        order_number="ORD-ROT-1",
        buyer_id=u.id,
        customer_name="Rotate User",
        customer_email="rotate_drill@example.com",
        shipping_address="99 Rotation Ave",
        shipping_phone="+919866666666",
        total_amount=Decimal("250.00"),
        status="CONFIRMED",
    )
    db.add(o)
    db.commit()

    unrotated_v1_ct = encrypt_value("+919877777777", aad=b"users.phone")
    assert unrotated_v1_ct.startswith("enc:v1:")

    # Step 1: Load {v1, v2} with active=v2 and rotate DB rows
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v1:{k1},v2:{k2}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v2")
    res = backfill_encrypted_pii(db, dry_run=False, rotate_to_active_key=True)
    assert res["rows_updated"] == 2

    raw_phone = db.execute(text("SELECT phone FROM users WHERE id = :uid"), {"uid": u.id}).scalar()
    raw_order_phone = db.execute(text("SELECT shipping_phone FROM orders WHERE order_number = 'ORD-ROT-1'")).scalar()
    assert raw_phone.startswith("enc:v2:")
    assert raw_order_phone.startswith("enc:v2:")

    # Step 2: Retire v1 (only v2 remains in keyring)
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", f"v2:{k2}")
    monkeypatch.setenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v2")
    db.expire_all()

    assert db.query(models.User).filter(models.User.id == u.id).first().phone == "+919866666666"
    assert db.query(models.Order).filter(models.Order.order_number == "ORD-ROT-1").first().shipping_phone == "+919866666666"

    # Unrotated enc:v1: value must fail closed once v1 is retired
    with pytest.raises(ValueError, match="Unknown encryption key_id 'v1'"):
        decrypt_value(unrotated_v1_ct, aad=b"users.phone")
    db.close()
