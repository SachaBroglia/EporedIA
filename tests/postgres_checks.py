"""Opt-in integration suite. Run python -m pytest -q tests/postgres_checks.py."""

from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.connection import database_url
from backend.app.db.models import Company, Site


@pytest.fixture
def migrated():
    url = database_url("EPOREDIA_TEST_DATABASE_URL")
    if url.database != "eporedia_test":
        pytest.fail("Use a dedicated database named eporedia_test.")
    engine = sa.create_engine(url, hide_parameters=True, poolclass=sa.pool.NullPool)
    with engine.connect() as conn, conn.begin() as outer:
        try:
            if conn.scalar(sa.text("SELECT current_database()")) != "eporedia_test":
                pytest.fail("Unexpected PostgreSQL database.")
            schema = "check_" + uuid4().hex
            conn.execute(sa.schema.CreateSchema(schema))
            conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            yield conn, cfg
        finally:
            outer.rollback()


@pytest.fixture
def session(migrated):
    with Session(migrated[0], join_transaction_mode="create_savepoint") as s:
        yield s


def test_migration_round_trip(migrated):
    conn, cfg = migrated
    command.downgrade(cfg, "base")
    assert not sa.inspect(conn).has_table("sites")
    assert not sa.inspect(conn).has_table("companies")
    command.upgrade(cfg, "head")
    assert {"sites", "companies"} <= set(sa.inspect(conn).get_table_names())


def test_independent_site_codes_and_defaults(session):
    a, b = Company(name="Alfa Demo"), Company(name="Beta Demo")
    session.add_all([a, b])
    session.flush()
    assert a.id != b.id and a.active and a.created_at.tzinfo
    session.add_all(
        [
            Site(company_id=a.id, code="HQ", name="Ivrea"),
            Site(company_id=a.id, code="TO", name="Torino"),
            Site(company_id=b.id, code="HQ", name="Pola"),
        ]
    )
    session.flush()
    names = session.scalars(sa.select(Site.name).where(Site.company_id == a.id))
    assert set(names) == {"Ivrea", "Torino"}


def test_site_code_unique_in_company(session):
    a = Company(name="Alfa Demo")
    session.add(a)
    session.flush()
    for name in ("Ivrea", "Torino"):
        session.add(Site(company_id=a.id, code="HQ", name=name))
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == "uq_sites_company_code"


def test_orphan_site_rejected(session):
    session.add(Site(company_id=uuid4(), code="HQ", name="Ivrea"))
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.sqlstate == "23503"


def test_cannot_delete_company_with_sites(session):
    a = Company(name="Alfa Demo")
    session.add(a)
    session.flush()
    session.add(Site(company_id=a.id, code="HQ", name="Ivrea"))
    session.flush()
    session.delete(a)
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.sqlstate == "23503"


@pytest.mark.parametrize("name", ["", "  ", "\t\n"])
def test_nonempty_company_name(session, name):
    session.add(Company(name=name))
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == "ck_companies_name"


@pytest.mark.parametrize(
    "name,code,check",
    [
        ("  ", "HQ", "ck_sites_name"),
        ("Ivrea", "", "ck_sites_code"),
        ("Ivrea", "a b", "ck_sites_code"),
    ],
)
def test_site_validation(session, name, code, check):
    a = Company(name="Alfa Demo")
    session.add(a)
    session.flush()
    session.add(Site(company_id=a.id, code=code, name=name))
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == check


def test_compound_reference_available(migrated):
    conn, _ = migrated
    constraints = sa.inspect(conn).get_unique_constraints("sites")
    assert ["company_id", "id"] in [c["column_names"] for c in constraints]
