"""Create the database tables, the HR account and the default countries.

python -m app.cli bootstrap
"""

import argparse

from sqlalchemy import select

from . import models as m
from .auth import hasher
from .core import insert_row, load_settings, make_engine, session_factory, start_database

MIN_PASSWORD_LENGTH = 12
COUNTRIES = [("US", "United States"), ("IN", "India"), ("DE", "Germany"), ("GB", "United Kingdom"), ("JP", "Japan")]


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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["bootstrap"])
    parser.parse_args()
    config = load_settings()
    engine = make_engine(config.database_url)
    start_database(engine, local_postgres=config.local_postgres)
    with session_factory(engine).begin() as db:
        m.metadata.create_all(db.connection())
        initialize(db, config.hr_email, config.hr_password)
    print("Database ready.")


if __name__ == "__main__":
    main()
