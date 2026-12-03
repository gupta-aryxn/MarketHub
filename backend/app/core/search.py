"""
Core Search Utilities for MarketHub.

Provides consistent, accurate SQL search filtering across Admin and Seller endpoints.
Rules:
1. Only explicitly specified visible columns are searched. Internal foreign keys,
   hidden IDs, and timestamps are NEVER included.
2. If the query starts with '#' (e.g. '#11', '#188', '#ORD-123'):
   - It is treated as an explicit ID / reference search.
   - ONLY ID and code columns are matched. Text fields are skipped.
3. If the query is purely numeric (e.g. '11', '188'):
   - Matches visible IDs and code columns (e.g. order_number, SKU, tracking) as substring / exact.
   - For text columns (name, email, title, etc.), matches ONLY discrete numeric tokens
     or word boundaries (e.g. 'Store 11', '11 Store', '#11', '(11)'), preventing
     accidental matches on random hex / alphanumeric hashes (e.g. '8dd11f').
4. If the query is text (letters/symbols):
   - Standard case-insensitive substring search on text columns and string code columns.
"""

from typing import Any, Sequence

from sqlalchemy import String, cast, or_


def build_search_clause(
    search: str | None,
    id_cols: Sequence[Any] = (),
    text_cols: Sequence[Any] = (),
    code_cols: Sequence[Any] = (),
):
    """
    Constructs a SQLAlchemy BinaryExpression that enforces accurate, leak-free search.

    :param search: The raw search string supplied by the user.
    :param id_cols: Integer primary keys or visible identifiers (e.g. Model.id).
    :param text_cols: Text columns visible in the table (e.g. name, email, description).
    :param code_cols: Alphanumeric code columns (e.g. order_number, SKU, tracking_number).
    :return: A SQLAlchemy expression (or None if search is empty).
    """
    if not search or not isinstance(search, str):
        return None
    raw = search.strip()
    if not raw:
        return None

    is_explicit_id = raw.startswith("#")
    # Normalize internal spaces and strip '#'
    clean = " ".join(raw.lstrip("#").split())
    if not clean:
        return None

    all_id_like = list(id_cols) + list(code_cols)

    # 1. Explicit ID search (#11, #188, #ORD-123)
    if is_explicit_id:
        conditions = []
        for col in all_id_like:
            conditions.append(cast(col, String).ilike(f"%{clean}%"))
        return or_(*conditions) if conditions else None

    # 2. Purely numeric search (e.g. "11", "188")
    if clean.isdigit():
        conditions = []
        for col in all_id_like:
            conditions.append(cast(col, String).ilike(f"%{clean}%"))
        for col in text_cols:
            conditions.extend([
                col.ilike(clean),
                col.ilike(f"{clean} %"),
                col.ilike(f"% {clean}"),
                col.ilike(f"% {clean} %"),
                col.ilike(f"%#{clean}%"),
                col.ilike(f"%({clean})%"),
            ])
        return or_(*conditions) if conditions else None

    # 3. Text query (contains letters or symbols)
    term = f"%{clean}%"
    conditions = []
    for col in all_id_like:
        conditions.append(cast(col, String).ilike(term))
    for col in text_cols:
        conditions.append(col.ilike(term))

    return or_(*conditions) if conditions else None
