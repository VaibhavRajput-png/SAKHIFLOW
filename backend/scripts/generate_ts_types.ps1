$ErrorActionPreference = "Stop"
$BackendDir = Split-Path -Parent $PSScriptRoot
Set-Location $BackendDir

python -m app.scripts.export_openapi
npx --yes openapi-typescript docs/openapi.json -o docs/api-types.d.ts
Write-Host "Generated backend/docs/api-types.d.ts"
