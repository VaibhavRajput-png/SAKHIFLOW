"""Payout governance state machine with quorum, objection window, and line-level holds."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.db.models import (
    Dispute,
    FederationAlert,
    Member,
    Payout,
    PayoutLine,
    Statement,
    Vote,
)
from app.governance.consent import verify_l2_consent_pin
from app.ledger import ConsentLevel, LedgerEventInput, LedgerEventType, append


class PayoutStatus(StrEnum):
    """Lifecycle states for payout governance."""

    DRAFT = "DRAFT"
    AUDIO_SENT = "AUDIO_SENT"
    VOTING = "VOTING"
    DISPUTED = "DISPUTED"
    APPROVED = "APPROVED"
    EXPORTED = "EXPORTED"
    PAID = "PAID"
    CLOSED = "CLOSED"


ALLOWED_TRANSITIONS: dict[PayoutStatus, set[PayoutStatus]] = {
    PayoutStatus.DRAFT: {PayoutStatus.AUDIO_SENT},
    PayoutStatus.AUDIO_SENT: {PayoutStatus.VOTING},
    PayoutStatus.VOTING: {PayoutStatus.DISPUTED, PayoutStatus.APPROVED},
    PayoutStatus.DISPUTED: {PayoutStatus.APPROVED, PayoutStatus.VOTING},
    PayoutStatus.APPROVED: {PayoutStatus.EXPORTED},
    PayoutStatus.EXPORTED: {PayoutStatus.PAID},
    PayoutStatus.PAID: {PayoutStatus.CLOSED},
    PayoutStatus.CLOSED: set(),
}


@dataclass(frozen=True)
class QuorumStatus:
    """Computed quorum and approval status for a payout."""

    eligible_voters: int
    total_votes: int
    approve_votes: int
    dispute_votes: int
    quorum_required: int
    quorum_met: bool
    open_disputes: int


def _transition(payout: Payout, target: PayoutStatus) -> None:
    current = PayoutStatus(payout.status)
    if target not in ALLOWED_TRANSITIONS[current]:
        raise ConflictError(
            f"Invalid payout transition from {current.value} to {target.value}",
            details={"current": current.value, "target": target.value},
        )
    payout.status = target.value
    payout.updated_at = datetime.now(UTC)


def compute_quorum_status(db: Session, payout: Payout) -> QuorumStatus:
    """Evaluate quorum (default two-thirds = 6667 bps) against active payout lines."""
    lines = list(db.scalars(select(PayoutLine).where(PayoutLine.payout_id == payout.id)))
    eligible_voters = max(1, len(lines))
    votes = list(db.scalars(select(Vote).where(Vote.payout_id == payout.id)))
    approve_votes = sum(1 for v in votes if v.choice == "approve")
    dispute_votes = sum(1 for v in votes if v.choice == "dispute")
    open_disputes = len(
        list(
            db.scalars(
                select(Dispute).where(
                    Dispute.payout_id == payout.id,
                    Dispute.status.in_(["open", "escalated"]),
                )
            )
        )
    )
    quorum_required = (eligible_voters * payout.quorum_bps + 9999) // 10_000
    quorum_met = approve_votes >= quorum_required
    return QuorumStatus(
        eligible_voters=eligible_voters,
        total_votes=len(votes),
        approve_votes=approve_votes,
        dispute_votes=dispute_votes,
        quorum_required=quorum_required,
        quorum_met=quorum_met,
        open_disputes=open_disputes,
    )


def send_payout_audio(
    db: Session,
    *,
    payout: Payout,
    statements: list[Statement],
    actor_id: str,
) -> Payout:
    """Transition DRAFT -> AUDIO_SENT after audio statements are recorded."""
    if not statements:
        raise ValidationError("Cannot mark AUDIO_SENT without delivered statements")
    _transition(payout, PayoutStatus.AUDIO_SENT)

    lines_by_member = {
        line.member_id: line
        for line in db.scalars(select(PayoutLine).where(PayoutLine.payout_id == payout.id))
    }
    for st in statements:
        db.add(st)
        db.flush()
        net = (
            lines_by_member[st.member_id].net_payout_paise if st.member_id in lines_by_member else 0
        )
        append(
            db,
            LedgerEventInput(
                shg_id=payout.shg_id,
                order_id=payout.order_id,
                event_type=LedgerEventType.STATEMENT_DELIVERED,
                payload={
                    "statement_id": st.id,
                    "payout_id": payout.id,
                    "member_id": st.member_id,
                    "net_payout_paise": net,
                    "audio_ref": st.audio_ref,
                    "channel": st.delivered_via,
                },
                actor_id=actor_id,
                consent_level=ConsentLevel.L1,
            ),
        )
    return payout


def open_payout_voting(
    db: Session,
    *,
    payout: Payout,
    actor_id: str,
    now: datetime | None = None,
) -> Payout:
    """Transition AUDIO_SENT -> VOTING and start the configurable objection window."""
    _transition(payout, PayoutStatus.VOTING)
    current_time = now or datetime.now(UTC)
    payout.voting_deadline_at = current_time + timedelta(hours=payout.objection_window_hours)
    db.flush()
    append(
        db,
        LedgerEventInput(
            shg_id=payout.shg_id,
            order_id=payout.order_id,
            event_type=LedgerEventType.CONSENT_GIVEN,
            payload={
                "consent_id": f"voting-open-{payout.id}",
                "member_id": actor_id,
                "subject_type": "payout_voting_opened",
                "subject_id": payout.id,
                "level": ConsentLevel.L1.value,
            },
            actor_id=actor_id,
            consent_level=ConsentLevel.L1,
        ),
    )
    return payout


def record_vote(
    db: Session,
    *,
    payout: Payout,
    member: Member,
    choice: str,
    consent_level: ConsentLevel = ConsentLevel.L1,
    pin: str | None = None,
    confirmation_id: str | None = None,
) -> Vote:
    """Record a member's approve or dispute vote and append VOTE_CAST to the ledger."""
    if PayoutStatus(payout.status) not in (PayoutStatus.VOTING, PayoutStatus.AUDIO_SENT):
        raise ConflictError(f"Cannot vote while payout is in '{payout.status}' state")
    if choice not in ("approve", "dispute"):
        raise ValidationError("Vote choice must be 'approve' or 'dispute'")
    if consent_level in (ConsentLevel.L2, ConsentLevel.L3):
        verify_l2_consent_pin(member, pin)

    existing = db.scalar(
        select(Vote).where(Vote.payout_id == payout.id, Vote.member_id == member.id)
    )
    if existing is not None:
        raise ConflictError(f"Member '{member.id}' has already voted on payout '{payout.id}'")

    vote = Vote(
        payout_id=payout.id,
        member_id=member.id,
        choice=choice,
        consent_level=consent_level.value,
        confirmation_id=confirmation_id,
    )
    db.add(vote)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=payout.shg_id,
            order_id=payout.order_id,
            event_type=LedgerEventType.VOTE_CAST,
            payload={
                "vote_id": vote.id,
                "payout_id": payout.id,
                "member_id": member.id,
                "choice": choice,
            },
            actor_id=member.id,
            confirmation_id=confirmation_id,
            consent_level=consent_level,
        ),
    )
    return vote


