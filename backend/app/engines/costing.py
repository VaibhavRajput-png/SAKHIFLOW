"""Order costing and underpricing alert engine (integer paise only, no floats)."""

from dataclasses import dataclass
from typing import Literal

LeaderFeeBase = Literal["order_value", "total_cost", "profit"]


def _ceil_div(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        raise ValueError("Denominator must be positive")
    if numerator <= 0:
        return 0
    return (numerator + denominator - 1) // denominator


def format_paise_as_rupees(paise: int) -> str:
    """Format integer paise as Rs X.YY using integer arithmetic only."""
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    return f"{sign}Rs {abs_p // 100}.{abs_p % 100:02d}"


@dataclass(frozen=True)
class MaterialCostItem:
    """Single material input in integer paise."""

    name: str
    quantity: int
    unit_cost_paise: int


@dataclass(frozen=True)
class CostingInput:
    """Pure inputs to the order costing engine."""

    materials: list[MaterialCostItem]
    labour_hours: int
    hourly_wage_paise: int
    waste_bps: int = 800
    power_lpg_paise: int = 0
    packaging_paise: int = 0
    transport_paise: int = 0
    other_paise: int = 0
    leader_fee_bps: int = 600
    leader_fee_base: LeaderFeeBase = "total_cost"
    target_margin_bps: int = 1500
    buyer_price_paise: int | None = None


@dataclass(frozen=True)
class CostingResult:
    """Deterministic costing breakdown and underpricing check (integer paise)."""

    materials_base_paise: int
    waste_paise: int
    materials_total_paise: int
    labour_paise: int
    direct_cost_paise: int
    leader_fee_paise: int
    total_cost_paise: int
    min_price_paise: int
    recommended_quote_paise: int
    expected_profit_paise: int
    underpricing_alert: bool
    expected_loss_paise: int
    explanation: str


def compute_costing(inp: CostingInput) -> CostingResult:
    """Compute order cost, minimum price, recommended quote, and underpricing alert."""
    if inp.waste_bps < 0 or inp.leader_fee_bps < 0 or inp.target_margin_bps < 0:
        raise ValueError("Basis points cannot be negative")
    if inp.leader_fee_bps + inp.target_margin_bps >= 10_000:
        raise ValueError("Leader fee plus target margin must be below 10000 bps (100%)")

    materials_base_paise = sum(m.quantity * m.unit_cost_paise for m in inp.materials)
    waste_paise = _ceil_div(materials_base_paise * inp.waste_bps, 10_000)
    materials_total_paise = materials_base_paise + waste_paise
    labour_paise = inp.labour_hours * inp.hourly_wage_paise

    direct_cost_paise = (
        materials_total_paise
        + labour_paise
        + inp.power_lpg_paise
        + inp.packaging_paise
        + inp.transport_paise
        + inp.other_paise
    )

    if inp.leader_fee_base == "total_cost":
        leader_fee_at_cost = (direct_cost_paise * inp.leader_fee_bps) // 10_000
        total_cost_paise = direct_cost_paise + leader_fee_at_cost
        min_price_paise = total_cost_paise
        recommended_quote_paise = _ceil_div(
            total_cost_paise * 10_000,
            10_000 - inp.target_margin_bps,
        )
        leader_fee_paise = leader_fee_at_cost
    elif inp.leader_fee_base == "order_value":
        min_price_paise = _ceil_div(direct_cost_paise * 10_000, 10_000 - inp.leader_fee_bps)
        recommended_quote_paise = _ceil_div(
            direct_cost_paise * 10_000,
            10_000 - inp.leader_fee_bps - inp.target_margin_bps,
        )
        eval_price = (
            inp.buyer_price_paise if inp.buyer_price_paise is not None else recommended_quote_paise
        )
        leader_fee_paise = (eval_price * inp.leader_fee_bps) // 10_000
        total_cost_paise = direct_cost_paise + leader_fee_paise
    elif inp.leader_fee_base == "profit":
        min_price_paise = direct_cost_paise
        recommended_quote_paise = _ceil_div(
            direct_cost_paise * 10_000,
            10_000 - inp.target_margin_bps,
        )
        eval_price = (
            inp.buyer_price_paise if inp.buyer_price_paise is not None else recommended_quote_paise
        )
        gross_surplus = max(0, eval_price - direct_cost_paise)
        leader_fee_paise = (gross_surplus * inp.leader_fee_bps) // 10_000
        total_cost_paise = direct_cost_paise + leader_fee_paise
    else:
        raise ValueError(f"Unsupported leader_fee_base: {inp.leader_fee_base}")

    evaluated_price = (
        inp.buyer_price_paise if inp.buyer_price_paise is not None else recommended_quote_paise
    )
    expected_profit_paise = evaluated_price - total_cost_paise

    underpricing_alert = (
        inp.buyer_price_paise is not None and inp.buyer_price_paise < min_price_paise
    )
    expected_loss_paise = (
        max(0, min_price_paise - inp.buyer_price_paise)
        if underpricing_alert and inp.buyer_price_paise is not None
        else 0
    )

    explanation_parts = [
        f"Direct production cost is {format_paise_as_rupees(direct_cost_paise)} "
        f"(materials {format_paise_as_rupees(materials_total_paise)} including waste, "
        f"labour {format_paise_as_rupees(labour_paise)}).",
        f"Leader fee ({inp.leader_fee_bps // 100}% on {inp.leader_fee_base}) is "
        f"{format_paise_as_rupees(leader_fee_paise)}; total cost is "
        f"{format_paise_as_rupees(total_cost_paise)}.",
        f"Minimum break-even price is {format_paise_as_rupees(min_price_paise)}; "
        f"recommended quote is {format_paise_as_rupees(recommended_quote_paise)}.",
    ]
    if underpricing_alert and inp.buyer_price_paise is not None:
        explanation_parts.append(
            f"UNDERPRICING ALERT: Buyer offer {format_paise_as_rupees(inp.buyer_price_paise)} "
            f"is below break-even; expected loss is {format_paise_as_rupees(expected_loss_paise)}."
        )

    return CostingResult(
        materials_base_paise=materials_base_paise,
        waste_paise=waste_paise,
        materials_total_paise=materials_total_paise,
        labour_paise=labour_paise,
        direct_cost_paise=direct_cost_paise,
        leader_fee_paise=leader_fee_paise,
        total_cost_paise=total_cost_paise,
        min_price_paise=min_price_paise,
        recommended_quote_paise=recommended_quote_paise,
        expected_profit_paise=expected_profit_paise,
        underpricing_alert=underpricing_alert,
        expected_loss_paise=expected_loss_paise,
        explanation=" ".join(explanation_parts),
    )
