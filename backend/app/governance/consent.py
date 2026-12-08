"""Consent policy mapping payout amount and member type to L1/L2/L3 and L2 PIN verification."""

from typing import Literal

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ForbiddenError, ValidationError
from app.core.security import verify_pin
from app.db.models import Consent, Member
from app.ledger import ConsentLevel, LedgerEventInput, LedgerEventType, append

MemberType = Literal["regular", "new", "no_phone", "shared_phone", "leader"]


def required_consent_level(
    *,
    amount_paise: int,
    member_type: MemberType = "regular",
    is_dispute_or_override: bool = False,
) -> ConsentLevel:
    """Determine minimum consent level (L1, L2, or L3) for an action or payout."""
    settings = get_settings()
    if is_dispute_or_override or amount_paise >= settings.l3_consent_threshold_paise:
        return ConsentLevel.L3
    if (
        member_type in ("no_phone", "shared_phone", "new")
        or amount_paise >= settings.l2_consent_threshold_paise
    ):
        return ConsentLevel.L2
    return ConsentLevel.L1


def verify_l2_consent_pin(member: Member, pin: str | None) -> None:
    """Verify salted L2 PIN hash for a member."""
    if not member.pin_hash:
        raise ValidationError(f"Member '{member.id}' does not have an L2 PIN configured")
    if not pin or not verify_pin(pin, member.pin_hash):
        raise ForbiddenError("Invalid L2 consent PIN")


def grant_consent(
    db: Session,
    *,
    shg_id: str,
    member: Member,
    subject_type: str,
    subject_id: str,
    level: ConsentLevel,
    actor_id: str,
    pin: str | None = None,
    confirmation_id: str | None = None,
    order_id: str | None = None,
) -> Consent:
    """Persist consent and append CONSENT_GIVEN to the immutable ledger."""
    if level in (ConsentLevel.L2, ConsentLevel.L3):
        verify_l2_consent_pin(member, pin)

    consent = Consent(
        shg_id=shg_id,
        member_id=member.id,
        subject_type=subject_type,
        subject_id=subject_id,
        level=level.value,
        granted=True,
        confirmation_id=confirmation_id,
    )
    db.add(consent)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=shg_id,
            order_id=order_id,
            event_type=LedgerEventType.CONSENT_GIVEN,
            payload={
                "consent_id": consent.id,
                "member_id": member.id,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "level": level.value,
            },
            actor_id=actor_id,
            confirmation_id=confirmation_id,
            consent_level=level,
        ),
    )
    return consent


def withdraw_consent(
    db: Session,
    *,
    shg_id: str,
    member: Member,
    subject_type: str,
    subject_id: str,
    actor_id: str,
    reason: str = "",
    order_id: str | None = None,
) -> Consent:
    """Record consent withdrawal and append CONSENT_WITHDRAWN to the ledger."""
    consent = Consent(
        shg_id=shg_id,
        member_id=member.id,
        subject_type=subject_type,
        subject_id=subject_id,
        level=ConsentLevel.L2.value,
        granted=False,
    )
    db.add(consent)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=shg_id,
            order_id=order_id,
            event_type=LedgerEventType.CONSENT_WITHDRAWN,
            payload={
                "consent_id": consent.id,
                "member_id": member.id,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "reason": reason,
            },
            actor_id=actor_id,
            consent_level=ConsentLevel.L2,
        ),
    )
    return consent
