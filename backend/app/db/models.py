"""SQLAlchemy 2.0 ORM models for SakhiFlow. All money columns are BIGINT paise."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONType = JSONB().with_variant(JSON, "sqlite")
AutoBigInt = BigInteger().with_variant(Integer, "sqlite")


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for all SakhiFlow tables."""


class SHG(Base):
    """Women's Self-Help Group entity."""

    __tablename__ = "shg"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    village: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    district: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    state: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    primary_language: Mapped[str] = mapped_column(String(16), nullable=False, default="hi")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    members: Mapped[list["Member"]] = relationship(back_populates="shg")


class Member(Base):
    """SHG member profile, production capacity, and L2 PIN hash."""

    __tablename__ = "member"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    role_in_shg: Mapped[str] = mapped_column(String(32), nullable=False, default="member")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="hi")
    channel_preference: Mapped[str] = mapped_column(String(24), nullable=False, default="whatsapp")
    daily_capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    skills: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    availability_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    current_load: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pin_hash: Mapped[str | None] = mapped_column(String(256), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    shg: Mapped["SHG"] = relationship(back_populates="members")
    phones: Mapped[list["Phone"]] = relationship(back_populates="member")


class Phone(Base):
    """Phone numbers linked to members or shared household/SHG phones."""

    __tablename__ = "phone"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    member_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=True, index=True
    )
    phone_number: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    is_household: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False, default="personal")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    member: Mapped["Member | None"] = relationship(back_populates="phones")


