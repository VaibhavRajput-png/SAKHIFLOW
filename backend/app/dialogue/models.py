"""Pydantic schemas for inbound events and dialogue actions."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class InboundKind(StrEnum):
    """Supported inbound event modalities."""

    VOICE = "voice"
    TEXT = "text"
    KEYPAD = "keypad"
    PHOTO = "photo"
    DOCUMENT = "document"


class DialogueActionType(StrEnum):
    """Actions returned by the dialogue state machine."""

    REPLY = "reply"
    CONFIRMATION_REQUEST = "confirmation_request"
    LEDGER_PROPOSAL = "ledger_proposal"
    ESCALATE = "escalate"


class InboundEvent(BaseModel):
    """Normalized inbound message from any channel."""

    channel: str
    sender_phone: str
    kind: InboundKind
    payload_ref: str = ""
    text: str = ""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    idempotency_key: str
    language: str | None = None
    order_id: str | None = None


class DialogueAction(BaseModel):
    """Single action produced by the dialogue state machine."""

    action_type: DialogueActionType
    text: str
    audio_ref: str | None = None
    event_type: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    confirmation_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DialogueResult(BaseModel):
    """Full output of one dialogue state machine turn."""

    actions: list[DialogueAction]
    flow_name: str
    step: str
    retry_count: int
    duplicate_ignored: bool = False
