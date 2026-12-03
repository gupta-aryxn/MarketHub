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
        test_db_path = (backend_dir / "test_temp.db").as_posix()
        os.environ["DATABASE_URL"] = f"sqlite:///{test_db_path}"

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
import app.models  # noqa: E402, F401