class AppUser(Base):
    """Authenticated API user across roles: member, leader, admin, federation, buyer."""

    __tablename__ = "app_user"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    phone_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False, default="member")
    shg_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("shg.id"), nullable=True)
    member_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Buyer(Base):
    """Institutional or commercial buyer placing SHG orders."""

    __tablename__ = "buyer"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    organization: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    gstin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Order(Base):
    """Production order placed with an SHG."""

    __tablename__ = "order"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    buyer_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("buyer.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    deadline_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    agreed_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_cost_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    leader_fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    lines: Mapped[list["OrderLine"]] = relationship(back_populates="order")


class OrderLine(Base):
    """Line item within an order."""

    __tablename__ = "order_line"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_piece_rate_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    required_skill: Mapped[str] = mapped_column(String(64), nullable=False, default="stitching")
    completed_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    order: Mapped["Order"] = relationship(back_populates="lines")


class Quote(Base):
    """Costing quote version for an order (money in BIGINT paise)."""

    __tablename__ = "quote"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    total_cost_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    min_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    recommended_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    buyer_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    expected_profit_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    underpricing_loss_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    is_underpriced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    breakdown: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="issued")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Allocation(Base):
    """Proposed or consented work allocation per member and order line."""

    __tablename__ = "allocation"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=False, index=True
    )
    order_line_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order_line.id"), nullable=False, index=True
    )
    member_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=False, index=True
    )
    assigned_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    consent_status: Mapped[str] = mapped_column(String(24), nullable=False, default="proposed")
    consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class MaterialIssue(Base):
    """Raw material issued, returned, and used for an order."""

    __tablename__ = "material_issue"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=False, index=True
    )
    member_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=True
    )
    material_name: Mapped[str] = mapped_column(String(120), nullable=False)
    unit: Mapped[str] = mapped_column(String(24), nullable=False, default="units")
    issued_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    returned_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unit_cost_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_cost_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class QACheck(Base):
    """Quality assurance inspection record."""

    __tablename__ = "qa_check"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=False, index=True
    )
    order_line_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("order_line.id"), nullable=True
    )
    member_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=True
    )
    sample_ref: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    decision: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    defect_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rework_cost_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    checked_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ProgressEvent(Base):
    """Member production progress or rescue pieces logged."""

    __tablename__ = "progress_event"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=False, index=True
    )
    order_line_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order_line.id"), nullable=False, index=True
    )
    member_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    is_rescue: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="voice")
    confirmation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Expense(Base):
    """Order-level shared expense (power, LPG, transport, packaging, etc.)."""

    __tablename__ = "expense"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=False, index=True
    )
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    receipt_ref: Mapped[str | None] = mapped_column(String(256), nullable=True)
    flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    flag_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    submitted_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Payout(Base):
    """Order payout governance record with state machine and reconciliation totals."""

    __tablename__ = "payout"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=False, index=True
    )
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    gross_received_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_costs_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    leader_fee_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_member_payout_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    retained_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    quorum_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=6666)
    objection_window_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    voting_deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PayoutLine(Base):
    """Per-member payout breakdown line (all money in BIGINT paise)."""

    __tablename__ = "payout_line"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    payout_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("payout.id"), nullable=False, index=True
    )
    member_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=False, index=True
    )
    pieces_done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    piece_rate_earnings_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    rescue_bonus_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    rework_deduction_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    advance_deduction_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    shared_cost_share_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    net_payout_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    hold_status: Mapped[str] = mapped_column(String(24), nullable=False, default="clear")
    paid_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    paid_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Statement(Base):
    """Voice/text payout statement delivered to a member."""

    __tablename__ = "statement"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    payout_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("payout.id"), nullable=False, index=True
    )
    member_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=False, index=True
    )
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="hi")
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    audio_ref: Mapped[str | None] = mapped_column(String(256), nullable=True)
    delivered_via: Mapped[str] = mapped_column(String(24), nullable=False, default="phone_sim")
    delivered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Vote(Base):
    """Member vote on a payout (approve or dispute)."""

    __tablename__ = "vote"
    __table_args__ = (UniqueConstraint("payout_id", "member_id", name="uq_vote_payout_member"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    payout_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("payout.id"), nullable=False, index=True
    )
    member_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=False, index=True
    )
    choice: Mapped[str] = mapped_column(String(16), nullable=False)
    consent_level: Mapped[str] = mapped_column(String(8), nullable=False, default="L1")
    confirmation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Dispute(Base):
    """Line-level or payout-level dispute raised by a member."""

    __tablename__ = "dispute"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    payout_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("payout.id"), nullable=False, index=True
    )
    payout_line_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payout_line.id"), nullable=True
    )
    member_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Consent(Base):
    """Explicit consent record (L1, L2, L3) for assignments, payouts, or voice actions."""

    __tablename__ = "consent"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    member_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=False, index=True
    )
    subject_type: Mapped[str] = mapped_column(String(48), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(64), nullable=False)
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    confirmation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class AudioClip(Base):
    """Inbound or outbound audio clip metadata and transcript."""

    __tablename__ = "audio_clip"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    order_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=True, index=True
    )
    member_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=True
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False, default="outbound")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="hi")
    storage_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    transcript: Mapped[str] = mapped_column(Text, nullable=False, default="")
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class FederationAlert(Base):
    """Escalation alert visible to federation supervisors."""

    __tablename__ = "federation_alert"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    order_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("order.id"), nullable=True)
    payout_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payout.id"), nullable=True
    )
    dispute_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("dispute.id"), nullable=True
    )
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="high")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class SessionState(Base):
    """Persistent dialogue state machine session per phone and channel."""

    __tablename__ = "session_state"
    __table_args__ = (UniqueConstraint("phone_number", "channel", name="uq_session_phone_channel"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    phone_number: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(24), nullable=False)
    shg_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("shg.id"), nullable=True)
    member_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("member.id"), nullable=True
    )
    flow_name: Mapped[str] = mapped_column(String(48), nullable=False, default="idle")
    step: Mapped[str] = mapped_column(String(48), nullable=False, default="start")
    context: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Job(Base):
    """Async background job queue record."""

    __tablename__ = "job"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class IdempotencyKey(Base):
    """Idempotency key store for API mutations and channel webhooks."""

    __tablename__ = "idempotency_key"
    __table_args__ = (UniqueConstraint("key", "scope", name="uq_idempotency_key_scope"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    scope: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class LedgerEntry(Base):
    """Immutable append-only hash-chained ledger entry per SHG."""

    __tablename__ = "ledger_entry"
    __table_args__ = (
        UniqueConstraint("shg_id", "seq", name="uq_ledger_shg_seq"),
        Index("ix_ledger_shg_order", "shg_id", "order_id"),
    )

    id: Mapped[int] = mapped_column(AutoBigInt, primary_key=True, autoincrement=True)
    shg_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("shg.id"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    order_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("order.id"), nullable=True, index=True
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirmation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    consent_level: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
