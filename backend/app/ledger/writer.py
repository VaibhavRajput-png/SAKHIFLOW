"""Single write path for the immutable SakhiFlow ledger."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import LedgerEntry
from app.ledger.canonical import canonical_json, compute_entry_hash
from app.ledger.schemas import EVENT_PAYLOAD_SCHEMAS, ConsentLevel, LedgerEventType

GENESIS_PREV_HASH = "0" * 64


@dataclass(frozen=True)
class LedgerEventInput:
    """Validated input envelope for appending a row to the SHG ledger."""

    shg_id: str
    order_id: str | None
    event_type: LedgerEventType
    payload: dict[str, Any]
    actor_id: str
    confirmation_id: str | None = None
    consent_level: ConsentLevel = ConsentLevel.L1


def append(db: Session, event: LedgerEventInput) -> LedgerEntry:
    """Validate payload, chain SHA-256 per SHG, and insert one immutable ledger row."""
    schema_cls = EVENT_PAYLOAD_SCHEMAS[event.event_type]
    validated_model = schema_cls.model_validate(event.payload)
    canonical_payload = json.loads(canonical_json(validated_model.model_dump(mode="json")))

    stmt = (
        select(LedgerEntry)
        .where(LedgerEntry.shg_id == event.shg_id)
        .order_by(LedgerEntry.seq.desc())
        .limit(1)
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    last_entry = db.scalar(stmt)
    next_seq = 1 if last_entry is None else last_entry.seq + 1
    prev_hash = GENESIS_PREV_HASH if last_entry is None else last_entry.hash
    created_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    entry_hash = compute_entry_hash(
        shg_id=event.shg_id,
        order_id=event.order_id,
        event_type=event.event_type.value,
        payload=canonical_payload,
        actor_id=event.actor_id,
        confirmation_id=event.confirmation_id,
        consent_level=event.consent_level.value,
        created_at=created_at,
        prev_hash=prev_hash,
    )

    row = LedgerEntry(
        shg_id=event.shg_id,
        seq=next_seq,
        order_id=event.order_id,
        event_type=event.event_type.value,
        payload=canonical_payload,
        actor_id=event.actor_id,
        confirmation_id=event.confirmation_id,
        consent_level=event.consent_level.value,
        created_at=created_at,
        prev_hash=prev_hash,
        hash=entry_hash,
    )
    db.add(row)
    db.flush()
    return row