def raise_dispute(
    db: Session,
    *,
    payout: Payout,
    member_id: str,
    reason: str,
    payout_line_id: str | None = None,
) -> Dispute:
    """Hold the disputed line (undisputed lines proceed), transition to DISPUTED, and log."""
    if PayoutStatus(payout.status) not in (PayoutStatus.VOTING, PayoutStatus.DISPUTED):
        raise ConflictError(f"Cannot raise dispute while payout is '{payout.status}'")

    target_line: PayoutLine | None = None
    if payout_line_id is not None:
        target_line = db.get(PayoutLine, payout_line_id)
        if target_line is None or target_line.payout_id != payout.id:
            raise NotFoundError("PayoutLine", payout_line_id)
    else:
        target_line = db.scalar(
            select(PayoutLine).where(
                PayoutLine.payout_id == payout.id,
                PayoutLine.member_id == member_id,
            )
        )

    if target_line is not None:
        target_line.hold_status = "disputed"

    if PayoutStatus(payout.status) == PayoutStatus.VOTING:
        _transition(payout, PayoutStatus.DISPUTED)

    dispute = Dispute(
        payout_id=payout.id,
        payout_line_id=target_line.id if target_line else None,
        member_id=member_id,
        reason=reason,
        status="open",
    )
    db.add(dispute)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=payout.shg_id,
            order_id=payout.order_id,
            event_type=LedgerEventType.DISPUTE_RAISED,
            payload={
                "dispute_id": dispute.id,
                "payout_id": payout.id,
                "payout_line_id": dispute.payout_line_id,
                "member_id": member_id,
                "reason": reason,
            },
            actor_id=member_id,
            consent_level=ConsentLevel.L2,
        ),
    )
    return dispute


