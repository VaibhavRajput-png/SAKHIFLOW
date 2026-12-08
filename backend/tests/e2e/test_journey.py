"""End-to-end scripted journey test from an empty database with all providers fake."""

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.db.seed import seed_database
from app.db.session import get_db
from app.main import app


def test_full_sakhiflow_journey_from_empty_db(db_engine: Engine) -> None:
    """Intake -> costing -> allocation -> voice progress -> rescue -> payout -> vote/dispute -> export -> paid."""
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
    client = TestClient(app)

    try:
        # 0. Seed empty database
        with factory() as db:
            seeded = seed_database(db)
        shg_id = seeded["shg_id"]
        buyer_id = seeded["buyer_id"]

        # 1. Leader OTP login
        otp_req = client.post("/auth/otp/request", json={"phone_number": "+919800000001"})
        assert otp_req.status_code == 200
        assert otp_req.json()["sent"] is True

        tok = client.post(
            "/auth/otp/verify",
            json={"phone_number": "+919800000001", "otp_code": "123456"},
        ).json()["access_token"]
        auth = {"Authorization": f"Bearer {tok}"}

        me = client.get("/me", headers=auth)
        assert me.status_code == 200
        assert me.json()["role"] == "leader"

        members_resp = client.get(f"/shgs/{shg_id}/members", headers=auth)
        assert members_resp.status_code == 200
        members = members_resp.json()["items"]
        assert len(members) == 15

        # 2. Intake: draft-from-message + confirm
        draft = client.post(
            "/orders/draft-from-message",
            json={
                "shg_id": shg_id,
                "buyer_id": buyer_id,
                "message_text": "Need 500 cotton tote bags in 10 days",
            },
            headers={**auth, "Idempotency-Key": "journey-draft-1"},
        )
        assert draft.status_code == 200
        order_id = draft.json()["id"]
        line_id = draft.json()["lines"][0]["id"]

        confirmed = client.post(
            f"/orders/{order_id}/confirm",
            json={"agreed_price_paise": 6_500_000},
            headers=auth,
        )
        assert confirmed.status_code == 200
        assert confirmed.json()["status"] == "confirmed"

        # 3. Costing & PDF quote
        quote_resp = client.post(
            f"/orders/{order_id}/quote",
            json={
                "materials": [
                    {"name": "cotton_fabric", "quantity": 500, "unit_cost_paise": 4500},
                    {"name": "handles_thread", "quantity": 500, "unit_cost_paise": 1200},
                ],
                "labour_hours": 250,
                "hourly_wage_paise": 8000,
                "power_lpg_paise": 100_000,
                "packaging_paise": 100_000,
                "transport_paise": 150_000,
                "buyer_price_paise": 6_500_000,
            },
            headers=auth,
        )
        assert quote_resp.status_code == 200
        assert quote_resp.json()["underpricing_alert"] is False

        pdf_resp = client.post(f"/orders/{order_id}/quote/pdf", headers=auth)
        assert pdf_resp.status_code == 200
        assert pdf_resp.content.startswith(b"%PDF")

        # 4. Allocation propose + member consent
        alloc_resp = client.post(f"/orders/{order_id}/allocation/propose", headers=auth)
        assert alloc_resp.status_code == 200
        allocations = alloc_resp.json()["allocations"]
        assert sum(a["assigned_qty"] for a in allocations) == 500

        first_alloc = allocations[0]
        consent_resp = client.post(
            f"/orders/{order_id}/allocation/consent",
            json={
                "allocation_id": first_alloc["allocation_id"],
                "member_id": first_alloc["member_id"],
                "accepted": True,
            },
            headers=auth,
        )
        assert consent_resp.status_code == 200
        assert consent_resp.json()["consent_status"] == "consented"

        # 5. Progress by fake voice via simulator + keypad confirmation
        voice_in = client.post(
            "/simulator/inbound",
            json={
                "sender_phone": "+919800000002",
                "kind": "voice",
                "payload_ref": "audio://demo/progress_25.wav",
                "idempotency_key": "sim-voice-25",
                "order_id": order_id,
            },
        )
        assert voice_in.status_code == 200
        assert voice_in.json()["actions"][0]["action_type"] == "confirmation_request"

        keypad_ok = client.post(
            "/simulator/keypad",
            json={
                "sender_phone": "+919800000002",
                "digits": "1",
                "idempotency_key": "sim-key-confirm-1",
                "order_id": order_id,
            },
        )
        assert keypad_ok.status_code == 200
        assert keypad_ok.json()["actions"][0]["action_type"] == "ledger_proposal"

        outbox = client.get("/simulator/outbox", params={"phone_number": "+919800000002"})
        assert outbox.status_code == 200
        assert len(outbox.json()["messages"]) >= 1

        # 6. Rescue, materials, QA, and expenses
        rescue_resp = client.post(
            f"/orders/{order_id}/rescue",
            json={
                "order_line_id": line_id,
                "from_member_id": members[2]["id"],
                "to_member_id": members[0]["id"],
                "quantity": 15,
                "rescue_rate_paise": 6000,
                "reason": "Covered delayed batch",
            },
            headers=auth,
        )
        assert rescue_resp.status_code == 200
        assert rescue_resp.json()["completed_quantity"] == 40

        mat_resp = client.post(
            f"/orders/{order_id}/materials",
            json={
                "material_name": "cotton_fabric",
                "issued_qty": 550,
                "returned_qty": 30,
                "used_qty": 520,
                "unit_cost_paise": 4500,
            },
            headers=auth,
        )
        assert mat_resp.status_code == 200
        assert mat_resp.json()["balance_status"] == "balanced"

        qa_resp = client.post(
            f"/orders/{order_id}/qa",
            json={"order_line_id": line_id, "sample_ref": "images://qa/good.jpg"},
            headers=auth,
        )
        assert qa_resp.status_code == 200
        assert qa_resp.json()["golden_score"] >= 0.9

        exp_resp = client.post(
            f"/orders/{order_id}/expenses",
            json={
                "category": "transport",
                "amount_paise": 150_000,
                "description": "Tempo delivery",
            },
            headers=auth,
        )
        assert exp_resp.status_code == 200

        # 7. Payout compute & audio statements
        payout_resp = client.post(
            f"/orders/{order_id}/payout/compute",
            json={"gross_received_paise": 6_500_000, "leader_fee_paise": 300_000},
            headers=auth,
        )
        assert payout_resp.status_code == 200
        assert payout_resp.json()["reconciliation_ok"] is True
        assert payout_resp.json()["status"] == "VOTING"

        stmt_resp = client.get(f"/orders/{order_id}/payout/statements", headers=auth)
        assert stmt_resp.status_code == 200
        statements = stmt_resp.json()["statements"]
        assert len(statements) == 15

        # 8. Votes (10 of 15 approve = 2/3 quorum) + 1 dispute
        for st in statements[:10]:
            v_resp = client.post(
                f"/orders/{order_id}/payout/votes",
                json={"member_id": st["member_id"], "choice": "approve", "pin": "1234"},
                headers=auth,
            )
            assert v_resp.status_code == 200

        disputed_stmt = statements[-1]
        d_resp = client.post(
            f"/orders/{order_id}/payout/disputes",
            json={
                "member_id": disputed_stmt["member_id"],
                "payout_line_id": disputed_stmt["payout_line_id"],
                "reason": "Piece count mismatch",
            },
            headers=auth,
        )
        assert d_resp.status_code == 200
        assert d_resp.json()["payout_status"] == "DISPUTED"

        # 9. Export clear lines (14 clear lines exported, 1 disputed line held)
        exp_payout = client.post(
            f"/orders/{order_id}/payout/export",
            json={"enforce_objection_window": False, "allow_partial_with_holds": True},
            headers=auth,
        )
        assert exp_payout.status_code == 200
        assert exp_payout.json()["exported_lines"] == 14
        exported_ids = exp_payout.json()["exported_line_ids"]
        assert disputed_stmt["payout_line_id"] not in exported_ids

        # 10. Confirm receipt on all 14 exported lines -> PAID
        for lid in exported_ids:
            conf_resp = client.post(
                f"/orders/{order_id}/payout/confirm-receipt",
                json={"payout_line_id": lid},
                headers=auth,
            )
            assert conf_resp.status_code == 200
        assert conf_resp.json()["payout_status"] == "PAID"

        # 11. Board, Thread, SSE stream, Record, Audit, Ledger verification
        board = client.get(f"/orders/{order_id}/board", headers=auth)
        assert board.status_code == 200
        assert board.json()["done_qty"] == 40

        thread = client.get(f"/orders/{order_id}/thread", headers=auth)
        assert thread.status_code == 200
        assert len(thread.json()["events"]) >= 10

        sse = client.get(f"/orders/{order_id}/thread/stream", headers=auth)
        assert sse.status_code == 200
        assert "ORDER_DRAFTED" in sse.text

        rec = client.get(f"/members/{members[0]['id']}/record", headers=auth)
        assert rec.status_code == 200
        assert rec.json()["earned_paise"] == rec.json()["received_paise"]

        audit = client.get("/admin/audit-log", params={"shg_id": shg_id}, headers=auth)
        assert audit.status_code == 200
        assert audit.json()["total"] >= 10

        verify = client.get("/ledger/verify", params={"shg_id": shg_id}, headers=auth)
        assert verify.status_code == 200
        assert verify.json()["valid"] is True
    finally:
        app.dependency_overrides.clear()
