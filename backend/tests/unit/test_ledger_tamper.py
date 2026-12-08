"""Ledger immutability trigger tests and SQL-tamper hash-chain verification tests."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.models import SHG, Buyer, Order
from app.ledger import ConsentLevel, LedgerEventInput, LedgerEventType, append, verify_chain


def _seed_shg_and_order(db: Session) -> tuple[str, str]:
    shg = SHG(name="Kiran SHG", village="Rampur", district="Sitapur", state="UP")
    buyer = Buyer(name="EcoBags Ltd", contact_phone="+919999900000")
    db.add_all([shg, buyer])
    db.flush()
    order = Order(shg_id=shg.id, buyer_id=buyer.id, title="500 Cotton Bags")
    db.add(order)
    db.commit()
    return shg.id, order.id


def test_ledger_append_correction_and_verify_chain(db_session: Session) -> None:
    """Valid append + CORRECTION entries pass verify_chain cleanly."""
    shg_id, order_id = _seed_shg_and_order(db_session)

    e1 = append(
        db_session,
        LedgerEventInput(
            shg_id=shg_id,
            order_id=order_id,
            event_type=LedgerEventType.ORDER_DRAFTED,
            payload={
                "order_id": order_id,
                "buyer_id": "b1",
                "title": "500 Cotton Bags",
                "deadline_days": 10,
                "total_quantity": 500,
                "source_channel": "api",
            },
            actor_id="leader-1",
            consent_level=ConsentLevel.L1,
        ),
    )
    e2 = append(
        db_session,
        LedgerEventInput(
            shg_id=shg_id,
            order_id=order_id,
            event_type=LedgerEventType.CORRECTION,
            payload={
                "original_entry_id": e1.id,
                "original_hash": e1.hash,
                "original_event_type": e1.event_type,
                "reason": "Corrected deadline from 10 to 12 days",
                "corrected_fields": {"deadline_days": 12},
            },
            actor_id="leader-1",
            consent_level=ConsentLevel.L2,
        ),
    )
    db_session.commit()

    assert e2.prev_hash == e1.hash
    res = verify_chain(db_session, shg_id)
    assert res.valid is True
    assert res.entries_checked == 2


def test_ledger_rejects_update_and_delete(db_session: Session) -> None:
    """Database triggers reject UPDATE and DELETE (and TRUNCATE on Postgres)."""
    shg_id, order_id = _seed_shg_and_order(db_session)
    entry = append(
        db_session,
        LedgerEventInput(
            shg_id=shg_id,
            order_id=order_id,
            event_type=LedgerEventType.ORDER_CONFIRMED,
            payload={
                "order_id": order_id,
                "agreed_price_paise": 6_500_000,
                "confirmed_by": "leader-1",
            },
            actor_id="leader-1",
            consent_level=ConsentLevel.L2,
        ),
    )
    db_session.commit()

    with pytest.raises(DBAPIError):
        db_session.execute(
            text("UPDATE ledger_entry SET actor_id = 'attacker' WHERE id = :id"),
            {"id": entry.id},
        )
    db_session.rollback()

    with pytest.raises(DBAPIError):
        db_session.execute(
            text("DELETE FROM ledger_entry WHERE id = :id"),
            {"id": entry.id},
        )
    db_session.rollback()

    if db_session.bind is not None and db_session.bind.dialect.name == "postgresql":
        with pytest.raises(DBAPIError):
            db_session.execute(text("TRUNCATE TABLE ledger_entry"))
        db_session.rollback()


def test_ledger_tamper_breaks_verify_chain(db_session: Session) -> None:
    """Simulating out-of-band SQL tampering breaks verify_chain at the tampered seq."""
    shg_id, order_id = _seed_shg_and_order(db_session)
    e1 = append(
        db_session,
        LedgerEventInput(
            shg_id=shg_id,
            order_id=order_id,
            event_type=LedgerEventType.ORDER_DRAFTED,
            payload={
                "order_id": order_id,
                "buyer_id": "b1",
                "title": "500 Cotton Bags",
                "deadline_days": 10,
                "total_quantity": 500,
            },
            actor_id="leader-1",
        ),
    )
    append(
        db_session,
        LedgerEventInput(
            shg_id=shg_id,
            order_id=order_id,
            event_type=LedgerEventType.ORDER_CONFIRMED,
            payload={
                "order_id": order_id,
                "agreed_price_paise": 6_000_000,
                "confirmed_by": "leader-1",
            },
            actor_id="leader-1",
        ),
    )
    db_session.commit()

    dialect = db_session.bind.dialect.name if db_session.bind is not None else "sqlite"
    if dialect == "postgresql":
        db_session.execute(
            text("ALTER TABLE ledger_entry DISABLE TRIGGER ledger_entry_no_update_delete")
        )
        db_session.execute(
            text("UPDATE ledger_entry SET actor_id = 'tampered' WHERE id = :id"),
            {"id": e1.id},
        )
        db_session.execute(
            text("ALTER TABLE ledger_entry ENABLE TRIGGER ledger_entry_no_update_delete")
        )
    else:
        db_session.execute(text("DROP TRIGGER ledger_entry_no_update"))
        db_session.execute(
            text("UPDATE ledger_entry SET actor_id = 'tampered' WHERE id = :id"),
            {"id": e1.id},
        )
        db_session.execute(
            text(
                "CREATE TRIGGER ledger_entry_no_update BEFORE UPDATE ON ledger_entry "
                "BEGIN SELECT RAISE(ABORT, 'ledger_entry is immutable; UPDATE is forbidden'); "
                "END;"
            )
        )
    db_session.commit()
    db_session.expire_all()

    res = verify_chain(db_session, shg_id)
    assert res.valid is False
    assert res.broken_at_seq == 1
