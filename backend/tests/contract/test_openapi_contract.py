"""Contract tests for OpenAPI schema, health providers, auth roles, and idempotency."""

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.db.seed import seed_database
from app.db.session import get_db
from app.main import app


def _make_client(db_engine: Engine) -> TestClient:
    factory = sessionmaker(
        bind=db_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    def _override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


def test_openapi_schema_and_all_routes_present(db_engine: Engine) -> None:
    """OpenAPI schema loads cleanly and exposes all required Phase 3 routes."""
    client = _make_client(db_engine)
    try:
        resp = client.get("/openapi.json")
        assert resp.status_code == 200
        schema = resp.json()
        paths = set(schema["paths"].keys())
        expected = {
            "/auth/otp/request",
            "/auth/otp/verify",
            "/me",
            "/shgs",
            "/shgs/{shg_id}/members",
            "/orders",
            "/orders/draft-from-message",
            "/orders/{order_id}/confirm",
            "/orders/{order_id}/board",
            "/orders/{order_id}/thread",
            "/orders/{order_id}/thread/stream",
            "/orders/{order_id}/quote",
            "/orders/{order_id}/quote/pdf",
            "/orders/{order_id}/allocation/propose",
            "/orders/{order_id}/allocation/consent",
            "/orders/{order_id}/progress",
            "/orders/{order_id}/materials",
            "/orders/{order_id}/qa",
            "/orders/{order_id}/rescue",
            "/orders/{order_id}/expenses",
            "/orders/{order_id}/payout/compute",
            "/orders/{order_id}/payout/statements",
            "/orders/{order_id}/payout/votes",
            "/orders/{order_id}/payout/disputes",
            "/orders/{order_id}/payout/export",
            "/orders/{order_id}/payout/confirm-receipt",
            "/inbox",
            "/members/{member_id}/record",
            "/ledger/verify",
            "/admin/audit-log",
            "/federation/alerts",
            "/simulator/inbound",
            "/simulator/keypad",
            "/simulator/outbox",
            "/health",
            "/health/providers",
        }
        missing = expected - paths
        assert not missing, f"Missing OpenAPI routes: {missing}"

        hp = client.get("/health/providers")
        assert hp.status_code == 200
        assert hp.json()["mock_mode"] is True
        assert all(v == "fake" for v in hp.json()["providers"].values())
    finally:
        app.dependency_overrides.clear()


def test_idempotency_key_and_rbac_error_format(db_engine: Engine) -> None:
    """Verify standardized error envelope, RBAC guards, and Idempotency-Key replay."""
    client = _make_client(db_engine)
    try:
        factory = sessionmaker(bind=db_engine, autoflush=False, autocommit=False)
        with factory() as db:
            seed_database(db)

        # Unauthenticated request returns standardized 401 envelope
        unauth = client.get("/me")
        assert unauth.status_code == 401
        assert unauth.json()["error"]["code"] == "UNAUTHORIZED"

        # Login as member (cannot create SHG -> 403)
        tok_member = client.post(
            "/auth/otp/verify",
            json={"phone_number": "+919800000002", "otp_code": "123456"},
        ).json()["access_token"]
        forbidden = client.post(
            "/shgs",
            json={"name": "Unauthorized SHG"},
            headers={"Authorization": f"Bearer {tok_member}"},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["error"]["code"] == "FORBIDDEN"

        # Login as leader + test Idempotency-Key replay & conflict
        tok_leader = client.post(
            "/auth/otp/verify",
            json={"phone_number": "+919800000001", "otp_code": "123456"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok_leader}", "Idempotency-Key": "shg-create-1"}
        r1 = client.post("/shgs", json={"name": "Ekta SHG"}, headers=headers)
        r2 = client.post("/shgs", json={"name": "Ekta SHG"}, headers=headers)
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r1.json()["id"] == r2.json()["id"]

        r_conflict = client.post("/shgs", json={"name": "Different SHG"}, headers=headers)
        assert r_conflict.status_code == 409
    finally:
        app.dependency_overrides.clear()
