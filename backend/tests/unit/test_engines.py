"""Unit tests for all Phase 1 engines including the 500-bag / 15-women demo."""

from app.engines import (
    AllocationLineInput,
    AllocationMemberInput,
    CostingInput,
    MaterialCostItem,
    MemberPayoutInput,
    ReceivableInvoice,
    allocate_order,
    analyze_receivables,
    assess_delay_risk,
    audit_bom_consumption,
    compute_costing,
    compute_material_balance,
    compute_payout,
)


def test_costing_500_cotton_bags_and_underpricing_alert() -> None:
    """500 cotton bags costing example with 8% waste, 6% leader fee, and underpricing alert."""
    materials = [
        MaterialCostItem(name="cotton_fabric_meters", quantity=500, unit_cost_paise=4500),
        MaterialCostItem(name="thread_and_handles", quantity=500, unit_cost_paise=1200),
    ]
    # Base materials = 500 * 5700 = 2,850,000 paise (Rs 28,500)
    # Waste 8% = 228,000 paise -> materials_total = 3,078,000 paise
    # Labour: 250 hrs * 8000 paise/hr = 2,000,000 paise (Rs 20,000)
    # Power/packaging/transport = 350,000 paise -> direct = 5,428,000 paise
    res_ok = compute_costing(
        CostingInput(
            materials=materials,
            labour_hours=250,
            hourly_wage_paise=8000,
            waste_bps=800,
            power_lpg_paise=100_000,
            packaging_paise=100_000,
            transport_paise=150_000,
            leader_fee_bps=600,
            leader_fee_base="total_cost",
            target_margin_bps=1500,
            buyer_price_paise=7_000_000,
        )
    )
    assert res_ok.materials_base_paise == 2_850_000
    assert res_ok.waste_paise == 228_000
    assert res_ok.direct_cost_paise == 5_428_000
    assert not res_ok.underpricing_alert
    assert res_ok.expected_loss_paise == 0
    assert res_ok.recommended_quote_paise >= res_ok.min_price_paise

    # Underpriced offer (Rs 50,000 = 5,000,000 paise)
    res_low = compute_costing(
        CostingInput(
            materials=materials,
            labour_hours=250,
            hourly_wage_paise=8000,
            power_lpg_paise=100_000,
            packaging_paise=100_000,
            transport_paise=150_000,
            leader_fee_base="order_value",
            buyer_price_paise=5_000_000,
        )
    )
    assert res_low.underpricing_alert is True
    assert res_low.expected_loss_paise > 0
    assert "UNDERPRICING ALERT" in res_low.explanation

    # Profit-base leader fee mode
    res_profit = compute_costing(
        CostingInput(
            materials=materials,
            labour_hours=250,
            hourly_wage_paise=8000,
            leader_fee_base="profit",
            buyer_price_paise=6_500_000,
        )
    )
    assert res_profit.leader_fee_paise > 0


def test_allocator_500_bags_15_women() -> None:
    """Allocate 500 cotton bags across 15 SHG women respecting skills, capacity, and caps."""
    lines = [
        AllocationLineInput(
            line_id="bag-body",
            quantity=350,
            required_skill="stitching",
            material_group="canvas",
        ),
        AllocationLineInput(
            line_id="bag-print",
            quantity=150,
            required_skill="printing",
            material_group="ink",
        ),
    ]
    members = []
    for i in range(1, 16):
        skills = ["stitching", "printing"] if i <= 6 else ["stitching"]
        cap = 50 if i <= 3 else None
        members.append(
            AllocationMemberInput(
                member_id=f"m{i}",
                name=f"Member {i}",
                daily_capacity=5,
                skills=skills,
                available_days=10,
                current_load=2 if i % 3 == 0 else 0,
                share_cap_qty=cap,
            )
        )

    plan = allocate_order(lines=lines, members=members, deadline_days=10)
    assert plan.feasible is True
    assert plan.predicted_lateness_days == 0
    total_body = sum(a.assigned_qty for a in plan.allocations if a.order_line_id == "bag-body")
    total_print = sum(a.assigned_qty for a in plan.allocations if a.order_line_id == "bag-print")
    assert total_body == 350
    assert total_print == 150
    assert len(plan.binding_constraints) >= 1
    assert "500 pieces" in plan.explanation


def test_payout_demo_with_rescue_and_rework_split() -> None:
    """Payout for 15 women with rescue pieces, 70/30 rework split, and advances."""
    members = [
        MemberPayoutInput(
            member_id=f"m{i}",
            pieces_done=30 if i <= 10 else 40,
            piece_rate_paise=5000,
            rescue_pieces=10 if i == 1 else 0,
            rescue_rate_paise=6000,
            rework_cost_paise=10000 if i == 2 else 0,
            advance_deduction_paise=20000 if i == 3 else 0,
        )
        for i in range(1, 16)
    ]
    res = compute_payout(
        gross_payment_paise=4_000_000,
        members=members,
        shared_costs_paise=350_000,
        leader_fee_paise=240_000,
        rework_member_share_bps=7000,
    )
    assert res.reconciliation_ok is True
    assert (
        res.gross_payment_paise
        == res.total_costs_paise
        + res.leader_fee_paise
        + res.total_member_payout_paise
        + res.retained_paise
    )
    # m2 rework: 70% of 10000 = 7000 member deduction, 3000 group cost
    m2_line = next(line for line in res.lines if line.member_id == "m2")
    assert m2_line.rework_deduction_paise == 7000
    assert res.total_costs_paise == 350_000 + 3000


def test_material_bom_delay_and_receivables() -> None:
    """Verify material balance, BOM audit, delay risk, and receivables engines."""
    mat = compute_material_balance(
        material_name="cotton_fabric_m",
        issued_qty=550,
        returned_qty=30,
        used_qty=510,
    )
    assert mat.unaccounted_qty == 10
    assert mat.status == "unreturned"

    bom = audit_bom_consumption(
        material_name="thread_cones",
        historical_per_unit=[1.0, 1.05, 0.98, 1.02, 1.01, 0.99],
        observed_per_unit=1.45,
        z_threshold=2.5,
    )
    assert bom.flagged is True
    assert "thread_cones" in bom.explanation

    risk = assess_delay_risk(
        total_units=500,
        completed_units=200,
        remaining_days=3,
        active_daily_capacity=75,
    )
    assert risk.risk_tier == "high"
    assert risk.remaining_units == 300

    aging = analyze_receivables(
        [
            ReceivableInvoice("o1", "GreenCo", 500_000, 5),
            ReceivableInvoice("o2", "EcoMart", 900_000, 35),
        ]
    )
    assert aging.total_outstanding_paise == 1_400_000
    assert aging.bucket_0_7_paise == 500_000
    assert aging.bucket_31_60_paise == 900_000
    assert aging.overdue_count == 2
