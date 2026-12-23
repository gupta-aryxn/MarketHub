"""Unit and Integration tests for MarketHub Google Sign-In authentication."""

import sys
import uuid
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

sys.path.insert(0, "backend")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.auth import google_auth, link_google_account, unlink_google_account
from app.core.security import hash_password, verify_password
from app.db.session import Base
from app.models.user import SellerApplication, User
from app.schemas.base import GoogleAuthRequest
from app.services.google_auth_service import (
    GoogleAuthVerificationError,
    verify_google_id_token,
)


@pytest.fixture(scope="module")
def db_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def db(db_engine):
    connection = db_engine.connect()
    transaction = connection.begin()
    Session = sessionmaker(bind=connection)
    session = Session()

    yield session

    session.close()
    transaction.rollback()
    connection.close()


def test_verify_password_with_null_hashed_password():
    """Verify password check returns False cleanly when hashed_password is None (Google-only user)."""
    assert verify_password("AnyPassword123!", None) is False
    assert verify_password("", None) is False
    assert verify_password("AnyPassword123!", "") is False


def test_verify_password_with_valid_hash():
    """Verify password check still works for normal password accounts."""
    hashed = hash_password("SecurePass123!")
    assert verify_password("SecurePass123!", hashed) is True
    assert verify_password("WrongPass123!", hashed) is False


def test_google_id_token_empty_validation():
    """Verify that an empty or whitespace-only token raises 400."""
    with pytest.raises(GoogleAuthVerificationError) as exc_info:
        verify_google_id_token("")
    assert exc_info.value.status_code == 400

    with pytest.raises(GoogleAuthVerificationError) as exc_info:
        verify_google_id_token("   ")
    assert exc_info.value.status_code == 400


def test_google_id_token_invalid_issuer():
    """Verify token from invalid issuer is rejected with 401."""
    mock_payload = {
        "iss": "https://malicious-issuer.com",
        "sub": "123456789",
        "email": "test@example.com",
        "email_verified": True,
    }
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=mock_payload):
        with pytest.raises(GoogleAuthVerificationError) as exc_info:
            verify_google_id_token("dummy_token", client_id="test-client-id.apps.googleusercontent.com")
        assert exc_info.value.status_code == 401
        assert "Invalid token issuer" in exc_info.value.message


def test_google_id_token_unverified_email():
    """Verify unverified Google email is rejected with 400."""
    mock_payload = {
        "iss": "accounts.google.com",
        "sub": "123456789",
        "email": "unverified@example.com",
        "email_verified": False,
    }
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=mock_payload):
        with pytest.raises(GoogleAuthVerificationError) as exc_info:
            verify_google_id_token("dummy_token", client_id="test-client-id.apps.googleusercontent.com")
        assert exc_info.value.status_code == 400
        assert "email is not verified" in exc_info.value.message


def test_google_id_token_valid():
    """Verify valid token claims are extracted and normalized."""
    mock_payload = {
        "iss": "https://accounts.google.com",
        "sub": "google-sub-9999",
        "email": "Test.User@Example.COM",
        "name": "Test User",
        "picture": "https://lh3.googleusercontent.com/photo.jpg",
        "email_verified": True,
    }
    with patch("google.oauth2.id_token.verify_oauth2_token", return_value=mock_payload):
        claims = verify_google_id_token("dummy_token", client_id="test-client-id.apps.googleusercontent.com")
        assert claims["sub"] == "google-sub-9999"
        assert claims["email"] == "test.user@example.com"
        assert claims["name"] == "Test User"
        assert claims["picture"] == "https://lh3.googleusercontent.com/photo.jpg"
        assert claims["email_verified"] is True


def test_google_auth_new_user_registration(db):
    """Test new user registers with default BUYER role and receives access token."""
    unique_id = uuid.uuid4().hex[:8]
    sub = f"google-sub-new-{unique_id}"
    email = f"google_new_{unique_id}@markethubtest.com"

    mock_claims = {
        "sub": sub,
        "email": email,
        "name": "Google Newbie",
        "picture": "https://example.com/pic.png",
        "email_verified": True,
    }

    auth_req = GoogleAuthRequest(id_token="valid_token", context="home")

    with patch("app.api.routes.auth.verify_google_id_token", return_value=mock_claims):
        response = google_auth(
            request=MagicMock(spec=Request),
            auth_data=auth_req,
            context="home",
            background_tasks=MagicMock(),
            db=db,
        )

    assert "access_token" in response
    assert response["user"]["email"] == email
    assert response["user"]["role"] == "BUYER"
    assert response["user"]["profile_picture_url"] == "https://example.com/pic.png"

    # Verify database state
    user_in_db = db.query(User).filter(User.google_sub == sub).first()
    assert user_in_db is not None
    assert user_in_db.hashed_password is None
    assert user_in_db.role == "BUYER"
    assert user_in_db.account_status == "ACTIVE"

    # Cleanup
    db.delete(user_in_db)
    db.commit()


