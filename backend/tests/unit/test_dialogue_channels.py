"""Tests for dialogue state machine flows, 2-retry escalation, phone_sim, and channel flags."""

from sqlalchemy.orm import Session

from app.channels import PhoneSimAdapter, TelegramAdapter, WhatsAppAdapter
from app.db.models import SHG, Buyer, Member, Order, OrderLine, Payout, PayoutLine, Phone
from app.dialogue import DialogueActionType, DialogueEngine, InboundEvent, InboundKind
from app.ledger.schemas import LedgerEventType


def _seed_dialogue_context(db: Session) -> tuple[SHG, Member, Order, OrderLine, Payout]:
    shg = SHG(name="Usha SHG", primary_language="hi")
    buyer = Buyer(name="RetailCo", contact_phone="+919900000099")
    db.add_all([shg, buyer])
    db.flush()

    member = Member(shg_id=shg.id, name="Asha Devi", language="hi", daily_capacity=20)
    db.add(member)
    db.flush()

    phone = Phone(shg_id=shg.id, member_id=member.id, phone_number="+919876543210")
    order = Order(shg_id=shg.id, buyer_id=buyer.id, title="500 Bags", agreed_price_paise=500_000)
    db.add_all([phone, order])
    db.flush()

    line = OrderLine(
        order_id=order.id,
        sku="BAG-1",
        description="Cotton Bag",
        quantity=500,
        unit_piece_rate_paise=5000,
    )
    payout = Payout(order_id=order.id, shg_id=shg.id, status="VOTING")
    db.add_all([line, payout])
    db.flush()

    db.add(
        PayoutLine(
            payout_id=payout.id,
            member_id=member.id,
            pieces_done=25,
            piece_rate_earnings_paise=125_000,
            net_payout_paise=125_000,
            paid_confirmed=False,
        )
    )
    db.commit()
    return shg, member, order, line, payout


def test_dialogue_log_progress_confirm_and_keypad_and_escalation(db_session: Session) -> None:
    """Voice progress requires confirmation; keypad confirms directly; 3rd failure escalates."""
    _, _, _, _, _ = _seed_dialogue_context(db_session)
    adapter = PhoneSimAdapter()

    # 1. Voice progress -> confirmation_request (NOT ledger_proposal yet!)
    r1 = adapter.receive(
        db_session,
        InboundEvent(
            channel="phone_sim",
            sender_phone="+919876543210",
            kind=InboundKind.VOICE,
            payload_ref="audio://demo/progress_25.wav",
            idempotency_key="evt-1",
        ),
    )
    assert r1.actions[0].action_type == DialogueActionType.CONFIRMATION_REQUEST
    assert r1.actions[0].metadata["proposed_qty"] == 25

    # Duplicate idempotency_key is ignored
    dup = adapter.receive(
        db_session,
        InboundEvent(
            channel="phone_sim",
            sender_phone="+919876543210",
            kind=InboundKind.VOICE,
            payload_ref="audio://demo/progress_25.wav",
            idempotency_key="evt-1",
        ),
    )
    assert dup.duplicate_ignored is True

    # 2. Confirm with keypad '1' -> emits ledger_proposal PROGRESS_LOGGED
    r2 = adapter.receive(
        db_session,
        InboundEvent(
            channel="phone_sim",
            sender_phone="+919876543210",
            kind=InboundKind.KEYPAD,
            text="1",
            idempotency_key="evt-2",
        ),
    )
    assert r2.actions[0].action_type == DialogueActionType.LEDGER_PROPOSAL
    assert r2.actions[0].event_type == LedgerEventType.PROGRESS_LOGGED.value
    assert r2.actions[0].payload["quantity"] == 25

    # 3. Ambiguous voice input -> 2 re-asks, then escalate on 3rd attempt
    for attempt in (1, 2):
        res = adapter.receive(
            db_session,
            InboundEvent(
                channel="phone_sim",
                sender_phone="+919876543210",
                kind=InboundKind.VOICE,
                payload_ref="audio://demo/ambiguous.wav",
                idempotency_key=f"amb-{attempt}",
            ),
        )
        assert res.actions[0].action_type == DialogueActionType.CONFIRMATION_REQUEST
        assert res.retry_count == attempt

    r_esc = adapter.receive(
        db_session,
        InboundEvent(
            channel="phone_sim",
            sender_phone="+919876543210",
            kind=InboundKind.VOICE,
            payload_ref="audio://demo/ambiguous.wav",
            idempotency_key="amb-3",
        ),
    )
    assert r_esc.actions[0].action_type == DialogueActionType.ESCALATE

    outbox = adapter.fetch_outbox(db_session, "+919876543210")
    assert len(outbox) >= 4


def test_dialogue_record_capacity_vote_and_channel_flags(db_session: Session) -> None:
    """Verify ask_record, capacity_query, payout_vote, and flagged channel adapters."""
    _seed_dialogue_context(db_session)
    engine = DialogueEngine()

    rec = engine.handle(
        db_session,
        InboundEvent(
            channel="phone_sim",
            sender_phone="+919876543210",
            kind=InboundKind.KEYPAD,
            text="3",
            idempotency_key="rec-1",
        ),
    )
    assert rec.actions[0].action_type == DialogueActionType.REPLY
    assert rec.actions[0].metadata["earned_paise"] == 125_000
    assert rec.actions[0].metadata["pending_paise"] == 125_000

    cap = engine.handle(
        db_session,
        InboundEvent(
            channel="phone_sim",
            sender_phone="+919876543210",
            kind=InboundKind.TEXT,
            text="capacity",
            idempotency_key="cap-1",
        ),
    )
    assert cap.actions[0].action_type == DialogueActionType.REPLY
    assert "daily capacity 20" in cap.actions[0].text

    v_prompt = engine.handle(
        db_session,
        InboundEvent(
            channel="phone_sim",
            sender_phone="+919876543210",
            kind=InboundKind.TEXT,
            text="vote",
            idempotency_key="vote-0",
        ),
    )
    assert v_prompt.actions[0].action_type == DialogueActionType.CONFIRMATION_REQUEST

    v_ok = engine.handle(
        db_session,
        InboundEvent(
            channel="phone_sim",
            sender_phone="+919876543210",
            kind=InboundKind.KEYPAD,
            text="1",
            idempotency_key="vote-1",
        ),
    )
    assert v_ok.actions[0].action_type == DialogueActionType.LEDGER_PROPOSAL
    assert v_ok.actions[0].event_type == LedgerEventType.VOTE_CAST.value

    tg = TelegramAdapter(enabled=False)
    assert tg.poll_updates(db_session) == []
    wa = WhatsAppAdapter(enabled=False)
    assert wa.verify_webhook("subscribe", "dev-wa-verify-token", "123") is None
