"""HTTP behaviour that needs no PostgreSQL: request guards, error envelopes and the API contract.

The app runs against in-memory SQLite; every request here is rejected before any query that
needs the real schema.
"""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool
from support import BASE, make_settings

from app.core import DomainError
from app.main import BODY_LIMIT, create_app


@pytest.fixture
def app():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    app = create_app(make_settings(), engine)

    @app.get("/test/domain-error")
    def domain_error():
        raise DomainError("SAMPLE", "Sample failure.", 418, field="name")

    @app.get("/test/integrity-error")
    def integrity_error():
        raise IntegrityError("INSERT ...", {"secret": "1200000"}, Exception("duplicate key"))

    @app.get("/test/crash")
    def crash():
        raise RuntimeError("salary 1200000 leaked")

    yield app
    engine.dispose()


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def error(result, status, code):
    assert result.status_code == status, result.text
    body = result.json()["error"]
    assert body["code"] == code
    return body


def test_health_and_security_headers(client):
    result = client.get("/health")
    assert result.json() == {"status": "ok"}
    assert result.headers["cache-control"] == "no-store"
    assert result.headers["x-content-type-options"] == "nosniff"
    assert result.headers["referrer-policy"] == "no-referrer"
    UUID(result.headers["x-request-id"])


def test_errors_use_the_envelope_with_request_id(client):
    result = client.get(BASE + "/employees")
    body = error(result, 401, "UNAUTHENTICATED")
    assert body["request_id"] == result.headers["x-request-id"]
    assert body["details"] == []


def test_domain_error_reports_its_field(client):
    body = error(client.get("/test/domain-error"), 418, "SAMPLE")
    assert body["message"] == "Sample failure."
    assert body["details"] == [{"field": "name", "code": "SAMPLE"}]


def test_database_and_unexpected_errors_never_leak_details(client):
    error(client.get("/test/integrity-error"), 409, "CONSTRAINT_CONFLICT")
    result = client.get("/test/crash")
    body = error(result, 500, "INTERNAL_ERROR")
    assert "1200000" not in result.text and body["message"] == "An unexpected error occurred."


def test_validation_errors_list_each_field(client):
    body = error(
        client.post(BASE + "/auth/login", json={"email": "hr@example.test", "extra": 1}), 422, "INVALID_REQUEST"
    )
    assert {detail["field"] for detail in body["details"]} == {"body.password", "body.extra"}


def test_oversized_bodies_are_rejected_before_reading(client):
    result = client.post(BASE + "/auth/login", content=b"x" * (BODY_LIMIT + 1))
    error(result, 413, "UPLOAD_LIMIT")
    assert result.headers["x-content-type-options"] == "nosniff"


def test_uploads_must_declare_their_length(client):
    for path in ("/imports", "/imports/preview"):
        error(client.post(BASE + path, content=iter([b"chunked"])), 411, "LENGTH_REQUIRED")


def test_cross_origin_login_is_refused(client):
    body = {"email": "hr@example.test", "password": "irrelevant"}
    error(client.post(BASE + "/auth/login", json=body, headers={"Origin": "http://evil.test"}), 403, "INVALID_ORIGIN")


def test_openapi_contract(client):
    schema = client.get("/openapi.json").json()
    assert "APIKeyCookie" in schema["components"]["securitySchemes"]
    parameters = schema["paths"]["/api/v1/employees"]["post"]["parameters"]
    assert any(p["name"] == "X-CSRF-Token" and p["in"] == "header" for p in parameters)
    responses = schema["paths"]["/api/v1/employees"]["get"]["responses"]
    assert responses["409"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorEnvelope")
    assert set(schema["paths"]) >= {"/api/v1/imports", "/api/v1/imports/preview", "/api/v1/imports/template"}


def test_built_frontend_serves_deep_links_and_keeps_api_routes_separate(app, tmp_path):
    (tmp_path / "index.html").write_text("<html>Employee Salary Management</html>", encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index-abc.js").write_text("console.log('ready')", encoding="utf-8")

    hosted = create_app(make_settings(frontend_dist=tmp_path), app.state.engine)
    with TestClient(hosted) as browser:
        assert "Employee Salary Management" in browser.get("/").text
        profile = browser.get("/employees/42", headers={"Accept": "text/html"})
        assert profile.status_code == 200 and "Employee Salary Management" in profile.text
        assert browser.get("/assets/index-abc.js").text == "console.log('ready')"
        assert browser.get("/assets/stale.js").status_code == 404
        assert browser.get("/api/v1/missing", headers={"Accept": "text/html"}).status_code == 404
        assert browser.get("/health").json() == {"status": "ok"}
