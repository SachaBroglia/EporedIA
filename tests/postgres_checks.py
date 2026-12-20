"""Opt-in integration suite. Run python -m pytest -q tests/postgres_checks.py."""

from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.authorization import authorized_action_revision
from backend.app.db.connection import database_url
from backend.app.db.memberships import active_membership_revision
from backend.app.db.models import (
    Company,
    Membership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    Site,
    User,
)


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


@pytest.fixture
def access_data(session, two_companies):
    user, a, b = two_companies
    ivrea = Site(company_id=a.id, name="Ivrea", code="IV")
    turin = Site(company_id=a.id, name="Turin", code="TO")
    pola = Site(company_id=b.id, name="Pola", code="PU")
    reader = Role(company_id=a.id, name="Accounting reader")
    mover = Role(company_id=a.id, name="Stock operator")
    foreign = Role(company_id=b.id, name="Reviewer")
    session.add_all([ivrea, turin, pola, reader, mover, foreign])
    session.flush()
    return user, a, b, ivrea, turin, pola, reader, mover, foreign


def grant_permission(session, role, code):
    grant = RolePermission(
        company_id=role.company_id, role_id=role.id, permission_code=code
    )
    session.add(grant)
    session.flush()
    return grant


def assign_role(session, user, role, site=None):
    assignment = RoleAssignment(
        company_id=role.company_id,
        user_id=user.id,
        role_id=role.id,
        scope="company" if site is None else "site",
        site_id=None if site is None else site.id,
    )
    session.add(assignment)
    session.flush()
    return assignment


def allowed(session, user, company, code, site=None):
    return authorized_action_revision(
        session,
        user_id=user.id,
        company_id=company.id,
        permission=code,
        scope="company" if site is None else "site",
        site_id=None if site is None else site.id,
    )


def test_permission_catalog_without_default_grants(session, access_data):
    user, a, _, ivrea, _, _, reader, _, _ = access_data
    codes = set(session.scalars(sa.select(Permission.code)))
    assert {
        "access.manage",
        "documents.read",
        "reports.sales.read",
        "inventory.move",
    } <= codes
    assert session.scalar(sa.select(sa.func.count()).select_from(RolePermission)) == 0
    assert session.scalar(sa.select(sa.func.count()).select_from(RoleAssignment)) == 0
    assert not allowed(session, user, a, "inventory.read", ivrea)
    assign_role(session, user, reader)
    assert not allowed(session, user, a, "inventory.read", ivrea)


def test_same_assignment_must_grant_action_and_scope(session, access_data):
    user, a, b, ivrea, turin, pola, reader, mover, foreign = access_data
    grant_permission(session, reader, "inventory.read")
    grant_permission(session, reader, "reports.sales.read")
    grant_permission(session, mover, "inventory.move")
    grant_permission(session, foreign, "reports.accounting.read")
    assign_role(session, user, reader)
    assign_role(session, user, mover, ivrea)
    assign_role(session, user, foreign)
    assert allowed(session, user, a, "inventory.read", ivrea)
    assert allowed(session, user, a, "inventory.read", turin)
    assert allowed(session, user, a, "inventory.read")
    assert allowed(session, user, a, "inventory.move", ivrea)
    assert not allowed(session, user, a, "inventory.move", turin)
    assert not allowed(session, user, a, "inventory.move")
    assert allowed(session, user, a, "reports.sales.read")
    assert not allowed(session, user, a, "sales.read")
    assert not allowed(session, user, a, "sales.export")
    assert not allowed(session, user, a, "reports.export")
    assert not allowed(session, user, a, "access.manage")
    assert not allowed(session, user, a, "accounting.approve")
    assert not allowed(session, user, a, "inventory.read", pola)
    assert allowed(session, user, b, "reports.accounting.read", pola)
    assert not allowed(session, user, b, "inventory.read", pola)
    assert not allowed(session, user, b, "reports.sales.read")


def test_unknown_or_missing_site_denied(session, access_data):
    user, a, _, ivrea, _, _, reader, _, _ = access_data
    grant_permission(session, reader, "inventory.read")
    assign_role(session, user, reader)
    for scope, site_id in [
        ("site", None),
        ("site", uuid4()),
        ("company", ivrea.id),
        ("unknown", None),
    ]:
        assert (
            authorized_action_revision(
                session,
                user_id=user.id,
                company_id=a.id,
                permission="inventory.read",
                scope=scope,
                site_id=site_id,
            )
            is None
        )
    assert not allowed(session, user, a, "inventory.UNKNOWN", ivrea)


