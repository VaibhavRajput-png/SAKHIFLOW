# SakhiFlow Backend

Voice-first coordination and payout-governance backend for women's Self-Help Groups (SHGs).

## Architecture Overview

- **Immutable Hash-Chained Ledger (`app/ledger/`)**: Every governance/production mutation appends a canonical JSON event via `ledger.append(event)`. PostgreSQL 16 triggers reject `UPDATE`, `DELETE`, and `TRUNCATE` on `ledger_entry`. Each SHG maintains an independent SHA-256 chain verified via `ledger.verify_chain(shg_id)`, with `CORRECTION` entries referencing the original entry rather than mutating history.
- **Integer-Only Money**: All monetary amounts are stored and calculated strictly as `BIGINT` / `int` paise. A static AST lint test (`tests/unit/test_no_float_money.py`) forbids floats and true division `/` in money modules.
- **Pure Engines (`app/engines/`)**:
  - `costing`: BOM + waste (8% default), labour, overheads, configurable leader fee base (`order_value`, `total_cost`, `profit`), margin share, and underpricing alert.
  - `payout`: Piece rates, rescue bonuses, configurable rework split (70/30 default), advances, largest-remainder rounding, and paisa-exact reconciliation proof.
  - `allocator`: OR-Tools CP-SAT minimizing predicted lateness, maximizing fairness, and minimizing material movement, with plain-language binding constraints.
  - `material`, `bom_audit` (robust MAD z-score), `delay_risk` (capacity rule + Beta-Binomial Bayesian rate), `receivables`.
- **Governance (`app/governance/`)**: Consent policy (`L1`/`L2`/`L3`), salted PBKDF2-SHA256 PIN verification for `L2`, payout state machine (`DRAFT -> AUDIO_SENT -> VOTING -> DISPUTED | APPROVED -> EXPORTED -> PAID -> CLOSED`), configurable two-thirds quorum, objection window, line-level dispute holds, and federation escalation alerts.
- **Voice, Dialogue & Channels (`app/voice/`, `app/dialogue/`, `app/channels/`, `app/agents/`)**: Typed ML provider protocols (`ASR`, `TTS`, `LLM`, `Vision`, `Speaker`, `OCR`) with fixture fakes (`MOCK_MODE=true`) and HTTP clients (`GPU_WORKER_URL`), Hindi number grammar (`0-1000`, `dedh`, `dhai`, `saadhe`), conversational 2-retry escalation state machine, `phone_sim` outbox, and flagged Telegram/WhatsApp adapters.

## Quick Start (Docker + Postgres 16)

```bash
cp .env.example .env
make up
make migrate
make seed
make test
```

OpenAPI docs are served at `http://localhost:8000/docs` and `http://localhost:8000/openapi.json`.

### Export OpenAPI & Generate Frontend TypeScript Types

```bash
make openapi
# Requires Node/npm for openapi-typescript:
bash backend/scripts/generate_ts_types.sh
```

See [backend/docs/WIRING.md](backend/docs/WIRING.md) for plugging in self-hosted ASR, TTS, Ollama LLM, Vision, Speaker, and OCR GPU workers later.

## Assumptions

1. **Integer Basis Points for Percentages**: Percentages in money engines (`waste_bps=800`, `leader_fee_bps=600`, `target_margin_bps=1500`, `rework_member_share_bps=7000`, `default_quorum_bps=6666`) are represented in integer basis points (`10000 bps = 100%`) so money calculations remain 100% float-free.
2. **Quorum Default (`6666 bps`)**: Using `6666 bps` with integer ceiling `(eligible * bps + 9999) // 10000` yields exact two-thirds (`2/3`) quorum for group sizes up to 3,333 members (e.g., 2 of 3, 10 of 15).
3. **Dev OTP Login**: In `dev`/`test` environments, `/auth/otp/verify` accepts `DEV_OTP_CODE` (`123456` by default) for seeded `app_user` phone numbers. Production deployments must replace this with an SMS/voice OTP gateway.
4. **Kannada Number Grammar**: Hindi (`hi`) number grammar is implemented and tested; Kannada (`kn`) raises `NotImplementedError` with a skipped TODO test in `tests/unit/test_voice_numbers.py`.
5. **OR-Tools OS Fallback**: `app/engines/allocator.py` uses OR-Tools CP-SAT (`ortools.sat.python.cp_model`). If a host OS application control policy blocks loading OR-Tools' unsigned native DLL, it falls back deterministically to a water-filling allocator while preserving the exact `AllocationPlanResult` contract; Linux/Docker/CI always execute OR-Tools CP-SAT.
6. **PostgreSQL vs Local SQLite Test Fallback**: Docker Compose and GitHub Actions CI run against PostgreSQL 16 (testing `UPDATE`, `DELETE`, and `TRUNCATE` triggers). When `TEST_DATABASE_URL`/`DATABASE_URL` is unreachable locally, `tests/conftest.py` runs Alembic migrations against a temporary SQLite database with `BEFORE UPDATE` / `BEFORE DELETE` triggers.
