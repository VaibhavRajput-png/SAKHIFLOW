"""Orders, costing quotes, allocations, progress, materials, QA, rescue, expenses, and payouts."""

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fpdf import FPDF
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.agents import propose_order_draft
from app.api.dependencies import CurrentUser, execute_idempotent, get_current_user, require_roles
from app.api.schemas import (
    AllocationConsentRequest,
    ExpenseCreateRequest,
    MaterialIssueRequest,
    OrderConfirmRequest,
    OrderCreateRequest,
    OrderDraftFromMessageRequest,
    OrderLineResponse,
    OrderResponse,
    PaginatedResponse,
    PayoutComputeRequest,
    PayoutConfirmReceiptRequest,
    PayoutDisputeRequest,
    PayoutExportRequest,
    PayoutVoteRequest,
    ProgressLogRequest,
    QACheckRequest,
    QuoteCreateRequest,
    QuoteResponse,
    RescueRequest,
    ThreadEventItem,
)
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError
from app.core.security import UserRole
from app.db.models import (
    Allocation,
    AudioClip,
    Expense,
    LedgerEntry,
    MaterialIssue,
    Member,
    Order,
    OrderLine,
    Payout,
    PayoutLine,
    ProgressEvent,
    QACheck,
    Quote,
    Statement,
)
from app.db.session import get_db
from app.engines import (
    AllocationLineInput,
    AllocationMemberInput,
    CostingInput,
    MaterialCostItem,
    MemberPayoutInput,
    allocate_order,
    compute_costing,
    compute_material_balance,
    compute_payout,
)
from app.engines.costing import format_paise_as_rupees
from app.governance import (
    PayoutStatus,
    approve_payout,
    compute_quorum_status,
    confirm_member_payment,
    export_payout,
    open_payout_voting,
    raise_dispute,
    record_vote,
    required_consent_level,
    send_payout_audio,
    verify_l2_consent_pin,
)
from app.ledger import ConsentLevel, LedgerEventInput, LedgerEventType, append
from app.voice import get_provider_registry

router = APIRouter()


def _order_to_response(db: Session, order: Order) -> OrderResponse:
    lines = list(db.scalars(select(OrderLine).where(OrderLine.order_id == order.id)))
    return OrderResponse(
        id=order.id,
        shg_id=order.shg_id,
        buyer_id=order.buyer_id,
        title=order.title,
        status=order.status,
        deadline_days=order.deadline_days,
        agreed_price_paise=order.agreed_price_paise,
        total_cost_paise=order.total_cost_paise,
        leader_fee_paise=order.leader_fee_paise,
        lines=[
            OrderLineResponse(
                id=line.id,
                sku=line.sku,
                description=line.description,
                quantity=line.quantity,
                unit_piece_rate_paise=line.unit_piece_rate_paise,
                required_skill=line.required_skill,
                completed_quantity=line.completed_quantity,
                rejected_quantity=line.rejected_quantity,
            )
            for line in lines
        ],
    )


def _get_order_or_404(db: Session, order_id: str) -> Order:
    order = db.get(Order, order_id)
    if order is None:
        raise NotFoundError("Order", order_id)
    return order


