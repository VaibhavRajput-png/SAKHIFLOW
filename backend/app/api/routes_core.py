"""Auth, SHGs, Inbox, Member Record, Ledger Verify, Audit, Federation, Health, and Simulator."""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser, execute_idempotent, get_current_user, require_roles
from app.api.schemas import (
    MemberRecordResponse,
    MemberResponse,
    OTPRequest,
    OTPRequestResponse,
    OTPVerifyRequest,
    PaginatedResponse,
    SHGCreateRequest,
    SHGResponse,
    SimulatorInboundRequest,
    SimulatorKeypadRequest,
    TokenResponse,
    UserMeResponse,
)
from app.channels import PhoneSimAdapter
from app.core.config import get_settings
from app.core.errors import NotFoundError, UnauthorizedError
from app.core.security import UserRole, create_access_token
from app.db.models import (
    SHG,
    Allocation,
    AppUser,
    Dispute,
    FederationAlert,
    LedgerEntry,
    Member,
    Order,
    OrderLine,
    Payout,
    PayoutLine,
    ProgressEvent,
    Vote,
)
from app.db.session import get_db
from app.dialogue import DialogueActionType, InboundEvent, InboundKind
from app.ledger import ConsentLevel, LedgerEventInput, LedgerEventType, append, verify_chain
from app.voice import get_provider_registry

router = APIRouter()


@router.post("/auth/otp/request", response_model=OTPRequestResponse, tags=["auth"])
def request_otp(body: OTPRequest) -> OTPRequestResponse:
    """Request an OTP login code (fixed dev code in dev mode)."""
    settings = get_settings()
    hint = settings.dev_otp_code if settings.app_env != "prod" else None
    return OTPRequestResponse(phone_number=body.phone_number, sent=True, dev_hint=hint)


@router.post("/auth/otp/verify", response_model=TokenResponse, tags=["auth"])
def verify_otp(body: OTPVerifyRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Verify dev OTP and issue a signed JWT."""
    settings = get_settings()
    if body.otp_code != settings.dev_otp_code:
        raise UnauthorizedError("Invalid OTP code")

    user = db.scalar(select(AppUser).where(AppUser.phone_number == body.phone_number))
    if user is None:
        raise NotFoundError("AppUser", body.phone_number)

    token = create_access_token(
        subject=user.id,
        role=user.role,
        shg_id=user.shg_id,
        member_id=user.member_id,
    )
    return TokenResponse(
        access_token=token,
        role=user.role,
        user_id=user.id,
        shg_id=user.shg_id,
        member_id=user.member_id,
    )


@router.get("/me", response_model=UserMeResponse, tags=["auth"])
def get_me(user: CurrentUser = Depends(get_current_user)) -> UserMeResponse:
    """Return the authenticated user's profile and role."""
    return UserMeResponse(
        user_id=user.user_id,
        phone_number=user.phone_number,
        role=user.role.value,
        shg_id=user.shg_id,
        member_id=user.member_id,
    )


@router.get("/shgs", response_model=PaginatedResponse, tags=["shgs"])
def list_shgs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse:
    """List SHGs with pagination."""
    _ = user
    total = int(db.scalar(select(func.count()).select_from(SHG)) or 0)
    rows = list(db.scalars(select(SHG).offset(offset).limit(limit)))
    items = [
        SHGResponse(
            id=r.id,
            name=r.name,
            village=r.village,
            district=r.district,
            state=r.state,
            primary_language=r.primary_language,
        ).model_dump()
        for r in rows
    ]
    return PaginatedResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=items,
        next_offset=offset + limit if offset + limit < total else None,
    )


@router.post("/shgs", response_model=SHGResponse, tags=["shgs"])
def create_shg(
    request: Request,
    body: SHGCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(
        require_roles(UserRole.LEADER, UserRole.ADMIN, UserRole.FEDERATION)
    ),
    db: Session = Depends(get_db),
) -> Any:
    """Create a new SHG."""
    _ = user

    def _run() -> SHGResponse:
        shg = SHG(
            name=body.name,
            village=body.village,
            district=body.district,
            state=body.state,
            primary_language=body.primary_language,
        )
        db.add(shg)
        db.commit()
        return SHGResponse(
            id=shg.id,
            name=shg.name,
            village=shg.village,
            district=shg.district,
            state=shg.state,
            primary_language=shg.primary_language,
        )

    res = execute_idempotent(
        db,
        request=request,
        idempotency_key=idempotency_key,
        payload=body.model_dump(),
        fn=_run,
    )
    db.commit()
    return res


