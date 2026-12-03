"""Targeted tests for Admin Dashboard controls, schemas, settings, and authorization rules."""

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.db.session import Base  # noqa: E402
from app.main import get_seller_reapplication_cooldown_days  # noqa: E402
from app.models import PlatformSetting, User  # noqa: E402
from app.schemas import (  # noqa: E402
    AdminAccountStatusUpdate,
    AdminCategoryCreate,
    PlatformSettingResponse,
    PlatformSettingUpdate,
)


def test_category_schema_slug_validation():
    """Verify that category slugs are strictly validated to lowercase alphanumeric with hyphens."""
    # Valid slugs
    valid_data = AdminCategoryCreate(name="Electronics", slug="electronics")
    assert valid_data.slug == "electronics"

    valid_multi = AdminCategoryCreate(name="Home & Kitchen", slug="home-and-kitchen")
    assert valid_multi.slug == "home-and-kitchen"

    # Invalid: uppercase letters
    with pytest.raises(ValidationError):
        AdminCategoryCreate(name="Electronics", slug="Electronics")

    # Invalid: spaces
    with pytest.raises(ValidationError):
        AdminCategoryCreate(name="Electronics", slug="electronics store")

    # Invalid: special characters
    with pytest.raises(ValidationError):
        AdminCategoryCreate(name="Electronics", slug="electronics_store!")


def test_admin_account_status_update_schema():
    """Verify that account status update requires ACTIVE or SUSPENDED and minimum 5 char reason."""
    # Valid suspension
    valid_suspend = AdminAccountStatusUpdate(
        account_status="SUSPENDED",
        reason="Repeated policy violations reported",
    )
    assert valid_suspend.account_status == "SUSPENDED"

    # Valid reactivation
    valid_reactivate = AdminAccountStatusUpdate(
        account_status="ACTIVE",
        reason="Merchant compliance verified",
    )
    assert valid_reactivate.account_status == "ACTIVE"

    # Invalid status
    with pytest.raises(ValidationError):
        AdminAccountStatusUpdate(account_status="PENDING", reason="Valid reason text")

    # Invalid reason (too short, < 5 chars)
    with pytest.raises(ValidationError):
        AdminAccountStatusUpdate(account_status="SUSPENDED", reason="Bad")


def test_platform_setting_schemas():
    """Verify platform setting schemas and values."""
    update = PlatformSettingUpdate(value="45")
    assert update.value == "45"

    with pytest.raises(ValidationError):
        PlatformSettingUpdate(value="")

    res = PlatformSettingResponse(
        key="seller_reapplication_cooldown_days",
        value="30",
        description="Test cooldown description",
    )
    assert res.key == "seller_reapplication_cooldown_days"
    assert res.value == "30"


def test_platform_setting_database_integration():
    """Verify PlatformSetting model persistence and cooldown calculation helper."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine, tables=[PlatformSetting.__table__, User.__table__])
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()

    # Default fallback when table is empty
    default_cooldown = get_seller_reapplication_cooldown_days(session)
    assert default_cooldown == 30

    # Insert setting
    setting = PlatformSetting(
        key="seller_reapplication_cooldown_days",
        value="60",
        description="Cooldown period",
    )
    session.add(setting)
    session.commit()

    # Dynamic lookup returns database value
    assert get_seller_reapplication_cooldown_days(session) == 60

    # Update setting
    setting.value = "14"
    session.commit()
    assert get_seller_reapplication_cooldown_days(session) == 14

    # Out of bounds fallback
    setting.value = "999"
    session.commit()
    assert get_seller_reapplication_cooldown_days(session) == 30

    session.close()

