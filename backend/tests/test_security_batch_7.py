"""Regression tests for Batch 7 hardening: MH-29 (AdminAuditLog IP/UA retention) & MH-30 (lockfile)."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.models.admin import AdminAuditLog
from app.services.privacy_service import anonymize_old_admin_audit_logs


def test_mh29_anonymize_old_admin_audit_logs_preserves_audit_trail():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()

    now = datetime.now(timezone.utc)
    old_ts = now - timedelta(days=120)
    recent_ts = now - timedelta(days=10)

    old_log = AdminAuditLog(
        admin_user_id=None,
        admin_name="Adm One",
        action="UPDATE_REFUND_STATUS",
        entity_type="REFUND_REQUEST",
        entity_id="99",
        previous_value={"status": "APPROVED"},
        new_value={"status": "PROCESSED", "gateway_transaction_id": "txn_123456"},
        reason="Settled",
        request_ip="203.0.113.50",
        user_agent="Mozilla/5.0",
        created_at=old_ts,
    )
    recent_log = AdminAuditLog(
        admin_user_id=None,
        admin_name="Adm One",
        action="ADMIN_LOGIN",
        entity_type="AUTH",
        entity_id="1",
        request_ip="203.0.113.51",
        user_agent="Mozilla/5.0",
        created_at=recent_ts,
    )
    db.add_all([old_log, recent_log])
    db.commit()
    db.refresh(old_log)
    db.refresh(recent_log)

    cleared = anonymize_old_admin_audit_logs(db, retention_days=90, now=now)
    assert cleared == 1

    db.refresh(old_log)
    db.refresh(recent_log)

    # Old row IP/UA cleared, audit trail fields preserved
    assert old_log.request_ip is None
    assert old_log.user_agent is None
    assert old_log.action == "UPDATE_REFUND_STATUS"
    assert old_log.new_value == {"status": "PROCESSED", "gateway_transaction_id": "txn_123456"}
    assert old_log.admin_name == "Adm One"

    # Recent row untouched
    assert recent_log.request_ip == "203.0.113.51"
    assert recent_log.user_agent == "Mozilla/5.0"
    db.close()


def test_mh30_requirements_lockfile_exists_and_pinned():
    backend_dir = Path(__file__).resolve().parent.parent
    lock_paths = [backend_dir / "requirements.lock"]
    torch_lock = backend_dir / "requirements-torch.lock"
    if torch_lock.exists():
        lock_paths.append(torch_lock)

    for lock_path in lock_paths:
        assert lock_path.exists()
        pkg_lines: list[str] = []
        hash_lines: list[str] = []
        for raw in lock_path.read_text(encoding="utf-8").splitlines():
            ln = raw.strip()
            if not ln or ln.startswith("#"):
                continue
            if ln.startswith("--hash="):
                clean_hash = ln.rstrip("\\").strip()
                assert clean_hash.startswith("--hash=sha256:"), f"Unexpected hash algorithm in {lock_path.name}: {ln}"
                hash_lines.append(clean_hash)
                continue
            if ln.startswith(("--index-url", "--extra-index-url")):
                continue
            pkg_lines.append(ln)

        assert len(pkg_lines) >= 1
        assert len(hash_lines) >= 1
        assert all("==" in ln for ln in pkg_lines), f"Unpinned line in {lock_path.name}"


def test_aud_m2_allowed_hosts_and_trusted_host_middleware():
    from fastapi import FastAPI
    from fastapi.middleware.trustedhost import TrustedHostMiddleware
    from fastapi.testclient import TestClient

    from app.core.config import get_allowed_hosts

    # Dev includes localhost, 127.0.0.1, testserver
    dev_hosts = get_allowed_hosts("development", "")
    assert "testserver" in dev_hosts
    assert "localhost" in dev_hosts

    # Production includes localhost/127.0.0.1 for healthchecks + configured hosts
    prod_hosts = get_allowed_hosts("production", "api.markethub.example")
    assert prod_hosts == ["localhost", "127.0.0.1", "api.markethub.example"]
    assert get_allowed_hosts("production", "") == []

    # TrustedHostMiddleware allows configured host and localhost, rejects spoofed Host with 400
    mini_app = FastAPI()
    mini_app.add_middleware(TrustedHostMiddleware, allowed_hosts=prod_hosts)

    @mini_app.get("/")
    def root():
        return {"ok": True}

    c = TestClient(mini_app)
    assert c.get("/", headers={"Host": "api.markethub.example"}).status_code == 200
    assert c.get("/", headers={"Host": "localhost:8000"}).status_code == 200
    assert c.get("/", headers={"Host": "evil.example"}).status_code == 400
