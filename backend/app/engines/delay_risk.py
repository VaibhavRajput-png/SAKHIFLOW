"""Schedule delay risk engine combining deterministic capacity rule and Bayesian rate."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DelayRiskResult:
    """Delay risk assessment with rule utilization and Beta-Binomial posterior rate."""

    remaining_units: int
    remaining_days: int
    capacity_per_day: int
    required_daily_rate: float
    posterior_on_time_prob: float
    risk_tier: str
    explanation: str


def assess_delay_risk(
    *,
    total_units: int,
    completed_units: int,
    remaining_days: int,
    active_daily_capacity: int,
    historical_on_time_orders: int = 4,
    historical_late_orders: int = 1,
    prior_alpha: float = 2.0,
    prior_beta: float = 1.0,
) -> DelayRiskResult:
    """Assess delivery delay risk via rule-based capacity ratio + Beta-Binomial Bayesian rate."""
    remaining_units = max(0, total_units - completed_units)
    if remaining_units == 0:
        return DelayRiskResult(
            remaining_units=0,
            remaining_days=remaining_days,
            capacity_per_day=active_daily_capacity,
            required_daily_rate=0.0,
            posterior_on_time_prob=1.0,
            risk_tier="low",
            explanation="All units are completed; zero delay risk.",
        )

    effective_days = max(1, remaining_days)
    required_daily_rate = remaining_units / effective_days
    capacity_ratio = required_daily_rate / max(1, active_daily_capacity)

    # Conjugate Beta-Binomial posterior on-time rate
    alpha = prior_alpha + max(0, historical_on_time_orders)
    beta = prior_beta + max(0, historical_late_orders)
    posterior_on_time = alpha / (alpha + beta)

    if remaining_days <= 0 or active_daily_capacity <= 0 or capacity_ratio > 1.1:
        risk_tier = "high"
    elif capacity_ratio > 0.85 or posterior_on_time < 0.65:
        risk_tier = "medium"
    else:
        risk_tier = "low"

    explanation = (
        f"{remaining_units} units left across {remaining_days} days "
        f"(need {required_daily_rate:.1f}/day vs capacity {active_daily_capacity}/day). "
        f"Bayesian on-time prior rate is {posterior_on_time:.0%}. Risk tier: {risk_tier.upper()}."
    )
    return DelayRiskResult(
        remaining_units=remaining_units,
        remaining_days=remaining_days,
        capacity_per_day=active_daily_capacity,
        required_daily_rate=round(required_daily_rate, 2),
        posterior_on_time_prob=round(posterior_on_time, 4),
        risk_tier=risk_tier,
        explanation=explanation,
    )
