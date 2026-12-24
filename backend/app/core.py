"""Shared foundations: settings, errors, database access, and HTTP helpers used by every feature."""

import os
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Generic, TypeVar

from fastapi import Depends, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from pydantic_settings import BaseSettings, DotEnvSettingsSource, SettingsConfigDict
from sqlalchemy import create_engine, func, insert, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

# --- Settings ------------------------------------------------------------------------------------

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
MB = 1024 * 1024


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    database_url: str = "postgresql+psycopg://acme:acme@localhost:5432/acme"
    local_postgres: bool = False
    secure_cookies: bool = True
    frontend_dist: Path | None = None
    session_hours: int = 12
    hr_email: str = "hr@example.test"
    hr_password: str = ""
    upload_limit: int = 15 * MB
    expanded_limit: int = 150 * MB


def load_settings():
    settings = Settings()
    if settings.local_postgres:
        # The bundled local PostgreSQL belongs to this project, so its .env DATABASE_URL wins
        # over any DATABASE_URL left in the shell environment.
        project = DotEnvSettingsSource(Settings, env_file=ENV_FILE)()
        settings.database_url = project.get("database_url", settings.database_url)
    return settings


# --- Errors --------------------------------------------------------------------------------------


class DomainError(Exception):
    """A business-rule violation, rendered by the API as a structured error envelope."""

    def __init__(self, code: str, message: str, status: int = 422, field: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.field = field


def require(condition: object, code: str, message: str, status: int = 422, field: str | None = None):
    """Raise a DomainError unless the condition holds."""
    if not condition:
        raise DomainError(code, message, status, field)


# --- Database ------------------------------------------------------------------------------------

INSERT_CHUNK = 1000
LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


def make_engine(url: str):
    # hide_parameters keeps bound values, including compensation, out of SQL errors and logs.
    return create_engine(url, pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 5})


def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


def get_db(request: Request):
    """FastAPI dependency: one transaction per request, committed when the handler succeeds."""
    with request.app.state.factory.begin() as db:
        yield db


def fetch_one(db, table, key, column=None, *, required=True):
    """Fetch a row as a dict by primary key (or another column); 404 if required and missing."""
    column = table.c.id if column is None else column
    row = db.execute(select(table).where(column == key)).mappings().first()
    require(row is not None or not required, "NOT_FOUND", "Record not found.", 404)
    return dict(row) if row is not None else None


def insert_row(db, table, values):
    """Insert one row and return it, including database defaults, as a dict."""
    return dict(db.execute(insert(table).values(**values).returning(*table.c)).mappings().one())


def insert_many(db, table, rows):
    """Bulk insert in bounded chunks to keep statement size reasonable."""
    for offset in range(0, len(rows), INSERT_CHUNK):
        db.execute(insert(table), rows[offset : offset + INSERT_CHUNK])


def check_connection(engine):
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def start_database(engine, *, local_postgres):
    """Verify the database is reachable, starting the bundled Windows PostgreSQL if configured."""
    try:
        check_connection(engine)
        return
    except OperationalError as exc:
        # Only an unreachable server is worth starting; auth or server-side errors are final.
        if not local_postgres or _server_responded(exc):
            raise database_error(exc) from None

    log, started = _start_local_postgres(engine.url)
    try:
        check_connection(engine)
    except OperationalError as exc:
        if not started and not _server_responded(exc):
            raise _start_failed(log) from None
        raise database_error(exc) from None


def _start_local_postgres(url):
    root = os.environ.get("LOCALAPPDATA")
    if os.name != "nt" or not root or url.host not in LOOPBACK_HOSTS:
        raise RuntimeError(
            "LOCAL_POSTGRES requires the Windows local PostgreSQL installation and a loopback DATABASE_URL."
        )
    local = Path(root) / "EmployeeSalaryManagement"
    control = local / "pgsql" / "bin" / "pg_ctl.exe"
    data = local / "postgres-data"
    log = local / "postgresql.log"
    if not control.is_file() or not (data / "PG_VERSION").is_file():
        raise RuntimeError(f"The local PostgreSQL installation or its data directory is missing under {local}.")
    command = [str(control), "-D", str(data), "-l", str(log), "-o", f"-p {url.port or 5432} -h localhost"]
    try:
        result = subprocess.run(
            [*command, "-w", "-t", "15", "start"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=20,
            check=False,  # The reconnect attempt decides whether startup worked.
        )
    except (OSError, subprocess.TimeoutExpired):
        raise _start_failed(log) from None
    return log, result.returncode == 0


def _start_failed(log):
    return RuntimeError(f"Could not start local PostgreSQL. Check {log}.")


def _server_responded(error):
    return bool(getattr(error.orig, "sqlstate", None)) or rejected_password(error)


def rejected_password(error):
    return getattr(error.orig, "sqlstate", None) == "28P01" or "password authentication failed" in str(error.orig)


def database_error(error):
    if rejected_password(error):
        return RuntimeError("PostgreSQL rejected the credentials in DATABASE_URL. Check the project .env file.")
    return RuntimeError("Could not connect to the PostgreSQL database. Check DATABASE_URL and the database server.")


# --- HTTP helpers --------------------------------------------------------------------------------

Db = Annotated[Session, Depends(get_db)]
PageNumber = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]

# Request field types.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Country = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
Amount = Annotated[str, StringConstraints(pattern=r"^\d{1,20}(\.\d{1,4})?$")]


class Strict(BaseModel):
    """Base for request bodies: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


T = TypeVar("T")


class Page(BaseModel, Generic[T]):  # noqa: UP046 - Pydantic generic response model
    items: list[T]
    total: int
    page: int
    page_size: int
    data_revision: int | None = None


def response(value, status=200):
    """JSON response with money (Decimal) serialized as exact decimal strings."""
    return JSONResponse(jsonable_encoder(value, custom_encoder={Decimal: str}), status_code=status)


def paginated(items, page, size, revision=None):
    result = {"items": items[(page - 1) * size : page * size], "total": len(items), "page": page, "page_size": size}
    if revision is not None:
        result["data_revision"] = revision
    return result


def query_page(db, query, page, size, *, serialize=dict):
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = db.execute(query.offset((page - 1) * size).limit(size)).mappings()
    return {"items": [serialize(row) for row in rows], "total": total, "page": page, "page_size": size}
