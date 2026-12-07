"""MarketHub Search Index Reconciliation & Integrity Audit Utility.

Compares eligible PostgreSQL product entities against Meilisearch indexed documents.

Guarantees:
- Read-Only by Default: Identifies drift and generates an audit report without making changes.
- Surgical Repair Mode: When '--repair' is explicitly enabled, only drifted/missing/stale
  documents are modified. Never resets, wipes, or recreates the index.
- Comprehensive Drift Detection: Checks missing documents, stale/deleted documents,
  and field-level inconsistencies (name, price, stock, category, seller, availability).
- Asynchronous Task Verification: Confirms that repair tasks succeed before completing.
- Zero Credential Exposure in CLI output and logs.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any

# Ensure backend directory is in sys.path
_CURRENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _CURRENT_DIR not in sys.path:
    sys.path.insert(0, _CURRENT_DIR)

from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.search.meilisearch_client import (
    EXPECTED_PRIMARY_KEY,
    MEILI_INDEX,
    get_meilisearch_client,
    get_products_index,
)
from app.search.product_document import build_product_documents

logger = logging.getLogger("markethub.reconcile")


FIELDS_TO_COMPARE = [
    "name",
    "price",
    "stock_quantity",
    "category_id",
    "category_name",
    "category_slug",
    "seller_id",
    "seller_name",
    "is_in_stock",
    "availability_status",
]


def reconcile_index(
    repair: bool = False,
    db: Session | None = None,
    timeout_ms: int = 15000,
) -> dict[str, Any]:
    """Audit and optionally repair drift between PostgreSQL and Meilisearch.

    Args:
        repair: When True, performs surgical upserts and deletes for drifted documents.
        db: Optional active database session. If None, creates and safely closes one.
        timeout_ms: Timeout in milliseconds for repair task verification.

    Returns:
        dict: Detailed reconciliation audit report.
    """
    start_time = time.perf_counter()
    own_session = db is None
    session = db if db is not None else SessionLocal()

    try:
        client = get_meilisearch_client()
        index = get_products_index()

        # 1. Fetch all eligible product documents from PostgreSQL
        pg_docs = build_product_documents(session)
        pg_map = {d["id"]: d for d in pg_docs}
        eligible_pg_ids = set(pg_map.keys())

        # 2. Fetch all documents currently indexed in Meilisearch (paginated to handle any catalog size)
        meili_map: dict[int, dict[str, Any]] = {}
        offset = 0
        limit = 500

        while True:
            res = index.get_documents({"offset": offset, "limit": limit})
            hits = getattr(res, "results", None) or res.get("results", [])
            if not hits:
                break
            for doc in hits:
                doc_dict = doc.__dict__ if hasattr(doc, "__dict__") else doc
                doc_id = doc_dict.get("id")
                if doc_id is not None:
                    meili_map[int(doc_id)] = doc_dict
            offset += limit
            if len(hits) < limit:
                break

        meili_ids = set(meili_map.keys())

        # 3. Detect Missing and Stale Documents
        missing_in_search = sorted(list(eligible_pg_ids - meili_ids))
        stale_in_search = sorted(list(meili_ids - eligible_pg_ids))

        # 4. Detect Field Inconsistencies for common IDs
        common_ids = eligible_pg_ids.intersection(meili_ids)
        inconsistent_docs: list[dict[str, Any]] = []

        for pid in sorted(list(common_ids)):
            pg_doc = pg_map[pid]
            meili_doc = meili_map[pid]
            differences: dict[str, dict[str, Any]] = {}

            for field in FIELDS_TO_COMPARE:
                pg_val = pg_doc.get(field)
                meili_val = meili_doc.get(field)
                if pg_val != meili_val:
                    differences[field] = {
                        "postgres": pg_val,
                        "meilisearch": meili_val,
                    }

            if differences:
                inconsistent_docs.append({
                    "product_id": pid,
                    "name": pg_doc.get("name"),
                    "differences": differences,
                })

        # 5. Detect Embedding Drift (PostgreSQL product_embeddings)
        embeddings_status = "NOT_AUDITED"
        missing_embeddings: list[int] = []
        orphaned_embeddings: list[int] = []
        total_embeddings = 0

        try:
            from app.models import ProductEmbedding
            embedding_rows = session.query(ProductEmbedding.product_id).all()
            embedded_ids = {row[0] for row in embedding_rows}
            total_embeddings = len(embedded_ids)
            missing_embeddings = sorted(list(eligible_pg_ids - embedded_ids))
            orphaned_embeddings = sorted(list(embedded_ids - eligible_pg_ids))
            embeddings_status = "DRIFT_DETECTED" if (missing_embeddings or orphaned_embeddings) else "PERFECT_PARITY"
        except Exception as exc:
            embeddings_status = f"TABLE_NOT_MIGRATED ({exc.__class__.__name__})"
            logger.debug("Product embeddings audit skipped (table may not exist): %s", exc)

        # 6. Parity Assessment
        has_meili_drift = bool(missing_in_search or stale_in_search or inconsistent_docs)
        has_drift = has_meili_drift or (embeddings_status == "DRIFT_DETECTED")
        parity_status = "DRIFT_DETECTED" if has_drift else "PERFECT_PARITY"

        repairs_executed: dict[str, Any] = {
            "upserted_missing": 0,
            "repaired_inconsistent": 0,
            "deleted_stale": 0,
            "deleted_orphaned_embeddings": 0,
            "generated_missing_embeddings": 0,
            "tasks": [],
        }

        # 7. Surgical Repair (Only if explicitly enabled)
        if repair and has_drift:
            logger.info("Executing surgical index and embedding repairs...")

            # A. Upsert missing documents to Meilisearch
            if missing_in_search:
                docs_to_add = [pg_map[pid] for pid in missing_in_search]
                t_add = index.add_documents(docs_to_add, primary_key=EXPECTED_PRIMARY_KEY)
                t_uid = getattr(t_add, "task_uid", None) or getattr(t_add, "uid", None)
                if t_uid:
                    task_res = client.wait_for_task(t_uid, timeout_in_ms=timeout_ms)
                    if task_res.status != "succeeded":
                        raise RuntimeError(f"Repair task #{t_uid} (add missing) failed: {task_res.error}")
                repairs_executed["upserted_missing"] = len(docs_to_add)
                repairs_executed["tasks"].append({"action": "add_missing", "task_uid": t_uid, "count": len(docs_to_add)})

            # B. Upsert inconsistent documents to Meilisearch
            if inconsistent_docs:
                inconsistent_ids = [d["product_id"] for d in inconsistent_docs]
                docs_to_update = [pg_map[pid] for pid in inconsistent_ids]
                t_up = index.add_documents(docs_to_update, primary_key=EXPECTED_PRIMARY_KEY)
                t_uid = getattr(t_up, "task_uid", None) or getattr(t_up, "uid", None)
                if t_uid:
                    task_res = client.wait_for_task(t_uid, timeout_in_ms=timeout_ms)
                    if task_res.status != "succeeded":
                        raise RuntimeError(f"Repair task #{t_uid} (update inconsistent) failed: {task_res.error}")
                repairs_executed["repaired_inconsistent"] = len(docs_to_update)
                repairs_executed["tasks"].append({"action": "update_inconsistent", "task_uid": t_uid, "count": len(docs_to_update)})

            # C. Delete stale documents from Meilisearch
            if stale_in_search:
                t_del = index.delete_documents(stale_in_search)
                t_uid = getattr(t_del, "task_uid", None) or getattr(t_del, "uid", None)
                if t_uid:
                    task_res = client.wait_for_task(t_uid, timeout_in_ms=timeout_ms)
                    if task_res.status != "succeeded":
                        raise RuntimeError(f"Repair task #{t_uid} (delete stale) failed: {task_res.error}")
                repairs_executed["deleted_stale"] = len(stale_in_search)
                repairs_executed["tasks"].append({"action": "delete_stale", "task_uid": t_uid, "count": len(stale_in_search)})

            # D. Purge orphaned embeddings
            if orphaned_embeddings and embeddings_status != "TABLE_NOT_MIGRATED":
                try:
                    from app.models import ProductEmbedding
                    deleted_embs = (
                        session.query(ProductEmbedding)
                        .filter(ProductEmbedding.product_id.in_(orphaned_embeddings))
                        .delete(synchronize_session=False)
                    )
                    session.commit()
                    repairs_executed["deleted_orphaned_embeddings"] = deleted_embs
                    logger.info("Purged %d orphaned embeddings.", deleted_embs)
                except Exception as exc:
                    session.rollback()
                    logger.warning("Failed to purge orphaned embeddings: %s", exc)

            # E. Generate missing embeddings if provider is configured
            if missing_embeddings and embeddings_status != "TABLE_NOT_MIGRATED":
                try:
                    from app.search.embeddings import get_embedding_provider
                    provider = get_embedding_provider()
                    if provider.is_configured():
                        from cli.generate_embeddings import generate_all_embeddings
                        emb_rep = generate_all_embeddings(db=session, force=False)
                        repairs_executed["generated_missing_embeddings"] = emb_rep.get("newly_generated", 0)
                        logger.info("Generated missing embeddings for %d products.", emb_rep.get("newly_generated", 0))
                    else:
                        repairs_executed["embedding_generation_skipped"] = "Provider unconfigured"
                except Exception as exc:
                    logger.warning("Failed to generate missing embeddings during repair: %s", exc)

            parity_status = "REPAIRED"
            logger.info("Surgical index and embedding repairs successfully completed.")

        elapsed = round(time.perf_counter() - start_time, 3)

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "parity_status": parity_status,
            "total_eligible_postgres": len(eligible_pg_ids),
            "total_indexed_meilisearch": len(meili_ids),
            "total_embeddings": total_embeddings,
            "embeddings_status": embeddings_status,
            "missing_count": len(missing_in_search),
            "stale_count": len(stale_in_search),
            "inconsistent_count": len(inconsistent_docs),
            "missing_embeddings_count": len(missing_embeddings),
            "orphaned_embeddings_count": len(orphaned_embeddings),
            "missing_ids": missing_in_search,
            "stale_ids": stale_in_search,
            "missing_embedding_ids": missing_embeddings,
            "orphaned_embedding_ids": orphaned_embeddings,
            "inconsistent_details": inconsistent_docs,
            "repair_mode_enabled": repair,
            "repairs_executed": repairs_executed,
            "execution_time_seconds": elapsed,
        }

    finally:
        if own_session:
            session.close()


def main() -> None:
    """CLI entrypoint for index reconciliation."""
    parser = argparse.ArgumentParser(
        description="MarketHub Search Index Reconciliation & Integrity Utility"
    )
    parser.add_argument(
        "--repair",
        action="store_true",
        help="Surgically repair detected inconsistencies and drift",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Perform read-only audit without making changes (default behavior)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Display detailed discrepancy field values in JSON",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    print("=" * 65)
    print("MarketHub Meilisearch Reconciliation Utility")
    print("=" * 65)
    print(f"Target Index:  {MEILI_INDEX}")
    print(f"Mode:          {'SURGICAL REPAIR' if args.repair else 'READ-ONLY AUDIT'}")
    print("-" * 65)

    try:
        report = reconcile_index(repair=args.repair)

        print("\nRECONCILIATION SUMMARY:")
        print(f"  Parity Status:            {report['parity_status']}")
        print(f"  Eligible PostgreSQL IDs:  {report['total_eligible_postgres']}")
        print(f"  Meilisearch Document IDs: {report['total_indexed_meilisearch']}")
        print(f"  Missing from Search:      {report['missing_count']} {report['missing_ids']}")
        print(f"  Stale/Extra in Search:    {report['stale_count']} {report['stale_ids']}")
        print(f"  Field Inconsistencies:    {report['inconsistent_count']}")
        print(f"  Embeddings Status:        {report['embeddings_status']}")
        print(f"  Total Embeddings:         {report['total_embeddings']}")
        print(f"  Missing Embeddings:       {report['missing_embeddings_count']} {report['missing_embedding_ids']}")
        print(f"  Orphaned Embeddings:      {report['orphaned_embeddings_count']} {report['orphaned_embedding_ids']}")
        print(f"  Execution Time:           {report['execution_time_seconds']}s")

        if report["inconsistent_count"] > 0 and args.verbose:
            print("\nInconsistency Details:")
            print(json.dumps(report["inconsistent_details"], indent=2))

        if args.repair and report.get("repairs_executed"):
            rep = report["repairs_executed"]
            print("\nRepairs Executed:")
            print(f"  Upserted Missing Docs: {rep['upserted_missing']}")
            print(f"  Repaired Inconsistent: {rep['repaired_inconsistent']}")
            print(f"  Deleted Stale Docs:    {rep['deleted_stale']}")
            print(f"  Purged Orphan Vectors: {rep.get('deleted_orphaned_embeddings', 0)}")
            print(f"  Generated Vectors:     {rep.get('generated_missing_embeddings', 0)}")

        print("=" * 65)

    except Exception as exc:
        print(f"\nFATAL: Reconciliation failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

