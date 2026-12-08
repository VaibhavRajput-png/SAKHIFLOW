"""Idempotency helpers backed by the idempotency_key table."""

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError


def compute_request_hash(payload: Any) -> str:
    """Compute canonical SHA-256 hash of a request payload."""
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def check_idempotency(
    db: Session,
    key: str,
    scope: str,
    request_hash: str,
) -> tuple[int, dict[str, Any]] | None:
    """Return cached (status, body) if key exists with matching hash, or raise ConflictError."""
    from app.db.models import IdempotencyKey

    existing = db.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.key == key,
            IdempotencyKey.scope == scope,
        )
    )
    if existing is None:
        return None
    if existing.request_hash != request_hash:
        raise ConflictError(
            "Idempotency-Key reused with different request payload",
            details={"key": key, "scope": scope},
        )
    return existing.response_status, existing.response_body


def save_idempotency(
    db: Session,
    key: str,
    scope: str,
    request_hash: str,
    response_status: int,
    response_body: dict[str, Any],
) -> None:
    """Persist an idempotency response record."""
    from app.db.models import IdempotencyKey

    record = IdempotencyKey(
        key=key,
        scope=scope,
        request_hash=request_hash,
        response_status=response_status,
        response_body=response_body,
    )
    db.add(record)
    db.flush()
