"""CoETL API application."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.config import Settings, get_settings
from api.routes import auth
from api.services.gotrue import GoTrueClient
from api.utils.airflow_api import AirflowAPIError, build_client

logger = logging.getLogger(__name__)

# Methods and headers the API actually uses. Listed rather than wildcarded so that widening what
# a browser may send cross-origin is a visible change.
CORS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
CORS_HEADERS = ["Authorization", "Content-Type"]


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application.

    Taking settings as an argument keeps the app constructible in a test without a fully
    populated environment.
    """
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # One HTTP client for the process, so connections to Airflow are pooled and the service
        # token is fetched once rather than per request.
        app.state.airflow = build_client(settings)
        app.state.gotrue = GoTrueClient(settings.auth_api_base, settings.supabase_anon_key)
        try:
            yield
        finally:
            await app.state.airflow.aclose()
            await app.state.gotrue.aclose()

    # The interactive docs are off unless asked for: they publish the shape of every endpoint,
    # and nothing outside development needs them.
    docs_enabled = os.getenv("API_DOCS_ENABLED", "false").strip().lower() == "true"

    app = FastAPI(
        title="CoETL API",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings

    # An empty allow-list means no cross-origin request is permitted, so the middleware is left
    # off entirely rather than installed with nothing to allow.
    if settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_allowed_origins),
            allow_credentials=True,
            allow_methods=CORS_METHODS,
            allow_headers=CORS_HEADERS,
        )

    @app.exception_handler(AirflowAPIError)
    async def airflow_error_handler(request, exc: AirflowAPIError) -> JSONResponse:
        """Answer with the status and nothing more.

        What Airflow said about the failure is already in this service's logs; passing it on
        would describe internal hosts and configuration to whoever made the request.
        """
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        """Say which field was wrong and why, without repeating what was submitted.

        The default response includes each rejected value, which for a sign-up or a password
        change is the password.
        """
        errors = [{"loc": list(error["loc"]), "msg": error["msg"]} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    app.include_router(auth.router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Liveness probe for the container healthcheck."""
        return {"status": "ok"}

    return app


def __getattr__(name: str):
    """Build the application on first access to `app`.

    `uvicorn api.main:app` resolves the attribute, which is where settings are read and a missing
    one stops the process. Deferring it to that moment keeps the module importable - by a test, or
    by anything that wants the factory - without a fully populated environment.
    """
    if name == "app":
        application = create_app()
        globals()["app"] = application
        return application
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
