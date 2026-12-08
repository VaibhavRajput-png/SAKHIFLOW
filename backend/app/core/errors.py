"""Standardized domain errors and FastAPI exception payloads."""

from typing import Any


class SakhiFlowError(Exception):
    """Base application exception mapped to a standard API error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class NotFoundError(SakhiFlowError):
    """Resource not found."""

    def __init__(self, resource: str, identifier: str) -> None:
        super().__init__(
            code="NOT_FOUND",
            message=f"{resource} '{identifier}' not found",
            status_code=404,
            details={"resource": resource, "id": identifier},
        )


class ForbiddenError(SakhiFlowError):
    """Caller lacks required role or ownership."""

    def __init__(self, message: str = "Insufficient permissions") -> None:
        super().__init__(code="FORBIDDEN", message=message, status_code=403)


class UnauthorizedError(SakhiFlowError):
    """Authentication failed or missing."""

    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(code="UNAUTHORIZED", message=message, status_code=401)


class ConflictError(SakhiFlowError):
    """State conflict or invalid transition."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code="CONFLICT", message=message, status_code=409, details=details)


class ValidationError(SakhiFlowError):
    """Domain validation error."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="VALIDATION_ERROR",
            message=message,
            status_code=422,
            details=details,
        )
