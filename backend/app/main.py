"""MarketHub Application Bootstrap.

Lean application entry point that initializes FastAPI, SlowAPI rate limiting,
CORS middleware, static asset mounting, background lifecycle hooks, and mounts
all domain routers via app.api.router.
"""

import logging
import os
import sys
import threading

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy.orm import Session

# Load environment configuration
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
env_path = os.path.join(BASE_DIR, ".env")
load_dotenv(dotenv_path=env_path)
load_dotenv()

from app.api.router import api_router  # noqa: E402
from app.core.config import (  # noqa: E402
    ALLOWED_HOSTS,
    CORS_ORIGIN_REGEX,
    CORS_ORIGINS,
    ENVIRONMENT,
)
from app.models.admin import PlatformSetting  # noqa: E402

logger = logging.getLogger("markethub")

# Upload directories
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
PRODUCT_UPLOAD_DIR = os.path.join(UPLOAD_DIR, "products")
AVATAR_UPLOAD_DIR = os.path.join(UPLOAD_DIR, "avatars")
PRIVATE_UPLOAD_DIR = os.path.join(BASE_DIR, "private_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(PRODUCT_UPLOAD_DIR, exist_ok=True)
os.makedirs(AVATAR_UPLOAD_DIR, exist_ok=True)
os.makedirs(PRIVATE_UPLOAD_DIR, exist_ok=True)


# -----------------------------------------------------------------------------
# Rate Limiting & Proxy IP Resolution
# -----------------------------------------------------------------------------

from app.core.dependencies import limiter  # noqa: E402


def get_seller_reapplication_cooldown_days(db: Session) -> int:
    """Fetch seller reapplication cooldown in days from PlatformSetting with validation and fallback."""
    try:
        setting = db.query(PlatformSetting).filter(PlatformSetting.key == "seller_reapplication_cooldown_days").first()
        if setting and setting.value:
            val = int(setting.value)
            if 1 <= val <= 365:
                return val
    except Exception:
        pass
    return 30


# -----------------------------------------------------------------------------
# FastAPI Application Bootstrap
# -----------------------------------------------------------------------------

_is_production_env = ENVIRONMENT == "production"

app = FastAPI(
    title="MarketHub API",
    description="Multi-Vendor E-Commerce Platform API",
    version="1.0.0",
    docs_url=None if _is_production_env else "/docs",
    redoc_url=None if _is_production_env else "/redoc",
    openapi_url=None if _is_production_env else "/openapi.json",
)

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if _is_production_env and ALLOWED_HOSTS:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

# SlowAPI Limiter Middleware
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log unhandled exceptions server-side and return a sanitized 500 JSON response."""
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.add_middleware(SlowAPIMiddleware)

# Static Files
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


# -----------------------------------------------------------------------------
# Lifecycle Startup & Shutdown Hooks
# -----------------------------------------------------------------------------

@app.on_event("startup")
def startup_environment_validation():
    """Validate critical environment variables at application startup without exposing secret values."""
    missing = []
    if not os.getenv("DATABASE_URL"):
        missing.append("DATABASE_URL")
    jwt_secret = (os.getenv("JWT_SECRET_KEY") or os.getenv("SECRET_KEY") or "").strip()
    if not jwt_secret:
        missing.append("JWT_SECRET_KEY (or SECRET_KEY)")
    if missing:
        raise RuntimeError(
            f"MarketHub startup failed: Missing required environment variables: {', '.join(missing)}. "
            "Please check backend/.env against backend/.env.example."
        )

    env_mode = os.getenv("ENVIRONMENT", ENVIRONMENT).strip().lower()
    if env_mode == "production":
        lowered = jwt_secret.lower()
        placeholders = ("replace_with_", "your_secure", "changeme", "development_jwt_secret")
        if len(jwt_secret) < 32 or any(marker in lowered for marker in placeholders):
            raise RuntimeError(
                "MarketHub production startup failed: JWT_SECRET_KEY/SECRET_KEY must be at least 32 characters "
                "and must not use placeholder values."
            )

    from app.core.crypto import validate_encryption_config

    validate_encryption_config()


_worker_instance = None
_worker_thread = None
_ranking_worker_instance = None
_ranking_worker_thread = None


def _are_embedded_workers_enabled() -> bool:
    """Return True only when embedded workers are enabled and not running under pytest/TESTING."""
    if os.getenv("TESTING") or "pytest" in sys.modules:
        return False
    return os.getenv("EMBEDDED_WORKERS_ENABLED", "true").lower() in ("true", "1", "yes")


@app.on_event("startup")
def startup_search_sync_worker():
    """Start embedded search sync outbox worker if enabled (default: true)."""
    global _worker_instance, _worker_thread
    if (
        _are_embedded_workers_enabled()
        and os.getenv("ENABLE_EMBEDDED_SEARCH_WORKER", "true").lower() in ("true", "1", "yes")
    ):
        try:
            from app.workers.search_sync_worker import SearchSyncWorker
            _worker_instance = SearchSyncWorker(poll_interval=1.0, batch_size=20)
            _worker_thread = threading.Thread(
                target=_worker_instance.run_forever,
                daemon=True,
                name="EmbeddedSearchSyncWorkerThread",
            )
            _worker_thread.start()
            logger.info("Embedded SearchSyncWorker thread started (poll_interval=1.0s, batch_size=20).")
        except Exception as exc:
            logger.error("Failed to start embedded SearchSyncWorker: %s", exc)


@app.on_event("startup")
def startup_meilisearch_initialization():
    """Ensure Meilisearch products index and settings are auto-initialized at startup."""
    if (
        os.getenv("ENABLE_MEILISEARCH_AUTO_INIT", "true").lower() in ("true", "1", "yes")
        and not os.getenv("TESTING")
        and "pytest" not in sys.modules
    ):
        def _auto_init():
            try:
                from app.search.meilisearch_client import ensure_products_index_initialized, get_products_index
                res = ensure_products_index_initialized(wait=True, timeout_ms=15000)
                logger.info("Meilisearch products index auto-initialization finished: status=%s", res.get("status"))
                try:
                    index = get_products_index()
                    stats = index.get_stats()
                    doc_count = getattr(stats, "number_of_documents", 0) if hasattr(stats, "number_of_documents") else (stats.get("numberOfDocuments", 0) if isinstance(stats, dict) else 0)
                    if doc_count == 0:
                        logger.info("Meilisearch index 'products' has 0 documents. Auto-reindexing from PostgreSQL...")
                        from cli.reindex_meilisearch import reindex_all_products
                        reindex_res = reindex_all_products(batch_size=500, wait=False)
                        logger.info("Meilisearch auto-reindex queued successfully: %s eligible products.", reindex_res.get("eligible_products", 0))
                    else:
                        logger.info("Meilisearch index 'products' is already populated with %s documents.", doc_count)
                except Exception as inner_exc:
                    logger.warning("Could not check/auto-reindex Meilisearch doc count: %s", inner_exc)
            except Exception as exc:
                logger.warning("Meilisearch products index auto-initialization deferred or failed: %s", exc)

        init_thread = threading.Thread(
            target=_auto_init,
            daemon=True,
            name="MeilisearchAutoInitThread",
        )
        init_thread.start()
        logger.info("Background thread launched for Meilisearch index auto-initialization.")


@app.on_event("startup")
def startup_homepage_ranking_worker():
    """Start embedded periodic homepage ranking refresh worker if enabled (default: true)."""
    global _ranking_worker_instance, _ranking_worker_thread
    if (
        _are_embedded_workers_enabled()
        and os.getenv("ENABLE_EMBEDDED_RANKING_WORKER", "true").lower() in ("true", "1", "yes")
    ):
        try:
            from app.workers.ranking_worker import HomepageRankingWorker
            _ranking_worker_instance = HomepageRankingWorker()
            _ranking_worker_thread = threading.Thread(
                target=_ranking_worker_instance.run_forever,
                daemon=True,
                name="EmbeddedHomepageRankingWorkerThread",
            )
            _ranking_worker_thread.start()
            logger.info("Embedded HomepageRankingWorker thread started.")
        except Exception as exc:
            logger.error("Failed to start embedded HomepageRankingWorker: %s", exc)


@app.on_event("shutdown")
def shutdown_search_sync_worker():
    """Signal embedded worker to stop gracefully on application shutdown."""
    global _worker_instance
    if _worker_instance:
        try:
            _worker_instance.stop()
            logger.info("Embedded SearchSyncWorker signaled to stop.")
        except Exception as exc:
            logger.warning("Error stopping embedded SearchSyncWorker: %s", exc)


@app.on_event("shutdown")
def shutdown_homepage_ranking_worker():
    """Signal embedded ranking worker to stop gracefully on application shutdown."""
    global _ranking_worker_instance
    if _ranking_worker_instance:
        try:
            _ranking_worker_instance.stop()
            logger.info("Embedded HomepageRankingWorker signaled to stop.")
        except Exception as exc:
            logger.warning("Error stopping embedded HomepageRankingWorker: %s", exc)


@app.on_event("shutdown")
def shutdown_redis_pool():
    """Close shared Redis client pool cleanly on application shutdown."""
    try:
        from app.core.cache import close_redis_client

        close_redis_client()
    except Exception as exc:
        logger.warning("Error closing Redis client pool: %s", exc)


# -----------------------------------------------------------------------------
# Mount Centralized Domain Routes
# -----------------------------------------------------------------------------

app.include_router(api_router)

from app.core.observability import setup_metrics, setup_observability  # noqa: E402
from app.db.session import engine as _db_engine  # noqa: E402

setup_metrics(app)
setup_observability(app=app, engine=_db_engine, service_name="markethub-backend")


# -----------------------------------------------------------------------------
# Backward-Compatible Re-Exports for Legacy Tests and Direct Invocations
# -----------------------------------------------------------------------------

from app.api.routes.admin import (  # noqa: E402, F401
    create_admin_support_query_reply,
    get_failed_notifications,
    retry_order_delivered_notification,
    retry_order_notification,
    retry_order_shipped_notification,
    retry_refund_notification,
    retry_return_notification,
    retry_seller_application_notification,
    retry_support_query_reply_notification,
    review_seller_application,
    update_admin_refund_status,
)
from app.api.routes.auth import get_me, login, logout, signup  # noqa: E402, F401
from app.api.routes.cart import sync_guest_cart  # noqa: E402, F401
from app.api.routes.orders import (  # noqa: E402, F401
    cancel_buyer_order,
    create_customer_order,
    get_order_detail,
    get_return_evidence,
    list_buyer_orders,
    submit_order_item_return,
)
from app.api.routes.products import get_public_product  # noqa: E402, F401
from app.api.routes.seller import (  # noqa: E402, F401
    SellerContext,
    get_seller_analytics,
    get_seller_overview_stats,
    inspect_returned_item,
    review_return_request,
    update_order_fulfillment,
)
from app.api.routes.stores import get_public_store_profile  # noqa: E402, F401
from app.core.config import LEGACY_RETURN_UPLOAD_DIR, RETURN_UPLOAD_DIR  # noqa: E402, F401
from app.core.dependencies import _get_sellable_product  # noqa: E402, F401
from app.integrations.notifications import (  # noqa: E402, F401
    MAX_NOTIFICATION_RETRIES,
    get_smtp_config,
    send_order_cancellation_notification,
    send_order_confirmation_notification,
    send_order_shipped_notification,
    send_refund_status_notification,
    send_return_inspection_notification,
    send_return_requested_notification,
    send_return_status_update_notification,
    send_seller_notification,
    send_seller_order_notification,
    send_support_reply_notification,
    send_welcome_notification,
)
from app.schemas import *  # noqa: E402, F403
from app.search import (  # noqa: E402
    search_service,  # noqa: E402, F401
    search_sync,  # noqa: E402, F401
)
from app.services.order_service import format_order_response  # noqa: E402, F401
