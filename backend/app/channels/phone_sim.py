"""Simulated phone channel adapter with DB-persisted outbox for frontend/testing."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.channels.base import OutboundMessage, receive_idempotent
from app.db.models import Job
from app.dialogue.models import DialogueResult, InboundEvent


class PhoneSimAdapter:
    """Phone simulator supporting inbound audio, keypad digits, and outbox inspection."""

    name = "phone_sim"

    def receive(self, db: Session, event: InboundEvent) -> DialogueResult:
        return receive_idempotent(db, event=event, adapter=self)

    def send(self, db: Session, message: OutboundMessage) -> dict[str, Any]:
        payload = message.model_dump(mode="json")
        job = Job(
            job_type=f"phone_sim_outbox:{message.recipient_phone}",
            payload=payload,
            status="done",
        )
        db.add(job)
        db.flush()
        return {"id": job.id, **payload}

    def fetch_outbox(self, db: Session, phone_number: str) -> list[dict[str, Any]]:
        """Fetch all simulated outbound messages/audio clips sent to phone_number."""
        jobs = list(
            db.scalars(
                select(Job)
                .where(Job.job_type == f"phone_sim_outbox:{phone_number}")
                .order_by(Job.created_at.asc())
            )
        )
        return [{"id": j.id, "created_at": j.created_at.isoformat(), **j.payload} for j in jobs]
