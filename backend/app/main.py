"""BeforeYouPromise FastAPI application factory."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from ai.preprocessing.ingestion import DataValidationError
from backend.app.api.routes import router
from backend.app.config.logging import configure_logging
from backend.app.config.settings import Settings
from backend.app.services.dataset_store import LocalDatasetStore

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    configure_logging()
    resolved_settings = settings or Settings.from_environment()
    application = FastAPI(
        title="BeforeYouPromise API",
        version="0.1.0",
        description="Production commitment feasibility before a customer promise is made.",
    )
    application.state.settings = resolved_settings
    application.state.dataset_store = LocalDatasetStore(resolved_settings.data_dir)
    application.include_router(router)

    frontend_dir = Path(__file__).resolve().parents[2] / "frontend"
    application.mount(
        "/static",
        StaticFiles(directory=frontend_dir),
        name="static",
    )

    @application.get("/", include_in_schema=False)
    def frontend() -> FileResponse:
        return FileResponse(frontend_dir / "index.html")

    @application.exception_handler(DataValidationError)
    async def data_validation_error_handler(
        _request: Request, exc: DataValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "code": "INVALID_PRODUCTION_DATA",
                "message": exc.message,
                "details": [issue.as_dict() for issue in exc.issues],
            },
        )

    @application.exception_handler(RequestValidationError)
    async def request_validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        details = [
            {
                "code": "INVALID_REQUEST_FIELD",
                "message": error["msg"],
                "column": ".".join(str(item) for item in error["loc"] if item != "body"),
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "code": "INVALID_REQUEST",
                "message": "Some request fields need attention.",
                "details": details,
            },
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if isinstance(exc.detail, dict) and "code" in exc.detail:
            content = {**exc.detail, "details": exc.detail.get("details", [])}
        else:
            content = {
                "code": "HTTP_ERROR",
                "message": str(exc.detail),
                "details": [],
            }
        return JSONResponse(status_code=exc.status_code, content=content)

    @application.exception_handler(Exception)
    async def unexpected_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API error", extra={"event": "unhandled_error"})
        return JSONResponse(
            status_code=500,
            content={
                "code": "INTERNAL_ERROR",
                "message": "The analysis could not be completed. No customer commitment was made.",
                "details": [],
            },
        )

    return application


app = create_app()
