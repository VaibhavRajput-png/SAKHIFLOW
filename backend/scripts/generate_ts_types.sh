#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(dirname "$SCRIPT_DIR")"
cd "$BACKEND_DIR"

python -m app.scripts.export_openapi
npx --yes openapi-typescript docs/openapi.json -o docs/api-types.d.ts
echo "Generated backend/docs/api-types.d.ts"
