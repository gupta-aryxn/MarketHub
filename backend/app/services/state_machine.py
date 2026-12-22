"""Centralized strict state machine transitions for MarketHub entities."""

from collections.abc import Mapping, Set

from fastapi import HTTPException, status

ORDER_ITEM_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"PROCESSING", "CANCELLED"},
    "PROCESSING": {"READY_TO_SHIP", "SHIPPED", "CANCELLED"},
    "READY_TO_SHIP": {"SHIPPED", "CANCELLED"},
    "SHIPPED": {"DELIVERED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}

RETURN_REQUEST_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"ACCEPTED", "REJECTED", "CANCELLED"},
    "ACCEPTED": {"PICKUP_IN_PROGRESS", "RECEIVED", "CANCELLED"},
    "PICKUP_IN_PROGRESS": {"PICKUP_IN_PROGRESS", "RECEIVED", "CANCELLED"},
    "RECEIVED": {"INSPECTION", "APPROVED", "REJECTED"},
    "INSPECTION": {"APPROVED", "REJECTED"},
    "APPROVED": set(),
    "REJECTED": set(),
    "CANCELLED": set(),
}

SELLER_APPLICATION_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"DRAFT", "PENDING"},
    "PENDING": {"APPROVED", "REJECTED"},
    "APPROVED": set(),
    "REJECTED": {"DRAFT", "PENDING"},
}

REFUND_REQUEST_TRANSITIONS: dict[str, set[str]] = {
    "REQUESTED": {"APPROVED", "PROCESSED", "REJECTED"},
    "APPROVED": {"PROCESSED", "REJECTED"},
    "PROCESSED": set(),
    "REJECTED": set(),
}


def validate_transition(
    entity_name: str,
    current_state: str,
    target_state: str,
    transitions: Mapping[str, Set[str] | list[str]],
    *,
    allow_same_state: bool = False,
    status_code: int = status.HTTP_400_BAD_REQUEST,
) -> None:
    """Validate an entity state transition against an explicit transition map.

    Raises HTTPException with current state, attempted state, and allowed next states
    when the transition is disallowed.
    """
    current = (current_state or "").strip().upper()
    target = (target_state or "").strip().upper()

    if allow_same_state and current == target:
        return

    allowed = set(transitions.get(current, ()))
    if target not in allowed:
        allowed_str = ", ".join(sorted(allowed)) if allowed else "none (terminal state)"
        raise HTTPException(
            status_code=status_code,
            detail=(
                f"Invalid {entity_name} transition from '{current}' to '{target}'. "
                f"Allowed next states: [{allowed_str}]."
            ),
        )
