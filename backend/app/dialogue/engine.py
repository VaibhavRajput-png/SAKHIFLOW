"""Dialogue state machine handling progress, record, vote, capacity, and consent flows."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Allocation,
    Member,
    Order,
    OrderLine,
    Payout,
    PayoutLine,
    Phone,
    SessionState,
)
from app.dialogue.models import (
    DialogueAction,
    DialogueActionType,
    DialogueResult,
    InboundEvent,
    InboundKind,
)
from app.engines.costing import format_paise_as_rupees
from app.ledger.schemas import LedgerEventType
from app.voice.numbers import parse_numbers
from app.voice.registry import ProviderRegistry, get_provider_registry

MAX_REASKS = 2


class DialogueEngine:
    """Deterministic conversational state machine with 2-retry escalation guard."""

    def __init__(self, providers: ProviderRegistry | None = None) -> None:
        self.providers = providers or get_provider_registry()

    def _resolve_member(self, db: Session, sender_phone: str) -> Member | None:
        phone = db.scalar(select(Phone).where(Phone.phone_number == sender_phone))
        if phone is None or phone.member_id is None:
            return None
        return db.get(Member, phone.member_id)

    def _get_or_create_session(
        self, db: Session, event: InboundEvent, member: Member | None
    ) -> SessionState:
        session = db.scalar(
            select(SessionState).where(
                SessionState.phone_number == event.sender_phone,
                SessionState.channel == event.channel,
            )
        )
        if session is None:
            session = SessionState(
                phone_number=event.sender_phone,
                channel=event.channel,
                shg_id=member.shg_id if member else None,
                member_id=member.id if member else None,
                flow_name="idle",
                step="start",
                context={},
                retry_count=0,
            )
            db.add(session)
            db.flush()
        elif member is not None:
            session.shg_id = member.shg_id
            session.member_id = member.id
        return session

    def _tts_ref(self, template_id: str, params: dict[str, Any], lang: str) -> str:
        return self.providers.tts.synthesize(template_id, params, lang).audio_ref

    def _extract_text(self, event: InboundEvent, lang: str) -> str:
        if event.kind == InboundKind.VOICE:
            ref = event.payload_ref or event.text
            hyps = self.providers.asr.transcribe(ref, lang)
            if not hyps:
                return ""
            top = max(hyps, key=lambda h: h.confidence)
            return top.text if top.confidence >= 0.5 else ""
        return (event.text or event.payload_ref).strip()

    def _detect_flow(self, event: InboundEvent, text: str) -> str:
        lower = text.lower()
        if event.kind == InboundKind.KEYPAD:
            digit = text.strip()
            if digit == "3":
                return "ask_record"
            if digit == "4":
                return "capacity_query"
            if digit == "5":
                return "payout_vote"
            if digit == "6":
                return "assignment_consent"
            return "log_progress"
        if any(k in lower for k in ("record", "hisab", "earned", "pending", "paisa", "hisaab")):
            return "ask_record"
        if any(k in lower for k in ("vote", "manzoor", "aapatti", "dispute", "bhugtan")):
            return "payout_vote"
        if any(k in lower for k in ("capacity", "shamta", "load")):
            return "capacity_query"
        if any(k in lower for k in ("consent", "sweekar", "assignment")):
            return "assignment_consent"
        return "log_progress"

    def _escalate(self, session: SessionState, reason: str, lang: str) -> DialogueResult:
        session.flow_name = "idle"
        session.step = "start"
        session.retry_count = 0
        session.context = {}
        session.updated_at = datetime.now(UTC)
        db_msg = f"Escalated to SHG leader: {reason}"
        audio = self._tts_ref("escalate_leader", {"reason": reason}, lang)
        return DialogueResult(
            actions=[
                DialogueAction(
                    action_type=DialogueActionType.ESCALATE,
                    text=db_msg,
                    audio_ref=audio,
                    metadata={"reason": reason},
                )
            ],
            flow_name="idle",
            step="start",
            retry_count=0,
        )

    def _handle_retry_or_escalate(
        self,
        session: SessionState,
        prompt_text: str,
        escalate_reason: str,
        lang: str,
    ) -> DialogueResult:
        session.retry_count += 1
        session.updated_at = datetime.now(UTC)
        if session.retry_count > MAX_REASKS:
            return self._escalate(session, escalate_reason, lang)
        return DialogueResult(
            actions=[
                DialogueAction(
                    action_type=DialogueActionType.CONFIRMATION_REQUEST,
                    text=prompt_text,
                    audio_ref=self._tts_ref("reask", {"attempt": session.retry_count}, lang),
                    metadata={"retry_count": session.retry_count},
                )
            ],
            flow_name=session.flow_name,
            step=session.step,
            retry_count=session.retry_count,
        )

    def _handle_log_progress(
        self,
        db: Session,
        session: SessionState,
        member: Member,
        event: InboundEvent,
        text: str,
        lang: str,
    ) -> DialogueResult:
        order_id = event.order_id or session.context.get("order_id")
        if not order_id:
            order = db.scalar(
                select(Order)
                .where(Order.shg_id == member.shg_id)
                .order_by(Order.created_at.desc())
                .limit(1)
            )
            order_id = order.id if order else ""

        line_id = session.context.get("order_line_id")
        if not line_id and order_id:
            line = db.scalar(select(OrderLine).where(OrderLine.order_id == order_id).limit(1))
            line_id = line.id if line else ""

        # Step 2: awaiting confirmation after voice/text number proposal
        if session.step == "awaiting_confirm":
            cleaned = text.strip().lower()
            if cleaned in ("1", "haan", "ha", "yes", "ok", "confirm"):
                qty = int(session.context["proposed_qty"])
                conf_id = f"conf-{uuid.uuid4().hex[:10]}"
                session.flow_name = "idle"
                session.step = "start"
                session.retry_count = 0
                session.context = {}
                session.updated_at = datetime.now(UTC)
                return DialogueResult(
                    actions=[
                        DialogueAction(
                            action_type=DialogueActionType.LEDGER_PROPOSAL,
                            text=f"Confirmed {qty} pieces for order.",
                            audio_ref=self._tts_ref("progress_saved", {"quantity": qty}, lang),
                            event_type=LedgerEventType.PROGRESS_LOGGED.value,
                            confirmation_id=conf_id,
                            payload={
                                "order_id": order_id,
                                "order_line_id": line_id,
                                "member_id": member.id,
                                "quantity": qty,
                                "source": event.kind.value,
                            },
                        )
                    ],
                    flow_name="idle",
                    step="start",
                    retry_count=0,
                )
            if cleaned in ("2", "nahi", "no"):
                session.step = "awaiting_quantity"
                return self._handle_retry_or_escalate(
                    session,
                    "Kripya sahi sankhya batayein ya keypad par darj karein.",
                    "Member rejected read-back more than twice",
                    lang,
                )

        # Direct keypad entry of an integer quantity (already verified by keypad)
        if event.kind == InboundKind.KEYPAD and text.strip().isdigit():
            qty = int(text.strip())
            if qty > 0:
                conf_id = f"keypad-{uuid.uuid4().hex[:10]}"
                session.flow_name = "idle"
                session.step = "start"
                session.retry_count = 0
                session.context = {}
                session.updated_at = datetime.now(UTC)
                return DialogueResult(
                    actions=[
                        DialogueAction(
                            action_type=DialogueActionType.LEDGER_PROPOSAL,
                            text=f"Keypad entry recorded: {qty} pieces.",
                            audio_ref=self._tts_ref("progress_saved", {"quantity": qty}, lang),
                            event_type=LedgerEventType.PROGRESS_LOGGED.value,
                            confirmation_id=conf_id,
                            payload={
                                "order_id": order_id,
                                "order_line_id": line_id,
                                "member_id": member.id,
                                "quantity": qty,
                                "source": "keypad",
                            },
                        )
                    ],
                    flow_name="idle",
                    step="start",
                    retry_count=0,
                )

        # Parse number from voice/text
        try:
            parses = parse_numbers(text, lang)
        except NotImplementedError:
            parses = parse_numbers(text, "en")

        if not parses or int(round(parses[0].value)) <= 0:
            session.flow_name = "log_progress"
            session.step = "awaiting_quantity"
            session.context = {"order_id": order_id, "order_line_id": line_id}
            return self._handle_retry_or_escalate(
                session,
                "Sankhya samajh nahi aayi. Kripya kitne bag bane phir batayein.",
                "Could not parse progress quantity after 2 re-asks",
                lang,
            )

        qty = int(round(parses[0].value))
        session.flow_name = "log_progress"
        session.step = "awaiting_confirm"
        session.context = {
            "proposed_qty": qty,
            "order_id": order_id,
            "order_line_id": line_id,
        }
        session.updated_at = datetime.now(UTC)
        prompt = f"Aapne {qty} bag bataye hain. Sahi ke liye 1 dabayein, badalne ke liye 2."
        return DialogueResult(
            actions=[
                DialogueAction(
                    action_type=DialogueActionType.CONFIRMATION_REQUEST,
                    text=prompt,
                    audio_ref=self._tts_ref("progress_confirm", {"quantity": qty}, lang),
                    metadata={"proposed_qty": qty},
                )
            ],
            flow_name="log_progress",
            step="awaiting_confirm",
            retry_count=session.retry_count,
        )

    def _handle_ask_record(
        self, db: Session, session: SessionState, member: Member, lang: str
    ) -> DialogueResult:
        lines = list(db.scalars(select(PayoutLine).where(PayoutLine.member_id == member.id)))
        earned = sum(line.net_payout_paise for line in lines)
        received = sum(line.net_payout_paise for line in lines if line.paid_confirmed)
        pending = earned - received
        reply_text = (
            f"{member.name}: kul kamai {format_paise_as_rupees(earned)}, "
            f"prapt {format_paise_as_rupees(received)}, "
            f"baaki {format_paise_as_rupees(pending)}."
        )
        session.flow_name = "idle"
        session.step = "start"
        session.retry_count = 0
        session.updated_at = datetime.now(UTC)
        return DialogueResult(
            actions=[
                DialogueAction(
                    action_type=DialogueActionType.REPLY,
                    text=reply_text,
                    audio_ref=self._tts_ref(
                        "member_record",
                        {"earned": earned, "received": received, "pending": pending},
                        lang,
                    ),
                    metadata={
                        "earned_paise": earned,
                        "received_paise": received,
                        "pending_paise": pending,
                    },
                )
            ],
            flow_name="idle",
            step="start",
            retry_count=0,
        )

    def _handle_payout_vote(
        self, db: Session, session: SessionState, member: Member, text: str, lang: str
    ) -> DialogueResult:
        payout = db.scalar(
            select(Payout)
            .where(Payout.shg_id == member.shg_id)
            .order_by(Payout.created_at.desc())
            .limit(1)
        )
        payout_id = payout.id if payout else session.context.get("payout_id", "")

        cleaned = text.strip().lower()
        if cleaned in ("1", "approve", "manzoor", "haan"):
            session.flow_name = "idle"
            session.step = "start"
            session.retry_count = 0
            session.updated_at = datetime.now(UTC)
            return DialogueResult(
                actions=[
                    DialogueAction(
                        action_type=DialogueActionType.LEDGER_PROPOSAL,
                        text="Payout vote recorded: APPROVE.",
                        audio_ref=self._tts_ref("vote_recorded", {"choice": "approve"}, lang),
                        event_type=LedgerEventType.VOTE_CAST.value,
                        confirmation_id=f"vote-{uuid.uuid4().hex[:10]}",
                        payload={
                            "payout_id": payout_id,
                            "member_id": member.id,
                            "choice": "approve",
                        },
                    )
                ],
                flow_name="idle",
                step="start",
                retry_count=0,
            )
        if cleaned in ("2", "dispute", "aapatti"):
            session.flow_name = "idle"
            session.step = "start"
            session.retry_count = 0
            session.updated_at = datetime.now(UTC)
            return DialogueResult(
                actions=[
                    DialogueAction(
                        action_type=DialogueActionType.LEDGER_PROPOSAL,
                        text="Payout dispute recorded.",
                        audio_ref=self._tts_ref("vote_recorded", {"choice": "dispute"}, lang),
                        event_type=LedgerEventType.DISPUTE_RAISED.value,
                        confirmation_id=f"dispute-{uuid.uuid4().hex[:10]}",
                        payload={
                            "payout_id": payout_id,
                            "member_id": member.id,
                            "choice": "dispute",
                            "reason": "Member pressed 2 to dispute payout statement",
                        },
                    )
                ],
                flow_name="idle",
                step="start",
                retry_count=0,
            )

        session.flow_name = "payout_vote"
        session.step = "awaiting_vote"
        return self._handle_retry_or_escalate(
            session,
            "Payout manzoor karne ke liye 1 dabayein, aapatti ke liye 2 dabayein.",
            "Unclear payout vote after 2 re-asks",
            lang,
        )

    def _handle_capacity_query(
        self, db: Session, session: SessionState, member: Member, lang: str
    ) -> DialogueResult:
        allocs = list(db.scalars(select(Allocation).where(Allocation.member_id == member.id)))
        assigned_total = sum(a.assigned_qty for a in allocs)
        total_cap = member.daily_capacity * member.availability_days
        remaining = max(0, total_cap - member.current_load - assigned_total)
        text = (
            f"{member.name}: daily capacity {member.daily_capacity}, "
            f"assigned {assigned_total}, remaining capacity {remaining} pieces."
        )
        session.flow_name = "idle"
        session.step = "start"
        session.retry_count = 0
        session.updated_at = datetime.now(UTC)
        return DialogueResult(
            actions=[
                DialogueAction(
                    action_type=DialogueActionType.REPLY,
                    text=text,
                    audio_ref=self._tts_ref(
                        "capacity_query",
                        {"remaining": remaining, "assigned": assigned_total},
                        lang,
                    ),
                    metadata={"remaining_capacity": remaining, "assigned_total": assigned_total},
                )
            ],
            flow_name="idle",
            step="start",
            retry_count=0,
        )

    def _handle_assignment_consent(
        self, db: Session, session: SessionState, member: Member, text: str, lang: str
    ) -> DialogueResult:
        alloc = db.scalar(
            select(Allocation)
            .where(Allocation.member_id == member.id, Allocation.consent_status == "proposed")
            .limit(1)
        )
        alloc_id = alloc.id if alloc else session.context.get("allocation_id", "")
        cleaned = text.strip().lower()
        if cleaned in ("1", "accept", "sweekar", "haan"):
            session.flow_name = "idle"
            session.step = "start"
            session.retry_count = 0
            session.updated_at = datetime.now(UTC)
            return DialogueResult(
                actions=[
                    DialogueAction(
                        action_type=DialogueActionType.LEDGER_PROPOSAL,
                        text="Assignment consent accepted.",
                        audio_ref=self._tts_ref("consent_saved", {"accepted": True}, lang),
                        event_type=LedgerEventType.ALLOCATION_CONSENTED.value,
                        confirmation_id=f"alloc-{uuid.uuid4().hex[:10]}",
                        payload={
                            "allocation_id": alloc_id,
                            "member_id": member.id,
                            "accepted": True,
                        },
                    )
                ],
                flow_name="idle",
                step="start",
                retry_count=0,
            )
        if cleaned in ("2", "decline", "mana", "nahi"):
            session.flow_name = "idle"
            session.step = "start"
            session.retry_count = 0
            session.updated_at = datetime.now(UTC)
            return DialogueResult(
                actions=[
                    DialogueAction(
                        action_type=DialogueActionType.LEDGER_PROPOSAL,
                        text="Assignment declined.",
                        audio_ref=self._tts_ref("consent_saved", {"accepted": False}, lang),
                        event_type=LedgerEventType.ALLOCATION_CONSENTED.value,
                        confirmation_id=f"alloc-{uuid.uuid4().hex[:10]}",
                        payload={
                            "allocation_id": alloc_id,
                            "member_id": member.id,
                            "accepted": False,
                        },
                    )
                ],
                flow_name="idle",
                step="start",
                retry_count=0,
            )

        session.flow_name = "assignment_consent"
        session.step = "awaiting_consent"
        return self._handle_retry_or_escalate(
            session,
            "Kaam sweekar karne ke liye 1 dabayein, mana karne ke liye 2 dabayein.",
            "Unclear assignment consent after 2 re-asks",
            lang,
        )

    def handle(self, db: Session, event: InboundEvent) -> DialogueResult:
        """Consume an InboundEvent, advance SessionState, and return DialogueActions."""
        member = self._resolve_member(db, event.sender_phone)
        session = self._get_or_create_session(db, event, member)
        lang = event.language or (member.language if member else "hi")

        if member is None:
            return self._escalate(session, f"Unregistered phone {event.sender_phone}", lang)

        text = self._extract_text(event, lang)

        if session.flow_name == "idle":
            session.flow_name = self._detect_flow(event, text)

        if session.flow_name == "ask_record":
            return self._handle_ask_record(db, session, member, lang)
        if session.flow_name == "capacity_query":
            return self._handle_capacity_query(db, session, member, lang)
        if session.flow_name == "payout_vote":
            return self._handle_payout_vote(db, session, member, text, lang)
        if session.flow_name == "assignment_consent":
            return self._handle_assignment_consent(db, session, member, text, lang)
        return self._handle_log_progress(db, session, member, event, text, lang)
