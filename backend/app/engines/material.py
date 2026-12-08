"""Material balance pure engine: issued - returned - used."""

from dataclasses import dataclass


@dataclass(frozen=True)
class MaterialBalanceResult:
    """Reconciliation of issued, returned, and used material quantities."""

    material_name: str
    issued_qty: int
    returned_qty: int
    used_qty: int
    unaccounted_qty: int
    status: str
    explanation: str


def compute_material_balance(
    *,
    material_name: str,
    issued_qty: int,
    returned_qty: int,
    used_qty: int,
) -> MaterialBalanceResult:
    """Compute material balance = issued - returned - used."""
    unaccounted_qty = issued_qty - returned_qty - used_qty
    if unaccounted_qty == 0:
        status = "balanced"
        explanation = (
            f"{material_name}: fully balanced ({issued_qty} issued = "
            f"{used_qty} used + {returned_qty} returned)."
        )
    elif unaccounted_qty > 0:
        status = "unreturned"
        explanation = (
            f"{material_name}: {unaccounted_qty} units still unaccounted "
            f"({issued_qty} issued - {returned_qty} returned - {used_qty} used)."
        )
    else:
        status = "over_reported"
        explanation = (
            f"{material_name}: returned + used exceeds issued by {-unaccounted_qty} units; "
            "please verify opening stock or count."
        )

    return MaterialBalanceResult(
        material_name=material_name,
        issued_qty=issued_qty,
        returned_qty=returned_qty,
        used_qty=used_qty,
        unaccounted_qty=unaccounted_qty,
        status=status,
        explanation=explanation,
    )
