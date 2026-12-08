"""Member payout engine with largest-remainder rounding and exact paisa reconciliation."""

from dataclasses import dataclass

from app.engines.costing import format_paise_as_rupees


def largest_remainder_allocate(total: int, weights: list[int]) -> list[int]:
    """Distribute integer `total` across `weights` using Hamilton largest-remainder method."""
    if total < 0:
        raise ValueError("Total to allocate must be non-negative")
    if not weights:
        return []
    if any(w < 0 for w in weights):
        raise ValueError("Weights must be non-negative")

    weight_sum = sum(weights)
    effective_weights = [1] * len(weights) if weight_sum == 0 else weights
    effective_sum = sum(effective_weights)

    quotients: list[int] = []
    remainders: list[tuple[int, int]] = []
    for idx, w in enumerate(effective_weights):
        product = total * w
        q = product // effective_sum
        r = product % effective_sum
        quotients.append(q)
        remainders.append((r, -idx))

    shortfall = total - sum(quotients)
    remainders.sort(reverse=True)
    for _, neg_idx in remainders[:shortfall]:
        quotients[-neg_idx] += 1

    return quotients


@dataclass(frozen=True)
class MemberPayoutInput:
    """Work and deduction inputs for one member (all money in integer paise)."""

    member_id: str
    pieces_done: int
    piece_rate_paise: int
    rescue_pieces: int = 0
    rescue_rate_paise: int = 0
    rework_cost_paise: int = 0
    advance_deduction_paise: int = 0


@dataclass(frozen=True)
class PayoutLineResult:
    """Computed payout line for one member (integer paise)."""

    member_id: str
    pieces_done: int
    piece_rate_earnings_paise: int
    rescue_bonus_paise: int
    rework_deduction_paise: int
    advance_deduction_paise: int
    shared_cost_share_paise: int
    net_payout_paise: int


@dataclass(frozen=True)
class PayoutResult:
    """Full order payout result with paisa-exact reconciliation proof."""

    gross_payment_paise: int
    total_costs_paise: int
    leader_fee_paise: int
    total_member_payout_paise: int
    retained_paise: int
    lines: list[PayoutLineResult]
    reconciliation_ok: bool
    scaled_to_pool: bool
    explanation: str


def compute_payout(
    *,
    gross_payment_paise: int,
    members: list[MemberPayoutInput],
    shared_costs_paise: int = 0,
    leader_fee_paise: int = 0,
    rework_member_share_bps: int = 7000,
    retention_bps: int = 0,
) -> PayoutResult:
    """Compute member payouts with rework split, largest-remainder rounding, and proof."""
    if gross_payment_paise < 0 or shared_costs_paise < 0 or leader_fee_paise < 0:
        raise ValueError("Money amounts must be non-negative")
    if not (0 <= rework_member_share_bps <= 10_000):
        raise ValueError("rework_member_share_bps must be between 0 and 10000")
    if not (0 <= retention_bps <= 10_000):
        raise ValueError("retention_bps must be between 0 and 10000")

    member_rework_deductions: list[int] = []
    group_rework_costs: list[int] = []
    raw_nets: list[int] = []
    piece_earnings_list: list[int] = []
    rescue_bonuses: list[int] = []
    work_weights: list[int] = []

    for m in members:
        piece_earnings = m.pieces_done * m.piece_rate_paise
        rescue_bonus = m.rescue_pieces * m.rescue_rate_paise
        member_rework = (m.rework_cost_paise * rework_member_share_bps) // 10_000
        group_rework = m.rework_cost_paise - member_rework
        raw_net = max(
            0,
            piece_earnings + rescue_bonus - member_rework - m.advance_deduction_paise,
        )
        piece_earnings_list.append(piece_earnings)
        rescue_bonuses.append(rescue_bonus)
        member_rework_deductions.append(member_rework)
        group_rework_costs.append(group_rework)
        raw_nets.append(raw_net)
        work_weights.append(max(1, m.pieces_done + m.rescue_pieces))

    total_costs_unbounded = shared_costs_paise + sum(group_rework_costs)
    actual_costs_paise = min(gross_payment_paise, total_costs_unbounded)
    remaining_after_costs = gross_payment_paise - actual_costs_paise
    actual_fee_paise = min(remaining_after_costs, leader_fee_paise)
    available_after_fee = remaining_after_costs - actual_fee_paise
    retention_floor = (available_after_fee * retention_bps) // 10_000
    distributable_pool = available_after_fee - retention_floor

    raw_total = sum(raw_nets)
    scaled_to_pool = raw_total > distributable_pool
    if scaled_to_pool:
        final_nets = largest_remainder_allocate(distributable_pool, raw_nets)
    else:
        final_nets = raw_nets

    shared_cost_shares = largest_remainder_allocate(shared_costs_paise, work_weights)
    total_member_payout_paise = sum(final_nets)
    retained_paise = (
        gross_payment_paise - actual_costs_paise - actual_fee_paise - total_member_payout_paise
    )

    lines: list[PayoutLineResult] = []
    for idx, m in enumerate(members):
        lines.append(
            PayoutLineResult(
                member_id=m.member_id,
                pieces_done=m.pieces_done + m.rescue_pieces,
                piece_rate_earnings_paise=piece_earnings_list[idx],
                rescue_bonus_paise=rescue_bonuses[idx],
                rework_deduction_paise=member_rework_deductions[idx],
                advance_deduction_paise=m.advance_deduction_paise,
                shared_cost_share_paise=shared_cost_shares[idx],
                net_payout_paise=final_nets[idx],
            )
        )

    reconciliation_ok = (
        gross_payment_paise
        == actual_costs_paise + actual_fee_paise + total_member_payout_paise + retained_paise
    )

    explanation = (
        f"Buyer payment {format_paise_as_rupees(gross_payment_paise)} reconciles to "
        f"costs {format_paise_as_rupees(actual_costs_paise)} + "
        f"leader fee {format_paise_as_rupees(actual_fee_paise)} + "
        f"member payouts {format_paise_as_rupees(total_member_payout_paise)} + "
        f"group retained {format_paise_as_rupees(retained_paise)}."
    )
    if scaled_to_pool:
        explanation += " Member payouts were proportionally scaled to fit the net pool."

    return PayoutResult(
        gross_payment_paise=gross_payment_paise,
        total_costs_paise=actual_costs_paise,
        leader_fee_paise=actual_fee_paise,
        total_member_payout_paise=total_member_payout_paise,
        retained_paise=retained_paise,
        lines=lines,
        reconciliation_ok=reconciliation_ok,
        scaled_to_pool=scaled_to_pool,
        explanation=explanation,
    )
