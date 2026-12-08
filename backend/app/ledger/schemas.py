"""Strict Pydantic v2 payload schemas for every ledger event type (all money in integer paise)."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ConsentLevel(StrEnum):
    """Governance consent levels."""

    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


class LedgerEventType(StrEnum):
    """All supported immutable ledger event types."""

    ORDER_DRAFTED = "ORDER_DRAFTED"
    ORDER_CONFIRMED = "ORDER_CONFIRMED"
    QUOTE_ISSUED = "QUOTE_ISSUED"
    QUOTE_ACCEPTED = "QUOTE_ACCEPTED"
    ALLOCATION_PROPOSED = "ALLOCATION_PROPOSED"
    ALLOCATION_CONSENTED = "ALLOCATION_CONSENTED"
    MATERIAL_ISSUED = "MATERIAL_ISSUED"
    QA_SAMPLE_SUBMITTED = "QA_SAMPLE_SUBMITTED"
    QA_DECISION = "QA_DECISION"
    PROGRESS_LOGGED = "PROGRESS_LOGGED"
    RESCUE_PROPOSED = "RESCUE_PROPOSED"
    RESCUE_APPROVED = "RESCUE_APPROVED"
    EXPENSE_LOGGED = "EXPENSE_LOGGED"
    EXPENSE_FLAGGED = "EXPENSE_FLAGGED"
    DELIVERY_RECORDED = "DELIVERY_RECORDED"
    BUYER_ACCEPTED = "BUYER_ACCEPTED"
    BUYER_REJECTED = "BUYER_REJECTED"
    PAYMENT_RECEIVED = "PAYMENT_RECEIVED"
    PAYOUT_COMPUTED = "PAYOUT_COMPUTED"
    STATEMENT_DELIVERED = "STATEMENT_DELIVERED"
    VOTE_CAST = "VOTE_CAST"
    DISPUTE_RAISED = "DISPUTE_RAISED"
    DISPUTE_RESOLVED = "DISPUTE_RESOLVED"
    PAYOUT_APPROVED = "PAYOUT_APPROVED"
    PAYOUT_EXPORTED = "PAYOUT_EXPORTED"
    PAYMENT_CONFIRMED = "PAYMENT_CONFIRMED"
    CORRECTION = "CORRECTION"
    CONSENT_GIVEN = "CONSENT_GIVEN"
    CONSENT_WITHDRAWN = "CONSENT_WITHDRAWN"


class StrictPayload(BaseModel):
    """Base model forbidding extra fields and enforcing integer money."""

    model_config = ConfigDict(extra="forbid", strict=False)


class OrderDraftedPayload(StrictPayload):
    order_id: str
    buyer_id: str
    title: str
    deadline_days: int
    total_quantity: int
    source_channel: str = "api"


class OrderConfirmedPayload(StrictPayload):
    order_id: str
    agreed_price_paise: int = Field(ge=0)
    confirmed_by: str


class QuoteIssuedPayload(StrictPayload):
    quote_id: str
    version: int = Field(ge=1)
    total_cost_paise: int = Field(ge=0)
    min_price_paise: int = Field(ge=0)
    recommended_price_paise: int = Field(ge=0)
    buyer_price_paise: int = Field(ge=0)
    is_underpriced: bool


class QuoteAcceptedPayload(StrictPayload):
    quote_id: str
    accepted_price_paise: int = Field(ge=0)
    accepted_by: str


class AllocationItem(StrictPayload):
    member_id: str
    order_line_id: str
    assigned_qty: int = Field(ge=0)


class AllocationProposedPayload(StrictPayload):
    order_id: str
    allocations: list[AllocationItem]
    binding_constraints: list[str] = Field(default_factory=list)


class AllocationConsentedPayload(StrictPayload):
    allocation_id: str
    member_id: str
    order_line_id: str
    assigned_qty: int = Field(ge=0)
    accepted: bool


class MaterialIssuedPayload(StrictPayload):
    material_issue_id: str
    material_name: str
    member_id: str | None = None
    issued_qty: int = Field(ge=0)
    returned_qty: int = Field(ge=0)
    used_qty: int = Field(ge=0)
    total_cost_paise: int = Field(ge=0)


class QASampleSubmittedPayload(StrictPayload):
    qa_check_id: str
    order_line_id: str | None = None
    member_id: str | None = None
    sample_ref: str


class QADecisionPayload(StrictPayload):
    qa_check_id: str
    decision: str
    defect_count: int = Field(ge=0)
    rework_cost_paise: int = Field(ge=0)
    notes: str = ""


class ProgressLoggedPayload(StrictPayload):
    progress_event_id: str
    order_line_id: str
    member_id: str
    quantity: int = Field(gt=0)
    is_rescue: bool = False
    source: str = "voice"


class RescueProposedPayload(StrictPayload):
    order_line_id: str
    from_member_id: str | None = None
    to_member_id: str
    quantity: int = Field(gt=0)
    reason: str


class RescueApprovedPayload(StrictPayload):
    order_line_id: str
    to_member_id: str
    quantity: int = Field(gt=0)
    rescue_rate_paise: int = Field(ge=0)
    approved_by: str


class ExpenseLoggedPayload(StrictPayload):
    expense_id: str
    category: str
    amount_paise: int = Field(ge=0)
    description: str = ""
    receipt_ref: str | None = None


class ExpenseFlaggedPayload(StrictPayload):
    expense_id: str
    reason: str
    flagged_by: str


class DeliveryRecordedPayload(StrictPayload):
    order_id: str
    delivered_qty: int = Field(ge=0)
    delivery_ref: str = ""


class BuyerAcceptedPayload(StrictPayload):
    order_id: str
    accepted_qty: int = Field(ge=0)
    accepted_by: str


class BuyerRejectedPayload(StrictPayload):
    order_id: str
    rejected_qty: int = Field(ge=0)
    reason: str


class PaymentReceivedPayload(StrictPayload):
    order_id: str
    amount_paise: int = Field(ge=0)
    payment_ref: str


class PayoutComputedPayload(StrictPayload):
    payout_id: str
    gross_received_paise: int = Field(ge=0)
    total_costs_paise: int = Field(ge=0)
    leader_fee_paise: int = Field(ge=0)
    total_member_payout_paise: int = Field(ge=0)
    retained_paise: int = Field(ge=0)
    reconciled: bool


class StatementDeliveredPayload(StrictPayload):
    statement_id: str
    payout_id: str
    member_id: str
    net_payout_paise: int = Field(ge=0)
    audio_ref: str | None = None
    channel: str


class VoteCastPayload(StrictPayload):
    vote_id: str
    payout_id: str
    member_id: str
    choice: str


class DisputeRaisedPayload(StrictPayload):
    dispute_id: str
    payout_id: str
    payout_line_id: str | None = None
    member_id: str
    reason: str


class DisputeResolvedPayload(StrictPayload):
    dispute_id: str
    payout_id: str
    resolution_note: str
    resolved_by: str
    adjustment_paise: int = 0


class PayoutApprovedPayload(StrictPayload):
    payout_id: str
    approve_votes: int = Field(ge=0)
    eligible_voters: int = Field(ge=1)
    held_lines: int = Field(ge=0)


class PayoutExportedPayload(StrictPayload):
    payout_id: str
    exported_lines: int = Field(ge=0)
    exported_total_paise: int = Field(ge=0)
    export_ref: str


class PaymentConfirmedPayload(StrictPayload):
    payout_id: str
    payout_line_id: str
    member_id: str
    amount_paise: int = Field(ge=0)
    confirmed_by: str


class CorrectionPayload(StrictPayload):
    original_entry_id: int
    original_hash: str
    original_event_type: str
    reason: str
    corrected_fields: dict[str, Any]


class ConsentGivenPayload(StrictPayload):
    consent_id: str
    member_id: str
    subject_type: str
    subject_id: str
    level: ConsentLevel


class ConsentWithdrawnPayload(StrictPayload):
    consent_id: str
    member_id: str
    subject_type: str
    subject_id: str
    reason: str = ""


EVENT_PAYLOAD_SCHEMAS: dict[LedgerEventType, type[StrictPayload]] = {
    LedgerEventType.ORDER_DRAFTED: OrderDraftedPayload,
    LedgerEventType.ORDER_CONFIRMED: OrderConfirmedPayload,
    LedgerEventType.QUOTE_ISSUED: QuoteIssuedPayload,
    LedgerEventType.QUOTE_ACCEPTED: QuoteAcceptedPayload,
    LedgerEventType.ALLOCATION_PROPOSED: AllocationProposedPayload,
    LedgerEventType.ALLOCATION_CONSENTED: AllocationConsentedPayload,
    LedgerEventType.MATERIAL_ISSUED: MaterialIssuedPayload,
    LedgerEventType.QA_SAMPLE_SUBMITTED: QASampleSubmittedPayload,
    LedgerEventType.QA_DECISION: QADecisionPayload,
    LedgerEventType.PROGRESS_LOGGED: ProgressLoggedPayload,
    LedgerEventType.RESCUE_PROPOSED: RescueProposedPayload,
    LedgerEventType.RESCUE_APPROVED: RescueApprovedPayload,
    LedgerEventType.EXPENSE_LOGGED: ExpenseLoggedPayload,
    LedgerEventType.EXPENSE_FLAGGED: ExpenseFlaggedPayload,
    LedgerEventType.DELIVERY_RECORDED: DeliveryRecordedPayload,
    LedgerEventType.BUYER_ACCEPTED: BuyerAcceptedPayload,
    LedgerEventType.BUYER_REJECTED: BuyerRejectedPayload,
    LedgerEventType.PAYMENT_RECEIVED: PaymentReceivedPayload,
    LedgerEventType.PAYOUT_COMPUTED: PayoutComputedPayload,
    LedgerEventType.STATEMENT_DELIVERED: StatementDeliveredPayload,
    LedgerEventType.VOTE_CAST: VoteCastPayload,
    LedgerEventType.DISPUTE_RAISED: DisputeRaisedPayload,
    LedgerEventType.DISPUTE_RESOLVED: DisputeResolvedPayload,
    LedgerEventType.PAYOUT_APPROVED: PayoutApprovedPayload,
    LedgerEventType.PAYOUT_EXPORTED: PayoutExportedPayload,
    LedgerEventType.PAYMENT_CONFIRMED: PaymentConfirmedPayload,
    LedgerEventType.CORRECTION: CorrectionPayload,
    LedgerEventType.CONSENT_GIVEN: ConsentGivenPayload,
    LedgerEventType.CONSENT_WITHDRAWN: ConsentWithdrawnPayload,
}
