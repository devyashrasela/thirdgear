import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import sessionmaker
from starlette.middleware.base import RequestResponseEndpoint

from app.core.errors import (
    AppError,
    ErrorResponse,
    error_response,
    new_request_id,
    register_error_handlers,
)
from app.core.settings import Settings
from app.db.session import make_engine
from app.modules.scheduling.auto import weekly_clock
from app.routers import files, management, operations

logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok"]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = None
        app.state.session_factory = None
        if settings.database_url is not None:
            engine = make_engine(settings.database_url.get_secret_value())
            app.state.session_factory = sessionmaker(
                bind=engine, expire_on_commit=False
            )
        clock = asyncio.create_task(weekly_clock(app)) if engine is not None else None
        try:
            yield
        finally:
            if clock is not None:
                clock.cancel()
            if engine is not None:
                engine.dispose()

    app = FastAPI(title="ThirdGear API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    register_error_handlers(app)
    # Added first so it sits innermost: it then sees whole bodies and can skip small ones.
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)

    @app.middleware("http")
    async def attach_request_id(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request.state.request_id = new_request_id()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled API error (%s)", request.state.request_id)
            return error_response(
                request,
                AppError(500, "INTERNAL_ERROR", "An unexpected error occurred."),
            )
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[str(settings.web_origin).removesuffix("/")],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        expose_headers=["X-Request-ID", "Retry-After"],
        # Browsers otherwise repeat the preflight request every ten minutes.
        max_age=7200,
    )

    @app.get(
        "/health",
        operation_id="getHealth",
        tags=["health"],
        responses={500: {"model": ErrorResponse}},
    )
    def health() -> HealthResponse:
        return HealthResponse(status="ok")

    app.include_router(management.router, prefix="/api/v1")
    app.include_router(operations.router, prefix="/api/v1")
    app.include_router(files.router, prefix="/api/v1")
    from app.routers import records
    app.include_router(records.router, prefix="/api/v1")
    return app


app = create_app()
