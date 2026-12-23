from types import SimpleNamespace

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app import core
from app.core import DomainError, fetch_one, insert_many, insert_row, rejected_password, session_factory, start_database

metadata = MetaData()
items = Table("items", metadata, Column("id", Integer, primary_key=True), Column("name", String(20)))


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    metadata.create_all(engine)
    with session_factory(engine).begin() as db:
        yield db
    engine.dispose()


def operational_error(message="connection refused", sqlstate=None):
    orig = Exception(message)
    orig.sqlstate = sqlstate
    return OperationalError("SELECT 1", {}, orig)


def test_insert_and_fetch_helpers(session):
    assert insert_row(session, items, {"id": 1, "name": "one"}) == {"id": 1, "name": "one"}
    assert fetch_one(session, items, 1) == {"id": 1, "name": "one"}
    assert fetch_one(session, items, "one", items.c.name)["id"] == 1
    assert fetch_one(session, items, 99, required=False) is None
    with pytest.raises(DomainError) as info:
        fetch_one(session, items, 99)
    assert (info.value.code, info.value.status) == ("NOT_FOUND", 404)


def test_insert_many_chunks_large_batches(session, monkeypatch):
    monkeypatch.setattr(core, "INSERT_CHUNK", 3)
    insert_many(session, items, [{"id": i, "name": str(i)} for i in range(1, 11)])
    insert_many(session, items, [])
    assert session.scalar(select(func.count()).select_from(items)) == 10


def test_rejected_password_detection():
    assert rejected_password(operational_error(sqlstate="28P01"))
    assert rejected_password(operational_error('FATAL: password authentication failed for user "x"'))
    assert not rejected_password(operational_error())


def test_reachable_database_starts_without_changes():
    start_database(create_engine("sqlite://"), local_postgres=False)


@pytest.mark.parametrize(
    ("error", "local", "message"),
    [
        (operational_error(), False, "Could not connect"),
        (operational_error(sqlstate="28P01"), True, "rejected the credentials"),
        (operational_error(sqlstate="3D000"), True, "Could not connect"),
    ],
)
def test_unreachable_database_errors_are_explained(monkeypatch, error, local, message):
    def fail(engine):
        raise error

    monkeypatch.setattr(core, "check_connection", fail)
    with pytest.raises(RuntimeError, match=message):
        start_database(SimpleNamespace(url=make_url("postgresql://u@localhost/db")), local_postgres=local)


def test_local_postgres_requires_a_loopback_windows_install(monkeypatch):
    def fail(engine):
        raise operational_error()

    monkeypatch.setattr(core, "check_connection", fail)
    engine = SimpleNamespace(url=make_url("postgresql://u@db.example.test/db"))
    with pytest.raises(RuntimeError, match="LOCAL_POSTGRES requires"):
        start_database(engine, local_postgres=True)
