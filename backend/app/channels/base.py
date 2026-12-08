"""Channel adapter protocol and idempotent inbound webhook deduplication."""

from typing import Any, Protocol

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.idempotency import check_idempotency, compute_request_hash, save_idempotency
from app.dialogue.engine import DialogueEngine
from app.dialogue.models import DialogueResult, InboundEvent


class OutboundMessage(BaseModel):
    """Outbound voice/text reply delivered to a member phone."""

    channel: str
    recipient_phone: str
    text: str
    audio_ref: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChannelAdapter(Protocol):
    """Common interface implemented by phone_sim, Telegram, and WhatsApp adapters."""

    name: str

    def receive(self, db: Session, event: InboundEvent) -> DialogueResult:
        """Process an inbound event and route replies."""

    def send(self, db: Session, message: OutboundMessage) -> dict[str, Any]:
        """Deliver an outbound message on this channel."""


def receive_idempotent(
    db: Session,
    *,
    event: InboundEvent,
    adapter: ChannelAdapter,
    engine: DialogueEngine | None = None,
) -> DialogueResult:
    """Ignore duplicate webhook/inbound events using the idempotency_key table."""
    scope = f"channel:{event.channel}"
    hash_payload = event.model_dump(mode="json", exclude={"timestamp"})
    req_hash = compute_request_hash(hash_payload)
    cached = check_idempotency(db, event.idempotency_key, scope, req_hash)
    if cached is not None:
        _, body = cached
        result = DialogueResult(**body)
        result.duplicate_ignored = True
        return result

    dlg = engine or DialogueEngine()
    result = dlg.handle(db, event)

    for action in result.actions:
        if action.action_type.value in ("reply", "confirmation_request", "escalate"):
            adapter.send(
                db,
                OutboundMessage(
                    channel=event.channel,
                    recipient_phone=event.sender_phone,
                    text=action.text,
                    audio_ref=action.audio_ref,
                    metadata=action.metadata,
                ),
            )

    save_idempotency(
        db,
        event.idempotency_key,
        scope,
        req_hash,
        200,
        result.model_dump(mode="json"),
    )
    return result
