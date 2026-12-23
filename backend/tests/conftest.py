import atexit
import os
import sys
from pathlib import Path

# Disable background workers and remote service init during test runs
os.environ["ENABLE_EMBEDDED_SEARCH_WORKER"] = "false"
os.environ["ENABLE_EMBEDDED_RANKING_WORKER"] = "false"
os.environ["ENABLE_MEILISEARCH_AUTO_INIT"] = "false"
os.environ["TESTING"] = "true"
os.environ.setdefault("RATELIMIT_ENABLED", "false")

backend_dir = Path(__file__).resolve().parent.parent

if "DATABASE_URL" not in os.environ or "markethub" in os.environ.get("DATABASE_URL", "").lower():
    if os.environ.get("ALLOW_OPERATIONAL_DB_TESTING") != "true":
        test_db_path = (backend_dir / f"test_temp_{os.getpid()}.db").as_posix()
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(f"{test_db_path}{suffix}")
            if candidate.exists():
                candidate.unlink()
        os.environ["DATABASE_URL"] = f"sqlite:///{test_db_path}"

        def _cleanup_temp_db():
            for suffix in ("", "-wal", "-shm"):
                p = Path(f"{test_db_path}{suffix}")
                try:
                    if p.exists():
                        p.unlink()
                except OSError:
                    pass

        atexit.register(_cleanup_temp_db)

if os.environ.get("ALLOW_OPERATIONAL_DB_TESTING") != "true":
    if not os.environ.get("MEILI_INDEX") or os.environ.get("MEILI_INDEX") == "products":
        os.environ["MEILI_INDEX"] = "products_test"

os.environ["JWT_SECRET_KEY"] = "test-secret-key-32-characters-minimum"
os.environ["SECRET_KEY"] = "test-secret-key-32-characters-minimum"

# Add backend directory to sys.path so tests can import backend modules directly
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

# Ensure all ORM models are registered on Base.metadata before any create_all()
import pytest  # noqa: E402
from sqlalchemy import event  # noqa: E402

import app.models  # noqa: E402, F401
from app.db.session import Base, engine  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Keep SlowAPI rate limiting disabled/reset between tests unless explicitly enabled in-test."""
    from app.core.dependencies import limiter

    expected_enabled = os.environ.get("RATELIMIT_ENABLED", "false").lower() not in ("false", "0")
    limiter.enabled = expected_enabled
    if hasattr(limiter, "_storage") and hasattr(limiter._storage, "reset"):
        limiter._storage.reset()
    yield
    limiter.enabled = expected_enabled
    if hasattr(limiter, "_storage") and hasattr(limiter._storage, "reset"):
        limiter._storage.reset()

if os.environ.get("ALLOW_OPERATIONAL_DB_TESTING") != "true" and engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)


def pytest_sessionfinish(session, exitstatus):
    """Dispose test DB connections and remove per-process temporary SQLite files."""
    if os.environ.get("ALLOW_OPERATIONAL_DB_TESTING") != "true" and engine.dialect.name == "sqlite":
        db_file = engine.url.database
        engine.dispose()
        if db_file and db_file != ":memory:":
            for suffix in ("", "-wal", "-shm"):
                candidate = Path(f"{db_file}{suffix}")
                if candidate.exists():
                    try:
                        candidate.unlink()
                    except OSError:
                        pass