@pytest.mark.parametrize(
    "inactive", ["membership", "pending", "user", "company", "site"]
)
def test_inactive_context_denied(session, access_data, inactive):
    user, a, _, ivrea, turin, _, reader, _, _ = access_data
    grant_permission(session, reader, "inventory.read")
    assign_role(session, user, reader)
    assert allowed(session, user, a, "inventory.read", ivrea)
    if inactive in ("membership", "pending"):
        link = session.get(Membership, (a.id, user.id))
        link.status = "suspended" if inactive == "membership" else "pending"
    elif inactive == "user":
        user.active = False
    elif inactive == "company":
        a.active = False
    else:
        ivrea.active = False
    session.flush()
    assert not allowed(session, user, a, "inventory.read", ivrea)
    if inactive == "site":
        assert allowed(session, user, a, "inventory.read", turin)


def test_action_without_membership_denied(session, access_data):
    _, a, _, ivrea, _, _, reader, _, _ = access_data
    outsider = demo_user(subject="Outsider")
    session.add(outsider)
    session.flush()
    grant_permission(session, reader, "inventory.read")
    assert not allowed(session, outsider, a, "inventory.read", ivrea)


@pytest.mark.parametrize("foreign_key", ["role", "membership", "site"])
def test_assignment_cross_company_or_missing_parent_rejected(
    session, access_data, foreign_key
):
    user, a, _, ivrea, _, pola, reader, _, foreign = access_data
    assignment = RoleAssignment(
        company_id=a.id,
        user_id=uuid4() if foreign_key == "membership" else user.id,
        role_id=foreign.id if foreign_key == "role" else reader.id,
        scope="site",
        site_id=pola.id if foreign_key == "site" else ivrea.id,
    )
    session.add(assignment)
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == f"fk_role_assignments_{foreign_key}"


def test_permission_cannot_cross_companies(session, access_data):
    _, a, _, _, _, _, _, _, foreign = access_data
    session.add(
        RolePermission(
            company_id=a.id, role_id=foreign.id, permission_code="documents.read"
        )
    )
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == "fk_role_permissions_role"


def test_unknown_permission_rejected(session, access_data):
    _, _, _, _, _, _, reader, _, _ = access_data
    with pytest.raises(IntegrityError) as exc:
        grant_permission(session, reader, "unknown.action")
    assert exc.value.orig.sqlstate == "23503"


@pytest.mark.parametrize(
    "scope,has_site", [("site", False), ("company", True), ("other", False)]
)
def test_invalid_assignment_scope_rejected(session, access_data, scope, has_site):
    user, a, _, ivrea, _, _, reader, _, _ = access_data
    session.add(
        RoleAssignment(
            company_id=a.id,
            user_id=user.id,
            role_id=reader.id,
            scope=scope,
            site_id=ivrea.id if has_site else None,
        )
    )
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == "ck_role_assignments_scope"


@pytest.mark.parametrize("site_scoped", [False, True])
def test_duplicate_assignment_rejected(session, access_data, site_scoped):
    user, _, _, ivrea, _, _, reader, _, _ = access_data
    site = ivrea if site_scoped else None
    assign_role(session, user, reader, site)
    with pytest.raises(IntegrityError) as exc:
        assign_role(session, user, reader, site)
    assert exc.value.orig.sqlstate == "23505"


def test_multiple_sites_and_multiple_roles_allowed(session, access_data):
    user, a, _, ivrea, turin, _, reader, mover, _ = access_data
    grant_permission(session, reader, "inventory.read")
    grant_permission(session, mover, "inventory.move")
    assign_role(session, user, reader, ivrea)
    assign_role(session, user, reader, turin)
    assign_role(session, user, mover, ivrea)
    assert allowed(session, user, a, "inventory.read", turin)
    assert allowed(session, user, a, "inventory.move", ivrea)
    assert not allowed(session, user, a, "inventory.move", turin)
    assert not allowed(session, user, a, "inventory.read")


