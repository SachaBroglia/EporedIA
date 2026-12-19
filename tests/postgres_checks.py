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
from backend.app.db.memberships import active_membership_revision
from backend.app.db.models import Company, Membership, Site, User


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


def demo_user(**changes):
    values = {
        "name": "Marta Demo",
        "issuer": "https://demo.invalid",
        "subject": "Marta",
    }
    return User(**(values | changes))


@pytest.fixture
def member_data(session):
    user, a, b = demo_user(), Company(name="Alfa Demo"), Company(name="Beta Demo")
    session.add_all([user, a, b])
    session.flush()
    return user, a, b


def revision_for(session, user, company):
    return active_membership_revision(session, user_id=user.id, company_id=company.id)


def test_user_defaults_and_missing_membership(session, member_data):
    user, a, _ = member_data
    assert user.active and user.language == "it" and user.created_at.tzinfo
    assert revision_for(session, user, a) is None


def test_duplicate_identity_rejected(session, member_data):
    session.add(demo_user(name="Different Name"))
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == "uq_users_identity"


def test_subject_is_case_sensitive_and_scoped_by_issuer(session, member_data):
    user, a, _ = member_data
    other = demo_user(issuer="https://other.invalid")
    lower = demo_user(subject="marta")
    session.add_all(
        [other, lower, Membership(company_id=a.id, user_id=user.id, status="active")]
    )
    session.flush()
    assert len({user.id, other.id, lower.id}) == 3
    assert revision_for(session, other, a) is None
    assert revision_for(session, lower, a) is None


@pytest.mark.parametrize(
    "field,value",
    [("name", " "), ("issuer", ""), ("subject", "\t"), ("language", "xx")],
)
def test_invalid_profile(session, field, value):
    session.add(demo_user(**{field: value}))
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == f"ck_users_{field}"


def test_new_membership_is_pending(session, member_data):
    user, a, _ = member_data
    link = Membership(company_id=a.id, user_id=user.id)
    session.add(link)
    session.flush()
    assert link.status == "pending" and link.created_at.tzinfo
    assert revision_for(session, user, a) is None
    link.status = "active"
    session.flush()
    assert revision_for(session, user, a) == link.access_revision


def test_duplicate_membership_rejected(session, member_data):
    user, a, _ = member_data
    session.add_all([Membership(company_id=a.id, user_id=user.id) for _ in range(2)])
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.sqlstate == "23505"


@pytest.mark.parametrize("missing", ["user", "company"])
def test_membership_requires_both_parents(session, member_data, missing):
    user, a, _ = member_data
    session.add(
        Membership(
            company_id=uuid4() if missing == "company" else a.id,
            user_id=uuid4() if missing == "user" else user.id,
        )
    )
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.sqlstate == "23503"


def test_membership_rejects_unknown_status(session, member_data):
    user, a, _ = member_data
    session.add(Membership(company_id=a.id, user_id=user.id, status="admin"))
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == "ck_memberships_status"


@pytest.fixture
def two_companies(session, member_data):
    user, a, b = member_data
    session.add_all(
        [Membership(company_id=c.id, user_id=user.id, status="active") for c in (a, b)]
    )
    session.flush()
    return user, a, b


def test_suspension_and_reactivation_only_affect_one_company(session, two_companies):
    user, a, b = two_companies
    first = revision_for(session, user, a)
    second = revision_for(session, user, b)
    assert first and second and first != second
    link = session.get(Membership, (a.id, user.id))
    link.status = "suspended"
    session.flush()
    suspended = link.access_revision
    assert suspended != first
    assert revision_for(session, user, a) is None
    assert revision_for(session, user, b) == second
    link.status = "active"
    session.flush()
    assert revision_for(session, user, a) not in (None, first, suspended)
    assert revision_for(session, user, b) == second


def test_language_does_not_change_membership(session, two_companies):
    user, a, b = two_companies
    before = [revision_for(session, user, c) for c in (a, b)]
    user.language = "en"
    session.flush()
    assert [revision_for(session, user, c) for c in (a, b)] == before


def test_disabled_user_has_no_active_memberships(session, two_companies):
    user, a, b = two_companies
    user.active = False
    session.flush()
    assert revision_for(session, user, a) is None
    assert revision_for(session, user, b) is None


def test_disabled_company_does_not_affect_another(session, two_companies):
    user, a, b = two_companies
    a.active = False
    session.flush()
    assert revision_for(session, user, a) is None
    assert revision_for(session, user, b) is not None


@pytest.mark.parametrize("parent", ["user", "company"])
def test_parent_deletion_restricted(session, two_companies, parent):
    user, a, _ = two_companies
    session.delete(user if parent == "user" else a)
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.sqlstate == "23503"


@pytest.mark.parametrize("column", ["user_id", "company_id"])
def test_membership_cannot_be_transferred(session, two_companies, column):
    user, a, _ = two_companies
    other = (
        demo_user(subject="Other")
        if column == "user_id"
        else Company(name="Gamma Demo")
    )
    session.add(other)
    session.flush()
    with pytest.raises(IntegrityError) as exc:
        session.execute(
            sa.update(Membership)
            .where(Membership.user_id == user.id, Membership.company_id == a.id)
            .values({column: other.id})
        )
    assert exc.value.orig.sqlstate == "23514"


def test_upgrade_preserves_existing_sites(migrated):
    conn, cfg = migrated
    command.downgrade(cfg, "0001")
    assert not sa.inspect(conn).has_table("users")
    assert not sa.inspect(conn).has_table("memberships")
    company = conn.scalar(sa.insert(Company).values(name="Demo").returning(Company.id))
    site = conn.scalar(
        sa.insert(Site)
        .values(name="Ivrea", code="HQ", company_id=company)
        .returning(Site.id)
    )
    command.upgrade(cfg, "head")
    assert {"users", "memberships"} <= set(sa.inspect(conn).get_table_names())
    assert conn.scalar(sa.select(Site.company_id).where(Site.id == site)) == company


@pytest.mark.parametrize("column", ["issuer", "subject"])
def test_profile_identity_cannot_be_transferred(session, two_companies, column):
    user, _, _ = two_companies
    setattr(user, column, "different")
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.sqlstate == "23514"
