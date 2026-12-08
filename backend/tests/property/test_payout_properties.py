"""Property-based tests proving paisa-exact payout reconciliation and rounding."""

from hypothesis import given
from hypothesis import strategies as st

from app.engines.payout import MemberPayoutInput, compute_payout, largest_remainder_allocate


@given(
    total=st.integers(min_value=0, max_value=10_000_000),
    weights=st.lists(st.integers(min_value=0, max_value=10_000), min_size=1, max_size=30),
)
def test_largest_remainder_conserves_exact_paise(total: int, weights: list[int]) -> None:
    """Largest-remainder rounding never creates or loses a single paisa."""
    allocated = largest_remainder_allocate(total, weights)
    assert len(allocated) == len(weights)
    assert all(x >= 0 for x in allocated)
    assert sum(allocated) == total


@given(
    gross_payment=st.integers(min_value=0, max_value=50_000_000),
    shared_costs=st.integers(min_value=0, max_value=10_000_000),
    leader_fee=st.integers(min_value=0, max_value=5_000_000),
    rework_bps=st.integers(min_value=0, max_value=10_000),
    retention_bps=st.integers(min_value=0, max_value=5_000),
    member_specs=st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=500),
            st.integers(min_value=0, max_value=50_000),
            st.integers(min_value=0, max_value=100),
            st.integers(min_value=0, max_value=50_000),
            st.integers(min_value=0, max_value=100_000),
            st.integers(min_value=0, max_value=200_000),
        ),
        min_size=1,
        max_size=20,
    ),
)
def test_payout_reconciles_to_exact_paisa(
    gross_payment: int,
    shared_costs: int,
    leader_fee: int,
    rework_bps: int,
    retention_bps: int,
    member_specs: list[tuple[int, int, int, int, int, int]],
) -> None:
    """Buyer payment always equals costs + fee + member payouts + retained to the paisa."""
    members = [
        MemberPayoutInput(
            member_id=f"m_{idx}",
            pieces_done=pieces,
            piece_rate_paise=rate,
            rescue_pieces=rescue,
            rescue_rate_paise=rescue_rate,
            rework_cost_paise=rework,
            advance_deduction_paise=advance,
        )
        for idx, (pieces, rate, rescue, rescue_rate, rework, advance) in enumerate(member_specs)
    ]

    result = compute_payout(
        gross_payment_paise=gross_payment,
        members=members,
        shared_costs_paise=shared_costs,
        leader_fee_paise=leader_fee,
        rework_member_share_bps=rework_bps,
        retention_bps=retention_bps,
    )

    assert result.reconciliation_ok is True
    assert (
        result.total_costs_paise
        + result.leader_fee_paise
        + result.total_member_payout_paise
        + result.retained_paise
        == gross_payment
    )
    assert all(line.net_payout_paise >= 0 for line in result.lines)
    assert sum(line.net_payout_paise for line in result.lines) == result.total_member_payout_paise