def test_google_auth_existing_account_linking_requires_reauthentication(db):
    """Test existing user with password cannot be automatically linked without reauthentication."""
    unique_id = uuid.uuid4().hex[:8]
    sub = f"google-sub-link-{unique_id}"
    email = f"link_user_{unique_id}@markethubtest.com"
    pwd = hash_password("OriginalPassword123!")

    existing_user = User(
        name="Existing Account",
        email=email,
        hashed_password=pwd,
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add(existing_user)
    db.commit()
    db.refresh(existing_user)

    mock_claims = {
        "sub": sub,
        "email": email,
        "name": "Existing Account Google",
        "picture": "https://example.com/new_pic.png",
        "email_verified": True,
    }

    # 1. Unauthenticated linking attempt must be rejected with 409 Conflict
    auth_req_no_pwd = GoogleAuthRequest(id_token="valid_token", context="home")
    with patch("app.api.routes.auth.verify_google_id_token", return_value=mock_claims):
        with pytest.raises(HTTPException) as exc_info:
            google_auth(
                request=MagicMock(spec=Request, headers={}),
                auth_data=auth_req_no_pwd,
                context="home",
                background_tasks=MagicMock(),
                db=db,
            )
        assert exc_info.value.status_code == 409
        assert "already exists" in exc_info.value.detail.lower()

    # 2. Reauthentication with invalid password must be rejected with 401 Unauthorized
    auth_req_wrong_pwd = GoogleAuthRequest(id_token="valid_token", context="home", password="WrongPassword123!")
    with patch("app.api.routes.auth.verify_google_id_token", return_value=mock_claims):
        with pytest.raises(HTTPException) as exc_info:
            google_auth(
                request=MagicMock(spec=Request, headers={}),
                auth_data=auth_req_wrong_pwd,
                context="home",
                background_tasks=MagicMock(),
                db=db,
            )
        assert exc_info.value.status_code == 401

    # 3. Reauthentication with correct password must succeed and link account
    auth_req_valid_pwd = GoogleAuthRequest(id_token="valid_token", context="home", password="OriginalPassword123!")
    with patch("app.api.routes.auth.verify_google_id_token", return_value=mock_claims):
        response = google_auth(
            request=MagicMock(spec=Request, headers={}),
            auth_data=auth_req_valid_pwd,
            context="home",
            background_tasks=MagicMock(),
            db=db,
        )

    assert "access_token" in response
    db.refresh(existing_user)
    assert existing_user.google_sub == sub
    assert existing_user.hashed_password == pwd  # Password unchanged
    assert existing_user.role == "BUYER"  # Role preserved

    # Verify password authentication still works for linked account
    assert verify_password("OriginalPassword123!", existing_user.hashed_password) is True

    # Cleanup
    db.delete(existing_user)
    db.commit()


def test_google_auth_seller_role_preservation(db):
    """Test existing SELLER account preserves SELLER role when linking Google with password."""
    unique_id = uuid.uuid4().hex[:8]
    sub = f"google-sub-seller-{unique_id}"
    email = f"seller_user_{unique_id}@markethubtest.com"

    seller_user = User(
        name="Boutique Seller",
        email=email,
        hashed_password=hash_password("SellerPass123!"),
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(seller_user)
    db.commit()
    db.refresh(seller_user)

    app_record = SellerApplication(
        user_id=seller_user.id,
        shop_name="Boutique Shop",
        status="APPROVED",
    )
    db.add(app_record)
    db.commit()

    mock_claims = {
        "sub": sub,
        "email": email,
        "name": "Boutique Seller",
        "picture": None,
        "email_verified": True,
    }
    # Provide password for secure reauthentication
    auth_req = GoogleAuthRequest(id_token="valid_token", context="seller", password="SellerPass123!")

    with patch("app.api.routes.auth.verify_google_id_token", return_value=mock_claims):
        response = google_auth(
            request=MagicMock(spec=Request, headers={}),
            auth_data=auth_req,
            context="seller",
            background_tasks=MagicMock(),
            db=db,
        )

    assert "access_token" in response
    assert response["user"]["role"] == "SELLER"
    db.refresh(seller_user)
    assert seller_user.role == "SELLER"
    assert seller_user.google_sub == sub

    # Cleanup
    db.delete(app_record)
    db.delete(seller_user)
    db.commit()


def test_google_auth_suspended_user_rejected(db):
    """Test suspended user is rejected with 403 Forbidden."""
    unique_id = uuid.uuid4().hex[:8]
    sub = f"google-sub-suspended-{unique_id}"
    email = f"suspended_{unique_id}@markethubtest.com"

    suspended_user = User(
        name="Suspended User",
        email=email,
        hashed_password=None,
        role="BUYER",
        google_sub=sub,
        account_status="SUSPENDED",
    )
    db.add(suspended_user)
    db.commit()

    mock_claims = {
        "sub": sub,
        "email": email,
        "name": "Suspended User",
        "picture": None,
        "email_verified": True,
    }
    auth_req = GoogleAuthRequest(id_token="valid_token", context="home")

    with patch("app.api.routes.auth.verify_google_id_token", return_value=mock_claims):
        with pytest.raises(HTTPException) as exc_info:
            google_auth(
                request=MagicMock(spec=Request),
                auth_data=auth_req,
                context="home",
                background_tasks=MagicMock(),
                db=db,
            )
        assert exc_info.value.status_code == 403
        assert "suspended" in exc_info.value.detail.lower()

    # Cleanup
    db.delete(suspended_user)
    db.commit()


def test_google_auth_seller_context_rejected_for_plain_buyer(db):
    """Test plain buyer attempting to login via seller portal is rejected with 403."""
    unique_id = uuid.uuid4().hex[:8]
    sub = f"google-sub-plain-{unique_id}"
    email = f"plain_buyer_{unique_id}@markethubtest.com"

    mock_claims = {
        "sub": sub,
        "email": email,
        "name": "Plain Buyer",
        "picture": None,
        "email_verified": True,
    }
    auth_req = GoogleAuthRequest(id_token="valid_token", context="seller")

    with patch("app.api.routes.auth.verify_google_id_token", return_value=mock_claims):
        with pytest.raises(HTTPException) as exc_info:
            google_auth(
                request=MagicMock(spec=Request),
                auth_data=auth_req,
                context="seller",
                background_tasks=MagicMock(),
                db=db,
            )
        assert exc_info.value.status_code == 403

    # Verify user was not created in DB on rejected seller attempt
    created_user = db.query(User).filter(User.google_sub == sub).first()
    assert created_user is None


def test_authenticated_google_link_and_unlink(db):
    """Test authenticated user explicitly linking and unlinking Google account."""
    unique_id = uuid.uuid4().hex[:8]
    sub = f"google-sub-authlink-{unique_id}"
    email = f"authlink_{unique_id}@markethubtest.com"
    pwd = hash_password("ValidPassword123!")

    test_user = User(
        name="Auth Link User",
        email=email,
        hashed_password=pwd,
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add(test_user)
    db.commit()
    db.refresh(test_user)

    mock_claims = {
        "sub": sub,
        "email": email,
        "name": "Auth Link User",
        "picture": "https://example.com/avatar.jpg",
        "email_verified": True,
    }

    # 1. Authenticated link
    with patch("app.api.routes.auth.verify_google_id_token", return_value=mock_claims):
        res = link_google_account(
            link_data=GoogleAuthRequest(id_token="valid_token"),
            current_user=test_user,
            db=db,
        )
        assert "successfully" in res["message"].lower()

    db.refresh(test_user)
    assert test_user.google_sub == sub
    assert test_user.profile_picture_url == "https://example.com/avatar.jpg"

    # 2. Authenticated unlink
    unlink_res = unlink_google_account(current_user=test_user, db=db)
    assert "successfully" in unlink_res["message"].lower()

    db.refresh(test_user)
    assert test_user.google_sub is None

    # Cleanup
    db.delete(test_user)
    db.commit()
