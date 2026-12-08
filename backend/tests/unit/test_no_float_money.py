"""Static AST lint rule forbidding floating point in money code."""

import ast
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2] / "app"

MONEY_FILES = [
    APP_DIR / "engines" / "costing.py",
    APP_DIR / "engines" / "payout.py",
    APP_DIR / "engines" / "receivables.py",
    APP_DIR / "ledger" / "canonical.py",
    APP_DIR / "ledger" / "schemas.py",
    APP_DIR / "ledger" / "writer.py",
    APP_DIR / "ledger" / "verifier.py",
    APP_DIR / "db" / "models.py",
]


def test_no_floating_point_in_money_code() -> None:
    """Reject float literals, float annotations, float() calls, and true division `/`."""
    violations: list[str] = []

    for path in MONEY_FILES:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                violations.append(f"{path.name}:{node.lineno}: float literal {node.value!r}")
            elif isinstance(node, ast.Name) and node.id == "float":
                violations.append(f"{path.name}:{node.lineno}: reference to 'float'")
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                violations.append(f"{path.name}:{node.lineno}: true division '/' forbidden")

    assert not violations, "Floating-point constructs found in money code:\n" + "\n".join(
        violations
    )
