"""Canonical JSON serialization and SHA-256 chain hashing helpers."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any


def _normalize(value: Any) -> Any:
    if isinstance(value, datetime):
        dt = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if isinstance(value, dict):
        return {
            str(k): _normalize(v) for k, v in sorted(value.items(), key=lambda item: str(item[0]))
        }
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    return value


def canonical_json(obj: Any) -> str:
    """Serialize any JSON-compatible object deterministically with sorted keys."""
    normalized = _normalize(obj)
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_entry_hash(
    *,
    shg_id: str,
    order_id: str | None,
    event_type: str,
    payload: dict[str, Any],
    actor_id: str,
    confirmation_id: str | None,
    consent_level: str,
    created_at: str,
    prev_hash: str,
) -> str:
    """Compute sha256(canonical_json(row_fields) + prev_hash)."""
    row_fields = {
        "shg_id": shg_id,
        "order_id": order_id,
        "event_type": event_type,
        "payload": payload,
        "actor_id": actor_id,
        "confirmation_id": confirmation_id,
        "consent_level": consent_level,
        "created_at": created_at,
    }
    digest_input = (canonical_json(row_fields) + prev_hash).encode("utf-8")
    return hashlib.sha256(digest_input).hexdigest()
