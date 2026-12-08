"""WhatsApp Cloud API webhook stub behind WHATSAPP_ENABLED feature flag."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.channels.base import OutboundMessage, receive_idempotent
from app.core.config import get_settings
from app.dialogue.models import DialogueResult, InboundEvent, InboundKind


class WhatsAppAdapter:
    """WhatsApp Cloud API stub (disabled unless WHATSAPP_ENABLED=true)."""

    name = "whatsapp"

    def __init__(
        self,
        enabled: bool | None = None,
        verify_token: str | None = None,
        access_token: str | None = None,
    ) -> None:
        settings = get_settings()
        self.enabled = enabled if enabled is not None else settings.whatsapp_enabled
        self.verify_token = (
            verify_token if verify_token is not None else settings.whatsapp_verify_token
        )
        self.access_token = (
            access_token if access_token is not None else settings.whatsapp_access_token
        )

    def verify_webhook(self, mode: str, token: str, challenge: str) -> str | None:
        """Verify Meta Cloud API webhook subscription challenge."""
        if not self.enabled:
            return None
        if mode == "subscribe" and token == self.verify_token:
            return challenge
        return None

    def normalize_webhook(self, payload: dict[str, Any]) -> list[InboundEvent]:
        """Extract normalized InboundEvents from a WhatsApp Cloud API webhook payload."""
        events: list[InboundEvent] = []
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                for msg in value.get("messages", []):
                    msg_type = msg.get("type", "text")
                    kind = InboundKind.VOICE if msg_type == "audio" else InboundKind.TEXT
                    text = str((msg.get("text") or {}).get("body", ""))
                    ref = str((msg.get("audio") or {}).get("id", ""))
                    events.append(
                        InboundEvent(
                            channel="whatsapp",
                            sender_phone=str(msg.get("from", "")),
                            kind=kind,
                            payload_ref=ref,
                            text=text,
                            timestamp=datetime.now(UTC),
                            idempotency_key=f"wa-{msg.get('id', '')}",
                        )
                    )
        return events

    def receive(self, db: Session, event: InboundEvent) -> DialogueResult:
        return receive_idempotent(db, event=event, adapter=self)

    def send(self, db: Session, message: OutboundMessage) -> dict[str, Any]:
        if not self.enabled or not self.access_token:
            return {"status": "stub_disabled", "channel": self.name, "text": message.text}
        # Production Cloud API endpoint (left as stub):
        # POST https://graph.facebook.com/v20.0/{phone_number_id}/messages
        return {"status": "stub_queued", "recipient": message.recipient_phone, "text": message.text}
