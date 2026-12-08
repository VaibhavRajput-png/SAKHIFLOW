"""BOM variance audit using robust MAD z-score with neutral wording."""

from dataclasses import dataclass
from statistics import median


@dataclass(frozen=True)
class BomAuditResult:
    """Neutral statistical audit of material consumption per unit vs group norms."""

    material_name: str
    observed_per_unit: float
    norm_median: float
    mad: float
    robust_z_score: float
    flagged: bool
    explanation: str


def audit_bom_consumption(
    *,
    material_name: str,
    historical_per_unit: list[float],
    observed_per_unit: float,
    z_threshold: float = 2.5,
) -> BomAuditResult:
    """Compute robust z-score (0.6745 * (x - median) / MAD) with neutral operational wording."""
    if not historical_per_unit:
        return BomAuditResult(
            material_name=material_name,
            observed_per_unit=observed_per_unit,
            norm_median=observed_per_unit,
            mad=0.0,
            robust_z_score=0.0,
            flagged=False,
            explanation=(
                f"{material_name}: baseline established at {observed_per_unit:.2f} per unit."
            ),
        )

    med = float(median(historical_per_unit))
    deviations = [abs(x - med) for x in historical_per_unit]
    mad = float(median(deviations))

    if mad == 0.0:
        scale = max(abs(med) * 0.1, 1e-6)
        z_score = (observed_per_unit - med) / scale
    else:
        z_score = 0.6745 * (observed_per_unit - med) / mad

    flagged = abs(z_score) >= z_threshold
    if flagged:
        direction = "above" if z_score > 0 else "below"
        explanation = (
            f"{material_name} usage ({observed_per_unit:.2f}/unit) is {abs(z_score):.1f} MAD "
            f"{direction} typical group norm ({med:.2f}/unit); "
            "review cutting layout, scrap log, or batch count."
        )
    else:
        explanation = (
            f"{material_name} usage ({observed_per_unit:.2f}/unit) is within normal range "
            f"(group median {med:.2f}/unit, z={z_score:.2f})."
        )

    return BomAuditResult(
        material_name=material_name,
        observed_per_unit=observed_per_unit,
        norm_median=med,
        mad=mad,
        robust_z_score=round(z_score, 3),
        flagged=flagged,
        explanation=explanation,
    )
