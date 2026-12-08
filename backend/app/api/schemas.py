"""Pydantic v2 request and response schemas for the SakhiFlow REST API."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorBody


class OTPRequest(BaseModel):
    phone_number: str


class OTPRequestResponse(BaseModel):
    phone_number: str
    sent: bool
    dev_hint: str | None = None


class OTPVerifyRequest(BaseModel):
    phone_number: str
    otp_code: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    user_id: str
    shg_id: str | None = None
    member_id: str | None = None


class UserMeResponse(BaseModel):
    user_id: str
    phone_number: str
    role: str
    shg_id: str | None = None
    member_id: str | None = None


class SHGCreateRequest(BaseModel):
    name: str
    village: str = ""
    district: str = ""
    state: str = ""
    primary_language: str = "hi"


class SHGResponse(BaseModel):
    id: str
    name: str
    village: str
    district: str
    state: str
    primary_language: str


class MemberResponse(BaseModel):
    id: str
    shg_id: str
    name: str
    role_in_shg: str
    language: str
    channel_preference: str
    daily_capacity: int
    skills: list[str]
    availability_days: int
    current_load: int
    is_active: bool


class OrderLineCreate(BaseModel):
    sku: str
    description: str
    quantity: int = Field(gt=0)
    unit_piece_rate_paise: int = Field(ge=0)
    required_skill: str = "stitching"


class OrderCreateRequest(BaseModel):
    shg_id: str
    buyer_id: str
    title: str
    deadline_days: int = Field(gt=0, default=14)
    agreed_price_paise: int = Field(ge=0, default=0)
    lines: list[OrderLineCreate] = Field(min_length=1)


class OrderDraftFromMessageRequest(BaseModel):
    shg_id: str
    buyer_id: str
    message_text: str


class OrderConfirmRequest(BaseModel):
    agreed_price_paise: int = Field(ge=0)


class OrderLineResponse(BaseModel):
    id: str
    sku: str
    description: str
    quantity: int
    unit_piece_rate_paise: int
    required_skill: str
    completed_quantity: int
    rejected_quantity: int


class OrderResponse(BaseModel):
    id: str
    shg_id: str
    buyer_id: str
    title: str
    status: str
    deadline_days: int
    agreed_price_paise: int
    total_cost_paise: int
    leader_fee_paise: int
    lines: list[OrderLineResponse] = Field(default_factory=list)


class QuoteMaterialInput(BaseModel):
    name: str
    quantity: int = Field(ge=0)
    unit_cost_paise: int = Field(ge=0)


class QuoteCreateRequest(BaseModel):
    materials: list[QuoteMaterialInput]
    labour_hours: int = Field(ge=0)
    hourly_wage_paise: int = Field(ge=0)
    waste_bps: int = 800
    power_lpg_paise: int = 0
    packaging_paise: int = 0
    transport_paise: int = 0
    other_paise: int = 0
    leader_fee_bps: int = 600
    leader_fee_base: str = "total_cost"
    target_margin_bps: int = 1500
    buyer_price_paise: int | None = None


class QuoteResponse(BaseModel):
    id: str
    order_id: str
    version: int
    total_cost_paise: int
    min_price_paise: int
    recommended_price_paise: int
    buyer_price_paise: int
    expected_profit_paise: int
    underpricing_alert: bool
    underpricing_loss_paise: int
    explanation: str


class AllocationConsentRequest(BaseModel):
    allocation_id: str
    member_id: str
    accepted: bool
    pin: str | None = None


class ProgressLogRequest(BaseModel):
    order_line_id: str
    member_id: str
    quantity: int = Field(gt=0)
    source: str = "api"
    confirmation_id: str | None = None


class MaterialIssueRequest(BaseModel):
    material_name: str
    unit: str = "units"
    member_id: str | None = None
    issued_qty: int = Field(ge=0)
    returned_qty: int = Field(ge=0, default=0)
    used_qty: int = Field(ge=0, default=0)
    unit_cost_paise: int = Field(ge=0, default=0)


class QACheckRequest(BaseModel):
    order_line_id: str | None = None
    member_id: str | None = None
    sample_ref: str
    decision: str = "passed"
    defect_count: int = Field(ge=0, default=0)
    rework_cost_paise: int = Field(ge=0, default=0)
    notes: str = ""


class RescueRequest(BaseModel):
    order_line_id: str
    from_member_id: str | None = None
    to_member_id: str
    quantity: int = Field(gt=0)
    rescue_rate_paise: int = Field(ge=0, default=6000)
    reason: str = "Schedule rescue"


class ExpenseCreateRequest(BaseModel):
    category: str
    amount_paise: int = Field(ge=0)
    description: str = ""
    receipt_ref: str | None = None
    flag_reason: str | None = None


class PayoutComputeRequest(BaseModel):
    gross_received_paise: int = Field(ge=0)
    shared_costs_paise: int = Field(ge=0, default=0)
    leader_fee_paise: int = Field(ge=0, default=0)
    rework_member_share_bps: int = 7000
    retention_bps: int = 0
    advances_by_member: dict[str, int] = Field(default_factory=dict)
    open_voting: bool = True


class PayoutVoteRequest(BaseModel):
    member_id: str
    choice: str
    pin: str | None = None


class PayoutDisputeRequest(BaseModel):
    member_id: str
    reason: str
    payout_line_id: str | None = None


class PayoutExportRequest(BaseModel):
    enforce_objection_window: bool = False
    allow_partial_with_holds: bool = True


class PayoutConfirmReceiptRequest(BaseModel):
    payout_line_id: str


class SimulatorInboundRequest(BaseModel):
    sender_phone: str
    kind: str = "voice"
    payload_ref: str = ""
    text: str = ""
    idempotency_key: str
    order_id: str | None = None


class SimulatorKeypadRequest(BaseModel):
    sender_phone: str
    digits: str
    idempotency_key: str
    order_id: str | None = None


class PaginatedResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[Any]
    next_offset: int | None = None


class ThreadEventItem(BaseModel):
    id: int
    seq: int
    event_type: str
    actor_id: str
    consent_level: str
    created_at: str
    payload: dict[str, Any]
    audio_refs: list[str] = Field(default_factory=list)


class MemberRecordResponse(BaseModel):
    member_id: str
    name: str
    earned_paise: int
    received_paise: int
    pending_paise: int
    pieces_completed: int
    updated_at: datetime | None = None