def resolve_dispute(
    db: Session,
    *,
    dispute: Dispute,
    payout: Payout,
    resolved_by: str,
    resolution_note: str,
    adjustment_paise: int = 0,
) -> Dispute:
    """Resolve an open or escalated dispute, release line hold, and append DISPUTE_RESOLVED."""
    if dispute.status not in ("open", "escalated"):
        raise ConflictError(f"Dispute '{dispute.id}' is already '{dispute.status}'")

    dispute.status = "resolved"
    dispute.resolution_note = resolution_note
    dispute.resolved_by = resolved_by
    dispute.resolved_at = datetime.now(UTC)

    if dispute.payout_line_id is not None:
        line = db.get(PayoutLine, dispute.payout_line_id)
        if line is not None:
            line.hold_status = "clear"
            if adjustment_paise != 0:
                new_net = line.net_payout_paise + adjustment_paise
                if new_net < 0:
                    raise ValidationError("Adjustment cannot make net payout negative")
                line.net_payout_paise = new_net

    db.flush()
    append(
        db,
        LedgerEventInput(
            shg_id=payout.shg_id,
            order_id=payout.order_id,
            event_type=LedgerEventType.DISPUTE_RESOLVED,
            payload={
                "dispute_id": dispute.id,
                "payout_id": payout.id,
                "resolution_note": resolution_note,
                "resolved_by": resolved_by,
                "adjustment_paise": adjustment_paise,
            },
            actor_id=resolved_by,
            consent_level=ConsentLevel.L3,
        ),
    )
    return dispute


def escalate_unresolved_disputes(
    db: Session,
    *,
    payout: Payout,
    now: datetime | None = None,
) -> list[FederationAlert]:
    """Create FederationAlert records for open disputes once the objection window expires."""
    current_time = now or datetime.now(UTC)
    if payout.voting_deadline_at is not None:
        deadline = (
            payout.voting_deadline_at.replace(tzinfo=UTC)
            if payout.voting_deadline_at.tzinfo is None
            else payout.voting_deadline_at
        )
        if current_time < deadline:
            return []

    open_disputes = list(
        db.scalars(select(Dispute).where(Dispute.payout_id == payout.id, Dispute.status == "open"))
    )
    alerts: list[FederationAlert] = []
    for d in open_disputes:
        existing = db.scalar(
            select(FederationAlert).where(
                FederationAlert.dispute_id == d.id,
                FederationAlert.status == "open",
            )
        )
        if existing is not None:
            continue
        d.status = "escalated"
        alert = FederationAlert(
            shg_id=payout.shg_id,
            order_id=payout.order_id,
            payout_id=payout.id,
            dispute_id=d.id,
            severity="high",
            reason=f"Unresolved payout dispute for member {d.member_id}: {d.reason}",
            status="open",
        )
        db.add(alert)
        alerts.append(alert)
    db.flush()
    return alerts


