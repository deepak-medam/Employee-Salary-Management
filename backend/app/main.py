"""The FastAPI application: feature routers, request guards, and structured error responses."""

import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from . import auth, bands, employees, imports, insights, organization, reports
from .core import MB, DomainError, check_connection, load_settings, make_engine, session_factory, start_database

UPLOAD_PATHS = ("/api/v1/imports", "/api/v1/imports/preview")
BODY_LIMIT = 1 * MB
# Multipart framing around the file itself.
UPLOAD_OVERHEAD = 1 * MB
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class ErrorDetail(BaseModel):
    field: str | None = None
    code: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)
    request_id: str | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody


def api_router():
    """All feature endpoints under /api/v1, documented with the shared error envelope."""
    router = APIRouter(
        prefix="/api/v1",
        responses={code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409, 410, 413, 415, 422)},
    )
    for feature in (auth, employees, organization, bands, reports, insights, imports):
        router.include_router(feature.router)
    return router


def error_response(request, code, message, status, details=None):
    body = {
        "code": code,
        "message": message,
        "details": details or [],
        "request_id": getattr(request.state, "request_id", None),
    }
    return JSONResponse({"error": body}, status_code=status)


def _body_limit_error(request, upload_limit):
    """Reject oversized bodies by Content-Length before they are read."""
    is_upload = request.url.path in UPLOAD_PATHS
    limit = upload_limit + UPLOAD_OVERHEAD if is_upload else BODY_LIMIT
    length = request.headers.get("content-length")
    if length and (not length.isdigit() or int(length) > limit):
        return error_response(request, "UPLOAD_LIMIT", "Request body exceeds its size limit.", 413)
    # Uploads must declare their size, so multipart parsing can never spool an unbounded body.
    if is_upload and request.method == "POST" and not length:
        return error_response(request, "LENGTH_REQUIRED", "Upload requires Content-Length.", 411)
    return None


def _install_error_handlers(app):
    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        details = [{"field": exc.field, "code": exc.code}] if exc.field else []
        return error_response(request, exc.code, exc.message, exc.status, details)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        details = [{"field": ".".join(str(part) for part in e["loc"]), "code": e["type"]} for e in exc.errors()]
        return error_response(request, "INVALID_REQUEST", "Check request fields.", 422, details)

    @app.exception_handler(IntegrityError)
    async def integrity_error(request, exc):
        return error_response(request, "CONSTRAINT_CONFLICT", "The change conflicts with existing data.", 409)

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        # Never echo exception text: it can contain SQL or spreadsheet values.
        return error_response(request, "INTERNAL_ERROR", "An unexpected error occurred.", 500)


def create_app(config=None, engine=None):
    owns_engine = engine is None

    @asynccontextmanager
    async def lifespan(app):
        await asyncio.to_thread(start_database, app.state.engine, local_postgres=app.state.config.local_postgres)
        yield
        if owns_engine:
            app.state.engine.dispose()

    app = FastAPI(
        title="Employee Salary Management",
        version="0.1.0",
        description="Compensation amounts are in INR.",
        lifespan=lifespan,
    )
    app.state.config = config or load_settings()
    app.state.engine = engine or make_engine(app.state.config.database_url)
    app.state.factory = session_factory(app.state.engine)

    @app.middleware("http")
    async def guard_requests(request: Request, call_next):
        request.state.request_id = str(uuid4())
        result = _body_limit_error(request, app.state.config.upload_limit) or await call_next(request)
        result.headers["X-Request-ID"] = request.state.request_id
        result.headers.update(SECURITY_HEADERS)
        return result

    _install_error_handlers(app)

    @app.get("/health")
    def health():
        check_connection(app.state.engine)
        return {"status": "ok"}

    app.include_router(api_router())
    dist = app.state.config.frontend_dist
    if dist is not None:
        index = dist / "index.html"
        if not index.is_file():
            raise RuntimeError("FRONTEND_DIST must point to a built frontend.")
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="frontend-assets")

        @app.get("/{path:path}", include_in_schema=False)
        def frontend(request: Request, path: str):
            if path.partition("/")[0] == "api" or (path and "text/html" not in request.headers.get("accept", "")):
                raise HTTPException(status_code=404)
            return FileResponse(index)

    return app


app = create_app()
