"""Application configuration loaded from environment variables."""

import ipaddress
import os
import tempfile

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
env_path = os.path.join(BASE_DIR, ".env")
load_dotenv(dotenv_path=env_path)
load_dotenv()

# Database
DATABASE_URL = os.getenv("DATABASE_URL", "")
if not DATABASE_URL:
    DATABASE_URL = os.getenv("DATABASE_URL", "")

# Security & JWT
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY") or os.getenv("SECRET_KEY")
ALGORITHM = os.getenv("ALGORITHM", "HS256")
JWT_ISSUER = os.getenv("JWT_ISSUER", "markethub-api")
JWT_AUDIENCE = os.getenv("JWT_AUDIENCE", "markethub-client")
APP_ENCRYPTION_KEYS = os.getenv("APP_ENCRYPTION_KEYS", "")
APP_ENCRYPTION_ACTIVE_KEY_ID = os.getenv("APP_ENCRYPTION_ACTIVE_KEY_ID", "v1")
APP_ENCRYPTION_STRICT_DECRYPT = (
    os.getenv("APP_ENCRYPTION_STRICT_DECRYPT", "false").strip().lower() in ("true", "1", "yes")
)
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "15"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "14"))
REFRESH_COOKIE_NAME = os.getenv("REFRESH_COOKIE_NAME", "markethub_refresh_token")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() in ("true", "1", "yes")
COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "lax")

# Business Policies
SELLER_REAPPLICATION_COOLDOWN_DAYS = int(os.getenv("SELLER_REAPPLICATION_COOLDOWN_DAYS", "30"))

# Rate Limiting & Proxies
RATE_LIMIT_LOGIN = os.getenv("RATE_LIMIT_LOGIN", "10/minute")
RATE_LIMIT_SIGNUP = os.getenv("RATE_LIMIT_SIGNUP", "5/minute")
RATE_LIMIT_REGISTER = RATE_LIMIT_SIGNUP
RATE_LIMIT_DEFAULT = os.getenv("RATE_LIMIT_DEFAULT", "100/minute")
RATE_LIMIT_PUBLIC = os.getenv("RATE_LIMIT_PUBLIC", "60/minute")
RATELIMIT_ENABLED = os.environ.get("RATELIMIT_ENABLED", "true").lower() not in ("false", "0")
TRUSTED_PROXY_CIDRS = tuple(
    ipaddress.ip_network(value.strip(), strict=False)
    for value in os.getenv("TRUSTED_PROXY_CIDRS", "").split(",")
    if value.strip()
)

# Upload Directories
MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
UPLOAD_ROOT = os.path.join(BASE_DIR, "uploads")
PRODUCT_UPLOAD_DIR = os.path.join(UPLOAD_ROOT, "products")
RETURN_UPLOAD_DIR = os.path.join(BASE_DIR, "private_uploads", "returns")
LEGACY_RETURN_UPLOAD_DIR = os.path.join(UPLOAD_ROOT, "returns")

os.makedirs(PRODUCT_UPLOAD_DIR, exist_ok=True)
os.makedirs(RETURN_UPLOAD_DIR, exist_ok=True)

# CORS Origins
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://192.168.0.101:5173",
]
DEFAULT_CORS_ORIGIN_REGEX = r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+)(:\d+)?$"


def get_cors_settings(environment: str, raw_origins: str) -> tuple[list[str], str | None]:
    """Return allowed CORS origins and optional regex; omit dev defaults in production."""
    custom_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    if environment.strip().lower() == "production":
        return list(dict.fromkeys(custom_origins)), None
    return list(dict.fromkeys(DEFAULT_CORS_ORIGINS + custom_origins)), DEFAULT_CORS_ORIGIN_REGEX


CORS_ORIGINS, CORS_ORIGIN_REGEX = get_cors_settings(ENVIRONMENT, os.getenv("CORS_ORIGINS", ""))


def get_allowed_hosts(environment: str, raw_hosts: str) -> list[str]:
    """Return allowed Host header values; include localhost/127.0.0.1 for container healthchecks."""
    custom_hosts = [h.strip() for h in raw_hosts.split(",") if h.strip()]
    if environment.strip().lower() == "production":
        if not custom_hosts:
            return []
        return list(dict.fromkeys(["localhost", "127.0.0.1", *custom_hosts]))
    return list(dict.fromkeys(["localhost", "127.0.0.1", "testserver", *custom_hosts]))


ALLOWED_HOSTS = get_allowed_hosts(ENVIRONMENT, os.getenv("ALLOWED_HOSTS", ""))

# Brevo SMTP Configuration
BREVO_SMTP_HOST = os.getenv("BREVO_SMTP_HOST", "smtp-relay.brevo.com")
BREVO_SMTP_PORT = int(os.getenv("BREVO_SMTP_PORT", "587"))
BREVO_SMTP_LOGIN = os.getenv("BREVO_SMTP_LOGIN", "")
BREVO_SMTP_KEY = os.getenv("BREVO_SMTP_KEY", "")
BREVO_SENDER_EMAIL = os.getenv("BREVO_SENDER_EMAIL", "noreply@markethub.com")
BREVO_SENDER_NAME = os.getenv("BREVO_SENDER_NAME", "MarketHub")

# Google OAuth Configuration
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")

# Background Workers
EMBEDDED_WORKERS_ENABLED = os.getenv("EMBEDDED_WORKERS_ENABLED", "true").lower() in ("true", "1", "yes")
WORKER_HEARTBEAT_FILE = os.getenv(
    "WORKER_HEARTBEAT_FILE",
    os.path.join(tempfile.gettempdir(), "markethub_worker_heartbeat"),
)

# Redis & Caching (intentionally disabled in single-node/prod compose via REDIS_ENABLED=false; uses in-process fallback)
REDIS_URL = os.getenv("REDIS_URL", "").strip()
REDIS_ENABLED = (
    os.getenv("REDIS_ENABLED", "true" if REDIS_URL else "false").lower() in ("true", "1", "yes")
    and bool(REDIS_URL)
    and not bool(os.getenv("TESTING"))
)
CACHE_DEFAULT_TTL_SECONDS = int(os.getenv("CACHE_DEFAULT_TTL_SECONDS", "60"))

# Search
MEILI_HOST = os.getenv("MEILI_HOST", "http://localhost:7700")
MEILI_MASTER_KEY = os.getenv("MEILI_MASTER_KEY", "")
MEILI_SEARCH_KEY = os.getenv("MEILI_SEARCH_KEY", "").strip()
MEILI_INDEX = os.getenv("MEILI_INDEX", "products")
SEARCH_SYNC_MAX_RETRIES = int(os.getenv("SEARCH_SYNC_MAX_RETRIES", "5"))

# Observability (Prometheus & OpenTelemetry; OTEL_ENABLED=false by default when observability stack is disabled)
METRICS_ENABLED = os.getenv("METRICS_ENABLED", "true").lower() in ("true", "1", "yes") and not bool(os.getenv("TESTING"))
OTEL_ENABLED = os.getenv("OTEL_ENABLED", "false").lower() in ("true", "1", "yes") and not bool(os.getenv("TESTING"))
OTEL_EXPORTER_OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://jaeger:4318/v1/traces")
OTEL_SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "markethub-backend")
ENABLE_MEILISEARCH_AUTO_INIT = os.getenv("ENABLE_MEILISEARCH_AUTO_INIT", "true").lower() in ("true", "1", "yes")

# Semantic Search & Embeddings
ENABLE_SEMANTIC_SEARCH = os.getenv("ENABLE_SEMANTIC_SEARCH", "true").lower() in ("true", "1", "yes")
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "ollama")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text:latest")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
