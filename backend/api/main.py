"""CoETL API application."""

from __future__ import annotations

import logging
import os
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from api.config import Settings, get_settings
from api.routes import (
    auth,
    organization_workflows,
    organizations,
    runs,
    sharing,
    workflows,
)
from api.services.gotrue import GoTrueClient
from api.services.organizations import OrganizationStore
from api.services.storage import UploadStorage
from api.services.workflows import WorkflowStore
from api.utils.airflow_api import AirflowAPIError, build_client
from api.utils.body_limit import BodySizeLimitMiddleware
from api.utils.db_hosts import DatabaseHostPolicy
from api.utils.uploads import MAX_UPLOAD_REQUEST_BYTES

logger = logging.getLogger(__name__)

# Methods and headers the API actually uses. Listed rather than wildcarded so that widening what
# a browser may send cross-origin is a visible change.
CORS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
CORS_HEADERS = ["Authorization", "Content-Type"]

# One id per request, so a caller who reports an error and a line in this process's own logs can
# be tied together without a payload ever crossing that boundary. A context variable rather than
# a parameter: logging calls deep inside a route have no request object to thread it through.
_request_id: ContextVar[str] = ContextVar("request_id", default="-")


class _RequestIDFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id.get()
        return True


# What any request body may weigh unless its route says otherwise.
DEFAULT_BODY_LIMIT = 1024 * 1024


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application.

    Taking settings as an argument keeps the app constructible in a test without a fully
    populated environment.
    """
    settings = settings or get_settings()
    handler = logging.StreamHandler()
    handler.addFilter(_RequestIDFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"))
    logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # One HTTP client for the process, so connections to Airflow are pooled and the service
        # token is fetched once rather than per request.
        app.state.airflow = build_client(settings)
        app.state.gotrue = GoTrueClient(settings.auth_api_base, settings.supabase_anon_key)
        app.state.storage = UploadStorage(settings.supabase_url, settings.supabase_anon_key)
        app.state.workflows = WorkflowStore(settings.supabase_url, settings.supabase_anon_key)
        app.state.organizations = OrganizationStore(settings.supabase_url, settings.supabase_anon_key)
        try:
            yield
        finally:
            await app.state.airflow.aclose()
            await app.state.gotrue.aclose()
            await app.state.storage.aclose()
            await app.state.workflows.aclose()
            await app.state.organizations.aclose()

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
    app.state.database_hosts = DatabaseHostPolicy(settings.database_allowed_hosts)

    # Reads the connecting client's real address and scheme out of X-Forwarded-For/-Proto, but
    # only from a connection this process believes is the reverse proxy - anyone else's forwarded
    # headers are ignored, so they cannot spoof a client address or force the scheme logged.
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=list(settings.forwarded_allow_ips))

    @app.middleware("http")
    async def assign_request_id(request: Request, call_next):
        """Every response leaves with the same id, including one from a bug.

        A handler registered for the bare `Exception` type is not reached through the normal
        routing: Starlette pulls it out into `ServerErrorMiddleware`, which sits outside every
        middleware added here, so a response it builds would never reach the header below. Catching
        here instead means one path builds that response, and it is the one place with the id.
        """
        request_id = uuid.uuid4().hex
        request.state.request_id = request_id
        token = _request_id.set(request_id)
        try:
            try:
                response = await call_next(request)
            except Exception:
                logger.exception("unhandled error (request_id=%s)", request_id)
                response = JSONResponse(
                    status_code=500, content={"detail": "Internal Server Error", "request_id": request_id}
                )
        finally:
            _request_id.reset(token)
        response.headers["X-Request-Id"] = request_id
        return response

    # A body is refused once it passes what its route allows, before the route reads it. Every
    # route takes a small JSON document except the one that takes a file.
    app.add_middleware(
        BodySizeLimitMiddleware,
        default_limit=DEFAULT_BODY_LIMIT,
        path_limits={
            "/api/workflows/file_input": MAX_UPLOAD_REQUEST_BYTES,
            # A workflow file is small; the allowance is for its multipart framing.
            "/api/workflows/upload": 2 * 1024 * 1024,
        },
    )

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
    app.include_router(workflows.router)
    app.include_router(runs.router)
    app.include_router(sharing.router)
    app.include_router(organizations.router)
    app.include_router(organization_workflows.router)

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
