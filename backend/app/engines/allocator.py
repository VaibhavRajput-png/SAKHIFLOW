"""Work allocation engine using OR-Tools CP-SAT with lexicographic objectives."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AllocationLineInput:
    """Order line demand and skill/material requirements."""

    line_id: str
    quantity: int
    required_skill: str
    material_group: str = "default"


@dataclass(frozen=True)
class AllocationMemberInput:
    """Member capacity, skills, current load, availability, and share cap."""

    member_id: str
    name: str
    daily_capacity: int
    skills: list[str]
    available_days: int
    current_load: int = 0
    share_cap_qty: int | None = None
    home_cluster: str = "main"


@dataclass(frozen=True)
class MemberLineAllocation:
    """Assigned quantity for a (member, order_line) pair."""

    member_id: str
    order_line_id: str
    assigned_qty: int


@dataclass(frozen=True)
class AllocationPlanResult:
    """Allocation plan, predicted lateness, binding constraints, and explanation."""

    feasible: bool
    solver_backend: str
    allocations: list[MemberLineAllocation]
    predicted_lateness_days: int
    fairness_spread_pct: int
    material_movements: int
    binding_constraints: list[str] = field(default_factory=list)
    explanation: str = ""


def _build_binding_constraints(
    lines: list[AllocationLineInput],
    members: list[AllocationMemberInput],
    deadline_days: int,
    assigned_by_member: dict[str, int],
    max_days_used: int,
) -> list[str]:
    constraints: list[str] = []
    for line in lines:
        eligible = [
            m
            for m in members
            if line.required_skill in m.skills and m.available_days > 0 and m.daily_capacity > 0
        ]
        if len(eligible) < len(members):
            constraints.append(
                f"Skill '{line.required_skill}' restricted line '{line.line_id}' "
                f"to {len(eligible)} of {len(members)} members."
            )

    for m in members:
        max_cap = m.daily_capacity * max(0, m.available_days)
        cap_limit = min(max_cap, m.share_cap_qty) if m.share_cap_qty is not None else max_cap
        qty = assigned_by_member.get(m.member_id, 0)
        if m.share_cap_qty is not None and qty >= m.share_cap_qty > 0:
            constraints.append(f"Member {m.name} reached share cap of {m.share_cap_qty} pieces.")
        elif cap_limit > 0 and qty >= cap_limit:
            constraints.append(f"Member {m.name} reached full capacity of {cap_limit} pieces.")

    if max_days_used > deadline_days:
        constraints.append(
            f"Deadline overrun: minimum predicted completion is {max_days_used} days "
            f"vs {deadline_days}-day deadline."
        )
    elif max_days_used == deadline_days and deadline_days > 0:
        constraints.append(f"Zero schedule slack against {deadline_days}-day deadline.")

    return constraints


def _solve_with_ortools(
    lines: list[AllocationLineInput],
    members: list[AllocationMemberInput],
    deadline_days: int,
) -> AllocationPlanResult:
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    num_m = len(members)
    num_l = len(lines)

    x: dict[tuple[int, int], cp_model.IntVar] = {}
    used_group: dict[tuple[int, str], cp_model.IntVar] = {}

    material_groups = sorted({line.material_group for line in lines})

    for mi, m in enumerate(members):
        max_member_cap = max(0, m.daily_capacity * m.available_days)
        if m.share_cap_qty is not None:
            max_member_cap = min(max_member_cap, m.share_cap_qty)
        for li, line in enumerate(lines):
            eligible = (
                line.required_skill in m.skills
                and m.available_days > 0
                and m.daily_capacity > 0
                and max_member_cap > 0
            )
            ub = min(line.quantity, max_member_cap) if eligible else 0
            x[(mi, li)] = model.new_int_var(0, ub, f"x_{mi}_{li}")

        for grp in material_groups:
            used_group[(mi, grp)] = model.new_bool_var(f"grp_{mi}_{grp}")

    # Demand satisfaction
    for li, line in enumerate(lines):
        model.add(sum(x[(mi, li)] for mi in range(num_m)) == line.quantity)

    # Member capacity, share cap, and utilization (scaled 0..1000)
    util_vars: list[cp_model.IntVar] = []
    days_vars: list[cp_model.IntVar] = []
    total_demand = sum(line.quantity for line in lines)
    max_possible_days = max(deadline_days, 1) + total_demand + 10

    for mi, m in enumerate(members):
        max_member_cap = max(0, m.daily_capacity * m.available_days)
        cap_limit = (
            min(max_member_cap, m.share_cap_qty) if m.share_cap_qty is not None else max_member_cap
        )
        member_total = sum(x[(mi, li)] for li in range(num_l))
        model.add(member_total <= cap_limit)

        for grp in material_groups:
            grp_qty = sum(
                x[(mi, li)] for li, line in enumerate(lines) if line.material_group == grp
            )
            model.add(grp_qty <= cap_limit * used_group[(mi, grp)])
            model.add(grp_qty >= used_group[(mi, grp)])

        if m.daily_capacity > 0 and m.available_days > 0:
            d_var = model.new_int_var(0, max_possible_days, f"days_{mi}")
            # d_var * daily_capacity >= current_load + member_total
            model.add(d_var * m.daily_capacity >= m.current_load + member_total)
            days_vars.append(d_var)

            u_var = model.new_int_var(0, 1000, f"util_{mi}")
            if cap_limit > 0:
                model.add(u_var * cap_limit <= member_total * 1000)
                model.add(u_var * cap_limit >= member_total * 1000 - (cap_limit - 1))
            else:
                model.add(u_var == 0)
            util_vars.append(u_var)

    max_days = model.new_int_var(0, max_possible_days, "max_days")
    if days_vars:
        model.add_max_equality(max_days, days_vars)
    else:
        model.add(max_days == 0)

    lateness = model.new_int_var(0, max_possible_days, "lateness")
    model.add(lateness >= max_days - deadline_days)
    model.add(lateness >= 0)

    max_util = model.new_int_var(0, 1000, "max_util")
    min_util = model.new_int_var(0, 1000, "min_util")
    if util_vars:
        model.add_max_equality(max_util, util_vars)
        model.add_min_equality(min_util, util_vars)
    else:
        model.add(max_util == 0)
        model.add(min_util == 0)

    fairness_spread = model.new_int_var(0, 1000, "fairness_spread")
    model.add(fairness_spread == max_util - min_util)

    material_movements = model.new_int_var(
        0, num_m * max(1, len(material_groups)), "material_movements"
    )
    model.add(
        material_movements
        == sum(used_group[(mi, grp)] for mi in range(num_m) for grp in material_groups)
    )

    # Lexicographic priority: lateness >> fairness >> material movement
    model.minimize(1_000_000 * lateness + 1_000 * fairness_spread + material_movements)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return AllocationPlanResult(
            feasible=False,
            solver_backend="ortools_cpsat",
            allocations=[],
            predicted_lateness_days=0,
            fairness_spread_pct=0,
            material_movements=0,
            binding_constraints=["Insufficient eligible member capacity for order demand."],
            explanation="No feasible allocation satisfies skill and capacity constraints.",
        )

    allocs: list[MemberLineAllocation] = []
    assigned_by_member: dict[str, int] = {m.member_id: 0 for m in members}
    for mi, m in enumerate(members):
        for li, line in enumerate(lines):
            qty = int(solver.value(x[(mi, li)]))
            if qty > 0:
                allocs.append(
                    MemberLineAllocation(
                        member_id=m.member_id,
                        order_line_id=line.line_id,
                        assigned_qty=qty,
                    )
                )
                assigned_by_member[m.member_id] += qty

    lateness_val = int(solver.value(lateness))
    spread_pct = int(solver.value(fairness_spread)) // 10
    movements_val = int(solver.value(material_movements))
    max_days_val = int(solver.value(max_days))

    binding = _build_binding_constraints(
        lines, members, deadline_days, assigned_by_member, max_days_val
    )
    active_count = sum(1 for v in assigned_by_member.values() if v > 0)
    explanation = (
        f"Allocated {total_demand} pieces across {active_count} "
        f"members via OR-Tools CP-SAT. Predicted lateness: {lateness_val} days; "
        f"fairness utilization spread: {spread_pct}%; material handoffs: {movements_val}."
    )
    return AllocationPlanResult(
        feasible=True,
        solver_backend="ortools_cpsat",
        allocations=allocs,
        predicted_lateness_days=lateness_val,
        fairness_spread_pct=spread_pct,
        material_movements=movements_val,
        binding_constraints=binding,
        explanation=explanation,
    )


def _solve_fallback(
    lines: list[AllocationLineInput],
    members: list[AllocationMemberInput],
    deadline_days: int,
) -> AllocationPlanResult:
    """Deterministic greedy water-filling fallback when OR-Tools native DLL is blocked by OS."""
    remaining_cap: dict[str, int] = {}
    for m in members:
        cap = max(0, m.daily_capacity * m.available_days)
        if m.share_cap_qty is not None:
            cap = min(cap, m.share_cap_qty)
        remaining_cap[m.member_id] = cap

    assigned_by_member: dict[str, int] = {m.member_id: 0 for m in members}
    alloc_map: dict[tuple[str, str], int] = {}
    member_groups: dict[str, set[str]] = {m.member_id: set() for m in members}

    for line in lines:
        need = line.quantity
        eligible = [
            m for m in members if line.required_skill in m.skills and remaining_cap[m.member_id] > 0
        ]
        while need > 0 and any(remaining_cap[m.member_id] > 0 for m in eligible):
            # Pick eligible member with lowest current utilization to maximize fairness
            eligible.sort(
                key=lambda m: (
                    (m.current_load + assigned_by_member[m.member_id]) / max(1, m.daily_capacity),
                    0 if line.material_group in member_groups[m.member_id] else 1,
                    m.member_id,
                )
            )
            chosen = next((m for m in eligible if remaining_cap[m.member_id] > 0), None)
            if chosen is None:
                break
            alloc_map[(chosen.member_id, line.line_id)] = (
                alloc_map.get((chosen.member_id, line.line_id), 0) + 1
            )
            assigned_by_member[chosen.member_id] += 1
            remaining_cap[chosen.member_id] -= 1
            member_groups[chosen.member_id].add(line.material_group)
            need -= 1

        if need > 0:
            return AllocationPlanResult(
                feasible=False,
                solver_backend="python_fallback",
                allocations=[],
                predicted_lateness_days=0,
                fairness_spread_pct=0,
                material_movements=0,
                binding_constraints=["Insufficient eligible member capacity for order demand."],
                explanation="No feasible allocation satisfies skill and capacity constraints.",
            )

    allocs = [
        MemberLineAllocation(member_id=mid, order_line_id=lid, assigned_qty=qty)
        for (mid, lid), qty in sorted(alloc_map.items())
        if qty > 0
    ]
    max_days_used = 0
    utils: list[int] = []
    for m in members:
        if m.daily_capacity > 0 and m.available_days > 0:
            total_load = m.current_load + assigned_by_member[m.member_id]
            days_needed = (total_load + m.daily_capacity - 1) // m.daily_capacity
            max_days_used = max(max_days_used, days_needed)
            cap = max(1, min(m.daily_capacity * m.available_days, m.share_cap_qty or 10**9))
            utils.append((assigned_by_member[m.member_id] * 100) // cap)

    lateness = max(0, max_days_used - deadline_days)
    spread_pct = (max(utils) - min(utils)) if utils else 0
    movements = sum(len(s) for s in member_groups.values())
    binding = _build_binding_constraints(
        lines, members, deadline_days, assigned_by_member, max_days_used
    )
    return AllocationPlanResult(
        feasible=True,
        solver_backend="python_fallback",
        allocations=allocs,
        predicted_lateness_days=lateness,
        fairness_spread_pct=spread_pct,
        material_movements=movements,
        binding_constraints=binding,
        explanation=(
            f"Allocated {sum(line.quantity for line in lines)} pieces across "
            f"{sum(1 for v in assigned_by_member.values() if v > 0)} members "
            f"(fallback solver). Predicted lateness: {lateness} days; "
            f"fairness utilization spread: {spread_pct}%."
        ),
    )


def allocate_order(
    lines: list[AllocationLineInput],
    members: list[AllocationMemberInput],
    deadline_days: int,
) -> AllocationPlanResult:
    """Allocate order lines across members using OR-Tools CP-SAT (with OS-block fallback)."""
    try:
        return _solve_with_ortools(lines, members, deadline_days)
    except (ImportError, OSError):
        return _solve_fallback(lines, members, deadline_days)
