"""Static AST guard ensuring only app/ledger/writer.py writes LedgerEntry rows."""

import ast
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2] / "app"
ALLOWED_WRITER = (APP_DIR / "ledger" / "writer.py").resolve()


def test_no_ledger_writes_outside_ledger_append() -> None:
    """LedgerEntry must only be instantiated inside app/ledger/writer.py."""
    violations: list[str] = []
    for py_file in APP_DIR.rglob("*.py"):
        if py_file.resolve() == ALLOWED_WRITER:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "LedgerEntry"
            ):
                violations.append(f"{py_file.relative_to(APP_DIR)}:{node.lineno}")
    assert not violations, f"LedgerEntry instantiated outside ledger.append: {violations}"