@router.get("/orders", response_model=PaginatedResponse, tags=["orders"])
def list_orders(
    shg_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse:
    """List orders with pagination."""
    _ = user
    filters = [Order.shg_id == shg_id] if shg_id else []
    total = int(db.scalar(select(func.count()).select_from(Order).where(*filters)) or 0)
    orders = list(
        db.scalars(
            select(Order)
            .where(*filters)
            .order_by(Order.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    items = [_order_to_response(db, o).model_dump() for o in orders]
    return PaginatedResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=items,
        next_offset=offset + limit if offset + limit < total else None,
    )


@router.post("/orders", response_model=OrderResponse, tags=["orders"])
def create_order(
    request: Request,
    body: OrderCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(
        require_roles(UserRole.LEADER, UserRole.ADMIN, UserRole.BUYER, UserRole.FEDERATION)
    ),
    db: Session = Depends(get_db),
) -> Any:
    """Create a draft order with order lines and append ORDER_DRAFTED."""

    def _run() -> OrderResponse:
        order = Order(
            shg_id=body.shg_id,
            buyer_id=body.buyer_id,
            title=body.title,
            status="draft",
            deadline_days=body.deadline_days,
            agreed_price_paise=body.agreed_price_paise,
        )
        db.add(order)
        db.flush()
        total_qty = 0
        for line in body.lines:
            db.add(
                OrderLine(
                    order_id=order.id,
                    sku=line.sku,
                    description=line.description,
                    quantity=line.quantity,
                    unit_piece_rate_paise=line.unit_piece_rate_paise,
                    required_skill=line.required_skill,
                )
            )
            total_qty += line.quantity
        db.flush()

        append(
            db,
            LedgerEventInput(
                shg_id=order.shg_id,
                order_id=order.id,
                event_type=LedgerEventType.ORDER_DRAFTED,
                payload={
                    "order_id": order.id,
                    "buyer_id": order.buyer_id,
                    "title": order.title,
                    "deadline_days": order.deadline_days,
                    "total_quantity": total_qty,
                    "source_channel": "api",
                },
                actor_id=user.user_id,
                consent_level=ConsentLevel.L1,
            ),
        )
        return _order_to_response(db, order)

    res = execute_idempotent(
        db, request=request, idempotency_key=idempotency_key, payload=body.model_dump(), fn=_run
    )
    db.commit()
    return res


@router.post("/orders/draft-from-message", response_model=OrderResponse, tags=["orders"])
def draft_order_from_message(
    request: Request,
    body: OrderDraftFromMessageRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN, UserRole.BUYER)),
    db: Session = Depends(get_db),
) -> Any:
    """Use LLM agent proposal tool (no ledger write) then persist unconfirmed draft."""

    def _run() -> OrderResponse:
        providers = get_provider_registry()
        proposal = propose_order_draft(providers.llm, body.message_text)
        order = Order(
            shg_id=body.shg_id,
            buyer_id=body.buyer_id,
            title=proposal.title,
            status="draft",
            deadline_days=proposal.deadline_days,
        )
        db.add(order)
        db.flush()
        db.add(
            OrderLine(
                order_id=order.id,
                sku="DRAFT-1",
                description=proposal.title,
                quantity=proposal.quantity,
                unit_piece_rate_paise=proposal.unit_piece_rate_paise,
                required_skill=proposal.required_skill,
            )
        )
        db.flush()
        append(
            db,
            LedgerEventInput(
                shg_id=order.shg_id,
                order_id=order.id,
                event_type=LedgerEventType.ORDER_DRAFTED,
                payload={
                    "order_id": order.id,
                    "buyer_id": order.buyer_id,
                    "title": order.title,
                    "deadline_days": order.deadline_days,
                    "total_quantity": proposal.quantity,
                    "source_channel": "llm_proposal",
                },
                actor_id=user.user_id,
                consent_level=ConsentLevel.L1,
            ),
        )
        return _order_to_response(db, order)

    res = execute_idempotent(
        db, request=request, idempotency_key=idempotency_key, payload=body.model_dump(), fn=_run
    )
    db.commit()
    return res


@router.post("/orders/{order_id}/confirm", response_model=OrderResponse, tags=["orders"])
def confirm_order(
    order_id: str,
    request: Request,
    body: OrderConfirmRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> Any:
    """Confirm a draft order with agreed price and append ORDER_CONFIRMED."""

    def _run() -> OrderResponse:
        order = _get_order_or_404(db, order_id)
        order.status = "confirmed"
        order.agreed_price_paise = body.agreed_price_paise
        db.flush()
        append(
            db,
            LedgerEventInput(
                shg_id=order.shg_id,
                order_id=order.id,
                event_type=LedgerEventType.ORDER_CONFIRMED,
                payload={
                    "order_id": order.id,
                    "agreed_price_paise": body.agreed_price_paise,
                    "confirmed_by": user.user_id,
                },
                actor_id=user.user_id,
                consent_level=ConsentLevel.L2,
            ),
        )
        return _order_to_response(db, order)

    res = execute_idempotent(
        db, request=request, idempotency_key=idempotency_key, payload=body.model_dump(), fn=_run
    )
    db.commit()
    return res


@router.get("/orders/{order_id}/board", tags=["orders"])
def get_order_board(
    order_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return production board: totals, done, pending, deadline, and per-member status."""
    _ = user
    order = _get_order_or_404(db, order_id)
    lines = list(db.scalars(select(OrderLine).where(OrderLine.order_id == order.id)))
    total_qty = sum(line.quantity for line in lines)
    done_qty = sum(line.completed_quantity for line in lines)
    pending_qty = max(0, total_qty - done_qty)

    allocs = list(db.scalars(select(Allocation).where(Allocation.order_id == order.id)))
    progress_rows = list(
        db.scalars(select(ProgressEvent).where(ProgressEvent.order_id == order.id))
    )
    members = {m.id: m for m in db.scalars(select(Member).where(Member.shg_id == order.shg_id))}

    assigned_by_member: dict[str, int] = {}
    consent_by_member: dict[str, str] = {}
    for a in allocs:
        assigned_by_member[a.member_id] = assigned_by_member.get(a.member_id, 0) + a.assigned_qty
        consent_by_member[a.member_id] = a.consent_status

    done_by_member: dict[str, int] = {}
    rescue_by_member: dict[str, int] = {}
    for pe in progress_rows:
        done_by_member[pe.member_id] = done_by_member.get(pe.member_id, 0) + pe.quantity
        if pe.is_rescue:
            rescue_by_member[pe.member_id] = rescue_by_member.get(pe.member_id, 0) + pe.quantity

    member_ids = sorted(set(assigned_by_member) | set(done_by_member))
    per_member = [
        {
            "member_id": mid,
            "name": members[mid].name if mid in members else mid,
            "assigned_qty": assigned_by_member.get(mid, 0),
            "done_qty": done_by_member.get(mid, 0),
            "rescue_qty": rescue_by_member.get(mid, 0),
            "pending_qty": max(0, assigned_by_member.get(mid, 0) - done_by_member.get(mid, 0)),
            "consent_status": consent_by_member.get(mid, "unassigned"),
        }
        for mid in member_ids
    ]

    return {
        "order_id": order.id,
        "title": order.title,
        "status": order.status,
        "deadline_days": order.deadline_days,
        "total_qty": total_qty,
        "done_qty": done_qty,
        "pending_qty": pending_qty,
        "per_member": per_member,
    }


def _thread_items(db: Session, order_id: str) -> list[ThreadEventItem]:
    entries = list(
        db.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.order_id == order_id)
            .order_by(LedgerEntry.seq.asc())
        )
    )
    clips = list(db.scalars(select(AudioClip).where(AudioClip.order_id == order_id)))
    clip_refs = [c.storage_ref for c in clips]
    items: list[ThreadEventItem] = []
    for e in entries:
        refs: list[str] = []
        if "audio_ref" in e.payload and e.payload["audio_ref"]:
            refs.append(str(e.payload["audio_ref"]))
        items.append(
            ThreadEventItem(
                id=e.id,
                seq=e.seq,
                event_type=e.event_type,
                actor_id=e.actor_id,
                consent_level=e.consent_level,
                created_at=e.created_at,
                payload=e.payload,
                audio_refs=refs or (clip_refs[:1] if e.event_type == "STATEMENT_DELIVERED" else []),
            )
        )
    return items


@router.get("/orders/{order_id}/thread", tags=["orders"])
def get_order_thread(
    order_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return chronological ledger thread and audio refs for an order."""
    _ = user
    _get_order_or_404(db, order_id)
    items = _thread_items(db, order_id)
    return {"order_id": order_id, "events": [item.model_dump() for item in items]}


@router.get("/orders/{order_id}/thread/stream", tags=["orders"])
def stream_order_thread(
    order_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EventSourceResponse:
    """SSE stream emitting the order's ledger events and audio refs."""
    _ = user
    _get_order_or_404(db, order_id)
    items = _thread_items(db, order_id)

    async def _event_gen():
        for item in items:
            yield {
                "event": item.event_type,
                "id": str(item.seq),
                "data": json.dumps(item.model_dump()),
            }

    return EventSourceResponse(_event_gen())


@router.post("/orders/{order_id}/quote", response_model=QuoteResponse, tags=["costing"])
def create_quote(
    order_id: str,
    request: Request,
    body: QuoteCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> Any:
    """Run pure costing engine, flag underpricing, persist Quote, and append QUOTE_ISSUED."""

    def _run() -> QuoteResponse:
        order = _get_order_or_404(db, order_id)
        cost_res = compute_costing(
            CostingInput(
                materials=[
                    MaterialCostItem(
                        name=m.name, quantity=m.quantity, unit_cost_paise=m.unit_cost_paise
                    )
                    for m in body.materials
                ],
                labour_hours=body.labour_hours,
                hourly_wage_paise=body.hourly_wage_paise,
                waste_bps=body.waste_bps,
                power_lpg_paise=body.power_lpg_paise,
                packaging_paise=body.packaging_paise,
                transport_paise=body.transport_paise,
                other_paise=body.other_paise,
                leader_fee_bps=body.leader_fee_bps,
                leader_fee_base=body.leader_fee_base,  # type: ignore[arg-type]
                target_margin_bps=body.target_margin_bps,
                buyer_price_paise=body.buyer_price_paise,
            )
        )
        prev_count = int(
            db.scalar(select(func.count()).select_from(Quote).where(Quote.order_id == order.id))
            or 0
        )
        buyer_price = body.buyer_price_paise or cost_res.recommended_quote_paise
        quote = Quote(
            order_id=order.id,
            version=prev_count + 1,
            total_cost_paise=cost_res.total_cost_paise,
            min_price_paise=cost_res.min_price_paise,
            recommended_price_paise=cost_res.recommended_quote_paise,
            buyer_price_paise=buyer_price,
            expected_profit_paise=cost_res.expected_profit_paise,
            underpricing_loss_paise=cost_res.expected_loss_paise,
            is_underpriced=cost_res.underpricing_alert,
            breakdown={
                "materials_base_paise": cost_res.materials_base_paise,
                "waste_paise": cost_res.waste_paise,
                "labour_paise": cost_res.labour_paise,
                "leader_fee_paise": cost_res.leader_fee_paise,
            },
            explanation=cost_res.explanation,
        )
        order.total_cost_paise = cost_res.total_cost_paise
        order.leader_fee_paise = cost_res.leader_fee_paise
        db.add(quote)
        db.flush()

        append(
            db,
            LedgerEventInput(
                shg_id=order.shg_id,
                order_id=order.id,
                event_type=LedgerEventType.QUOTE_ISSUED,
                payload={
                    "quote_id": quote.id,
                    "version": quote.version,
                    "total_cost_paise": quote.total_cost_paise,
                    "min_price_paise": quote.min_price_paise,
                    "recommended_price_paise": quote.recommended_price_paise,
                    "buyer_price_paise": quote.buyer_price_paise,
                    "is_underpriced": quote.is_underpriced,
                },
                actor_id=user.user_id,
                consent_level=ConsentLevel.L1,
            ),
        )
        return QuoteResponse(
            id=quote.id,
            order_id=quote.order_id,
            version=quote.version,
            total_cost_paise=quote.total_cost_paise,
            min_price_paise=quote.min_price_paise,
            recommended_price_paise=quote.recommended_price_paise,
            buyer_price_paise=quote.buyer_price_paise,
            expected_profit_paise=quote.expected_profit_paise,
            underpricing_alert=quote.is_underpriced,
            underpricing_loss_paise=quote.underpricing_loss_paise,
            explanation=quote.explanation,
        )

    res = execute_idempotent(
        db, request=request, idempotency_key=idempotency_key, payload=body.model_dump(), fn=_run
    )
    db.commit()
    return res


@router.post("/orders/{order_id}/quote/pdf", tags=["costing"])
def export_quote_pdf(
    order_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Render the latest order quote as a downloadable PDF."""
    _ = user
    order = _get_order_or_404(db, order_id)
    quote = db.scalar(
        select(Quote).where(Quote.order_id == order.id).order_by(Quote.version.desc()).limit(1)
    )
    if quote is None:
        raise NotFoundError("Quote", order_id)

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, f"SakhiFlow Quote - {order.title}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=11)
    lines = [
        f"Order ID: {order.id}",
        f"Quote Version: {quote.version}",
        f"Total Cost: {format_paise_as_rupees(quote.total_cost_paise)}",
        f"Minimum Break-Even Price: {format_paise_as_rupees(quote.min_price_paise)}",
        f"Recommended Quote: {format_paise_as_rupees(quote.recommended_price_paise)}",
        f"Buyer Price: {format_paise_as_rupees(quote.buyer_price_paise)}",
        f"Expected Profit: {format_paise_as_rupees(quote.expected_profit_paise)}",
        f"Underpricing Alert: {'YES' if quote.is_underpriced else 'NO'}",
        f"Notes: {quote.explanation}",
    ]
    for txt in lines:
        pdf.multi_cell(0, 8, txt)
    pdf_bytes = bytes(pdf.output())
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="quote-{order.id[:8]}.pdf"'},
    )


@router.post("/orders/{order_id}/allocation/propose", tags=["allocation"])
def propose_allocation(
    order_id: str,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> Any:
    """Compute optimal allocation via OR-Tools CP-SAT and append ALLOCATION_PROPOSED."""

    def _run() -> dict[str, Any]:
        order = _get_order_or_404(db, order_id)
        order_lines = list(db.scalars(select(OrderLine).where(OrderLine.order_id == order.id)))
        members = list(
            db.scalars(
                select(Member).where(Member.shg_id == order.shg_id, Member.is_active.is_(True))
            )
        )
        plan = allocate_order(
            lines=[
                AllocationLineInput(
                    line_id=ol.id,
                    quantity=ol.quantity,
                    required_skill=ol.required_skill,
                )
                for ol in order_lines
            ],
            members=[
                AllocationMemberInput(
                    member_id=m.id,
                    name=m.name,
                    daily_capacity=m.daily_capacity,
                    skills=list(m.skills),
                    available_days=m.availability_days,
                    current_load=m.current_load,
                )
                for m in members
            ],
            deadline_days=order.deadline_days,
        )
        if not plan.feasible:
            raise ConflictError(plan.explanation)

        created: list[dict[str, Any]] = []
        for item in plan.allocations:
            alloc = Allocation(
                order_id=order.id,
                order_line_id=item.order_line_id,
                member_id=item.member_id,
                assigned_qty=item.assigned_qty,
                consent_status="proposed",
            )
            db.add(alloc)
            db.flush()
            created.append(
                {
                    "allocation_id": alloc.id,
                    "member_id": alloc.member_id,
                    "order_line_id": alloc.order_line_id,
                    "assigned_qty": alloc.assigned_qty,
                }
            )

        append(
            db,
            LedgerEventInput(
                shg_id=order.shg_id,
                order_id=order.id,
                event_type=LedgerEventType.ALLOCATION_PROPOSED,
                payload={
                    "order_id": order.id,
                    "allocations": [
                        {
                            "member_id": a.member_id,
                            "order_line_id": a.order_line_id,
                            "assigned_qty": a.assigned_qty,
                        }
                        for a in plan.allocations
                    ],
                    "binding_constraints": plan.binding_constraints,
                },
                actor_id=user.user_id,
                consent_level=ConsentLevel.L1,
            ),
        )
        return {
            "order_id": order.id,
            "solver_backend": plan.solver_backend,
            "predicted_lateness_days": plan.predicted_lateness_days,
            "binding_constraints": plan.binding_constraints,
            "explanation": plan.explanation,
            "allocations": created,
        }

    res = execute_idempotent(
        db,
        request=request,
        idempotency_key=idempotency_key,
        payload={"order_id": order_id},
        fn=_run,
    )
    db.commit()
    return res


@router.post("/orders/{order_id}/allocation/consent", tags=["allocation"])
def consent_allocation(
    order_id: str,
    body: AllocationConsentRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record member consent or decline for an allocation and append ALLOCATION_CONSENTED."""
    order = _get_order_or_404(db, order_id)
    alloc = db.get(Allocation, body.allocation_id)
    if alloc is None or alloc.order_id != order.id:
        raise NotFoundError("Allocation", body.allocation_id)
    member = db.get(Member, body.member_id)
    if member is None:
        raise NotFoundError("Member", body.member_id)

    level = ConsentLevel.L1
    if member.channel_preference in ("none", "keypad") and body.pin:
        verify_l2_consent_pin(member, body.pin)
        level = ConsentLevel.L2

    alloc.consent_status = "consented" if body.accepted else "declined"
    alloc.consented_at = datetime.now(UTC)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.ALLOCATION_CONSENTED,
            payload={
                "allocation_id": alloc.id,
                "member_id": member.id,
                "order_line_id": alloc.order_line_id,
                "assigned_qty": alloc.assigned_qty,
                "accepted": body.accepted,
            },
            actor_id=user.user_id,
            consent_level=level,
        ),
    )
    db.commit()
    return {
        "allocation_id": alloc.id,
        "consent_status": alloc.consent_status,
        "member_id": member.id,
    }


@router.post("/orders/{order_id}/progress", tags=["execution"])
def log_progress(
    order_id: str,
    request: Request,
    body: ProgressLogRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """Log confirmed member progress and append PROGRESS_LOGGED."""

    def _run() -> dict[str, Any]:
        order = _get_order_or_404(db, order_id)
        line = db.get(OrderLine, body.order_line_id)
        if line is None or line.order_id != order.id:
            raise NotFoundError("OrderLine", body.order_line_id)

        pe = ProgressEvent(
            order_id=order.id,
            order_line_id=line.id,
            member_id=body.member_id,
            quantity=body.quantity,
            is_rescue=False,
            source=body.source,
            confirmation_id=body.confirmation_id,
        )
        line.completed_quantity += body.quantity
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
                    "member_id": body.member_id,
                    "quantity": body.quantity,
                    "is_rescue": False,
                    "source": body.source,
                },
                actor_id=user.user_id,
                confirmation_id=body.confirmation_id,
                consent_level=ConsentLevel.L1,
            ),
        )
        return {"progress_event_id": pe.id, "completed_quantity": line.completed_quantity}

    res = execute_idempotent(
        db, request=request, idempotency_key=idempotency_key, payload=body.model_dump(), fn=_run
    )
    db.commit()
    return res


@router.post("/orders/{order_id}/materials", tags=["execution"])
def record_material_issue(
    order_id: str,
    body: MaterialIssueRequest,
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record material issue/return/usage and compute balance."""
    order = _get_order_or_404(db, order_id)
    total_cost = body.used_qty * body.unit_cost_paise
    mi = MaterialIssue(
        order_id=order.id,
        member_id=body.member_id,
        material_name=body.material_name,
        unit=body.unit,
        issued_qty=body.issued_qty,
        returned_qty=body.returned_qty,
        used_qty=body.used_qty,
        unit_cost_paise=body.unit_cost_paise,
        total_cost_paise=total_cost,
    )
    db.add(mi)
    db.flush()
    balance = compute_material_balance(
        material_name=body.material_name,
        issued_qty=body.issued_qty,
        returned_qty=body.returned_qty,
        used_qty=body.used_qty,
    )
    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.MATERIAL_ISSUED,
            payload={
                "material_issue_id": mi.id,
                "material_name": mi.material_name,
                "member_id": mi.member_id,
                "issued_qty": mi.issued_qty,
                "returned_qty": mi.returned_qty,
                "used_qty": mi.used_qty,
                "total_cost_paise": mi.total_cost_paise,
            },
            actor_id=user.user_id,
            consent_level=ConsentLevel.L1,
        ),
    )
    db.commit()
    return {
        "material_issue_id": mi.id,
        "balance_status": balance.status,
        "unaccounted_qty": balance.unaccounted_qty,
        "explanation": balance.explanation,
    }


@router.post("/orders/{order_id}/qa", tags=["execution"])
def record_qa_check(
    order_id: str,
    body: QACheckRequest,
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN, UserRole.BUYER)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run vision check (fake/http) + record QA sample and decision to ledger."""
    order = _get_order_or_404(db, order_id)
    providers = get_provider_registry()
    score = providers.vision.golden_sample_score(body.sample_ref, ["ref://golden/default.jpg"])
    defects = providers.vision.detect_defects(body.sample_ref)

    qa = QACheck(
        order_id=order.id,
        order_line_id=body.order_line_id,
        member_id=body.member_id,
        sample_ref=body.sample_ref,
        decision=body.decision,
        defect_count=max(body.defect_count, defects.defect_count),
        rework_cost_paise=body.rework_cost_paise,
        notes=body.notes or score.notes,
        checked_by=user.user_id,
    )
    db.add(qa)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.QA_SAMPLE_SUBMITTED,
            payload={
                "qa_check_id": qa.id,
                "order_line_id": qa.order_line_id,
                "member_id": qa.member_id,
                "sample_ref": qa.sample_ref,
            },
            actor_id=user.user_id,
            consent_level=ConsentLevel.L1,
        ),
    )
    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.QA_DECISION,
            payload={
                "qa_check_id": qa.id,
                "decision": qa.decision,
                "defect_count": qa.defect_count,
                "rework_cost_paise": qa.rework_cost_paise,
                "notes": qa.notes,
            },
            actor_id=user.user_id,
            consent_level=ConsentLevel.L2,
        ),
    )
    db.commit()
    return {
        "qa_check_id": qa.id,
        "decision": qa.decision,
        "golden_score": score.score,
        "defect_count": qa.defect_count,
    }


