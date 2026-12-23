"""MarketHub External Market Trend Intelligence Service (Phase 3).

Integrates official, free external market trend information using the public
Google Trends RSS Daily Search Trends feed (geo=IN).
Requires NO paid APIs, NO unofficial web scraping, and operates with
strict timeout guards and graceful offline fallback.
"""

from __future__ import annotations

import logging
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from defusedxml import ElementTree as ET

logger = logging.getLogger(__name__)

GOOGLE_TRENDS_RSS_URL = "https://trends.google.com/trending/rss?geo=IN"
DEFAULT_FETCH_TIMEOUT_SECONDS = 5.0

# Curated fallback market categories and topics for offline/sandbox operation
OFFLINE_MARKET_TREND_BASELINE = [
    {"keyword": "cotton kurta", "approx_traffic": 50000, "category": "Fashion"},
    {"keyword": "wireless earbuds", "approx_traffic": 40000, "category": "Electronics"},
    {"keyword": "smart watch", "approx_traffic": 35000, "category": "Electronics"},
    {"keyword": "festive saree", "approx_traffic": 30000, "category": "Ethnic Wear"},
    {"keyword": "running shoes", "approx_traffic": 25000, "category": "Footwear"},
    {"keyword": "leather wallet", "approx_traffic": 20000, "category": "Accessories"},
    {"keyword": "handcrafted jewelry", "approx_traffic": 15000, "category": "Jewelry"},
    {"keyword": "organic skincare", "approx_traffic": 12000, "category": "Beauty"},
]


@dataclass
class ExternalTrendTopic:
    """Standardized representation of an external market trend signal."""
    keyword: str
    approx_traffic: int
    source: str
    retrieval_time: datetime
    normalized_score: float  # 0.0 to 1.0 relative strength
    confidence: float        # 0.0 to 1.0 source confidence
    category_hint: Optional[str] = None


class ExternalTrendService:
    """Service retrieving and normalizing free external market trend intelligence."""

    def __init__(self, feed_url: str = GOOGLE_TRENDS_RSS_URL, timeout: float = DEFAULT_FETCH_TIMEOUT_SECONDS):
        self.feed_url = feed_url
        self.timeout = timeout
        self._cached_topics: List[ExternalTrendTopic] = []
        self._last_fetch_time: Optional[datetime] = None
        self._last_fetch_status: str = "INITIALIZED"

    def fetch_market_trends(
        self,
        force_refresh: bool = False,
    ) -> List[ExternalTrendTopic]:
        """Fetch external trends from Google Trends RSS with cached and offline fallback.
        
        Guarantees:
        - Strict network timeout (5 seconds).
        - Free, official public RSS feed (no scraping or credentials).
        - Deterministic fallback on connection failures, timeouts, or sandbox network restrictions.
        """
        now = datetime.now(timezone.utc)

        # Reuse cache if retrieved within last 30 minutes unless forced
        if not force_refresh and self._cached_topics and self._last_fetch_time:
            age = (now - self._last_fetch_time).total_seconds()
            if age < 1800:
                return self._cached_topics

        try:
            if urlparse(self.feed_url).scheme not in ("http", "https"):
                raise ValueError("Unsupported URL scheme for external trend feed")
            req = urllib.request.Request(
                self.feed_url,
                headers={
                    "User-Agent": "MarketHub-TrendEngine/3.0 (Ecommerce Analytics; contact@markethub.internal)"
                },
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                if resp.status == 200:
                    xml_content = resp.read()
                    parsed = self._parse_rss_feed(xml_content, now)
                    if parsed:
                        self._cached_topics = parsed
                        self._last_fetch_time = now
                        self._last_fetch_status = "SUCCESS_GOOGLE_TRENDS_RSS"
                        logger.info("Successfully fetched %d external trends from Google Trends RSS.", len(parsed))
                        return parsed
        except Exception as exc:
            logger.warning(
                "External Google Trends RSS unavailable or timed out (%s). Falling back to offline baseline.",
                exc,
            )
            self._last_fetch_status = f"OFFLINE_FALLBACK ({type(exc).__name__})"

        # Deterministic offline fallback
        fallback_topics = self._generate_offline_baseline(now)
        self._cached_topics = fallback_topics
        self._last_fetch_time = now
        return fallback_topics

    def _parse_rss_feed(self, xml_bytes: bytes, retrieval_time: datetime) -> List[ExternalTrendTopic]:
        """Parse standard Google Trends RSS XML into normalized topic items."""
        topics: List[ExternalTrendTopic] = []
        try:
            root = ET.fromstring(xml_bytes)
            # Find all <item> tags
            items = root.findall(".//item")
            max_traffic = 1

            raw_items = []
            for item in items:
                title_elem = item.find("title")
                if title_elem is None or not title_elem.text:
                    continue

                clean_title = title_elem.text.strip().lower()

                # Google Trends RSS uses <ht:approx_traffic> namespace
                traffic_val = 10000  # Default base traffic
                for child in item:
                    if "approx_traffic" in child.tag and child.text:
                        raw_traffic = re.sub(r"[^\d]", "", child.text)
                        if raw_traffic:
                            traffic_val = int(raw_traffic)
                        break

                max_traffic = max(max_traffic, traffic_val)
                raw_items.append((clean_title, traffic_val))

            for title, traffic in raw_items:
                # Log-scaled normalization bounded [0.1, 1.0]
                norm_score = round(min(1.0, max(0.1, traffic / max_traffic)), 4)
                topics.append(
                    ExternalTrendTopic(
                        keyword=title,
                        approx_traffic=traffic,
                        source="GOOGLE_TRENDS_RSS",
                        retrieval_time=retrieval_time,
                        normalized_score=norm_score,
                        confidence=0.85,
                    )
                )

        except Exception as parse_err:
            logger.error("XML parse error on Google Trends RSS: %s", parse_err)

        return topics

    def _generate_offline_baseline(self, retrieval_time: datetime) -> List[ExternalTrendTopic]:
        """Return deterministic baseline market trends when external network is unavailable."""
        topics: List[ExternalTrendTopic] = []
        max_traffic = max(item["approx_traffic"] for item in OFFLINE_MARKET_TREND_BASELINE)

        for item in OFFLINE_MARKET_TREND_BASELINE:
            norm_score = round(float(item["approx_traffic"]) / max_traffic, 4)
            topics.append(
                ExternalTrendTopic(
                    keyword=item["keyword"],
                    approx_traffic=item["approx_traffic"],
                    source="OFFLINE_STATIC_BASELINE",
                    retrieval_time=retrieval_time,
                    normalized_score=norm_score,
                    confidence=0.50,  # Lower confidence for offline baseline
                    category_hint=item["category"],
                )
            )

        return topics

    def get_service_status(self) -> Dict[str, Any]:
        """Return diagnostic status for admin visibility."""
        return {
            "source_type": "GOOGLE_TRENDS_RSS",
            "feed_url": self.feed_url,
            "last_status": self._last_fetch_status,
            "last_retrieval_time": self._last_fetch_time.isoformat() if self._last_fetch_time else None,
            "cached_topic_count": len(self._cached_topics),
            "top_cached_topics": [t.keyword for t in self._cached_topics[:5]],
        }


external_trend_service = ExternalTrendService()
