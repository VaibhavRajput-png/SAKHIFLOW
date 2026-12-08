"""FastAPI dependencies: JWT auth, RBAC role guards, and Idempotency-Key support."""

from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.idempotency import check_idempotency, compute_request_hash, save_idempotency
from app.core.security import UserRole, decode_access_token
from app.db.models import AppUser
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    """Authenticated user context extracted from JWT."""

    user_id: str
    phone_number: str
    role: UserRole
    shg_id: str | None
    member_id: str | None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> CurrentUser:
    """Validate Bearer JWT and resolve user identity."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Missing Bearer token")
    claims = decode_access_token(credentials.credentials)
    user_id = str(claims.get("sub", ""))
    user = db.get(AppUser, user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("User account inactive or missing")
    return CurrentUser(
        user_id=user.id,
        phone_number=user.phone_number,
        role=UserRole(user.role),
        shg_id=user.shg_id,
        member_id=user.member_id,
    )


def require_roles(*allowed_roles: UserRole):
    """Dependency factory enforcing RBAC role membership."""

    def _checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in allowed_roles:
            raise ForbiddenError(f"Role '{user.role.value}' is not authorized for this operation")
        return user

    return _checker


def execute_idempotent(
    db: Session,
    *,
    request: Request,
    idempotency_key: str | None,
    payload: Any,
    fn,
) -> Any:
    """Wrap a mutation handler with optional Idempotency-Key deduplication."""
    if not idempotency_key:
        return fn()

    scope = f"{request.method}:{request.url.path}"
    req_hash = compute_request_hash(payload)
    cached = check_idempotency(db, idempotency_key, scope, req_hash)
    if cached is not None:
        status_code, body = cached
        return JSONResponse(status_code=status_code, content=body)

    result = fn()
    serialized = result.model_dump(mode="json") if hasattr(result, "model_dump") else result
    save_idempotency(db, idempotency_key, scope, req_hash, 200, serialized)
    return result
