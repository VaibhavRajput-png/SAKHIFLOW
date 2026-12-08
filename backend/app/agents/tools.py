"""LLM-powered tool definitions that return unconfirmed proposals (never write ledger)."""

from pydantic import BaseModel, Field

from app.voice.numbers import parse_numbers
from app.voice.protocols import LLMProvider, OCRProvider


class OrderDraftProposal(BaseModel):
    """Structured order draft proposed from a WhatsApp/voice message."""

    title: str
    quantity: int = Field(gt=0)
    unit_piece_rate_paise: int = Field(ge=0)
    deadline_days: int = Field(gt=0)
    required_skill: str = "stitching"
    requires_leader_confirmation: bool = True


class ProgressProposal(BaseModel):
    """Unconfirmed progress count proposed from a voice transcript."""

    quantity: int = Field(gt=0)
    confidence: float = Field(ge=0.0, le=1.0)
    matched_text: str
    requires_member_confirmation: bool = True


class ExpenseProposal(BaseModel):
    """Unconfirmed expense extracted from a receipt photo."""

    vendor: str
    category: str
    amount_paise: int = Field(ge=0)
    invoice_number: str = ""
    requires_leader_confirmation: bool = True


class RescueProposal(BaseModel):
    """Proposed rescue reassignment when a member falls behind."""

    order_line_id: str
    from_member_id: str | None = None
    to_member_id: str
    quantity: int = Field(gt=0)
    reason: str
    requires_leader_approval: bool = True


def propose_order_draft(llm: LLMProvider, message_text: str) -> OrderDraftProposal:
    """Use LLMProvider.chat_json to extract an unconfirmed order draft proposal."""
    schema = OrderDraftProposal.model_json_schema()
    raw = llm.chat_json(
        system="Extract an SHG production order draft into JSON.",
        user=message_text,
        json_schema=schema,
    )
    return OrderDraftProposal(**raw, requires_leader_confirmation=True)


def propose_progress_from_transcript(
    transcript: str, language: str = "hi"
) -> ProgressProposal | None:
    """Extract the top-ranked integer progress count from a transcript without writing ledger."""
    parses = parse_numbers(transcript, language)
    if not parses:
        return None
    top = parses[0]
    qty = int(round(top.value))
    if qty <= 0:
        return None
    return ProgressProposal(
        quantity=qty,
        confidence=top.confidence,
        matched_text=top.matched_text,
        requires_member_confirmation=True,
    )


def propose_expense_from_receipt(ocr: OCRProvider, image_ref: str) -> ExpenseProposal:
    """Extract an unconfirmed expense proposal from a receipt image."""
    result = ocr.extract_bill(image_ref)
    fields = result.fields
    return ExpenseProposal(
        vendor=str(fields.get("vendor", "Unknown Vendor")),
        category=str(fields.get("category", "other")),
        amount_paise=int(fields.get("amount_paise", 0)),
        invoice_number=str(fields.get("invoice_number", "")),
        requires_leader_confirmation=True,
    )


def propose_rescue_reassignment(
    *,
    order_line_id: str,
    from_member_id: str | None,
    to_member_id: str,
    quantity: int,
    reason: str,
) -> RescueProposal:
    """Return a rescue proposal requiring explicit leader approval."""
    return RescueProposal(
        order_line_id=order_line_id,
        from_member_id=from_member_id,
        to_member_id=to_member_id,
        quantity=quantity,
        reason=reason,
        requires_leader_approval=True,
    )
