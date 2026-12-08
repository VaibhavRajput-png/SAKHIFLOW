"""FastAPI application entrypoint for SakhiFlow."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routes_core import router as core_router
from app.api.routes_orders import router as orders_router
from app.core.config import get_settings
from app.core.errors import SakhiFlowError
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    """Create and configure the SakhiFlow FastAPI application."""
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="SakhiFlow Backend API",
        version="0.1.0",
        description=(
            "Voice-first coordination and payout-governance API for women's "
            "self-help groups (SHGs). All monetary values are integer paise."
        ),
        openapi_url="/openapi.json",
    )

    @app.exception_handler(SakhiFlowError)
    async def sakhiflow_error_handler(_request: Request, exc: SakhiFlowError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    app.include_router(core_router)
    app.include_router(orders_router)
    return app


app = create_app()
