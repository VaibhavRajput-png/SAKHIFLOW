"""Tests for consent policy, L2 PIN, payout state machine, quorum, holds, and alerts."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, ForbiddenError
from app.core.security import hash_pin
from app.db.models import (
    SHG,
    Buyer,
    FederationAlert,
    LedgerEntry,
    Member,
    Order,
    Payout,
    PayoutLine,
    Statement,
)
from app.governance import (
    PayoutStatus,
    approve_payout,
    close_payout,
    compute_quorum_status,
    confirm_member_payment,
    escalate_unresolved_disputes,
    export_payout,
    grant_consent,
    open_payout_voting,
    raise_dispute,
    record_vote,
    required_consent_level,
    resolve_dispute,
    send_payout_audio,
    verify_l2_consent_pin,
)
from app.ledger import ConsentLevel, verify_chain


def _setup_payout_fixture(db: Session) -> tuple[SHG, list[Member], Order, Payout, list[PayoutLine]]:
    shg = SHG(name="Nari Shakti SHG", village="Belur", district="Hassan", state="KA")
    buyer = Buyer(name="CraftIndia", contact_phone="+919800000001")
    db.add_all([shg, buyer])
    db.flush()

    members: list[Member] = []
    for i in range(1, 4):
        m = Member(
            shg_id=shg.id,
            name=f"Sakhi {i}",
            pin_hash=hash_pin("4321"),
        )
        db.add(m)
        members.append(m)
    db.flush()

    order = Order(shg_id=shg.id, buyer_id=buyer.id, title="Cotton Bags", agreed_price_paise=300_000)
    db.add(order)
    db.flush()

    payout = Payout(
        order_id=order.id,
        shg_id=shg.id,
        status=PayoutStatus.DRAFT.value,
        gross_received_paise=300_000,
        total_costs_paise=0,
        leader_fee_paise=0,
        total_member_payout_paise=300_000,
        retained_paise=0,
        quorum_bps=6666,
        objection_window_hours=24,
    )
    db.add(payout)
    db.flush()

    lines = [
        PayoutLine(
            payout_id=payout.id,
            member_id=m.id,
            pieces_done=20,
            piece_rate_earnings_paise=100_000,
            net_payout_paise=100_000,
        )
        for m in members
    ]
    db.add_all(lines)
    db.commit()
    return shg, members, order, payout, lines


def test_consent_levels_and_l2_pin(db_session: Session) -> None:
    """Consent levels map member type/amount to L1/L2/L3 and verify salted L2 PIN."""
    assert required_consent_level(amount_paise=20_000, member_type="regular") == ConsentLevel.L1
    assert required_consent_level(amount_paise=60_000, member_type="regular") == ConsentLevel.L2
    assert required_consent_level(amount_paise=10_000, member_type="no_phone") == ConsentLevel.L2
    assert required_consent_level(amount_paise=600_000, member_type="regular") == ConsentLevel.L3

    shg, members, order, _, _ = _setup_payout_fixture(db_session)
    m = members[0]
    verify_l2_consent_pin(m, "4321")
    with pytest.raises(ForbiddenError):
        verify_l2_consent_pin(m, "0000")

    consent = grant_consent(
        db_session,
        shg_id=shg.id,
        member=m,
        subject_type="allocation",
        subject_id="alloc-1",
        level=ConsentLevel.L2,
        actor_id=m.id,
        pin="4321",
        order_id=order.id,
    )
    assert consent.granted is True
    assert verify_chain(db_session, shg.id).valid is True


def test_payout_fsm_line_level_hold_and_federation_alert(db_session: Session) -> None:
    """Undisputed lines proceed to export while disputed line is held and escalates on expiry."""
    shg, members, _, payout, lines = _setup_payout_fixture(db_session)

    # DRAFT -> AUDIO_SENT
    statements = [
        Statement(
            payout_id=payout.id,
            member_id=m.id,
            language="hi",
            summary_text=f"Payout Rs 1000.00 for {m.name}",
            audio_ref=f"audio://fake-tts/{m.id}.wav",
        )
        for m in members
    ]
    send_payout_audio(db_session, payout=payout, statements=statements, actor_id="leader-1")
    assert payout.status == PayoutStatus.AUDIO_SENT.value

    # AUDIO_SENT -> VOTING
    t0 = datetime.now(UTC)
    open_payout_voting(db_session, payout=payout, actor_id="leader-1", now=t0)
    assert payout.status == PayoutStatus.VOTING.value

    # 2 of 3 approve (meets 2/3 quorum), 1 disputes her line
    record_vote(db_session, payout=payout, member=members[0], choice="approve")
    record_vote(db_session, payout=payout, member=members[1], choice="approve")
    dispute = raise_dispute(
        db_session,
        payout=payout,
        member_id=members[2].id,
        reason="Missing 5 rescue bags",
        payout_line_id=lines[2].id,
    )
    assert payout.status == PayoutStatus.DISPUTED.value
    assert lines[2].hold_status == "disputed"

    quorum = compute_quorum_status(db_session, payout)
    assert quorum.quorum_met is True
    assert quorum.open_disputes == 1

    # Cannot approve before objection window elapses
    with pytest.raises(ConflictError):
        approve_payout(db_session, payout=payout, actor_id="leader-1", now=t0 + timedelta(hours=1))

    # After objection window: escalate unresolved dispute + approve payout with line hold
    after_window = t0 + timedelta(hours=25)
    alerts = escalate_unresolved_disputes(db_session, payout=payout, now=after_window)
    assert len(alerts) == 1
    assert db_session.scalar(
        select(FederationAlert).where(FederationAlert.dispute_id == dispute.id)
    )

    approve_payout(
        db_session,
        payout=payout,
        actor_id="leader-1",
        now=after_window,
        allow_partial_with_holds=True,
    )
    assert payout.status == PayoutStatus.APPROVED.value

    # Export exports ONLY the 2 clear lines (200,000 paise), leaving held line out
    _, exported_lines, _ = export_payout(db_session, payout=payout, actor_id="leader-1")
    assert len(exported_lines) == 2
    assert sum(line.net_payout_paise for line in exported_lines) == 200_000

    # Confirm receipt on exported lines -> PAID
    for line in exported_lines:
        confirm_member_payment(db_session, payout=payout, payout_line=line, confirmed_by="leader-1")
    assert payout.status == PayoutStatus.PAID.value

    # Cannot close while held line is unconfirmed; resolve dispute, confirm, then close
    with pytest.raises(ConflictError):
        close_payout(db_session, payout=payout)

    resolve_dispute(
        db_session,
        dispute=dispute,
        payout=payout,
        resolved_by="federation-1",
        resolution_note="Added 5 rescue bags",
        adjustment_paise=25_000,
    )
    assert lines[2].hold_status == "clear"
    assert lines[2].net_payout_paise == 125_000
    confirm_member_payment(db_session, payout=payout, payout_line=lines[2], confirmed_by="leader-1")
    close_payout(db_session, payout=payout)
    assert payout.status == PayoutStatus.CLOSED.value

    db_session.commit()
    assert verify_chain(db_session, shg.id).valid is True
    events = list(db_session.scalars(select(LedgerEntry).where(LedgerEntry.shg_id == shg.id)))
    assert len(events) >= 10