@router.post("/orders/{order_id}/rescue", tags=["execution"])
def approve_rescue(
    order_id: str,
    body: RescueRequest,
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Approve rescue pieces for a member and append RESCUE_PROPOSED + RESCUE_APPROVED."""
    order = _get_order_or_404(db, order_id)
    line = db.get(OrderLine, body.order_line_id)
    if line is None or line.order_id != order.id:
        raise NotFoundError("OrderLine", body.order_line_id)

    pe = ProgressEvent(
        order_id=order.id,
        order_line_id=line.id,
        member_id=body.to_member_id,
        quantity=body.quantity,
        is_rescue=True,
        source="rescue",
    )
    line.completed_quantity += body.quantity
    db.add(pe)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.RESCUE_PROPOSED,
            payload={
                "order_line_id": line.id,
                "from_member_id": body.from_member_id,
                "to_member_id": body.to_member_id,
                "quantity": body.quantity,
                "reason": body.reason,
            },
            actor_id=user.user_id,
            consent_level=ConsentLevel.L1,
        ),
    )
    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.RESCUE_APPROVED,
            payload={
                "order_line_id": line.id,
                "to_member_id": body.to_member_id,
                "quantity": body.quantity,
                "rescue_rate_paise": body.rescue_rate_paise,
                "approved_by": user.user_id,
            },
            actor_id=user.user_id,
            consent_level=ConsentLevel.L2,
        ),
    )
    db.commit()
    return {
        "progress_event_id": pe.id,
        "to_member_id": body.to_member_id,
        "rescue_quantity": body.quantity,
        "completed_quantity": line.completed_quantity,
    }


@router.post("/orders/{order_id}/expenses", tags=["execution"])
def log_expense(
    order_id: str,
    body: ExpenseCreateRequest,
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Log an order expense (optionally flagged) and append to ledger."""
    order = _get_order_or_404(db, order_id)
    exp = Expense(
        order_id=order.id,
        shg_id=order.shg_id,
        category=body.category,
        description=body.description,
        amount_paise=body.amount_paise,
        receipt_ref=body.receipt_ref,
        flagged=bool(body.flag_reason),
        flag_reason=body.flag_reason,
        submitted_by=user.user_id,
    )
    db.add(exp)
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.EXPENSE_LOGGED,
            payload={
                "expense_id": exp.id,
                "category": exp.category,
                "amount_paise": exp.amount_paise,
                "description": exp.description,
                "receipt_ref": exp.receipt_ref,
            },
            actor_id=user.user_id,
            consent_level=ConsentLevel.L1,
        ),
    )
    if exp.flagged and exp.flag_reason:
        append(
            db,
            LedgerEventInput(
                shg_id=order.shg_id,
                order_id=order.id,
                event_type=LedgerEventType.EXPENSE_FLAGGED,
                payload={
                    "expense_id": exp.id,
                    "reason": exp.flag_reason,
                    "flagged_by": user.user_id,
                },
                actor_id=user.user_id,
                consent_level=ConsentLevel.L2,
            ),
        )
    db.commit()
    return {"expense_id": exp.id, "amount_paise": exp.amount_paise, "flagged": exp.flagged}


