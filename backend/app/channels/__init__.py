"""Channel adapters: base interface, phone_sim, Telegram (flagged), WhatsApp stub (flagged)."""

from app.channels.base import ChannelAdapter, OutboundMessage, receive_idempotent
from app.channels.phone_sim import PhoneSimAdapter
from app.channels.telegram import TelegramAdapter
from app.channels.whatsapp import WhatsAppAdapter

__all__ = [
    "ChannelAdapter",
    "OutboundMessage",
    "PhoneSimAdapter",
    "TelegramAdapter",
    "WhatsAppAdapter",
    "receive_idempotent",
]
