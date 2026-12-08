"""Receivables aging engine (integer paise only, no floats)."""

from dataclasses import dataclass

from app.engines.costing import format_paise_as_rupees


@dataclass(frozen=True)
class ReceivableInvoice:
    """Outstanding buyer invoice in integer paise."""

    order_id: str
    buyer_name: str
    amount_due_paise: int
    days_past_due: int


@dataclass(frozen=True)
class ReceivablesAgingResult:
    """Bucketed buyer receivables aging summary in integer paise."""

    total_outstanding_paise: int
    bucket_0_7_paise: int
    bucket_8_30_paise: int
    bucket_31_60_paise: int
    bucket_60_plus_paise: int
    overdue_count: int
    explanation: str


def analyze_receivables(invoices: list[ReceivableInvoice]) -> ReceivablesAgingResult:
    """Bucket outstanding buyer receivables into 0-7, 8-30, 31-60, and 60+ days."""
    b0_7 = 0
    b8_30 = 0
    b31_60 = 0
    b60_plus = 0
    overdue_count = 0

    for inv in invoices:
        if inv.amount_due_paise <= 0:
            continue
        if inv.days_past_due > 0:
            overdue_count += 1
        if inv.days_past_due <= 7:
            b0_7 += inv.amount_due_paise
        elif inv.days_past_due <= 30:
            b8_30 += inv.amount_due_paise
        elif inv.days_past_due <= 60:
            b31_60 += inv.amount_due_paise
        else:
            b60_plus += inv.amount_due_paise

    total = b0_7 + b8_30 + b31_60 + b60_plus
    explanation = (
        f"Total buyer receivables: {format_paise_as_rupees(total)} across "
        f"{overdue_count} overdue invoice(s) "
        f"(0-7d: {format_paise_as_rupees(b0_7)}, 8-30d: {format_paise_as_rupees(b8_30)}, "
        f"31-60d: {format_paise_as_rupees(b31_60)}, 60+d: {format_paise_as_rupees(b60_plus)})."
    )
    return ReceivablesAgingResult(
        total_outstanding_paise=total,
        bucket_0_7_paise=b0_7,
        bucket_8_30_paise=b8_30,
        bucket_31_60_paise=b31_60,
        bucket_60_plus_paise=b60_plus,
        overdue_count=overdue_count,
        explanation=explanation,
    )