@router.post("/orders/{order_id}/payout/compute", tags=["payouts"])
def compute_order_payout(
    order_id: str,
    body: PayoutComputeRequest,
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute member payouts, deliver TTS audio statements, and optionally open voting."""
    order = _get_order_or_404(db, order_id)
    lines = list(db.scalars(select(OrderLine).where(OrderLine.order_id == order.id)))
    rate = lines[0].unit_piece_rate_paise if lines else 5000
    progress = list(db.scalars(select(ProgressEvent).where(ProgressEvent.order_id == order.id)))
    qa_checks = list(db.scalars(select(QACheck).where(QACheck.order_id == order.id)))
    expenses = list(db.scalars(select(Expense).where(Expense.order_id == order.id)))

    regular_by_m: dict[str, int] = {}
    rescue_by_m: dict[str, int] = {}
    for pe in progress:
        if pe.is_rescue:
            rescue_by_m[pe.member_id] = rescue_by_m.get(pe.member_id, 0) + pe.quantity
        else:
            regular_by_m[pe.member_id] = regular_by_m.get(pe.member_id, 0) + pe.quantity

    rework_by_m: dict[str, int] = {}
    for qa in qa_checks:
        if qa.member_id and qa.rework_cost_paise > 0:
            rework_by_m[qa.member_id] = rework_by_m.get(qa.member_id, 0) + qa.rework_cost_paise

    alloc_members = {
        a.member_id for a in db.scalars(select(Allocation).where(Allocation.order_id == order.id))
    }
    member_ids = sorted(set(regular_by_m) | set(rescue_by_m) | alloc_members)
    if not member_ids:
        member_ids = [
            m.id
            for m in db.scalars(
                select(Member).where(Member.shg_id == order.shg_id, Member.is_active.is_(True))
            )
        ]

    shared_costs = body.shared_costs_paise or sum(e.amount_paise for e in expenses)
    payout_res = compute_payout(
        gross_payment_paise=body.gross_received_paise,
        members=[
            MemberPayoutInput(
                member_id=mid,
                pieces_done=regular_by_m.get(mid, 0),
                piece_rate_paise=rate,
                rescue_pieces=rescue_by_m.get(mid, 0),
                rescue_rate_paise=(rate * 12) // 10,
                rework_cost_paise=rework_by_m.get(mid, 0),
                advance_deduction_paise=body.advances_by_member.get(mid, 0),
            )
            for mid in member_ids
        ],
        shared_costs_paise=shared_costs,
        leader_fee_paise=body.leader_fee_paise,
        rework_member_share_bps=body.rework_member_share_bps,
        retention_bps=body.retention_bps,
    )

    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.PAYMENT_RECEIVED,
            payload={
                "order_id": order.id,
                "amount_paise": body.gross_received_paise,
                "payment_ref": f"PAY-{order.id[:8]}",
            },
            actor_id=user.user_id,
            consent_level=ConsentLevel.L2,
        ),
    )

    settings = get_settings()
    payout = Payout(
        order_id=order.id,
        shg_id=order.shg_id,
        status=PayoutStatus.DRAFT.value,
        gross_received_paise=payout_res.gross_payment_paise,
        total_costs_paise=payout_res.total_costs_paise,
        leader_fee_paise=payout_res.leader_fee_paise,
        total_member_payout_paise=payout_res.total_member_payout_paise,
        retained_paise=payout_res.retained_paise,
        quorum_bps=settings.default_quorum_bps,
        objection_window_hours=settings.default_objection_window_hours,
    )
    db.add(payout)
    db.flush()

    for line_res in payout_res.lines:
        db.add(
            PayoutLine(
                payout_id=payout.id,
                member_id=line_res.member_id,
                pieces_done=line_res.pieces_done,
                piece_rate_earnings_paise=line_res.piece_rate_earnings_paise,
                rescue_bonus_paise=line_res.rescue_bonus_paise,
                rework_deduction_paise=line_res.rework_deduction_paise,
                advance_deduction_paise=line_res.advance_deduction_paise,
                shared_cost_share_paise=line_res.shared_cost_share_paise,
                net_payout_paise=line_res.net_payout_paise,
            )
        )
    db.flush()

    append(
        db,
        LedgerEventInput(
            shg_id=order.shg_id,
            order_id=order.id,
            event_type=LedgerEventType.PAYOUT_COMPUTED,
            payload={
                "payout_id": payout.id,
                "gross_received_paise": payout.gross_received_paise,
                "total_costs_paise": payout.total_costs_paise,
                "leader_fee_paise": payout.leader_fee_paise,
                "total_member_payout_paise": payout.total_member_payout_paise,
                "retained_paise": payout.retained_paise,
                "reconciled": payout_res.reconciliation_ok,
            },
            actor_id=user.user_id,
            consent_level=ConsentLevel.L2,
        ),
    )

    providers = get_provider_registry()
    members_map = {m.id: m for m in db.scalars(select(Member).where(Member.shg_id == order.shg_id))}
    statements: list[Statement] = []
    for line_res in payout_res.lines:
        m = members_map.get(line_res.member_id)
        lang = m.language if m else "hi"
        tts = providers.tts.synthesize(
            "payout_statement",
            {"amount_rupees": line_res.net_payout_paise // 100},
            lang,
        )
        statements.append(
            Statement(
                payout_id=payout.id,
                member_id=line_res.member_id,
                language=lang,
                summary_text=(
                    f"Net payout {format_paise_as_rupees(line_res.net_payout_paise)} "
                    f"for {line_res.pieces_done} pieces."
                ),
                audio_ref=tts.audio_ref,
                delivered_via=m.channel_preference if m else "phone_sim",
            )
        )
    send_payout_audio(db, payout=payout, statements=statements, actor_id=user.user_id)
    if body.open_voting:
        open_payout_voting(db, payout=payout, actor_id=user.user_id)

    db.commit()
    return {
        "payout_id": payout.id,
        "status": payout.status,
        "reconciliation_ok": payout_res.reconciliation_ok,
        "explanation": payout_res.explanation,
        "total_member_payout_paise": payout.total_member_payout_paise,
        "retained_paise": payout.retained_paise,
    }


def _latest_payout_or_404(db: Session, order_id: str) -> Payout:
    payout = db.scalar(
        select(Payout)
        .where(Payout.order_id == order_id)
        .order_by(Payout.created_at.desc())
        .limit(1)
    )
    if payout is None:
        raise NotFoundError("Payout", order_id)
    return payout


@router.get("/orders/{order_id}/payout/statements", tags=["payouts"])
def get_payout_statements(
    order_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List payout lines and delivered statements for an order's payout."""
    _ = user
    payout = _latest_payout_or_404(db, order_id)
    lines = list(db.scalars(select(PayoutLine).where(PayoutLine.payout_id == payout.id)))
    statements = list(db.scalars(select(Statement).where(Statement.payout_id == payout.id)))
    stmt_by_member = {s.member_id: s for s in statements}
    quorum = compute_quorum_status(db, payout)
    return {
        "payout_id": payout.id,
        "status": payout.status,
        "quorum": {
            "eligible_voters": quorum.eligible_voters,
            "approve_votes": quorum.approve_votes,
            "quorum_required": quorum.quorum_required,
            "quorum_met": quorum.quorum_met,
            "open_disputes": quorum.open_disputes,
        },
        "statements": [
            {
                "payout_line_id": line.id,
                "member_id": line.member_id,
                "pieces_done": line.pieces_done,
                "net_payout_paise": line.net_payout_paise,
                "hold_status": line.hold_status,
                "paid_confirmed": line.paid_confirmed,
                "summary_text": stmt_by_member[line.member_id].summary_text
                if line.member_id in stmt_by_member
                else "",
                "audio_ref": stmt_by_member[line.member_id].audio_ref
                if line.member_id in stmt_by_member
                else None,
            }
            for line in lines
        ],
    }


@router.post("/orders/{order_id}/payout/votes", tags=["payouts"])
def cast_payout_vote(
    order_id: str,
    body: PayoutVoteRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cast an approve or dispute vote on an order's payout."""
    _ = user
    payout = _latest_payout_or_404(db, order_id)
    member = db.get(Member, body.member_id)
    if member is None:
        raise NotFoundError("Member", body.member_id)
    line = db.scalar(
        select(PayoutLine).where(
            PayoutLine.payout_id == payout.id,
            PayoutLine.member_id == member.id,
        )
    )
    amount = line.net_payout_paise if line else 0
    mtype = "no_phone" if member.channel_preference == "none" else "regular"
    req_level = required_consent_level(amount_paise=amount, member_type=mtype)  # type: ignore[arg-type]
    level = req_level if body.pin else ConsentLevel.L1
    vote = record_vote(
        db,
        payout=payout,
        member=member,
        choice=body.choice,
        consent_level=level,
        pin=body.pin,
    )
    quorum = compute_quorum_status(db, payout)
    db.commit()
    return {
        "vote_id": vote.id,
        "choice": vote.choice,
        "quorum_met": quorum.quorum_met,
        "approve_votes": quorum.approve_votes,
    }


@router.post("/orders/{order_id}/payout/disputes", tags=["payouts"])
def raise_payout_dispute(
    order_id: str,
    body: PayoutDisputeRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Raise a line-level dispute so disputed line is held while undisputed lines proceed."""
    _ = user
    payout = _latest_payout_or_404(db, order_id)
    dispute = raise_dispute(
        db,
        payout=payout,
        member_id=body.member_id,
        reason=body.reason,
        payout_line_id=body.payout_line_id,
    )
    db.commit()
    return {
        "dispute_id": dispute.id,
        "payout_line_id": dispute.payout_line_id,
        "payout_status": payout.status,
    }


@router.post("/orders/{order_id}/payout/export", tags=["payouts"])
def approve_and_export_payout(
    order_id: str,
    body: PayoutExportRequest,
    user: CurrentUser = Depends(require_roles(UserRole.LEADER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Approve payout when quorum met and export clear (undisputed) payout lines."""
    payout = _latest_payout_or_404(db, order_id)
    if PayoutStatus(payout.status) in (PayoutStatus.VOTING, PayoutStatus.DISPUTED):
        approve_payout(
            db,
            payout=payout,
            actor_id=user.user_id,
            enforce_objection_window=body.enforce_objection_window,
            allow_partial_with_holds=body.allow_partial_with_holds,
        )
    payout, exported_lines, export_ref = export_payout(db, payout=payout, actor_id=user.user_id)
    db.commit()
    return {
        "payout_id": payout.id,
        "status": payout.status,
        "export_ref": export_ref,
        "exported_lines": len(exported_lines),
        "exported_total_paise": sum(line.net_payout_paise for line in exported_lines),
        "exported_line_ids": [line.id for line in exported_lines],
    }


@router.post("/orders/{order_id}/payout/confirm-receipt", tags=["payouts"])
def confirm_payout_receipt(
    order_id: str,
    body: PayoutConfirmReceiptRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Confirm per-member payment receipt and mark payout PAID when all clear lines confirm."""
    payout = _latest_payout_or_404(db, order_id)
    line = db.get(PayoutLine, body.payout_line_id)
    if line is None or line.payout_id != payout.id:
        raise NotFoundError("PayoutLine", body.payout_line_id)
    confirm_member_payment(db, payout=payout, payout_line=line, confirmed_by=user.user_id)
    db.commit()
    return {
        "payout_id": payout.id,
        "payout_status": payout.status,
        "payout_line_id": line.id,
        "paid_confirmed": line.paid_confirmed,
    }
