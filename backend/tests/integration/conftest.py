"""PostgreSQL fixtures. Each test runs in its own throwaway schema of TEST_DATABASE_URL."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from support import BASE, HR_EMAIL, PASSWORD, make_settings, sign_in

from app.cli import initialize
from app.core import session_factory
from app.main import create_app
from app.models import metadata

HERE = Path(__file__).parent


def pytest_collection_modifyitems(items):
    for item in items:
        if HERE in Path(item.fspath).parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture
def database():
    """Yield (engine, session factory, HR account id) for an initialized, empty schema."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests.")
    url = make_url(url)
    assert url.get_backend_name() == "postgresql"
    admin = create_engine(url, hide_parameters=True)
    schema = "test_" + uuid4().hex
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, hide_parameters=True)
    try:
        factory = session_factory(engine)
        with factory.begin() as db:
            metadata.create_all(db.connection())
            actor = initialize(db, HR_EMAIL, PASSWORD)
        yield engine, factory, actor
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def factory(database):
    return database[1]


@pytest.fixture
def client(database):
    """A signed-in API client."""
    engine, _, _ = database
    with TestClient(create_app(make_settings(), engine)) as client:
        sign_in(client)
        yield client


@pytest.fixture
def configured(client):
    """Two departments, a title and a grade. Returns ({code: id}, data revision)."""
    revision, refs = 0, {}
    for kind, code, name in [
        ("departments", "ENG", "Engineering"),
        ("departments", "OPS", "Operations"),
        ("job_titles", "DEV", "Developer"),
        ("job_grades", "G1", "Grade 1"),
    ]:
        result = client.post(
            f"{BASE}/reference-data/{kind}", json={"expected_data_revision": revision, "code": code, "name": name}
        )
        assert result.status_code == 201, result.text
        refs[code] = result.json()["id"]
        revision = result.json()["data_revision"]
    return refs, revision
