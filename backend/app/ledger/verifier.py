"""Ledger hash-chain verifier."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import LedgerEntry
from app.ledger.canonical import compute_entry_hash
from app.ledger.writer import GENESIS_PREV_HASH


@dataclass(frozen=True)
class ChainVerificationResult:
    """Result of verifying an SHG's immutable ledger hash chain."""

    shg_id: str
    valid: bool
    entries_checked: int
    broken_at_seq: int | None = None
    error: str | None = None


def verify_chain(db: Session, shg_id: str) -> ChainVerificationResult:
    """Recompute every SHA-256 hash in seq order for an SHG and detect any tampering."""
    entries = list(
        db.scalars(
            select(LedgerEntry).where(LedgerEntry.shg_id == shg_id).order_by(LedgerEntry.seq.asc())
        )
    )

    expected_prev_hash = GENESIS_PREV_HASH
    expected_seq = 1
    for entry in entries:
        if entry.seq != expected_seq:
            return ChainVerificationResult(
                shg_id=shg_id,
                valid=False,
                entries_checked=expected_seq - 1,
                broken_at_seq=entry.seq,
                error=f"Sequence gap: expected {expected_seq}, got {entry.seq}",
            )
        if entry.prev_hash != expected_prev_hash:
            return ChainVerificationResult(
                shg_id=shg_id,
                valid=False,
                entries_checked=entry.seq,
                broken_at_seq=entry.seq,
                error="prev_hash mismatch",
            )
        recomputed = compute_entry_hash(
            shg_id=entry.shg_id,
            order_id=entry.order_id,
            event_type=entry.event_type,
            payload=entry.payload,
            actor_id=entry.actor_id,
            confirmation_id=entry.confirmation_id,
            consent_level=entry.consent_level,
            created_at=entry.created_at,
            prev_hash=entry.prev_hash,
        )
        if entry.hash != recomputed:
            return ChainVerificationResult(
                shg_id=shg_id,
                valid=False,
                entries_checked=entry.seq,
                broken_at_seq=entry.seq,
                error="hash mismatch (tampered row)",
            )
        expected_prev_hash = entry.hash
        expected_seq += 1

    return ChainVerificationResult(
        shg_id=shg_id,
        valid=True,
        entries_checked=len(entries),
    )
