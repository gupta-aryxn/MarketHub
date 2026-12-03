"""MarketHub Context Calendar & Trend Theme Intelligence Service.

Phase 1 Foundation for AI-Powered Contextual Trending Now.

Identifies market-level product demand surges driven by:
1. Recurring Seasons: Winter, Summer, Monsoon.
2. Indian Lunisolar Festivals: Diwali, Holi, Raksha Bandhan, Navratri, Durga Puja, Eid.
3. Occasions & Holidays: Christmas, New Year, Valentine's Day, Wedding Season.

Guarantees:
- Strictly market-level contextual trending; zero buyer-level tracking or personalization.
- Pure background calculation foundation; zero synchronous blocking on public HTTP requests.
- Preserves Phase 1 ranking formulas (0.50*S7 + 0.30*S14 + 0.20*S30) and Phase 2 semantic embeddings.
- Deterministic, testable with arbitrary reference dates.
- Never invents solar dates for unconfigured lunisolar festival years.
- Reusable cross-context product deduplication and aggregation for Phase 2.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.product import Category, Product, ProductVariant
try:
    from app.search.product_visibility import public_product_filters, effective_product_stock
except ImportError:
    from app.search.product_visibility import public_product_filters, effective_product_stock

logger = logging.getLogger("markethub.trend_intelligence")


# ============================================================================
# Enums
# ============================================================================

class ContextType(str, Enum):
    """Broad category of context."""
    SEASON = "SEASON"
    FESTIVAL = "FESTIVAL"
    OCCASION = "OCCASION"


class ContextPhase(str, Enum):
    """Lifecycle phase of a context at a given point in time."""
    UPCOMING = "UPCOMING"    # Before the advance activation window
    SURGE = "SURGE"          # Inside advance activation window leading to peak
    PEAK = "PEAK"            # Core peak demand period
    FADE = "FADE"            # Post-event decay period
    INACTIVE = "INACTIVE"    # Beyond decay period, disabled, or unconfigured


# ============================================================================
# Dataclasses
# ============================================================================

@dataclass(frozen=True)
class ScheduleRule:
    """Defines how start, end, and peak dates are resolved for any target calendar year."""
    # For fixed annual dates (e.g., Christmas Dec 25 to Dec 25, or Summer Mar 15 to Jun 15)
    start_month: Optional[int] = None
    start_day: Optional[int] = None
    end_month: Optional[int] = None
    end_day: Optional[int] = None

    # Independent peak window (e.g. Summer peak Apr 15 to May 31 within Mar 15 to Jun 15)
    peak_start_month: Optional[int] = None
    peak_start_day: Optional[int] = None
    peak_end_month: Optional[int] = None
    peak_end_day: Optional[int] = None

    # For lunisolar / variable festivals, year -> ((start_m, start_d), (end_m, end_d))
    annual_dates: Optional[Dict[int, Tuple[Tuple[int, int], Tuple[int, int]]]] = None

    def resolve_dates(self, target_year: int, ref_date: date) -> Tuple[Optional[date], Optional[date]]:
        """Resolve the active (start_date, end_date) closest or relevant to ref_date.
        
        Returns (None, None) if the target year is not configured for variable festivals.
        Never silently invents solar fallback dates for lunar/lunisolar festivals.
        """
        # 1. Variable annual dates table (e.g., Lunisolar festivals)
        if self.annual_dates:
            if target_year in self.annual_dates:
                (sm, sd), (em, ed) = self.annual_dates[target_year]
                return date(target_year, sm, sd), date(target_year, em, ed)

            # Explicit unconfigured year: log warning and return None (never invent dates)
            logger.warning(
                "Lunisolar festival schedule not configured for year %d. No fallback date generated.",
                target_year,
            )
            return None, None

        # 2. Fixed recurring dates (e.g. Christmas, Valentine's, Seasons)
        sm = self.start_month or 1
        sd = self.start_day or 1
        em = self.end_month or 12
        ed = self.end_day or 31

        # Check for year wrap-around (e.g. Winter: Nov 15 to Feb 15)
        is_year_wrap = (sm > em) or (sm == em and sd > ed)

        if not is_year_wrap:
            s_date = date(target_year, sm, sd)
            e_date = date(target_year, em, ed)
            return s_date, e_date

        # Year wrap-around case (e.g., Winter Nov 15 -> Feb 15)
        # If ref_date is in Jan/Feb (<= end_month), winter started in target_year - 1
        if ref_date.month <= em:
            s_date = date(target_year - 1, sm, sd)
            e_date = date(target_year, em, ed)
        else:
            # ref_date is in Nov/Dec, winter ends in target_year + 1
            s_date = date(target_year, sm, sd)
            e_date = date(target_year + 1, em, ed)

        return s_date, e_date

    def resolve_peak_dates(
        self,
        s_date: Optional[date] = None,
        e_date: Optional[date] = None,
    ) -> Tuple[Optional[date], Optional[date]]:
        """Resolve independent (peak_start_date, peak_end_date) anchored to event bounds."""
        if not (self.peak_start_month and self.peak_end_month and s_date and e_date):
            return None, None

        psm = self.peak_start_month
        psd = self.peak_start_day or 1
        pem = self.peak_end_month
        ped = self.peak_end_day or 28

        # Anchor peak start and end years to the resolved event dates
        p_start_year = s_date.year if psm >= s_date.month else e_date.year
        p_end_year = e_date.year if pem <= e_date.month else s_date.year

        try:
            p_start = date(p_start_year, psm, psd)
            p_end = date(p_end_year, pem, ped)
            return p_start, p_end
        except ValueError:
            return None, None


@dataclass
class TrendContext:
    """A contextual calendar event, festival, or season."""
    context_id: str
    name: str
    description: str
    context_type: ContextType
    theme_key: str
    schedule: ScheduleRule
    advance_activation_days: int = 14
    peak_days_before: int = 5
    fade_days_after: int = 3
    is_active: bool = True
    priority_weight: float = 1.0
    badge_text: str = "Trending"
    target_categories: List[str] = field(default_factory=list)


@dataclass
class TrendTheme:
    """Structured trend theme capturing consumer demand signals."""
    theme_key: str
    display_name: str
    description: str
    target_categories: List[str] = field(default_factory=list)
    target_keywords: List[str] = field(default_factory=list)
    spec_affinities: Dict[str, List[str]] = field(default_factory=dict)
    search_intents: List[str] = field(default_factory=list)
    priority_weight: float = 1.0
    is_active: bool = True


@dataclass
class ActiveContextEvaluation:
    """Evaluation result of a TrendContext for a specific reference date."""
    context: TrendContext
    reference_date: date
    phase: ContextPhase
    weight: float
    days_to_peak: int
    days_from_end: int
    surge_start_date: date
    peak_start_date: date
    event_start_date: date
    event_end_date: date
    fade_end_date: date

    @property
    def is_currently_active(self) -> bool:
        return self.phase in (ContextPhase.SURGE, ContextPhase.PEAK, ContextPhase.FADE) and self.weight > 0.0


@dataclass
class MatchedProduct:
    """Product matched to a trend context or theme with relevance scoring."""
    product_id: int
    product_name: str
    category_id: int
    category_name: str
    price: float
    relevance_score: float
    category_score: float
    keyword_score: float
    spec_score: float
    matched_keywords: List[str]
    matched_specs: Dict[str, str]
    badge_text: str
    context_id: Optional[str] = None
    theme_key: Optional[str] = None


@dataclass
class AggregatedMatchedProduct:
    """Product matched across one or more trend contexts with deduplication and combined scoring."""
    product_id: int
    product_name: str
    category_id: int
    category_name: str
    price: float
    primary_relevance_score: float
    composite_boost_score: float
    matched_contexts: List[str]
    matched_themes: List[str]
    badges: List[str]
    all_matched_keywords: List[str]
    all_matched_specs: Dict[str, str]
    primary_badge: str


# ============================================================================
# Catalog Definitions: Pre-Configured Themes & Context Calendar
# ============================================================================

DEFAULT_TREND_THEMES: Dict[str, TrendTheme] = {
    "winter": TrendTheme(
        theme_key="winter",
        display_name="Winter Warmth & Essentials",
        description="Warm clothing, thermal layers, room heaters, cozy home textiles, and cold-weather skincare.",
        target_categories=["fashion", "home-living", "electronics"],
        target_keywords=[
            "wool", "woolen", "sweater", "jacket", "trench coat", "hoodie", "thermal",
            "fleece", "heater", "quilt", "blanket", "cardigan", "beanie", "gloves",
            "boots", "moisturizer", "cold cream", "lip balm", "cozy", "puffer"
        ],
        spec_affinities={
            "material": ["wool", "cashmere", "fleece", "flannel", "leather", "down"],
            "type": ["jacket", "coat", "sweater", "heater", "quilt", "blanket"],
        },
        search_intents=[
            "warm winter jacket", "room heater", "winter wool sweater",
            "thermal innerwear", "fleece blanket"
        ],
        priority_weight=1.0,
    ),
    "christmas": TrendTheme(
        theme_key="christmas",
        display_name="Christmas & Holiday Cheer",
        description="Festive decorations, holiday gifting, party outfits, warm candles, and winter holiday cheer.",
        target_categories=["home-living", "art-collectibles", "kitchen-dining", "fashion", "books-stationery"],
        target_keywords=[
            "christmas", "xmas", "holiday", "gift", "gifting", "decor", "candle",
            "ornament", "baking", "cookie", "lighting", "fairy lights", "partywear",
            "wreath", "stationery set", "fountain pen", "chocolates", "festive"
        ],
        spec_affinities={
            "occasion": ["christmas", "holiday", "party", "gifting"],
            "finish": ["brass", "glass", "ceramic", "gold", "silver"],
        },
        search_intents=[
            "christmas gifts", "holiday home decor", "party wear dress",
            "scented candles", "fountain pen gift set"
        ],
        priority_weight=1.0,
    ),
    "new_year": TrendTheme(
        theme_key="new_year",
        display_name="New Year Celebrations & Fresh Starts",
        description="Party wear, high-end audio, planners, journals, fitness accessories, and lifestyle upgrades.",
        target_categories=["fashion", "books-stationery", "electronics", "high-end-audio"],
        target_keywords=[
            "party", "blazer", "dress", "planner", "journal", "notebook", "calendar",
            "fitness", "audio", "headphones", "speaker", "soundbar", "watch",
            "chronometer", "lifestyle", "gadget", "smart watch"
        ],
        spec_affinities={
            "type": ["planner", "journal", "headphones", "speaker", "blazer", "chronometer"],
        },
        search_intents=[
            "new year party wear", "2025 planner journal", "bluetooth party speaker",
            "wireless anc headphones", "leather watch"
        ],
        priority_weight=1.0,
    ),
    "summer": TrendTheme(
        theme_key="summer",
        display_name="Summer Coolers & Lightweight Living",
        description="Light cotton apparel, linen, desk fans, coolers, sunglasses, suncare, and hydration essentials.",
        target_categories=["fashion", "home-living", "electronics"],
        target_keywords=[
            "cotton", "linen", "t-shirt", "tee", "fan", "cooler", "air cooler",
            "sunglasses", "sunscreen", "hydration", "shorts", "sandals", "breathable",
            "lightweight", "summer", "sun protection", "ice"
        ],
        spec_affinities={
            "material": ["cotton", "linen", "khadi", "bamboo"],
            "sleeve": ["half sleeve", "sleeveless", "short sleeve"],
        },
        search_intents=[
            "pure cotton shirt", "breathable linen trousers", "portable desk fan",
            "uv sunglasses", "lightweight sandals"
        ],
        priority_weight=1.0,
    ),
    "monsoon": TrendTheme(
        theme_key="monsoon",
        display_name="Monsoon Gear & Rain Essentials",
        description="Waterproof trench coats, umbrellas, quick-dry clothing, water-resistant accessories, and dehumidifiers.",
        target_categories=["fashion", "home-living", "electronics"],
        target_keywords=[
            "waterproof", "water-resistant", "raincoat", "umbrella", "trench coat",
            "boots", "rain boots", "dehumidifier", "quick-dry", "monsoon",
            "weatherproof", "anti-slip"
        ],
        spec_affinities={
            "feature": ["waterproof", "water resistant", "quick dry", "weatherproof"],
            "type": ["trench coat", "boots", "umbrella", "jacket"],
        },
        search_intents=[
            "waterproof trench coat", "rain jacket", "water resistant boots",
            "monsoon essentials", "durable umbrella"
        ],
        priority_weight=1.0,
    ),
    "diwali": TrendTheme(
        theme_key="diwali",
        display_name="Diwali Festive Grandeur",
        description="Ethnic festive attire, decorative lamps, brass accents, diyas, sweets, premium dinnerware, and gifts.",
        target_categories=["fashion", "home-living", "art-collectibles", "kitchen-dining", "artisan-crafts"],
        target_keywords=[
            "ethnic", "kurta", "saree", "diya", "lamp", "lantern", "brass", "candle",
            "decor", "sweets", "kintsugi", "ceramic", "terracotta", "gifting",
            "festive", "traditional", "handcrafted", "embroidery", "silk", "puja"
        ],
        spec_affinities={
            "material": ["brass", "silk", "ceramic", "terracotta", "kintsugi", "copper"],
            "occasion": ["festive", "diwali", "traditional", "ethnic", "party"],
        },
        search_intents=[
            "diwali lights and lamps", "designer ethnic kurta", "handcrafted brass decor",
            "festive dinnerware gift", "ceramic art pieces"
        ],
        priority_weight=1.2,
    ),
    "holi": TrendTheme(
        theme_key="holi",
        display_name="Holi Colors & Joyful Casuals",
        description="Crisp white cottons, joyful casuals, herbal skincare, hair nourishment, and vibrant festive essentials.",
        target_categories=["fashion", "home-living", "artisan-crafts"],
        target_keywords=[
            "white shirt", "white kurta", "white tee", "cotton", "casual",
            "skincare", "hair oil", "body oil", "aloe", "organic", "bright",
            "colorful", "festive", "holi", "easy wash"
        ],
        spec_affinities={
            "color": ["white", "off-white", "bright", "multi"],
            "material": ["cotton", "organic cotton"],
        },
        search_intents=[
            "white cotton kurta for holi", "organic skincare oil",
            "white casual t-shirt", "festive bright casuals"
        ],
        priority_weight=1.1,
    ),
    "rakhi": TrendTheme(
        theme_key="rakhi",
        display_name="Raksha Bandhan Gifting & Elegance",
        description="Traditional ethnic wear, artisan gifts, luxury stationery, handcrafted keepsakes, and tokens of love.",
        target_categories=["fashion", "art-collectibles", "books-stationery", "artisan-crafts"],
        target_keywords=[
            "rakhi", "gifting", "gift", "ethnic wear", "kurta", "handcrafted",
            "stationery set", "fountain pen", "pen set", "hamper", "watch",
            "keepsake", "accessories", "wallet", "leather wallet", "bracelet"
        ],
        spec_affinities={
            "type": ["stationery set", "pen set", "wallet", "watch", "kurta"],
            "occasion": ["gifting", "rakhi", "festive", "celebration"],
        },
        search_intents=[
            "rakhi gift hamper", "luxury fountain pen set", "designer ethnic kurta",
            "artisan handcrafted gifts", "leather wallet gift"
        ],
        priority_weight=1.1,
    ),
    "wedding_season": TrendTheme(
        theme_key="wedding_season",
        display_name="Wedding Celebrations & Luxury Ethnic",
        description="Grand ethnic wear, bespoke sherwanis, silk sarees, jewelry, handcrafted footwear, and heirloom gifting.",
        target_categories=["fashion", "art-collectibles", "artisan-crafts", "high-end-audio"],
        target_keywords=[
            "wedding", "ethnic luxury", "sherwani", "lehenga", "saree", "silk",
            "brocade", "tuxedo", "blazer", "formal shoes", "leather shoes",
            "jewelry", "gifting", "heirloom", "bespoke", "chronometer", "perfume"
        ],
        spec_affinities={
            "occasion": ["wedding", "reception", "formal", "party", "luxury"],
            "material": ["silk", "leather", "brocade", "velvet", "gold", "silver"],
        },
        search_intents=[
            "wedding guest ethnic wear", "formal leather dress shoes",
            "bespoke luxury blazer", "wedding gift sets", "handcrafted jewelry"
        ],
        priority_weight=1.15,
    ),
}


DEFAULT_CONTEXT_CALENDAR: List[TrendContext] = [
    # ---------------- Seasons ----------------
    # Winter Season: Nov 15 to Feb 15. Independent Peak Window: Dec 15 to Jan 15.
    TrendContext(
        context_id="winter",
        name="Winter Season",
        description="Colder weather drives surge in warm clothing, home heaters, quilts, and protective skincare.",
        context_type=ContextType.SEASON,
        theme_key="winter",
        schedule=ScheduleRule(
            start_month=11,
            start_day=15,
            end_month=2,
            end_day=15,
            peak_start_month=12,
            peak_start_day=15,
            peak_end_month=1,
            peak_end_day=15,
        ),
        advance_activation_days=14,  # Starts Nov 1
        peak_days_before=0,          # Uses explicit peak schedule
        fade_days_after=14,          # Fades until Mar 1
        is_active=True,
        priority_weight=1.0,
        badge_text="Winter Warmth",
        target_categories=["fashion", "home-living", "electronics"],
    ),
    # Summer Season: Mar 15 to Jun 15. Independent Peak Window: Apr 15 to May 31.
    TrendContext(
        context_id="summer",
        name="Summer Season",
        description="Warm sunshine demands breathable cottons, fans, air coolers, sunglasses, and hydration.",
        context_type=ContextType.SEASON,
        theme_key="summer",
        schedule=ScheduleRule(
            start_month=3,
            start_day=15,
            end_month=6,
            end_day=15,
            peak_start_month=4,
            peak_start_day=15,
            peak_end_month=5,
            peak_end_day=31,
        ),
        advance_activation_days=14,  # Starts Mar 1
        peak_days_before=0,          # Uses explicit peak schedule
        fade_days_after=14,          # Fades until Jun 29
        is_active=True,
        priority_weight=1.0,
        badge_text="Summer Essential",
        target_categories=["fashion", "home-living", "electronics"],
    ),
    # Monsoon Season: Jun 15 to Sep 15. Independent Peak Window: Jul 1 to Aug 15.
    TrendContext(
        context_id="monsoon",
        name="Monsoon Season",
        description="Rainy days call for waterproof gear, trench coats, umbrellas, and moisture protection.",
        context_type=ContextType.SEASON,
        theme_key="monsoon",
        schedule=ScheduleRule(
            start_month=6,
            start_day=15,
            end_month=9,
            end_day=15,
            peak_start_month=7,
            peak_start_day=1,
            peak_end_month=8,
            peak_end_day=15,
        ),
        advance_activation_days=10,  # Starts Jun 5
        peak_days_before=0,          # Uses explicit peak schedule
        fade_days_after=10,          # Fades until Sep 25
        is_active=True,
        priority_weight=1.0,
        badge_text="Monsoon Ready",
        target_categories=["fashion", "home-living", "electronics"],
    ),

    # ---------------- Indian Festivals (Verified 2024 - 2030) ----------------
    TrendContext(
        context_id="diwali",
        name="Diwali Festival of Lights",
        description="India's largest shopping surge for ethnic wear, lights, home decor, dinnerware, and gifts.",
        context_type=ContextType.FESTIVAL,
        theme_key="diwali",
        schedule=ScheduleRule(
            annual_dates={
                2024: ((10, 31), (11, 1)),
                2025: ((10, 20), (10, 21)),
                2026: ((11, 8), (11, 9)),
                2027: ((10, 29), (10, 30)),
                2028: ((10, 17), (10, 18)),
                2029: ((11, 5), (11, 6)),
                2030: ((10, 26), (10, 27)),
            }
        ),
        advance_activation_days=24,  # Surges 24 days before Diwali
        peak_days_before=5,          # Peak is 5 days leading up to and during festival
        fade_days_after=3,           # Fades 3 days after
        is_active=True,
        priority_weight=1.25,
        badge_text="Diwali Festive",
        target_categories=["fashion", "home-living", "art-collectibles", "kitchen-dining", "artisan-crafts"],
    ),
    TrendContext(
        context_id="holi",
        name="Holi Festival of Colors",
        description="Celebration of colors, white ethnic casuals, organic skincare, and joyful gatherings.",
        context_type=ContextType.FESTIVAL,
        theme_key="holi",
        schedule=ScheduleRule(
            annual_dates={
                2024: ((3, 25), (3, 25)),
                2025: ((3, 14), (3, 14)),
                2026: ((3, 4), (3, 4)),
                2027: ((3, 22), (3, 22)),
                2028: ((3, 11), (3, 11)),
                2029: ((3, 1), (3, 1)),
                2030: ((3, 20), (3, 20)),
            }
        ),
        advance_activation_days=14,  # Surges 14 days before
        peak_days_before=4,          # Peak 4 days before
        fade_days_after=2,           # Fades 2 days after
        is_active=True,
        priority_weight=1.1,
        badge_text="Holi Special",
        target_categories=["fashion", "home-living", "artisan-crafts"],
    ),
    TrendContext(
        context_id="raksha_bandhan",
        name="Raksha Bandhan",
        description="Sibling bond celebration bringing elevated gifting, ethnic outfits, watches, and pens.",
        context_type=ContextType.FESTIVAL,
        theme_key="rakhi",
        schedule=ScheduleRule(
            annual_dates={
                2024: ((8, 19), (8, 19)),
                2025: ((8, 9), (8, 9)),
                2026: ((8, 28), (8, 28)),
                2027: ((8, 17), (8, 17)),
                2028: ((8, 5), (8, 5)),
                2029: ((8, 23), (8, 23)),
                2030: ((8, 13), (8, 13)),
            }
        ),
        advance_activation_days=18,  # Surges 18 days before
        peak_days_before=5,          # Peak 5 days before
        fade_days_after=2,           # Fades 2 days after
        is_active=True,
        priority_weight=1.15,
        badge_text="Rakhi Gift",
        target_categories=["fashion", "art-collectibles", "books-stationery", "artisan-crafts"],
    ),

    # ---------------- Occasions & Holidays ----------------
    TrendContext(
        context_id="christmas",
        name="Christmas & Holiday Season",
        description="Global holiday shopping for home decorations, partywear, gifting, and cozy treats.",
        context_type=ContextType.OCCASION,
        theme_key="christmas",
        schedule=ScheduleRule(start_month=12, start_day=25, end_month=12, end_day=25),
        advance_activation_days=24,  # Surges Dec 1 onwards
        peak_days_before=7,          # Dec 18 to Dec 25
        fade_days_after=3,           # Fades Dec 28
        is_active=True,
        priority_weight=1.2,
        badge_text="Holiday Special",
        target_categories=["home-living", "art-collectibles", "kitchen-dining", "fashion", "books-stationery"],
    ),
    TrendContext(
        context_id="new_year",
        name="New Year Celebrations",
        description="Party wear, party audio, resolutions, journals, planners, and lifestyle fresh starts.",
        context_type=ContextType.OCCASION,
        theme_key="new_year",
        schedule=ScheduleRule(start_month=1, start_day=1, end_month=1, end_day=1),
        advance_activation_days=14,  # Surges Dec 18 onwards
        peak_days_before=4,          # Dec 28 to Jan 1
        fade_days_after=4,           # Jan 5
        is_active=True,
        priority_weight=1.15,
        badge_text="New Year Pick",
        target_categories=["fashion", "books-stationery", "electronics", "high-end-audio"],
    ),
    TrendContext(
        context_id="valentine",
        name="Valentine's Day",
        description="Romance and appreciation gifting, jewelry, fragrances, chocolates, and bespoke stationery.",
        context_type=ContextType.OCCASION,
        theme_key="christmas",  # Shares premium gifting theme affinities
        schedule=ScheduleRule(start_month=2, start_day=14, end_month=2, end_day=14),
        advance_activation_days=14,  # Feb 1 onwards
        peak_days_before=4,          # Feb 10 to Feb 14
        fade_days_after=2,           # Feb 16
        is_active=True,
        priority_weight=1.1,
        badge_text="Valentine's Gift",
        target_categories=["fashion", "art-collectibles", "books-stationery"],
    ),
    TrendContext(
        context_id="wedding_season_winter",
        name="Winter Wedding Season",
        description="Peak Indian winter marriage season for luxury ethnic wear, sherwanis, silk, jewelry, and gifts.",
        context_type=ContextType.OCCASION,
        theme_key="wedding_season",
        schedule=ScheduleRule(start_month=11, start_day=15, end_month=2, end_day=28),
        advance_activation_days=14,  # Nov 1 onwards
        peak_days_before=0,          # Sustained across Dec - Jan
        fade_days_after=7,           # Mar 7
        is_active=True,
        priority_weight=1.1,
        badge_text="Wedding Collection",
        target_categories=["fashion", "art-collectibles", "artisan-crafts", "high-end-audio"],
    ),
]


# ============================================================================
# Engine Service Class
# ============================================================================

class TrendIntelligenceService:
    """Core intelligence engine for Context Calendar & Trend Themes."""

    def __init__(
        self,
        contexts: Optional[Sequence[TrendContext]] = None,
        themes: Optional[Dict[str, TrendTheme]] = None,
    ):
        self._contexts: List[TrendContext] = list(contexts) if contexts is not None else list(DEFAULT_CONTEXT_CALENDAR)
        self._themes: Dict[str, TrendTheme] = dict(themes) if themes is not None else dict(DEFAULT_TREND_THEMES)

    # ------------------------------------------------------------------------
    # Catalog Management
    # ------------------------------------------------------------------------

    def get_all_contexts(self) -> List[TrendContext]:
        """Return all registered trend contexts."""
        return list(self._contexts)

    def get_context(self, context_id: str) -> Optional[TrendContext]:
        """Lookup a context by context_id."""
        for ctx in self._contexts:
            if ctx.context_id == context_id:
                return ctx
        return None

    def get_all_themes(self) -> Dict[str, TrendTheme]:
        """Return all registered trend themes."""
        return dict(self._themes)

    def get_theme(self, theme_key: str) -> Optional[TrendTheme]:
        """Lookup a theme by theme_key."""
        return self._themes.get(theme_key)

    def register_context(self, context: TrendContext) -> None:
        """Register or overwrite a trend context."""
        for i, existing in enumerate(self._contexts):
            if existing.context_id == context.context_id:
                self._contexts[i] = context
                return
        self._contexts.append(context)

    def register_theme(self, theme: TrendTheme) -> None:
        """Register or overwrite a trend theme."""
        self._themes[theme.theme_key] = theme

    # ------------------------------------------------------------------------
    # Context Evaluation & Phase Calculation
    # ------------------------------------------------------------------------

    def evaluate_context(
        self,
        context: TrendContext,
        reference_date: Optional[Union[date, datetime]] = None,
    ) -> ActiveContextEvaluation:
        """Compute the lifecycle phase, temporal boundaries, and active weight of a context.

        Evaluation Logic:
        - If not is_active: INACTIVE, weight = 0.0.
        - Resolves event (start_date, end_date) for reference_date.
        - If dates are None (e.g. unconfigured lunisolar festival year): INACTIVE, weight = 0.0.
        - Resolves independent peak window (peak_start, peak_end) or falls back to peak_days_before.
        - surge_start = start_date - advance_activation_days
        - fade_end = end_date + fade_days_after
        - Computes phase:
          - UPCOMING: ref_date < surge_start
          - SURGE: surge_start <= ref_date < peak_start
          - PEAK: peak_start <= ref_date <= peak_end
          - FADE: peak_end < ref_date <= fade_end
          - INACTIVE: ref_date > fade_end
        - Computes smooth weight in [0.0, 1.0].
        """
        if reference_date is None:
            ref_date = datetime.now(timezone.utc).date()
        elif isinstance(reference_date, datetime):
            ref_date = reference_date.date()
        else:
            ref_date = reference_date

        # Default inactive response if toggled off
        if not context.is_active:
            s_date, e_date = context.schedule.resolve_dates(ref_date.year, ref_date)
            fallback_date = s_date or ref_date
            return ActiveContextEvaluation(
                context=context,
                reference_date=ref_date,
                phase=ContextPhase.INACTIVE,
                weight=0.0,
                days_to_peak=999,
                days_from_end=999,
                surge_start_date=fallback_date,
                peak_start_date=fallback_date,
                event_start_date=fallback_date,
                event_end_date=e_date or fallback_date,
                fade_end_date=e_date or fallback_date,
            )

        # Resolve dates for the target year
        s_date, e_date = context.schedule.resolve_dates(ref_date.year, ref_date)

        # If festival dates are not configured for this year, return explicit INACTIVE
        if s_date is None or e_date is None:
            return ActiveContextEvaluation(
                context=context,
                reference_date=ref_date,
                phase=ContextPhase.INACTIVE,
                weight=0.0,
                days_to_peak=999,
                days_from_end=999,
                surge_start_date=ref_date,
                peak_start_date=ref_date,
                event_start_date=ref_date,
                event_end_date=ref_date,
                fade_end_date=ref_date,
            )

        # Calculate phase boundaries with independent peak resolution
        p_start, p_end = context.schedule.resolve_peak_dates(s_date, e_date)
        if p_start is not None and p_end is not None:
            peak_start, peak_end = p_start, p_end
        else:
            if context.peak_days_before > 0:
                peak_start = s_date - timedelta(days=context.peak_days_before)
            else:
                peak_start = s_date
            peak_end = e_date

        surge_start = s_date - timedelta(days=max(0, context.advance_activation_days))
        fade_end = e_date + timedelta(days=max(0, context.fade_days_after))

        # Handle wrap-around check if ref_date is far in past/future
        # E.g. for annual events, if ref_date passed fade_end by a lot, check next year's surge
        if ref_date > fade_end:
            next_s, next_e = context.schedule.resolve_dates(ref_date.year + 1, ref_date)
            if next_s is not None and next_e is not None:
                next_surge = next_s - timedelta(days=max(0, context.advance_activation_days))
                if next_surge <= ref_date:
                    s_date, e_date = next_s, next_e
                    surge_start = next_surge
                    p_start, p_end = context.schedule.resolve_peak_dates(s_date, e_date)
                    if p_start is not None and p_end is not None:
                        peak_start, peak_end = p_start, p_end
                    else:
                        peak_start = (
                            s_date - timedelta(days=context.peak_days_before)
                            if context.peak_days_before > 0
                            else s_date
                        )
                        peak_end = e_date
                    fade_end = e_date + timedelta(days=max(0, context.fade_days_after))

        # Determine phase and weight
        days_to_peak = (peak_start - ref_date).days
        days_from_end = (ref_date - e_date).days

        if ref_date < surge_start:
            phase = ContextPhase.UPCOMING
            weight = 0.0
        elif surge_start <= ref_date < peak_start:
            phase = ContextPhase.SURGE
            total_surge_days = max(1, (peak_start - surge_start).days)
            elapsed_surge_days = (ref_date - surge_start).days
            # Linear ramp from 0.15 to 0.95 during surge window
            progress = max(0.0, min(1.0, elapsed_surge_days / total_surge_days))
            weight = round(0.15 + (0.80 * progress), 4)
        elif peak_start <= ref_date <= peak_end:
            phase = ContextPhase.PEAK
            weight = 1.0
        elif peak_end < ref_date <= fade_end:
            phase = ContextPhase.FADE
            total_fade_days = max(1, (fade_end - peak_end).days)
            elapsed_fade_days = (ref_date - peak_end).days
            # Linear decay from 0.85 down to 0.10 during fade window
            decay_progress = max(0.0, min(1.0, elapsed_fade_days / total_fade_days))
            weight = round(max(0.0, 0.85 * (1.0 - decay_progress)), 4)
        else:
            phase = ContextPhase.INACTIVE
            weight = 0.0

        return ActiveContextEvaluation(
            context=context,
            reference_date=ref_date,
            phase=phase,
            weight=weight,
            days_to_peak=days_to_peak,
            days_from_end=days_from_end,
            surge_start_date=surge_start,
            peak_start_date=peak_start,
            event_start_date=s_date,
            event_end_date=e_date,
            fade_end_date=fade_end,
        )

    def get_active_trend_contexts(
        self,
        reference_date: Optional[Union[date, datetime]] = None,
        min_weight: float = 0.1,
    ) -> List[ActiveContextEvaluation]:
        """Find all contexts currently in SURGE, PEAK, or FADE with weight >= min_weight.

        Returns evaluations sorted by (weight * priority_weight) descending.
        """
        active_evals: List[ActiveContextEvaluation] = []
        for ctx in self._contexts:
            if not ctx.is_active:
                continue
            ev = self.evaluate_context(ctx, reference_date=reference_date)
            if ev.is_currently_active and ev.weight >= min_weight:
                active_evals.append(ev)

        # Sort by composite strength descending
        active_evals.sort(
            key=lambda ev: (ev.weight * ev.context.priority_weight),
            reverse=True,
        )
        return active_evals

    # ------------------------------------------------------------------------
    # Product Matching Foundation
    # ------------------------------------------------------------------------

    def match_product_against_theme(
        self,
        product: Product,
        theme: TrendTheme,
        category_name: Optional[str] = None,
    ) -> Optional[Tuple[float, float, float, float, List[str], Dict[str, str]]]:
        """Calculate the thematic relevance score of a single product.

        Returns:
            (relevance_score, category_score, keyword_score, spec_score, matched_keywords, matched_specs)
            or None if no match.
        """
        cat_name = (category_name or (product.category.name if product.category else "") or "").strip().lower()
        cat_slug = (product.category.slug if product.category else "").strip().lower()

        # 1. Category Score (0.0 to 1.0)
        category_score = 0.0
        target_cats_lower = [c.lower() for c in theme.target_categories]
        for t_cat in target_cats_lower:
            if t_cat in cat_name or t_cat in cat_slug:
                category_score = 1.0
                break
            # Partial soft category match
            if any(part in cat_name for part in t_cat.split("-")):
                category_score = max(category_score, 0.5)

        # 2. Keyword Matching across Name, Description, and Specs
        name_lower = (product.name or "").lower()
        desc_lower = (product.description or "").lower()
        specs = product.specifications if isinstance(product.specifications, dict) else {}

        # Prepare specs text
        spec_text_parts: List[str] = []
        for k, v in specs.items():
            spec_text_parts.append(f"{str(k).lower()}: {str(v).lower()}")
        specs_lower = " | ".join(spec_text_parts)

        matched_keywords: List[str] = []
        name_hits = 0
        desc_hits = 0
        spec_hits = 0

        for kw in theme.target_keywords:
            pattern = r"\b" + re.escape(kw.lower()) + r"\b"
            in_name = bool(re.search(pattern, name_lower))
            in_desc = bool(re.search(pattern, desc_lower))
            in_specs = bool(re.search(pattern, specs_lower))

            if in_name or in_desc or in_specs:
                matched_keywords.append(kw)
                if in_name:
                    name_hits += 1
                if in_desc:
                    desc_hits += 1
                if in_specs:
                    spec_hits += 1

        # Keyword score bounded in [0.0, 1.0]
        raw_kw_score = (name_hits * 0.40) + (desc_hits * 0.15) + (spec_hits * 0.20)
        keyword_score = round(min(1.0, raw_kw_score), 4)

        # 3. Spec Affinity Matching
        matched_specs: Dict[str, str] = {}
        spec_hits_count = 0
        total_spec_keys = len(theme.spec_affinities)

        if total_spec_keys > 0 and specs:
            for spec_key, target_vals in theme.spec_affinities.items():
                for actual_k, actual_v in specs.items():
                    if spec_key.lower() in str(actual_k).lower():
                        actual_val_str = str(actual_v).lower()
                        for target_val in target_vals:
                            if target_val.lower() in actual_val_str:
                                matched_specs[str(actual_k)] = str(actual_v)
                                spec_hits_count += 1
                                break
            spec_score = round(min(1.0, spec_hits_count / max(1, total_spec_keys)), 4)
        else:
            spec_score = 0.0

        # Composite Relevance Score Formula:
        # Category affinity provides strong prior, keywords establish semantic match, specs reinforce
        relevance_score = (
            (0.35 * category_score)
            + (0.45 * keyword_score)
            + (0.20 * spec_score)
        )
        relevance_score = round(min(1.0, max(0.0, relevance_score)), 4)

        if relevance_score <= 0.0:
            return None

        return (
            relevance_score,
            category_score,
            keyword_score,
            spec_score,
            matched_keywords,
            matched_specs,
        )

    def match_products_for_context(
        self,
        db: Session,
        context_or_theme: Union[TrendContext, TrendTheme, str],
        limit: int = 20,
        min_relevance: float = 0.20,
    ) -> List[MatchedProduct]:
        """Find genuine marketplace products matching a trend context or theme.

        Guarantees:
        - Applies strict public product visibility filters (active seller, approved moderation, in stock).
        - Uses real catalog data only; never mocks or mutates catalog products.
        - Returns ranked products with transparent match explanations.
        """
        # Resolve theme and context
        if isinstance(context_or_theme, TrendContext):
            context = context_or_theme
            theme = self.get_theme(context.theme_key)
            if not theme:
                logger.warning("Theme '%s' not found for context '%s'", context.theme_key, context.context_id)
                return []
            badge_text = context.badge_text
            context_id = context.context_id
            theme_key = theme.theme_key
        elif isinstance(context_or_theme, TrendTheme):
            theme = context_or_theme
            context = None
            badge_text = theme.display_name
            context_id = None
            theme_key = theme.theme_key
        else:
            # Passed string id: check context first, then theme
            context = self.get_context(str(context_or_theme))
            if context:
                theme = self.get_theme(context.theme_key)
                badge_text = context.badge_text
                context_id = context.context_id
                theme_key = theme.theme_key if theme else str(context_or_theme)
            else:
                theme = self.get_theme(str(context_or_theme))
                context_id = None
                theme_key = theme.theme_key if theme else str(context_or_theme)
                badge_text = theme.display_name if theme else "Trending"

        if not theme:
            logger.warning("Could not resolve theme for '%s'", context_or_theme)
            return []

        # 1. Base query with strict visibility
        visibility_filters = public_product_filters(require_available_stock=True)

        # 2. Optimization: Filter by candidate categories or query broadly if multi-category
        query = (
            db.query(Product)
            .options(
                joinedload(Product.category),
                joinedload(Product.variants),
            )
            .filter(*visibility_filters)
        )

        # If theme specifies target categories, prioritize querying them
        target_cats = theme.target_categories
        if target_cats:
            cat_filters = []
            for tc in target_cats:
                cat_filters.append(func.lower(Category.name).contains(tc.lower()))
                cat_filters.append(func.lower(Category.slug).contains(tc.lower()))
            # Products in target categories or products with keyword in name
            name_kw_filters = [
                func.lower(Product.name).contains(kw.lower())
                for kw in theme.target_keywords[:8]
            ]
            query = query.join(Product.category).filter(
                or_(
                    *cat_filters,
                    *name_kw_filters,
                )
            )

        candidates = query.limit(300).all()

        # 3. Score candidates
        matched_results: List[MatchedProduct] = []
        for product in candidates:
            match_res = self.match_product_against_theme(product, theme)
            if not match_res:
                continue

            (
                rel_score,
                cat_score,
                kw_score,
                sp_score,
                m_keywords,
                m_specs,
            ) = match_res

            if rel_score < min_relevance:
                continue

            # Calculate effective price
            try:
                price_val = float(product.price)
            except (TypeError, ValueError):
                price_val = 0.0

            matched_results.append(
                MatchedProduct(
                    product_id=product.id,
                    product_name=product.name,
                    category_id=product.category_id,
                    category_name=product.category.name if product.category else "",
                    price=price_val,
                    relevance_score=rel_score,
                    category_score=cat_score,
                    keyword_score=kw_score,
                    spec_score=sp_score,
                    matched_keywords=m_keywords,
                    matched_specs=m_specs,
                    badge_text=badge_text,
                    context_id=context_id,
                    theme_key=theme_key,
                )
            )

        # Sort by relevance score descending
        matched_results.sort(key=lambda m: m.relevance_score, reverse=True)
        return matched_results[:limit]

    # ------------------------------------------------------------------------
    # Cross-Context Product Deduplication & Aggregation
    # ------------------------------------------------------------------------

    def aggregate_matched_products(
        self,
        context_matches: Dict[str, List[MatchedProduct]],
        context_weights: Optional[Dict[str, float]] = None,
        limit: Optional[int] = None,
    ) -> List[AggregatedMatchedProduct]:
        """Aggregate product matches from multiple contexts with cross-context deduplication.

        Guarantees:
        - Each product appears exactly once in the aggregated result.
        - Preserves all associated context IDs, theme keys, badges, and matched keywords.
        - Calculates composite contextual relevance weighting across matching contexts.
        - Returns ranked products sorted by composite boost score descending.
        """
        if not context_matches:
            return []

        weights = context_weights or {}
        merged: Dict[int, Dict[str, Any]] = {}

        for ctx_id, products in context_matches.items():
            ctx_weight = max(0.1, float(weights.get(ctx_id, 1.0)))

            for p in products:
                pid = p.product_id
                weighted_score = round(p.relevance_score * ctx_weight, 4)

                if pid not in merged:
                    merged[pid] = {
                        "product_id": pid,
                        "product_name": p.product_name,
                        "category_id": p.category_id,
                        "category_name": p.category_name,
                        "price": p.price,
                        "primary_relevance_score": p.relevance_score,
                        "composite_boost_score": weighted_score,
                        "matched_contexts": [ctx_id],
                        "matched_themes": [p.theme_key] if p.theme_key else [],
                        "badges": [p.badge_text] if p.badge_text else [],
                        "keywords": list(p.matched_keywords),
                        "specs": dict(p.matched_specs),
                        "primary_badge": p.badge_text,
                        "top_score": weighted_score,
                    }
                else:
                    item = merged[pid]
                    # Update primary relevance if this context had higher individual match
                    if p.relevance_score > item["primary_relevance_score"]:
                        item["primary_relevance_score"] = p.relevance_score

                    # Accumulate composite boost: max + fractional contribution from other contexts
                    if weighted_score > item["top_score"]:
                        item["composite_boost_score"] += (weighted_score - item["top_score"]) + (item["top_score"] * 0.15)
                        item["top_score"] = weighted_score
                        item["primary_badge"] = p.badge_text
                    else:
                        item["composite_boost_score"] += (weighted_score * 0.15)

                    item["composite_boost_score"] = round(min(1.5, item["composite_boost_score"]), 4)

                    if ctx_id not in item["matched_contexts"]:
                        item["matched_contexts"].append(ctx_id)
                    if p.theme_key and p.theme_key not in item["matched_themes"]:
                        item["matched_themes"].append(p.theme_key)
                    if p.badge_text and p.badge_text not in item["badges"]:
                        item["badges"].append(p.badge_text)

                    # Deduplicated union of keywords
                    for kw in p.matched_keywords:
                        if kw not in item["keywords"]:
                            item["keywords"].append(kw)

                    # Union of specs
                    item["specs"].update(p.matched_specs)

        # Convert to dataclass instances
        results = [
            AggregatedMatchedProduct(
                product_id=v["product_id"],
                product_name=v["product_name"],
                category_id=v["category_id"],
                category_name=v["category_name"],
                price=v["price"],
                primary_relevance_score=v["primary_relevance_score"],
                composite_boost_score=v["composite_boost_score"],
                matched_contexts=v["matched_contexts"],
                matched_themes=v["matched_themes"],
                badges=v["badges"],
                all_matched_keywords=v["keywords"],
                all_matched_specs=v["specs"],
                primary_badge=v["primary_badge"],
            )
            for v in merged.values()
        ]

        # Sort by composite boost score descending
        results.sort(key=lambda r: (r.composite_boost_score, r.primary_relevance_score), reverse=True)

        if limit is not None and limit > 0:
            return results[:limit]
        return results

    def get_aggregated_active_context_products(
        self,
        db: Session,
        reference_date: Optional[Union[date, datetime]] = None,
        limit_per_context: int = 20,
        overall_limit: int = 30,
        min_relevance: float = 0.20,
    ) -> List[AggregatedMatchedProduct]:
        """Query and aggregate products across all currently active contexts for a given date."""
        active_evals = self.get_active_trend_contexts(reference_date=reference_date)
        if not active_evals:
            return []

        context_matches: Dict[str, List[MatchedProduct]] = {}
        context_weights: Dict[str, float] = {}

        for ev in active_evals:
            ctx_id = ev.context.context_id
            context_weights[ctx_id] = ev.weight * ev.context.priority_weight
            matches = self.match_products_for_context(
                db=db,
                context_or_theme=ev.context,
                limit=limit_per_context,
                min_relevance=min_relevance,
            )
            if matches:
                context_matches[ctx_id] = matches

        return self.aggregate_matched_products(
            context_matches=context_matches,
            context_weights=context_weights,
            limit=overall_limit,
        )


# Global singleton service instance
trend_intelligence_service = TrendIntelligenceService()

__all__ = [
    "ContextType",
    "ContextPhase",
    "ScheduleRule",
    "TrendContext",
    "TrendTheme",
    "ActiveContextEvaluation",
    "MatchedProduct",
    "AggregatedMatchedProduct",
    "DEFAULT_TREND_THEMES",
    "DEFAULT_CONTEXT_CALENDAR",
    "TrendIntelligenceService",
    "trend_intelligence_service",
]
