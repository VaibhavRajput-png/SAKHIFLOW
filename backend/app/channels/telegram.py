"""Telegram Bot long-polling adapter behind TELEGRAM_ENABLED feature flag."""

from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.channels.base import OutboundMessage, receive_idempotent
from app.core.config import get_settings
from app.dialogue.models import DialogueResult, InboundEvent, InboundKind


class TelegramAdapter:
    """Long-polling Telegram Bot API adapter (disabled unless TELEGRAM_ENABLED=true)."""

    name = "telegram"

    def __init__(self, bot_token: str | None = None, enabled: bool | None = None) -> None:
        settings = get_settings()
        self.bot_token = bot_token if bot_token is not None else settings.telegram_bot_token
        self.enabled = enabled if enabled is not None else settings.telegram_enabled

    def receive(self, db: Session, event: InboundEvent) -> DialogueResult:
        return receive_idempotent(db, event=event, adapter=self)

    def send(self, db: Session, message: OutboundMessage) -> dict[str, Any]:
        if not self.enabled or not self.bot_token:
            return {"status": "disabled", "channel": self.name}
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, json={"chat_id": message.recipient_phone, "text": message.text})
            resp.raise_for_status()
            return dict(resp.json())

    def poll_updates(self, db: Session, offset: int = 0) -> list[DialogueResult]:
        """Fetch and process one long-poll batch when TELEGRAM_ENABLED=true."""
        if not self.enabled or not self.bot_token:
            return []
        url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(url, params={"offset": offset, "timeout": 20})
            resp.raise_for_status()
            updates = resp.json().get("result", [])

        results: list[DialogueResult] = []
        for upd in updates:
            msg = upd.get("message") or {}
            chat_id = str((msg.get("chat") or {}).get("id", ""))
            if not chat_id:
                continue
            voice = msg.get("voice")
            event = InboundEvent(
                channel="telegram",
                sender_phone=chat_id,
                kind=InboundKind.VOICE if voice else InboundKind.TEXT,
                payload_ref=str((voice or {}).get("file_id", "")),
                text=str(msg.get("text", "")),
                timestamp=datetime.now(UTC),
                idempotency_key=f"tg-{upd['update_id']}",
            )
            results.append(self.receive(db, event))
        return results
