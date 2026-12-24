"""Set up the application database and populate a fresh demo database.

python -m app.cli init-db
python -m app.cli seed-demo
"""

import argparse
from collections import defaultdict
from pathlib import Path

from sqlalchemy import func, inspect, select

from . import models as m
from .auth import hasher
from .bands import add_band
from .core import DomainError, insert_row, load_settings, make_engine, require, session_factory, start_database
from .imports import Corrections, commit
from .money import paise, percentile
from .organization import lock_organization
from .population import Filters, resolve

MIN_PASSWORD_LENGTH = 12
COUNTRIES = [("US", "United States"), ("IN", "India"), ("DE", "Germany"), ("GB", "United Kingdom"), ("JP", "Japan")]
DEMO_WORKBOOK = Path(__file__).resolve().parents[2] / "examples" / "synthetic-employees-10000.xlsx"
DEMO_EMPLOYEES = 10_000


def initialize(db, email, password):
    """Create the HR account and organization settings if missing. Returns the account id."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"HR_PASSWORD must contain at least {MIN_PASSWORD_LENGTH} characters.")
    email = email.lower()
    actor = db.scalar(select(m.users.c.id).where(m.users.c.email == email))
    if actor is None:
        actor = insert_row(db, m.users, {"email": email, "password_hash": hasher.hash(password)})["id"]
    if db.scalar(select(m.settings.c.id)) is None:
        for code, name in COUNTRIES:
            insert_row(db, m.countries, {"code": code, "name": name})
        insert_row(db, m.settings, {"id": 1})
    return actor


def _seed_bands(db, actor):
    """Create demo ranges from the annual base pay in each populated country and grade."""
    snapshot = db.scalar(select(func.max(m.employees.c.joining_date)))
    cohorts = defaultdict(list)
    for employee in resolve(db, snapshot, Filters(), "base"):
        if employee["amount_inr"] is not None:
            cohorts[employee["country"], employee["grade_id"]].append(employee["amount_inr"])
    for (country, grade), amounts in cohorts.items():
        minimum, midpoint, maximum = (paise(percentile(amounts, point)) for point in (".1", ".5", ".9"))
        add_band(
            db,
            {
                "country": country,
                "grade_id": grade,
                "effective_date": snapshot,
                "comparison_basis": "base",
                "minimum": minimum,
                "midpoint": midpoint,
                "maximum": maximum,
                "active": True,
                "reason": "Synthetic demo band based on annual base pay for this country and grade",
            },
            actor,
        )
    return len(cohorts)


def seed_demo(db, config):
    """Seed the bundled workforce and bands in the same transaction."""
    require(
        inspect(db.connection()).has_table(m.settings.name) and db.scalar(select(m.settings.c.id)) is not None,
        "DATABASE_NOT_INITIALIZED",
        "Run python -m app.cli init-db on the demo database first.",
    )
    revision = lock_organization(db)["data_revision"]
    source = f"Demo seed - {DEMO_WORKBOOK.name}"
    seeded = db.scalar(
        select(m.batches.c.id)
        .where(m.batches.c.source_name == source, m.batches.c.created_employees == DEMO_EMPLOYEES)
        .limit(1)
    )
    if seeded:
        return "Demo data is already seeded."

    require(
        revision == 0 and db.scalar(select(m.employees.c.id).limit(1)) is None,
        "DEMO_DATABASE_REQUIRED",
        "Seed a fresh demo database before adding or importing organization data.",
    )
    actor = db.scalar(
        select(m.users.c.id).where(m.users.c.email == config.hr_email.lower(), m.users.c.active.is_(True))
    )
    require(actor, "HR_ACCOUNT_REQUIRED", "Set HR_EMAIL to the active account used to initialize the demo database.")
    require(DEMO_WORKBOOK.is_file(), "DEMO_WORKBOOK_MISSING", f"Missing demo workbook at {DEMO_WORKBOOK}.")

    record = commit(db, actor, source, DEMO_WORKBOOK.read_bytes(), config, revision, Corrections())
    require(
        record["created_employees"] == DEMO_EMPLOYEES,
        "DEMO_EMPLOYEE_COUNT",
        f"The demo workbook must create {DEMO_EMPLOYEES:,} employees.",
    )
    bands = _seed_bands(db, actor)
    label = "salary band" if bands == 1 else "salary bands"
    return f"Seeded {record['created_employees']:,} synthetic employees and {bands} {label}."


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["init-db", "seed-demo"])
    args = parser.parse_args()
    config = load_settings()
    engine = make_engine(config.database_url)
    try:
        start_database(engine, local_postgres=config.local_postgres)
        with session_factory(engine).begin() as db:
            if args.command == "init-db":
                m.metadata.create_all(db.connection())
                initialize(db, config.hr_email, config.hr_password)
                message = "Database ready."
            else:
                message = seed_demo(db, config)
    except DomainError as exc:
        raise SystemExit(exc.message) from None
    finally:
        engine.dispose()
    print(message)


if __name__ == "__main__":
    main()