def approve_payout(
    db: Session,
    *,
    payout: Payout,
    actor_id: str,
    now: datetime | None = None,
    enforce_objection_window: bool = True,
    allow_partial_with_holds: bool = True,
) -> Payout:
    """Approve payout when quorum is met; disputed lines remain held unless blocked."""
    current_time = now or datetime.now(UTC)
    if enforce_objection_window and payout.voting_deadline_at is not None:
        deadline = (
            payout.voting_deadline_at.replace(tzinfo=UTC)
            if payout.voting_deadline_at.tzinfo is None
            else payout.voting_deadline_at
        )
        if current_time < deadline:
            raise ConflictError("Objection window has not elapsed yet")

    quorum = compute_quorum_status(db, payout)
    if not quorum.quorum_met:
        raise ConflictError(
            f"Quorum not met: {quorum.approve_votes}/{quorum.quorum_required} approvals needed"
        )
    if quorum.open_disputes > 0 and not allow_partial_with_holds:
        raise ConflictError("Open disputes prevent full payout approval")

    _transition(payout, PayoutStatus.APPROVED)
    held_lines = len(
        list(
            db.scalars(
                select(PayoutLine).where(
                    PayoutLine.payout_id == payout.id,
                    PayoutLine.hold_status == "disputed",
                )
            )
        )
    )
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=payout.shg_id,
            order_id=payout.order_id,
            event_type=LedgerEventType.PAYOUT_APPROVED,
            payload={
                "payout_id": payout.id,
                "approve_votes": quorum.approve_votes,
                "eligible_voters": quorum.eligible_voters,
                "held_lines": held_lines,
            },
            actor_id=actor_id,
            consent_level=ConsentLevel.L2,
        ),
    )
    return payout


def export_payout(
    db: Session,
    *,
    payout: Payout,
    actor_id: str,
) -> tuple[Payout, list[PayoutLine], str]:
    """Export all undisputed (clear) payout lines; held lines stay excluded."""
    _transition(payout, PayoutStatus.EXPORTED)
    clear_lines = list(
        db.scalars(
            select(PayoutLine).where(
                PayoutLine.payout_id == payout.id,
                PayoutLine.hold_status == "clear",
            )
        )
    )
    export_ref = f"BATCH-{payout.id[:8]}-{uuid.uuid4().hex[:6]}"
    exported_total = sum(line.net_payout_paise for line in clear_lines)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=payout.shg_id,
            order_id=payout.order_id,
            event_type=LedgerEventType.PAYOUT_EXPORTED,
            payload={
                "payout_id": payout.id,
                "exported_lines": len(clear_lines),
                "exported_total_paise": exported_total,
                "export_ref": export_ref,
            },
            actor_id=actor_id,
            consent_level=ConsentLevel.L2,
        ),
    )
    return payout, clear_lines, export_ref


def confirm_member_payment(
    db: Session,
    *,
    payout: Payout,
    payout_line: PayoutLine,
    confirmed_by: str,
) -> PayoutLine:
    """Confirm receipt of payout for a member line and transition EXPORTED -> PAID when complete."""
    if PayoutStatus(payout.status) not in (PayoutStatus.EXPORTED, PayoutStatus.PAID):
        raise ConflictError(f"Cannot confirm receipt in payout status '{payout.status}'")
    if payout_line.hold_status != "clear":
        raise ConflictError("Cannot confirm payment for a held/disputed payout line")

    payout_line.paid_confirmed = True
    payout_line.paid_confirmed_at = datetime.now(UTC)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=payout.shg_id,
            order_id=payout.order_id,
            event_type=LedgerEventType.PAYMENT_CONFIRMED,
            payload={
                "payout_id": payout.id,
                "payout_line_id": payout_line.id,
                "member_id": payout_line.member_id,
                "amount_paise": payout_line.net_payout_paise,
                "confirmed_by": confirmed_by,
            },
            actor_id=confirmed_by,
            consent_level=ConsentLevel.L2,
        ),
    )

    clear_lines = list(
        db.scalars(
            select(PayoutLine).where(
                PayoutLine.payout_id == payout.id,
                PayoutLine.hold_status == "clear",
            )
        )
    )
    if (
        clear_lines
        and all(line.paid_confirmed for line in clear_lines)
        and PayoutStatus(payout.status) == PayoutStatus.EXPORTED
    ):
        _transition(payout, PayoutStatus.PAID)
        db.flush()

    return payout_line


def close_payout(db: Session, *, payout: Payout) -> Payout:
    """Transition PAID -> CLOSED once all lines are clear and paid-confirmed."""
    unconfirmed = list(
        db.scalars(
            select(PayoutLine).where(
                PayoutLine.payout_id == payout.id,
                PayoutLine.paid_confirmed.is_(False),
            )
        )
    )
    if unconfirmed:
        raise ConflictError("Cannot close payout while unconfirmed or held lines remain")
    _transition(payout, PayoutStatus.CLOSED)
    db.flush()
    return payout