@router.get("/shgs/{shg_id}/members", response_model=PaginatedResponse, tags=["shgs"])
def list_shg_members(
    shg_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse:
    """List members belonging to an SHG."""
    _ = user
    if db.get(SHG, shg_id) is None:
        raise NotFoundError("SHG", shg_id)
    total = int(
        db.scalar(select(func.count()).select_from(Member).where(Member.shg_id == shg_id)) or 0
    )
    rows = list(
        db.scalars(select(Member).where(Member.shg_id == shg_id).offset(offset).limit(limit))
    )
    items = [
        MemberResponse(
            id=m.id,
            shg_id=m.shg_id,
            name=m.name,
            role_in_shg=m.role_in_shg,
            language=m.language,
            channel_preference=m.channel_preference,
            daily_capacity=m.daily_capacity,
            skills=list(m.skills),
            availability_days=m.availability_days,
            current_load=m.current_load,
            is_active=m.is_active,
        ).model_dump()
        for m in rows
    ]
    return PaginatedResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=items,
        next_offset=offset + limit if offset + limit < total else None,
    )


@router.get("/inbox", tags=["governance"])
def get_leader_inbox(
    shg_id: str | None = None,
    user: CurrentUser = Depends(
        require_roles(UserRole.LEADER, UserRole.ADMIN, UserRole.FEDERATION)
    ),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return pending leader approvals: draft orders, open disputes, unconsented allocations."""
    target_shg = shg_id or user.shg_id
    draft_orders = list(
        db.scalars(
            select(Order).where(
                Order.status == "draft",
                *([] if not target_shg else [Order.shg_id == target_shg]),
            )
        )
    )
    open_disputes = list(
        db.scalars(select(Dispute).where(Dispute.status.in_(["open", "escalated"])))
    )
    pending_allocs = list(
        db.scalars(select(Allocation).where(Allocation.consent_status == "proposed"))
    )
    return {
        "draft_orders": [{"id": o.id, "title": o.title, "shg_id": o.shg_id} for o in draft_orders],
        "open_disputes": [
            {"id": d.id, "payout_id": d.payout_id, "member_id": d.member_id, "reason": d.reason}
            for d in open_disputes
        ],
        "pending_allocations": len(pending_allocs),
    }


@router.get("/members/{member_id}/record", response_model=MemberRecordResponse, tags=["members"])
def get_member_record(
    member_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MemberRecordResponse:
    """Return earned, received, and pending paise for a member."""
    _ = user
    member = db.get(Member, member_id)
    if member is None:
        raise NotFoundError("Member", member_id)
    lines = list(db.scalars(select(PayoutLine).where(PayoutLine.member_id == member_id)))
    earned = sum(line.net_payout_paise for line in lines)
    received = sum(line.net_payout_paise for line in lines if line.paid_confirmed)
    progress = list(db.scalars(select(ProgressEvent).where(ProgressEvent.member_id == member_id)))
    pieces = sum(p.quantity for p in progress)
    return MemberRecordResponse(
        member_id=member.id,
        name=member.name,
        earned_paise=earned,
        received_paise=received,
        pending_paise=earned - received,
        pieces_completed=pieces,
        updated_at=datetime.now(UTC),
    )


@router.get("/ledger/verify", tags=["ledger"])
def verify_ledger_endpoint(
    shg_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify hash-chain integrity for an SHG's immutable ledger."""
    _ = user
    res = verify_chain(db, shg_id)
    return {
        "shg_id": res.shg_id,
        "valid": res.valid,
        "entries_checked": res.entries_checked,
        "broken_at_seq": res.broken_at_seq,
        "error": res.error,
    }


@router.get("/admin/audit-log", response_model=PaginatedResponse, tags=["admin"])
def get_audit_log(
    shg_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(
        require_roles(UserRole.ADMIN, UserRole.LEADER, UserRole.FEDERATION)
    ),
    db: Session = Depends(get_db),
) -> PaginatedResponse:
    """Return immutable ledger audit entries with pagination."""
    _ = user
    filters = [LedgerEntry.shg_id == shg_id] if shg_id else []
    total = int(db.scalar(select(func.count()).select_from(LedgerEntry).where(*filters)) or 0)
    rows = list(
        db.scalars(
            select(LedgerEntry)
            .where(*filters)
            .order_by(LedgerEntry.seq.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    items = [
        {
            "id": r.id,
            "shg_id": r.shg_id,
            "seq": r.seq,
            "order_id": r.order_id,
            "event_type": r.event_type,
            "actor_id": r.actor_id,
            "consent_level": r.consent_level,
            "created_at": r.created_at,
            "hash": r.hash,
            "payload": r.payload,
        }
        for r in rows
    ]
    return PaginatedResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=items,
        next_offset=offset + limit if offset + limit < total else None,
    )


@router.get("/federation/alerts", response_model=PaginatedResponse, tags=["federation"])
def get_federation_alerts(
    shg_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(
        require_roles(UserRole.FEDERATION, UserRole.ADMIN, UserRole.LEADER)
    ),
    db: Session = Depends(get_db),
) -> PaginatedResponse:
    """List federation escalation alerts."""
    _ = user
    filters = [FederationAlert.shg_id == shg_id] if shg_id else []
    total = int(db.scalar(select(func.count()).select_from(FederationAlert).where(*filters)) or 0)
    rows = list(
        db.scalars(
            select(FederationAlert)
            .where(*filters)
            .order_by(FederationAlert.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    items = [
        {
            "id": a.id,
            "shg_id": a.shg_id,
            "order_id": a.order_id,
            "payout_id": a.payout_id,
            "dispute_id": a.dispute_id,
            "severity": a.severity,
            "reason": a.reason,
            "status": a.status,
            "created_at": a.created_at.isoformat(),
        }
        for a in rows
    ]
    return PaginatedResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=items,
        next_offset=offset + limit if offset + limit < total else None,
    )


def _apply_dialogue_proposals(db: Session, result_actions: list[Any], actor_phone: str) -> None:
    """Commit confirmed dialogue LEDGER_PROPOSAL actions to domain tables and ledger."""
    for action in result_actions:
        if action.action_type != DialogueActionType.LEDGER_PROPOSAL:
            continue
        p = action.payload
        if action.event_type == LedgerEventType.PROGRESS_LOGGED.value:
            order_id = p.get("order_id", "")
            line_id = p.get("order_line_id", "")
            member_id = p.get("member_id", "")
            qty = int(p.get("quantity", 0))
            order = db.get(Order, order_id)
            line = db.get(OrderLine, line_id)
            if order and line and qty > 0:
                pe = ProgressEvent(
                    order_id=order.id,
                    order_line_id=line.id,
                    member_id=member_id,
                    quantity=qty,
                    is_rescue=False,
                    source=str(p.get("source", "voice")),
                    confirmation_id=action.confirmation_id,
                )
                line.completed_quantity += qty
                db.add(pe)
                db.flush()
                append(
                    db,
                    LedgerEventInput(
                        shg_id=order.shg_id,
                        order_id=order.id,
                        event_type=LedgerEventType.PROGRESS_LOGGED,
                        payload={
                            "progress_event_id": pe.id,
                            "order_line_id": line.id,
                            "member_id": member_id,
                            "quantity": qty,
                            "is_rescue": False,
                            "source": pe.source,
                        },
                        actor_id=member_id or actor_phone,
                        confirmation_id=action.confirmation_id,
                        consent_level=ConsentLevel.L1,
                    ),
                )
        elif action.event_type == LedgerEventType.VOTE_CAST.value:
            payout = db.get(Payout, p.get("payout_id", ""))
            member_id = p.get("member_id", "")
            if payout and member_id:
                existing = db.scalar(
                    select(Vote).where(Vote.payout_id == payout.id, Vote.member_id == member_id)
                )
                if existing is None:
                    v = Vote(
                        payout_id=payout.id,
                        member_id=member_id,
                        choice="approve",
                        consent_level="L1",
                        confirmation_id=action.confirmation_id,
                    )
                    db.add(v)
                    db.flush()
                    append(
                        db,
                        LedgerEventInput(
                            shg_id=payout.shg_id,
                            order_id=payout.order_id,
                            event_type=LedgerEventType.VOTE_CAST,
                            payload={
                                "vote_id": v.id,
                                "payout_id": payout.id,
                                "member_id": member_id,
                                "choice": "approve",
                            },
                            actor_id=member_id,
                            confirmation_id=action.confirmation_id,
                            consent_level=ConsentLevel.L1,
                        ),
                    )
        elif action.event_type == LedgerEventType.ALLOCATION_CONSENTED.value:
            alloc = db.get(Allocation, p.get("allocation_id", ""))
            if alloc is not None:
                accepted = bool(p.get("accepted", True))
                alloc.consent_status = "consented" if accepted else "declined"
                alloc.consented_at = datetime.now(UTC)
                order = db.get(Order, alloc.order_id)
                if order is not None:
                    append(
                        db,
                        LedgerEventInput(
                            shg_id=order.shg_id,
                            order_id=order.id,
                            event_type=LedgerEventType.ALLOCATION_CONSENTED,
                            payload={
                                "allocation_id": alloc.id,
                                "member_id": alloc.member_id,
                                "order_line_id": alloc.order_line_id,
                                "assigned_qty": alloc.assigned_qty,
                                "accepted": accepted,
                            },
                            actor_id=alloc.member_id,
                            confirmation_id=action.confirmation_id,
                            consent_level=ConsentLevel.L1,
                        ),
                    )


@router.post("/simulator/inbound", tags=["simulator"])
def simulator_inbound(
    body: SimulatorInboundRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Receive simulated inbound voice/text/photo event and execute confirmed proposals."""
    adapter = PhoneSimAdapter()
    kind = InboundKind(body.kind)
    result = adapter.receive(
        db,
        InboundEvent(
            channel="phone_sim",
            sender_phone=body.sender_phone,
            kind=kind,
            payload_ref=body.payload_ref,
            text=body.text,
            idempotency_key=body.idempotency_key,
            order_id=body.order_id,
        ),
    )
    if not result.duplicate_ignored:
        _apply_dialogue_proposals(db, result.actions, body.sender_phone)
    db.commit()
    return result.model_dump(mode="json")


@router.post("/simulator/keypad", tags=["simulator"])
def simulator_keypad(
    body: SimulatorKeypadRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Receive simulated DTMF keypad digits and execute confirmed proposals."""
    adapter = PhoneSimAdapter()
    result = adapter.receive(
        db,
        InboundEvent(
            channel="phone_sim",
            sender_phone=body.sender_phone,
            kind=InboundKind.KEYPAD,
            text=body.digits,
            idempotency_key=body.idempotency_key,
            order_id=body.order_id,
        ),
    )
    if not result.duplicate_ignored:
        _apply_dialogue_proposals(db, result.actions, body.sender_phone)
    db.commit()
    return result.model_dump(mode="json")


@router.get("/simulator/outbox", tags=["simulator"])
def simulator_outbox(
    phone_number: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fetch outbound voice/text messages delivered to a simulated phone."""
    adapter = PhoneSimAdapter()
    return {"phone_number": phone_number, "messages": adapter.fetch_outbox(db, phone_number)}


@router.get("/health", tags=["health"])
def health() -> dict[str, Any]:
    """Basic liveness health endpoint."""
    settings = get_settings()
    return {"status": "ok", "app_env": settings.app_env, "mock_mode": settings.mock_mode}


@router.get("/health/providers", tags=["health"])
def health_providers() -> dict[str, Any]:
    """Report active mode (fake vs http) for every ML provider."""
    settings = get_settings()
    reg = get_provider_registry(settings)
    return {
        "mock_mode": settings.mock_mode,
        "gpu_worker_url": settings.gpu_worker_url,
        "providers": reg.modes,
    }
