"""Export FastAPI OpenAPI schema to docs/openapi.json."""

import json
from pathlib import Path

from app.main import app


def export_openapi() -> Path:
    """Write formatted OpenAPI 3.x JSON to backend/docs/openapi.json and root docs/openapi.json."""
    schema = app.openapi()
    serialized = json.dumps(schema, indent=2, sort_keys=True) + "\n"

    backend_docs = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
    backend_docs.parent.mkdir(parents=True, exist_ok=True)
    backend_docs.write_text(serialized, encoding="utf-8")

    root_docs = Path(__file__).resolve().parents[3] / "docs" / "openapi.json"
    root_docs.parent.mkdir(parents=True, exist_ok=True)
    root_docs.write_text(serialized, encoding="utf-8")
    return backend_docs


if __name__ == "__main__":
    out = export_openapi()
    print(f"Exported OpenAPI schema to {out}")
