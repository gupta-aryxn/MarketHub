"""Automated Test Suite for MarketHub Context Calendar & Trend Theme Intelligence Service.

Phase 1 Verification:
1. Context Types, Lifecycle Phases, and Enums.
2. Default Themes Catalog Integrity (keywords, categories, search intents).
3. Context Calendar Integrity (seasons, lunisolar festivals, occasions).
4. Temporal Schedule Resolution (fixed annual dates, year wrap-around, lunisolar tables).
5. Surge / Advance Activation Window Calculations & Smooth Ramp Weights.
6. Peak Period Calculations (weight = 1.0) and Fade Decay Period Calculations.
7. Date Boundary Conditions (leap years, year rollover, exact boundary matches).
8. Multi-Context Simultaneous Activation and Priority Sorting.
9. Inactive Context Toggle Handling.
10. Dynamic Context and Theme Registration.
11. Product-Theme Scoring (Category, Keyword, Specifications, Composite).
12. End-to-End Database Product Matching with Visibility Rules.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.product import Category, Product, ProductVariant
from app.models.user import SellerApplication, User
from app.services.trend_intelligence_service import (
    ContextPhase,
    ContextType,
    MatchedProduct,
    ScheduleRule,
    TrendContext,
    TrendIntelligenceService,
    TrendTheme,
)


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database for trend product matching tests."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def service():
    """Fresh instance of TrendIntelligenceService for isolated testing."""
    return TrendIntelligenceService()


# ============================================================================
# 1. Enums & Integrity Tests
# ============================================================================

def test_context_types_and_phases_enums():
    """Verify ContextType and ContextPhase enum values."""
    assert ContextType.SEASON == "SEASON"
    assert ContextType.FESTIVAL == "FESTIVAL"
    assert ContextType.OCCASION == "OCCASION"

    assert ContextPhase.UPCOMING == "UPCOMING"
    assert ContextPhase.SURGE == "SURGE"
    assert ContextPhase.PEAK == "PEAK"
    assert ContextPhase.FADE == "FADE"
    assert ContextPhase.INACTIVE == "INACTIVE"


def test_default_themes_integrity(service: TrendIntelligenceService):
    """Verify all required themes exist in the catalog with expected attributes."""
    themes = service.get_all_themes()
    required_theme_keys = [
        "winter",
        "christmas",
        "new_year",
        "summer",
        "monsoon",
        "diwali",
        "holi",
        "rakhi",
        "wedding_season",
    ]

    for key in required_theme_keys:
        assert key in themes, f"Theme '{key}' must be defined in default catalog"
        theme = themes[key]
        assert theme.theme_key == key
        assert len(theme.display_name) > 0
        assert len(theme.description) > 0
        assert len(theme.target_categories) > 0
        assert len(theme.target_keywords) > 0
        assert len(theme.search_intents) > 0
        assert theme.priority_weight > 0.0
        assert theme.is_active is True


def test_default_context_calendar_integrity(service: TrendIntelligenceService):
    """Verify all required seasons, festivals, and occasions exist in the calendar."""
    contexts = {ctx.context_id: ctx for ctx in service.get_all_contexts()}
    required_context_ids = [
        "winter",
        "summer",
        "monsoon",
        "diwali",
        "holi",
        "raksha_bandhan",
        "christmas",
        "new_year",
        "valentine",
        "wedding_season_winter",
    ]

    for ctx_id in required_context_ids:
        assert ctx_id in contexts, f"Context '{ctx_id}' must be in calendar"
        ctx = contexts[ctx_id]
        assert ctx.context_id == ctx_id
        assert len(ctx.name) > 0
        assert len(ctx.badge_text) > 0
        assert ctx.advance_activation_days >= 0
        assert ctx.fade_days_after >= 0
        assert ctx.is_active is True
        assert service.get_theme(ctx.theme_key) is not None, f"Theme '{ctx.theme_key}' must resolve"


# ============================================================================
# 2. Temporal Schedule Resolution Tests
# ============================================================================

def test_schedule_resolution_fixed_annual():
    """Verify fixed annual schedule rules resolve correct dates."""
    rule_christmas = ScheduleRule(start_month=12, start_day=25, end_month=12, end_day=25)
    s_date, e_date = rule_christmas.resolve_dates(2025, date(2025, 12, 10))
    assert s_date == date(2025, 12, 25)
    assert e_date == date(2025, 12, 25)

    rule_summer = ScheduleRule(start_month=3, start_day=15, end_month=6, end_day=15)
    s_date, e_date = rule_summer.resolve_dates(2025, date(2025, 4, 1))
    assert s_date == date(2025, 3, 15)
    assert e_date == date(2025, 6, 15)


def test_schedule_resolution_year_wraparound():
    """Verify Winter schedule (Nov 15 -> Feb 15) resolves seamlessly across year wrap."""
    rule_winter = ScheduleRule(start_month=11, start_day=15, end_month=2, end_day=15)

    # In December 2024: winter started Nov 15, 2024 and ends Feb 15, 2025
    s_date, e_date = rule_winter.resolve_dates(2024, date(2024, 12, 1))
    assert s_date == date(2024, 11, 15)
    assert e_date == date(2025, 2, 15)

    # In January 2025: winter started Nov 15, 2024 and ends Feb 15, 2025
    s_date, e_date = rule_winter.resolve_dates(2025, date(2025, 1, 15))
    assert s_date == date(2024, 11, 15)
    assert e_date == date(2025, 2, 15)


def test_schedule_resolution_lunisolar_festivals():
    """Verify lunisolar festival annual dates table resolution."""
    rule_diwali = ScheduleRule(
        annual_dates={
            2024: ((10, 31), (11, 1)),
            2025: ((10, 20), (10, 21)),
            2026: ((11, 8), (11, 9)),
            2027: ((10, 29), (10, 30)),
            2028: ((10, 17), (10, 18)),
            2029: ((11, 5), (11, 6)),
            2030: ((10, 26), (10, 27)),
        }
    )

    s_2024, e_2024 = rule_diwali.resolve_dates(2024, date(2024, 10, 15))
    assert s_2024 == date(2024, 10, 31)
    assert e_2024 == date(2024, 11, 1)

    s_2025, e_2025 = rule_diwali.resolve_dates(2025, date(2025, 10, 5))
    assert s_2025 == date(2025, 10, 20)
    assert e_2025 == date(2025, 10, 21)

    s_2026, e_2026 = rule_diwali.resolve_dates(2026, date(2026, 11, 1))
    assert s_2026 == date(2026, 11, 8)
    assert e_2026 == date(2026, 11, 9)

    # 2028 - 2030 verified dates
    s_2028, e_2028 = rule_diwali.resolve_dates(2028, date(2028, 10, 1))
    assert s_2028 == date(2028, 10, 17)
    assert e_2028 == date(2028, 10, 18)

    s_2029, e_2029 = rule_diwali.resolve_dates(2029, date(2029, 10, 20))
    assert s_2029 == date(2029, 11, 5)
    assert e_2029 == date(2029, 11, 6)

    s_2030, e_2030 = rule_diwali.resolve_dates(2030, date(2030, 10, 15))
    assert s_2030 == date(2030, 10, 26)
    assert e_2030 == date(2030, 10, 27)


def test_festival_dates_2028_to_2030_in_catalog(service: TrendIntelligenceService):
    """Verify configured Diwali, Holi and Raksha Bandhan dates for 2028-2030 in calendar."""
    ctx_diwali = service.get_context("diwali")
    ctx_holi = service.get_context("holi")
    ctx_rakhi = service.get_context("raksha_bandhan")
    assert ctx_diwali and ctx_holi and ctx_rakhi

    # Diwali
    assert ctx_diwali.schedule.resolve_dates(2028, date(2028, 10, 1))[0] == date(2028, 10, 17)
    assert ctx_diwali.schedule.resolve_dates(2029, date(2029, 10, 1))[0] == date(2029, 11, 5)
    assert ctx_diwali.schedule.resolve_dates(2030, date(2030, 10, 1))[0] == date(2030, 10, 26)

    # Holi
    assert ctx_holi.schedule.resolve_dates(2028, date(2028, 3, 1))[0] == date(2028, 3, 11)
    assert ctx_holi.schedule.resolve_dates(2029, date(2029, 2, 20))[0] == date(2029, 3, 1)
    assert ctx_holi.schedule.resolve_dates(2030, date(2030, 3, 1))[0] == date(2030, 3, 20)

    # Raksha Bandhan
    assert ctx_rakhi.schedule.resolve_dates(2028, date(2028, 7, 20))[0] == date(2028, 8, 5)
    assert ctx_rakhi.schedule.resolve_dates(2029, date(2029, 8, 1))[0] == date(2029, 8, 23)
    assert ctx_rakhi.schedule.resolve_dates(2030, date(2030, 8, 1))[0] == date(2030, 8, 13)


def test_unconfigured_year_no_silent_fallback(service: TrendIntelligenceService):
    """Verify that unconfigured year returns (None, None) and never invents festival dates."""
    ctx_diwali = service.get_context("diwali")
    assert ctx_diwali is not None

    # Year 2035 is not configured
    s_date, e_date = ctx_diwali.schedule.resolve_dates(2035, date(2035, 10, 1))
    assert s_date is None
    assert e_date is None

    # Evaluate context in unconfigured year should be safely INACTIVE
    ev = service.evaluate_context(ctx_diwali, date(2035, 10, 20))
    assert ev.phase == ContextPhase.INACTIVE
    assert ev.weight == 0.0
    assert ev.is_currently_active is False


# ============================================================================
# 3. Surge / Advance Activation Window Calculations
# ============================================================================

def test_christmas_advance_surge_window(service: TrendIntelligenceService):
    """Christmas (Dec 25) with advance_activation_days=24 surges starting Dec 1."""
    ctx = service.get_context("christmas")
    assert ctx is not None

    # Before surge (Nov 30): UPCOMING, weight 0.0
    ev_nov30 = service.evaluate_context(ctx, date(2025, 11, 30))
    assert ev_nov30.phase == ContextPhase.UPCOMING
    assert ev_nov30.weight == 0.0
    assert ev_nov30.is_currently_active is False

    # Surge starts (Dec 1): SURGE, weight ramps up
    ev_dec1 = service.evaluate_context(ctx, date(2025, 12, 1))
    assert ev_dec1.phase == ContextPhase.SURGE
    assert 0.10 <= ev_dec1.weight <= 0.25
    assert ev_dec1.is_currently_active is True

    # Mid surge (Dec 10): SURGE, weight higher
    ev_dec10 = service.evaluate_context(ctx, date(2025, 12, 10))
    assert ev_dec10.phase == ContextPhase.SURGE
    assert ev_dec10.weight > ev_dec1.weight

    # Peak period (Dec 18 - Dec 25): PEAK, weight == 1.0
    ev_dec20 = service.evaluate_context(ctx, date(2025, 12, 20))
    assert ev_dec20.phase == ContextPhase.PEAK
    assert ev_dec20.weight == 1.0
    assert ev_dec20.is_currently_active is True

    ev_dec25 = service.evaluate_context(ctx, date(2025, 12, 25))
    assert ev_dec25.phase == ContextPhase.PEAK
    assert ev_dec25.weight == 1.0

    # Fade period (Dec 26 - Dec 28): FADE, weight decaying
    ev_dec26 = service.evaluate_context(ctx, date(2025, 12, 26))
    assert ev_dec26.phase == ContextPhase.FADE
    assert 0.0 < ev_dec26.weight < 1.0

    # Post fade (Dec 29): INACTIVE
    ev_dec29 = service.evaluate_context(ctx, date(2025, 12, 29))
    assert ev_dec29.phase == ContextPhase.INACTIVE
    assert ev_dec29.weight == 0.0


def test_diwali_advance_surge_window(service: TrendIntelligenceService):
    """Diwali in 2025 is on Oct 20. With 24-day advance surge, it begins on Sep 26."""
    ctx = service.get_context("diwali")
    assert ctx is not None

    # Before surge (Sep 20, 2025)
    ev_sep20 = service.evaluate_context(ctx, date(2025, 9, 20))
    assert ev_sep20.phase == ContextPhase.UPCOMING
    assert ev_sep20.weight == 0.0

    # First day of surge (Sep 26, 2025)
    ev_sep26 = service.evaluate_context(ctx, date(2025, 9, 26))
    assert ev_sep26.phase == ContextPhase.SURGE
    assert ev_sep26.weight >= 0.15

    # Peak days (Oct 16 - Oct 21, 2025)
    ev_oct18 = service.evaluate_context(ctx, date(2025, 10, 18))
    assert ev_oct18.phase == ContextPhase.PEAK
    assert ev_oct18.weight == 1.0

    # Fade period (Oct 22 - Oct 24, 2025)
    ev_oct23 = service.evaluate_context(ctx, date(2025, 10, 23))
    assert ev_oct23.phase == ContextPhase.FADE
    assert 0.0 < ev_oct23.weight <= 0.85

    # Inactive post fade (Oct 26, 2025)
    ev_oct26 = service.evaluate_context(ctx, date(2025, 10, 26))
    assert ev_oct26.phase == ContextPhase.INACTIVE
    assert ev_oct26.weight == 0.0


# ============================================================================
# 4. Date Boundary Conditions & Leap Year Tests
# ============================================================================

def test_leap_year_boundary(service: TrendIntelligenceService):
    """Test date calculations on leap day (Feb 29, 2024)."""
    ctx_winter = service.get_context("winter")
    assert ctx_winter is not None

    # In leap year 2024, Feb 29 is within the fade window of Winter (ends Feb 15 + 14d fade = Feb 29)
    ev_leap = service.evaluate_context(ctx_winter, date(2024, 2, 29))
    assert ev_leap.phase == ContextPhase.FADE
    assert ev_leap.weight >= 0.0


def test_new_year_boundary_transition(service: TrendIntelligenceService):
    """New Year (Jan 1) transitions cleanly from surge on Dec 31 to peak on Jan 1."""
    ctx = service.get_context("new_year")
    assert ctx is not None

    # Dec 31, 2025 is in peak window (peak_days_before=4 -> Dec 28 to Jan 1)
    ev_dec31 = service.evaluate_context(ctx, date(2025, 12, 31))
    assert ev_dec31.phase == ContextPhase.PEAK
    assert ev_dec31.weight == 1.0

    # Jan 1, 2026 is exact event day
    ev_jan1 = service.evaluate_context(ctx, date(2026, 1, 1))
    assert ev_jan1.phase == ContextPhase.PEAK
    assert ev_jan1.weight == 1.0

    # Jan 2, 2026 is in fade window
    ev_jan2 = service.evaluate_context(ctx, date(2026, 1, 2))
    assert ev_jan2.phase == ContextPhase.FADE
    assert 0.0 < ev_jan2.weight <= 0.85


# ============================================================================
# 5. Multi-Context Simultaneous Activation
# ============================================================================

def test_multi_context_simultaneous_activation(service: TrendIntelligenceService):
    """In late December (Dec 22), Winter, Christmas, New Year, and Wedding Season are all active."""
    ref_date = date(2025, 12, 22)
    active_evals = service.get_active_trend_contexts(ref_date)

    active_context_ids = [ev.context.context_id for ev in active_evals]
    assert "christmas" in active_context_ids
    assert "winter" in active_context_ids
    assert "new_year" in active_context_ids
    assert "wedding_season_winter" in active_context_ids

    # Christmas should be at peak (weight == 1.0) with high priority
    christmas_ev = next(ev for ev in active_evals if ev.context.context_id == "christmas")
    assert christmas_ev.phase == ContextPhase.PEAK
    assert christmas_ev.weight == 1.0

    # Results should be sorted by (weight * priority_weight) descending
    for i in range(len(active_evals) - 1):
        score_curr = active_evals[i].weight * active_evals[i].context.priority_weight
        score_next = active_evals[i + 1].weight * active_evals[i + 1].context.priority_weight
        assert score_curr >= score_next


def test_summer_activation_in_may(service: TrendIntelligenceService):
    """In May, Summer is active and Winter/Christmas are completely inactive."""
    ref_date = date(2025, 5, 10)
    active_evals = service.get_active_trend_contexts(ref_date)

    active_context_ids = [ev.context.context_id for ev in active_evals]
    assert "summer" in active_context_ids
    assert "winter" not in active_context_ids
    assert "christmas" not in active_context_ids


def test_season_independent_peak_windows(service: TrendIntelligenceService):
    """Verify independent peak windows for Winter, Summer, and Monsoon."""
    ctx_winter = service.get_context("winter")
    ctx_summer = service.get_context("summer")
    ctx_monsoon = service.get_context("monsoon")
    assert ctx_winter and ctx_summer and ctx_monsoon

    # Winter: Season Nov 15 - Feb 15, Independent Peak: Dec 15 - Jan 15
    # Nov 20: In SURGE (not PEAK), weight ramping
    ev_w_surge = service.evaluate_context(ctx_winter, date(2025, 11, 20))
    assert ev_w_surge.phase == ContextPhase.SURGE
    assert 0.15 <= ev_w_surge.weight < 1.0

    # Dec 25: In PEAK, weight == 1.0
    ev_w_peak = service.evaluate_context(ctx_winter, date(2025, 12, 25))
    assert ev_w_peak.phase == ContextPhase.PEAK
    assert ev_w_peak.weight == 1.0

    # Jan 25: Post-peak, in FADE
    ev_w_fade = service.evaluate_context(ctx_winter, date(2026, 1, 25))
    assert ev_w_fade.phase == ContextPhase.FADE
    assert 0.0 < ev_w_fade.weight <= 0.85

    # Summer: Season Mar 15 - Jun 15, Independent Peak: Apr 15 - May 31
    # Mar 25: In SURGE
    ev_s_surge = service.evaluate_context(ctx_summer, date(2025, 3, 25))
    assert ev_s_surge.phase == ContextPhase.SURGE
    assert 0.15 <= ev_s_surge.weight < 1.0

    # May 10: In PEAK
    ev_s_peak = service.evaluate_context(ctx_summer, date(2025, 5, 10))
    assert ev_s_peak.phase == ContextPhase.PEAK
    assert ev_s_peak.weight == 1.0

    # Jun 5: In FADE
    ev_s_fade = service.evaluate_context(ctx_summer, date(2025, 6, 5))
    assert ev_s_fade.phase == ContextPhase.FADE
    assert 0.0 < ev_s_fade.weight <= 0.85

    # Monsoon: Season Jun 15 - Sep 15, Independent Peak: Jul 1 - Aug 15
    # Jun 20: In SURGE
    ev_m_surge = service.evaluate_context(ctx_monsoon, date(2025, 6, 20))
    assert ev_m_surge.phase == ContextPhase.SURGE
    assert 0.15 <= ev_m_surge.weight < 1.0

    # Jul 20: In PEAK
    ev_m_peak = service.evaluate_context(ctx_monsoon, date(2025, 7, 20))
    assert ev_m_peak.phase == ContextPhase.PEAK
    assert ev_m_peak.weight == 1.0

    # Aug 25: In FADE
    ev_m_fade = service.evaluate_context(ctx_monsoon, date(2025, 8, 25))
    assert ev_m_fade.phase == ContextPhase.FADE
    assert 0.0 < ev_m_fade.weight <= 0.85


# ============================================================================
# 6. Inactive Toggle Handling
# ============================================================================

def test_inactive_context_toggle(service: TrendIntelligenceService):
    """Toggling is_active=False completely suppresses context evaluation."""
    ctx = service.get_context("christmas")
    assert ctx is not None

    # Active evaluation on Dec 20
    ev_active = service.evaluate_context(ctx, date(2025, 12, 20))
    assert ev_active.phase == ContextPhase.PEAK
    assert ev_active.weight == 1.0

    # Toggle off
    ctx.is_active = False
    ev_disabled = service.evaluate_context(ctx, date(2025, 12, 20))
    assert ev_disabled.phase == ContextPhase.INACTIVE
    assert ev_disabled.weight == 0.0
    assert ev_disabled.is_currently_active is False

    # Should not appear in active contexts
    active_evals = service.get_active_trend_contexts(date(2025, 12, 20))
    assert "christmas" not in [ev.context.context_id for ev in active_evals]


# ============================================================================
# 7. Custom Context and Theme Registration
# ============================================================================

def test_custom_theme_and_context_registration(service: TrendIntelligenceService):
    """Test dynamically adding a custom theme and context."""
    custom_theme = TrendTheme(
        theme_key="back_to_school",
        display_name="Back to School Essentials",
        description="Backpacks, notebooks, geometry boxes, and student laptops.",
        target_categories=["books-stationery", "electronics"],
        target_keywords=["backpack", "notebook", "geometry", "laptop", "school"],
        priority_weight=1.2,
    )
    service.register_theme(custom_theme)
    assert service.get_theme("back_to_school") is not None

    custom_context = TrendContext(
        context_id="school_season",
        name="School Reopening Season",
        description="Surge in school and college supplies in June.",
        context_type=ContextType.OCCASION,
        theme_key="back_to_school",
        schedule=ScheduleRule(start_month=6, start_day=1, end_month=6, end_day=30),
        advance_activation_days=10,
        peak_days_before=0,
        fade_days_after=5,
        badge_text="School Special",
    )
    service.register_context(custom_context)
    assert service.get_context("school_season") is not None

    # Evaluate in June
    ev = service.evaluate_context(custom_context, date(2025, 6, 15))
    assert ev.phase == ContextPhase.PEAK
    assert ev.weight == 1.0


# ============================================================================
# 8. Product-Theme Relevance Scoring
# ============================================================================

def test_product_matching_theme_scoring(service: TrendIntelligenceService):
    """Test match_product_against_theme scoring logic."""
    theme_winter = service.get_theme("winter")
    assert theme_winter is not None

    # Dummy product: Winter Jacket
    cat_fashion = Category(id=2, name="Fashion", slug="fashion")
    prod_jacket = Product(
        id=101,
        name="Artisan Woolen Winter Jacket with Warm Fleece Lining",
        description="Handcrafted pure wool outerwear designed to protect against cold winter winds.",
        category=cat_fashion,
        category_id=2,
        price=Decimal("129.99"),
        specifications={"material": "Wool & Fleece", "type": "Winter Jacket"},
    )

    res = service.match_product_against_theme(prod_jacket, theme_winter)
    assert res is not None
    rel_score, cat_score, kw_score, sp_score, matched_kws, matched_specs = res

    assert cat_score == 1.0  # Fashion matches target_categories
    assert kw_score > 0.4    # Hits 'wool', 'woolen', 'winter', 'jacket', 'fleece'
    assert sp_score > 0.0    # Hits material: wool, type: jacket
    assert rel_score >= 0.50
    assert "wool" in matched_kws or "woolen" in matched_kws or "jacket" in matched_kws


def test_product_matching_unrelated_product(service: TrendIntelligenceService):
    """Test that completely unrelated products receive zero or near-zero relevance."""
    theme_winter = service.get_theme("winter")
    assert theme_winter is not None

    cat_books = Category(id=4, name="Books & Stationery", slug="books-stationery")
    prod_book = Product(
        id=202,
        name="Ancient Greek Philosophy Hardcover Novel",
        description="A scholarly treatise on classical metaphysics and ethics.",
        category=cat_books,
        category_id=4,
        price=Decimal("29.99"),
        specifications={"language": "English", "pages": "450"},
    )

    res = service.match_product_against_theme(prod_book, theme_winter)
    assert res is None  # Zero relevance score returns None


# ============================================================================
# 9. End-to-End Database Product Matching with Visibility Rules
# ============================================================================

def test_match_products_for_context_e2e(db_session, service: TrendIntelligenceService):
    """Verify match_products_for_context executes queries and honors visibility rules."""
    # 1. Seed Categories
    cat_fashion = Category(id=2, name="Fashion", slug="fashion")
    cat_home = Category(id=3, name="Home & Living", slug="home-living")
    cat_electronics = Category(id=1, name="Electronics", slug="electronics")
    db_session.add_all([cat_fashion, cat_home, cat_electronics])

    # 2. Seed Sellers
    approved_seller = User(
        id=10,
        email="approved_seller@test.com",
        hashed_password="hash",
        name="Approved Boutique",
        role="SELLER",
        account_status="ACTIVE",
    )
    suspended_seller = User(
        id=11,
        email="suspended_seller@test.com",
        hashed_password="hash",
        name="Suspended Boutique",
        role="SELLER",
        account_status="SUSPENDED",
    )
    db_session.add_all([approved_seller, suspended_seller])
    db_session.flush()

    app_approved = SellerApplication(user_id=10, status="APPROVED", shop_name="Approved Boutique")
    app_suspended = SellerApplication(user_id=11, status="APPROVED", shop_name="Suspended Boutique")
    db_session.add_all([app_approved, app_suspended])
    db_session.flush()

    # 3. Seed Products
    # P1: Matching, visible, in stock
    p1 = Product(
        id=1001,
        seller_id=10,
        category_id=2,
        name="Premium Wool Trench Coat with Warm Lining",
        description="Luxury winter wool coat tailored for elegant chilly evenings.",
        price=Decimal("199.99"),
        stock_quantity=15,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"material": "Wool", "type": "Trench Coat"},
    )
    # P2: Matching, visible, variant in stock
    p2 = Product(
        id=1002,
        seller_id=10,
        category_id=2,
        name="Casual Fleece Hoodie for Winter",
        description="Cozy winter pullover with fleece interior.",
        price=Decimal("59.99"),
        stock_quantity=0,  # Parent stock 0, but variant has 10
        is_active=True,
        moderation_status="APPROVED",
        specifications={"material": "Fleece"},
    )
    var2 = ProductVariant(
        id=5001,
        product_id=1002,
        title="Size L",
        sku="HOODIE-L",
        price=Decimal("59.99"),
        stock_quantity=10,
        is_active=True,
    )

    # P3: Matching, but seller is SUSPENDED (Must be excluded)
    p3 = Product(
        id=1003,
        seller_id=11,  # Suspended seller
        category_id=2,
        name="Suspended Seller Woolen Scarf",
        description="Winter scarf from suspended seller.",
        price=Decimal("25.00"),
        stock_quantity=50,
        is_active=True,
        moderation_status="APPROVED",
    )

    # P4: Matching, but OUT OF STOCK (Must be excluded)
    p4 = Product(
        id=1004,
        seller_id=10,
        category_id=2,
        name="Sold Out Wool Cardigan",
        description="Winter wool cardigan completely out of stock.",
        price=Decimal("45.00"),
        stock_quantity=0,
        is_active=True,
        moderation_status="APPROVED",
    )

    # P5: In stock, but inactive moderation (PENDING) (Must be excluded)
    p5 = Product(
        id=1005,
        seller_id=10,
        category_id=2,
        name="Unapproved Wool Beanie",
        description="Winter wool beanie awaiting moderation.",
        price=Decimal("19.99"),
        stock_quantity=20,
        is_active=True,
        moderation_status="PENDING",
    )

    db_session.add_all([p1, p2, var2, p3, p4, p5])
    db_session.commit()

    # Query for Winter context
    matched = service.match_products_for_context(db_session, "winter", limit=10)

    # Verify results
    matched_ids = [m.product_id for m in matched]
    assert 1001 in matched_ids, "Visible in-stock trench coat must be included"
    assert 1002 in matched_ids, "Variant-backed fleece hoodie must be included"
    assert 1003 not in matched_ids, "Suspended seller product must be excluded"
    assert 1004 not in matched_ids, "Out of stock product must be excluded"
    assert 1005 not in matched_ids, "Unapproved product must be excluded"

    # Verify score ranking: Trench coat (P1) hits more keywords and specs
    top_match = matched[0]
    assert top_match.product_id == 1001
    assert top_match.relevance_score >= 0.40
    assert top_match.badge_text == "Winter Warmth"
    assert "wool" in [kw.lower() for kw in top_match.matched_keywords]


# ============================================================================
# 10. Cross-Context Deduplication & Aggregation Tests
# ============================================================================

def test_cross_context_deduplication(service: TrendIntelligenceService):
    """Verify aggregate_matched_products removes duplicates and preserves context associations."""
    # Product 1001 matches Winter and Christmas
    p1_winter = MatchedProduct(
        product_id=1001,
        product_name="Premium Wool Trench Coat",
        category_id=2,
        category_name="Fashion",
        price=199.99,
        relevance_score=0.80,
        category_score=1.0,
        keyword_score=0.8,
        spec_score=0.5,
        matched_keywords=["wool", "jacket"],
        matched_specs={"material": "Wool"},
        badge_text="Winter Warmth",
        context_id="winter",
        theme_key="winter",
    )
    p1_xmas = MatchedProduct(
        product_id=1001,
        product_name="Premium Wool Trench Coat",
        category_id=2,
        category_name="Fashion",
        price=199.99,
        relevance_score=0.60,
        category_score=0.5,
        keyword_score=0.6,
        spec_score=0.0,
        matched_keywords=["partywear", "gift"],
        matched_specs={},
        badge_text="Holiday Special",
        context_id="christmas",
        theme_key="christmas",
    )

    # Product 1002 matches only Christmas
    p2_xmas = MatchedProduct(
        product_id=1002,
        product_name="Ceramic Holiday Candle Set",
        category_id=3,
        category_name="Home & Living",
        price=39.99,
        relevance_score=0.75,
        category_score=1.0,
        keyword_score=0.7,
        spec_score=0.0,
        matched_keywords=["candle", "holiday", "decor"],
        matched_specs={},
        badge_text="Holiday Special",
        context_id="christmas",
        theme_key="christmas",
    )

    context_matches = {
        "winter": [p1_winter],
        "christmas": [p1_xmas, p2_xmas],
    }
    context_weights = {"winter": 1.0, "christmas": 1.0}

    aggregated = service.aggregate_matched_products(context_matches, context_weights)

    # Must contain exactly 2 unique products (P1 and P2)
    assert len(aggregated) == 2
    agg_p1 = next(p for p in aggregated if p.product_id == 1001)
    agg_p2 = next(p for p in aggregated if p.product_id == 1002)

    # Product 1001 assertions:
    assert agg_p1.primary_relevance_score == 0.80
    assert "winter" in agg_p1.matched_contexts
    assert "christmas" in agg_p1.matched_contexts
    assert "Winter Warmth" in agg_p1.badges
    assert "Holiday Special" in agg_p1.badges
    assert "wool" in agg_p1.all_matched_keywords
    assert "partywear" in agg_p1.all_matched_keywords
    assert agg_p1.primary_badge == "Winter Warmth"
    # Composite boost rewards appearance in multiple active contexts
    assert agg_p1.composite_boost_score > agg_p1.primary_relevance_score

    # Product 1002 assertions:
    assert agg_p2.matched_contexts == ["christmas"]
    assert agg_p2.badges == ["Holiday Special"]


def test_get_aggregated_active_context_products_e2e(db_session, service: TrendIntelligenceService):
    """Verify get_aggregated_active_context_products queries and aggregates active contexts."""
    # Seed minimal catalog
    cat_fashion = Category(id=2, name="Fashion", slug="fashion")
    db_session.add(cat_fashion)

    seller = User(id=10, email="sel@test.com", hashed_password="h", name="S", role="SELLER", account_status="ACTIVE")
    db_session.add(seller)
    db_session.flush()

    app = SellerApplication(user_id=10, status="APPROVED", shop_name="S Boutique")
    db_session.add(app)
    db_session.flush()

    p = Product(
        id=2001,
        seller_id=10,
        category_id=2,
        name="Cozy Woolen Party Blazer for Winter Holiday",
        description="Wool and partywear winter holiday blazer.",
        price=Decimal("150.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
        specifications={"material": "Wool"},
    )
    db_session.add(p)
    db_session.commit()

    # Query on Dec 22 (when Winter, Christmas, and New Year are all active)
    results = service.get_aggregated_active_context_products(
        db=db_session,
        reference_date=date(2025, 12, 22),
        overall_limit=10,
    )

    # Product 2001 should appear exactly once
    assert len(results) >= 1
    p_matched = next(r for r in results if r.product_id == 2001)
    assert p_matched.product_id == 2001
    assert len(p_matched.matched_contexts) >= 1