def test_revision_changes_on_grant_and_revocation(session, access_data):
    user, a, b, ivrea, _, _, reader, _, _ = access_data
    initial = revision_for(session, user, a)
    other = revision_for(session, user, b)
    assignment = assign_role(session, user, reader, ivrea)
    assigned = revision_for(session, user, a)
    assert assigned != initial
    permission = grant_permission(session, reader, "inventory.read")
    granted = revision_for(session, user, a)
    assert granted != assigned
    assert allowed(session, user, a, "inventory.read", ivrea) == granted
    session.delete(permission)
    session.flush()
    revoked = revision_for(session, user, a)
    assert revoked != granted
    assert not allowed(session, user, a, "inventory.read", ivrea)
    grant_permission(session, reader, "inventory.read")
    reinstated = revision_for(session, user, a)
    session.delete(assignment)
    session.flush()
    assert revision_for(session, user, a) != reinstated
    assert not allowed(session, user, a, "inventory.read", ivrea)
    assert revision_for(session, user, b) == other


def test_site_deactivation_and_reactivation_rotate_revision(session, access_data):
    user, a, b, ivrea, _, _, reader, _, _ = access_data
    grant_permission(session, reader, "inventory.read")
    assign_role(session, user, reader)
    before = revision_for(session, user, a)
    other = revision_for(session, user, b)
    ivrea.active = False
    session.flush()
    changed = revision_for(session, user, a)
    assert changed != before
    assert not allowed(session, user, a, "inventory.read", ivrea)
    ivrea.active = True
    session.flush()
    assert allowed(session, user, a, "inventory.read", ivrea) not in (
        before,
        changed,
        None,
    )
    assert revision_for(session, user, b) == other


@pytest.mark.parametrize("kind", ["permission", "assignment"])
def test_grant_cannot_be_updated_in_place(session, access_data, kind):
    user, _, _, ivrea, _, _, reader, _, _ = access_data
    if kind == "permission":
        grant = grant_permission(session, reader, "inventory.read")
        grant.permission_code = "inventory.move"
    else:
        assignment = assign_role(session, user, reader, ivrea)
        assignment.scope = "company"
        assignment.site_id = None
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.sqlstate == "23514"


def test_upgrade_roles_preserves_membership_and_never_grants_access(migrated):
    conn, cfg = migrated
    command.downgrade(cfg, "0002")
    company = conn.scalar(sa.insert(Company).values(name="Demo").returning(Company.id))
    user = conn.scalar(
        sa.insert(User)
        .values(name="Marta", issuer="https://demo.invalid", subject="Marta")
        .returning(User.id)
    )
    before = conn.scalar(
        sa.insert(Membership)
        .values(company_id=company, user_id=user, status="active")
        .returning(Membership.access_revision)
    )
    command.upgrade(cfg, "head")
    assert (
        conn.scalar(
            sa.select(Membership.access_revision).where(
                Membership.company_id == company, Membership.user_id == user
            )
        )
        == before
    )
    assert conn.scalar(sa.select(sa.func.count()).select_from(RoleAssignment)) == 0
    with Session(conn, join_transaction_mode="create_savepoint") as s:
        assert (
            authorized_action_revision(
                s,
                user_id=user,
                company_id=company,
                permission="access.manage",
                scope="company",
            )
            is None
        )


def test_grant_and_revision_rollback_together(session, access_data):
    user, a, _, ivrea, _, _, reader, _, _ = access_data
    grant_permission(session, reader, "inventory.read")
    before = revision_for(session, user, a)
    with session.begin_nested() as nested:
        assign_role(session, user, reader, ivrea)
        assert allowed(session, user, a, "inventory.read", ivrea) != before
        nested.rollback()
    assert not allowed(session, user, a, "inventory.read", ivrea)
    assert revision_for(session, user, a) == before


def test_role_names_unique_only_within_company(session, access_data):
    _, a, b, _, _, _, reader, _, _ = access_data
    session.add(Role(company_id=b.id, name=reader.name))
    session.flush()
    session.add(Role(company_id=a.id, name=reader.name))
    with pytest.raises(IntegrityError) as exc:
        session.flush()
    assert exc.value.orig.diag.constraint_name == "uq_roles_company_name"
