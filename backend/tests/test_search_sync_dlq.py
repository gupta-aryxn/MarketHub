"""Tests for SearchSyncOutbox Dead Letter Queue (DLQ) and Admin Replay endpoints."""

import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import create_access_token
from app.db.session import Base, get_db
from app.main import app
from app.models.admin import AdminAuditLog
from app.models.product import SearchSyncOutbox
from app.models.user import User
from app.workers.search_sync_worker import SearchSyncWorker


def _make_sqlite_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_worker_transitions_to_dead_and_skips_on_subsequent_polls():
    SessionLocal = _make_sqlite_session()
    db = SessionLocal()
    try:
        job = SearchSyncOutbox(
            job_id=str(uuid.uuid4()),
            action="SYNC_PRODUCT",
            entity_id=12345,
            status="PENDING",
            retry_count=0,
            max_retries=5,
        )
        db.add(job)
        db.commit()
        job_id = job.id
    finally:
        db.close()

    worker = SearchSyncWorker(db_factory=SessionLocal, batch_size=10)

    with patch("app.workers.search_sync_worker.SEARCH_SYNC_MAX_RETRIES", 3), patch(
        "app.workers.search_sync_worker.get_meilisearch_client",
        side_effect=RuntimeError("Meilisearch connection refused"),
    ):
        for _ in range(3):
            db = SessionLocal()
            try:
                row = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.id == job_id).first()
                row.next_retry_at = row.created_at
                db.commit()
                claimed = worker.claim_jobs(db)
                assert claimed == [job_id]
                ok = worker.process_job(db, job_id)
                assert ok is False
            finally:
                db.close()

    # Verify job is now DEAD with last_error and failed_at, and worker skips it
    db = SessionLocal()
    try:
        dead_row = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.id == job_id).first()
        assert dead_row.status == "DEAD"
        assert dead_row.retry_count == 3
        assert "Meilisearch connection refused" in (dead_row.last_error or "")
        assert dead_row.failed_at is not None

        claimed_after = worker.claim_jobs(db)
        assert claimed_after == []
    finally:
        db.close()


def test_admin_dlq_list_replay_and_replay_all_with_audit_logs():
    SessionLocal = _make_sqlite_session()
    db = SessionLocal()
    try:
        admin = User(
            name="Admin User",
            email=f"admin_dlq_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="ADMIN",
        )
        buyer = User(
            name="Buyer User",
            email=f"buyer_dlq_{uuid.uuid4().hex[:6]}@example.com",
            hashed_password="x",
            role="BUYER",
        )
        db.add_all([admin, buyer])
        db.flush()

        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        dead_1 = SearchSyncOutbox(
            job_id=str(uuid.uuid4()),
            action="SYNC_PRODUCT",
            entity_id=101,
            status="DEAD",
            retry_count=5,
            max_retries=5,
            last_error="Timeout connecting to Meilisearch",
            failed_at=now,
        )
        dead_2 = SearchSyncOutbox(
            job_id=str(uuid.uuid4()),
            action="REMOVE_PRODUCT",
            entity_id=102,
            status="DEAD",
            retry_count=5,
            max_retries=5,
            last_error="Index locked",
            failed_at=now,
        )
        dead_3 = SearchSyncOutbox(
            job_id=str(uuid.uuid4()),
            action="SYNC_PRODUCT",
            entity_id=103,
            status="DEAD",
            retry_count=5,
            max_retries=5,
            last_error="Network error",
            failed_at=now,
        )
        pending_ok = SearchSyncOutbox(
            job_id=str(uuid.uuid4()),
            action="SYNC_PRODUCT",
            entity_id=104,
            status="PENDING",
            retry_count=0,
            max_retries=5,
        )
        db.add_all([dead_1, dead_2, dead_3, pending_ok])
        db.commit()

        admin_id = admin.id
        buyer_id = buyer.id
        d1_id = dead_1.id
    finally:
        db.close()

    def override_get_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    admin_token = create_access_token(admin_id)
    buyer_token = create_access_token(buyer_id)

    try:
        # Non-admin must be rejected
        r_forbid = client.get(
            "/api/admin/search-sync/dlq",
            headers={"Authorization": f"Bearer {buyer_token}"},
        )
        assert r_forbid.status_code == 403

        # 1. List DLQ
        r_list = client.get(
            "/api/admin/search-sync/dlq",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_list.status_code == 200, r_list.text
        data = r_list.json()
        assert data["total"] == 3
        assert data["summary"]["dead_count"] == 3
        assert data["summary"]["pending_count"] == 1

        # 2. Replay single event
        r_replay = client.post(
            f"/api/admin/search-sync/dlq/{d1_id}/replay",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_replay.status_code == 200, r_replay.text
        assert r_replay.json()["status"] == "PENDING"

        # 3. Replay all remaining dead events
        r_replay_all = client.post(
            "/api/admin/search-sync/dlq/replay-all",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_replay_all.status_code == 200, r_replay_all.text
        assert r_replay_all.json()["replayed_count"] == 2

        # Verify all rows are now PENDING and audit logs were created
        verify_db = SessionLocal()
        try:
            replayed_row = verify_db.query(SearchSyncOutbox).filter(SearchSyncOutbox.id == d1_id).first()
            assert replayed_row.status == "PENDING"
            assert replayed_row.retry_count == 0
            assert replayed_row.failed_at is None
            assert replayed_row.last_error is None

            dead_remaining = verify_db.query(SearchSyncOutbox).filter(SearchSyncOutbox.status == "DEAD").count()
            assert dead_remaining == 0

            audits = (
                verify_db.query(AdminAuditLog)
                .filter(AdminAuditLog.entity_type == "SEARCH_SYNC_OUTBOX")
                .all()
            )
            actions = {a.action for a in audits}
            assert "REPLAY_SEARCH_SYNC_DLQ" in actions
            assert "REPLAY_ALL_SEARCH_SYNC_DLQ" in actions
        finally:
            verify_db.close()
    finally:
        app.dependency_overrides.pop(get_db, None)
