"""Regression tests for separate member and seller login policies."""

import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.core.auth import hash_password  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app, login  # noqa: E402
from app.models import AdminAuditLog, RefreshToken, SellerApplication, User  # noqa: E402
from app.schemas import UserLogin  # noqa: E402

PASSWORD = "SecurePassword123!"
TEST_ACCOUNTS = (
    ("buyer", "BUYER", None),
    ("admin", "ADMIN", None),
    ("approved", "SELLER", "APPROVED"),
    ("draft", "SELLER", "DRAFT"),
    ("pending", "SELLER", "PENDING"),
    ("rejected", "SELLER", "REJECTED"),
    ("unknown-role", "OTHER", None),
)

LOGIN_MATRIX = (
    ("home", "buyer", True),
    ("home", "admin", True),
    ("home", "approved", True),
    ("home", "draft", False),
    ("home", "pending", False),
    ("home", "rejected", False),
    ("home", "unknown-role", False),
    ("seller", "buyer", False),
    ("seller", "admin", True),
    ("seller", "approved", True),
    ("seller", "draft", True),
    ("seller", "pending", True),
    ("seller", "rejected", True),
    ("seller", "unknown-role", False),
)


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[User.__table__, RefreshToken.__table__, SellerApplication.__table__, AdminAuditLog.__table__],
    )
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    password_hash = hash_password(PASSWORD)

    for suffix, role, application_status in TEST_ACCOUNTS:
        user = User(
            name=f"Test {suffix.title()}",
            email=f"{suffix}@example.com",
            hashed_password=password_hash,
            role=role,
        )
        session.add(user)
        session.flush()
        if application_status:
            session.add(
                SellerApplication(
                    user_id=user.id,
                    shop_name=f"{suffix.title()} Shop",
                    status=application_status,
                    current_step=2,
                )
            )

    session.commit()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(
            engine,
            tables=[AdminAuditLog.__table__, SellerApplication.__table__, User.__table__],
        )
        engine.dispose()


@pytest.mark.parametrize(("context", "suffix", "allowed"), LOGIN_MATRIX)
def test_login_entry_point_role_and_application_policy(db, context, suffix, allowed):
    user = next(account for account in TEST_ACCOUNTS if account[0] == suffix)
    _, expected_role, application_status = user
    credentials = UserLogin(
        email=f"{suffix}@example.com",
        password=PASSWORD,
        context=context,
    )

    if not allowed:
        with pytest.raises(HTTPException) as error:
            login(user_data=credentials, context=context, db=db)
        assert error.value.status_code == 403
        assert error.value.detail == "You are not allowed to log in here."
        return

    response = login(user_data=credentials, context=context, db=db)
    assert response["access_token"]
    assert response["user"]["role"] == expected_role
    assert response["user"]["seller_application_status"] == application_status
    assert response["user"]["has_seller_application"] == (application_status is not None)


def test_invalid_password_still_fails_for_every_login_context(db):
    with pytest.raises(HTTPException) as error:
        login(
            user_data=UserLogin(
                email="approved@example.com",
                password="incorrect-password",
                context="home",
            ),
            context="home",
            db=db,
        )

    assert error.value.status_code == 401


def test_login_context_from_payload_is_enforced_when_query_context_is_missing(db):
    response = login(
        user_data=UserLogin(
            email="draft@example.com",
            password=PASSWORD,
            context="seller",
        ),
        context=None,
        db=db,
    )
    assert response["user"]["seller_application_status"] == "DRAFT"

    with pytest.raises(HTTPException) as error:
        login(
            user_data=UserLogin(
                email="draft@example.com",
                password=PASSWORD,
                context="seller",
            ),
            context="home",
            db=db,
        )
    assert error.value.status_code == 403


def test_invalid_login_context_is_rejected(db):
    with pytest.raises(HTTPException) as error:
        login(
            user_data=UserLogin(
                email="buyer@example.com",
                password=PASSWORD,
                context="unknown",
            ),
            context="unknown",
            db=db,
        )

    assert error.value.status_code == 400
    assert error.value.detail == "Invalid login entry point."


def test_http_login_enforces_entry_point_policy_without_issuing_denied_token(db):
    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            denied = client.post(
                "/api/auth/login?context=home",
                json={
                    "email": "draft@example.com",
                    "password": PASSWORD,
                    "context": "seller",
                },
            )
            assert denied.status_code == 403
            assert "access_token" not in denied.json()

            allowed = client.post(
                "/api/auth/login?context=seller",
                json={
                    "email": "draft@example.com",
                    "password": PASSWORD,
                    "context": "home",
                },
            )
            assert allowed.status_code == 200
            assert allowed.json()["access_token"]
            assert allowed.json()["user"]["seller_application_status"] == "DRAFT"
    finally:
        app.dependency_overrides.pop(get_db, None)
