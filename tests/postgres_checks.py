"""Opt-in integration suite. Run python -m pytest -q tests/postgres_checks.py."""

import time
from base64 import b64encode, urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID, uuid4

import jwt
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from backend.app.archive import ask as archive_ask
from backend.app.archive import catalog as archive_catalog
from backend.app.archive import http as archive_http
from backend.app.archive.storage import (
    ArchiveIntegrityError,
    ArchiveNotFound,
    ArchiveObject,
    ArchiveStorageError,
    ContentInfo,
    LocalArchiveStore,
)
from backend.app.archive.workflow import UploadMetadata, store_new_document
from backend.app.auth import provider
from backend.app.auth.http import LOGIN_COOKIE, SESSION_COOKIE
from backend.app.auth.oidc import VerifiedIdentity
from backend.app.auth.provider import LoginError, ProviderConfig, ProviderError
from backend.app.auth.sessions import LoginStart, new_secret, secret_digest
from backend.app.auth_app import create_auth_app
from backend.app.business_app import create_business_app, protect_business_api
from backend.app.db.audit import (
    recent_activity,
    record_archive_access,
    record_business_access,
)
from backend.app.db.auth_maintenance import PurgeCounts, purge_authentication
from backend.app.db.authorization import authorized_action_revision
from backend.app.db.business_access import (
    InvalidSession,
    authorize,
    company_options,
    select_company,
)
from backend.app.db.connection import database_url
from backend.app.db.identities import resolve_verified_user
from backend.app.db.login import complete_login, start_login
from backend.app.db.memberships import active_membership_revision
from backend.app.db.models import (
    ArchiveDocument,
    ArchiveVersion,
    AuditEvent,
    AuthenticationEvent,
    AuthSession,
    Company,
    LoginAttempt,
    Membership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    Site,
    User,
)
from backend.app.db.runtime import (
    ARCHIVE_FUNCTIONS,
    AUTH_FUNCTIONS,
    PRIVATE_AUTH_TABLES,
    TENANT_TABLES,
    grant_runtime_reads,
    tenant_session,
    verify_runtime,
)
from backend.app.db.sessions import (
    authenticate_session,
    begin_login,
    consume_login,
    issue_session,
    revoke_session,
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


@pytest.fixture
def isolated_runtime():
    """Committed, disposable schema accessed by two real PostgreSQL logins."""
    owner_url = database_url("EPOREDIA_TEST_DATABASE_URL")
    runtime_url = database_url("EPOREDIA_TEST_RUNTIME_DATABASE_URL")
    if (
        owner_url.database != "eporedia_test"
        or runtime_url.database != "eporedia_test"
        or (owner_url.host, owner_url.port) != (runtime_url.host, runtime_url.port)
        or runtime_url.username == owner_url.username
        or not runtime_url.username
    ):
        pytest.fail(
            "Use distinct owner and runtime logins in the dedicated test database."
        )

    schema = "rls_" + uuid4().hex
    owner = sa.create_engine(
        owner_url, hide_parameters=True, poolclass=sa.pool.NullPool
    )
    runtime = sa.create_engine(
        runtime_url,
        hide_parameters=True,
        pool_size=1,
        max_overflow=0,
        connect_args={"options": f"-c search_path={schema}"},
    )
    scoped_owner = sa.create_engine(
        owner_url,
        hide_parameters=True,
        poolclass=sa.pool.NullPool,
        connect_args={"options": f"-c search_path={schema}"},
    )
    try:
        with owner.begin() as conn:
            assert conn.scalar(sa.text("SELECT current_database()")) == "eporedia_test"
            conn.execute(sa.schema.CreateSchema(schema))
            conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            grant_runtime_reads(conn, schema=schema, role=runtime_url.username)
            with (
                Session(conn, join_transaction_mode="create_savepoint") as s,
                s.begin(),
            ):
                a, b = Company(name="Alfa"), Company(name="Beta")
                marta, luca = demo_user(), demo_user(name="Luca", subject="Luca")
                s.add_all([a, b, marta, luca])
                s.flush()
                s.add_all(
                    [
                        Membership(company_id=a.id, user_id=marta.id, status="active"),
                        Membership(company_id=b.id, user_id=marta.id, status="active"),
                        Membership(company_id=a.id, user_id=luca.id, status="active"),
                    ]
                )
                ivrea = Site(company_id=a.id, name="Ivrea", code="IV")
                turin = Site(company_id=a.id, name="Turin", code="TO")
                pola = Site(company_id=b.id, name="Pola", code="PU")
                reader = Role(company_id=a.id, name="Reader")
                mover = Role(company_id=a.id, name="Mover")
                reviewer = Role(company_id=b.id, name="Reviewer")
                unrelated = Role(company_id=a.id, name="Luca only")
                s.add_all([ivrea, turin, pola, reader, mover, reviewer, unrelated])
                s.flush()
                grant_permission(s, reader, "inventory.read")
                grant_permission(s, mover, "inventory.move")
                grant_permission(s, reviewer, "reports.accounting.read")
                grant_permission(s, unrelated, "sales.edit")
                assign_role(s, marta, reader)
                assign_role(s, marta, mover, ivrea)
                assign_role(s, marta, reviewer)
                assign_role(s, luca, unrelated)
                ids = SimpleNamespace(
                    a=a.id,
                    b=b.id,
                    marta=marta.id,
                    luca=luca.id,
                    ivrea=ivrea.id,
                    turin=turin.id,
                    pola=pola.id,
                    reader=reader.id,
                    mover=mover.id,
                    reviewer=reviewer.id,
                    unrelated=unrelated.id,
                )
        yield SimpleNamespace(
            runtime=runtime,
            owner=scoped_owner,
            ids=ids,
            owner_role=owner_url.username,
        )
    finally:
        runtime.dispose()
        scoped_owner.dispose()
        with owner.begin() as conn:
            conn.execute(sa.schema.DropSchema(schema, cascade=True, if_exists=True))
        owner.dispose()


def visible_ids(session, model):
    return set(session.scalars(sa.select(model.id)))


def test_runtime_connection_is_real_distinct_login(isolated_runtime):
    env = isolated_runtime
    with Session(env.runtime) as s:
        verify_runtime(s)
        login = s.scalar(sa.text("SELECT session_user"))
        assert login != env.owner_role
        assert s.scalar(sa.text("SELECT current_user")) == login


def test_unfiltered_queries_are_tenant_and_user_scoped(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s:
        assert visible_ids(s, Company) == {ids.a}
        assert visible_ids(s, User) == {ids.marta}
        assert visible_ids(s, Site) == {ids.ivrea, ids.turin}
        assert visible_ids(s, Role) == {ids.reader, ids.mover}
        assert {
            (row.company_id, row.user_id) for row in s.scalars(sa.select(Membership))
        } == {(ids.a, ids.marta)}
        assert set(s.scalars(sa.select(RoleAssignment.role_id))) == {
            ids.reader,
            ids.mover,
        }
        assert set(s.scalars(sa.select(RolePermission.permission_code))) == {
            "inventory.read",
            "inventory.move",
        }
        assert s.get(Company, ids.b) is None
        assert s.get(Site, ids.pola) is None
        assert s.get(User, ids.luca) is None
        assert s.get(Role, ids.reviewer) is None
        assert s.get(Role, ids.unrelated) is None


def test_switch_company_does_not_inherit_grants(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with tenant_session(env.runtime, user_id=ids.marta, company_id=ids.b) as s:
        assert visible_ids(s, Company) == {ids.b}
        assert visible_ids(s, Site) == {ids.pola}
        assert visible_ids(s, Role) == {ids.reviewer}
        assert set(s.scalars(sa.select(RolePermission.permission_code))) == {
            "reports.accounting.read"
        }
        assert not authorized_action_revision(
            s,
            user_id=ids.marta,
            company_id=ids.a,
            scope="site",
            site_id=ids.ivrea,
            permission="inventory.move",
        )
        assert authorized_action_revision(
            s,
            user_id=ids.marta,
            company_id=ids.b,
            scope="site",
            site_id=ids.pola,
            permission="reports.accounting.read",
        )


@pytest.mark.parametrize("outcome", ["commit", "rollback", "denied"])
def test_pool_reuse_never_keeps_tenant_context(isolated_runtime, outcome):
    env, ids = isolated_runtime, isolated_runtime.ids
    with Session(env.runtime) as s:
        pid = s.scalar(sa.text("SELECT pg_backend_pid()"))
        for table in TENANT_TABLES:
            assert s.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0

    if outcome == "commit":
        with tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s:
            assert visible_ids(s, Company) == {ids.a}
    elif outcome == "rollback":
        with (
            pytest.raises(ValueError, match="deliberate"),
            tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s,
        ):
            assert visible_ids(s, Company) == {ids.a}
            raise ValueError("deliberate")
    else:
        with (
            pytest.raises(PermissionError),
            tenant_session(env.runtime, user_id=ids.luca, company_id=ids.b),
        ):
            pytest.fail("Unauthorized context was accepted.")

    with Session(env.runtime) as s:
        assert s.scalar(sa.text("SELECT pg_backend_pid()")) == pid
        for table in TENANT_TABLES:
            assert s.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0
        # The global catalog contains action codes, not tenant data.
        assert s.scalar(sa.select(sa.func.count()).select_from(Permission)) > 0

    with tenant_session(env.runtime, user_id=ids.luca, company_id=ids.a) as s:
        assert s.scalar(sa.text("SELECT pg_backend_pid()")) == pid
        assert visible_ids(s, User) == {ids.luca}
        assert visible_ids(s, Role) == {ids.unrelated}


@pytest.mark.parametrize("missing", ["user", "company"])
def test_partial_context_has_no_tenant_rows(isolated_runtime, missing):
    env, ids = isolated_runtime, isolated_runtime.ids
    with Session(env.runtime) as s:
        key, value = (
            ("eporedia.company_id", ids.a)
            if missing == "user"
            else ("eporedia.user_id", ids.marta)
        )
        s.execute(
            sa.text("SELECT set_config(:key, :value, true)"),
            {"key": key, "value": str(value)},
        )
        for table in TENANT_TABLES:
            assert s.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0


@pytest.mark.parametrize("inactive", ["membership", "user", "company"])
def test_inactive_context_rejected_and_business_metadata_hidden(
    isolated_runtime, inactive
):
    env, ids = isolated_runtime, isolated_runtime.ids
    with env.owner.begin() as conn:
        if inactive == "membership":
            conn.execute(
                sa.update(Membership)
                .where(Membership.company_id == ids.a, Membership.user_id == ids.marta)
                .values(status="suspended")
            )
        elif inactive == "user":
            conn.execute(
                sa.update(User).where(User.id == ids.marta).values(active=False)
            )
        else:
            conn.execute(
                sa.update(Company).where(Company.id == ids.a).values(active=False)
            )
    with (
        pytest.raises(PermissionError),
        tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a),
    ):
        pytest.fail("Inactive context was accepted.")
    # Check row policies directly, without the application helper.
    with Session(env.runtime) as s:
        s.execute(
            sa.text("""
            SELECT set_config('eporedia.user_id', :user, true),
                   set_config('eporedia.company_id', :company, true)
        """),
            {"user": str(ids.marta), "company": str(ids.a)},
        )
        for model in (Company, Site, Role, RoleAssignment, RolePermission):
            assert s.scalar(sa.select(sa.func.count()).select_from(model)) == 0


def test_scoped_permission_decisions_under_runtime_rls(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s:
        for code, site, expected in (
            ("inventory.read", ids.ivrea, True),
            ("inventory.read", ids.turin, True),
            ("inventory.move", ids.ivrea, True),
            ("inventory.move", ids.turin, False),
            ("inventory.move", ids.pola, False),
            ("sales.edit", ids.ivrea, False),
        ):
            assert (
                bool(
                    authorized_action_revision(
                        s,
                        user_id=ids.marta,
                        company_id=ids.a,
                        permission=code,
                        scope="site",
                        site_id=site,
                    )
                )
                is expected
            )


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO companies (name) VALUES ('Forbidden')",
        "UPDATE companies SET name='Forbidden'",
        "DELETE FROM companies",
        "TRUNCATE companies CASCADE",
        (
            "INSERT INTO role_permissions (company_id, role_id, permission_code) "
            "SELECT company_id, role_id, 'access.manage' FROM role_permissions LIMIT 1"
        ),
        "CREATE TABLE forbidden (id integer)",
        "CREATE SCHEMA forbidden_schema",
        "CREATE TEMP TABLE forbidden_temp (id integer)",
    ],
)
def test_runtime_cannot_write_or_change_schema(isolated_runtime, sql):
    env, ids = isolated_runtime, isolated_runtime.ids
    with (
        pytest.raises(DBAPIError) as exc,
        tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s,
    ):
        s.execute(sa.text(sql))
    assert exc.value.orig.sqlstate == "42501"


def test_runtime_cannot_assume_owner_role(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with (
        pytest.raises(DBAPIError) as exc,
        tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s,
    ):
        name = s.get_bind().dialect.identifier_preparer.quote_identifier(env.owner_role)
        s.execute(sa.text(f"SET ROLE {name}"))
    assert exc.value.orig.sqlstate == "42501"


def test_row_security_off_does_not_reveal_data(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with (
        pytest.raises(DBAPIError) as exc,
        tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s,
    ):
        s.execute(sa.text("SET LOCAL row_security = off"))
        s.execute(sa.select(Company.id)).all()
    assert exc.value.orig.sqlstate == "42501"


def test_owner_connection_refused_by_runtime_helper(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with (
        pytest.raises(RuntimeError, match="Unsafe|row security|read only"),
        tenant_session(env.owner, user_id=ids.marta, company_id=ids.a),
    ):
        pytest.fail("Owner connection was accepted as runtime.")


def test_runtime_refuses_existing_session_level_context(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    # Deliberately contaminate the pooled session to test detection, not a
    # permitted application operation.
    with Session(env.runtime) as s, s.begin():
        s.execute(
            sa.text("SELECT set_config('eporedia.company_id', :id, false)"),
            {"id": str(ids.b)},
        )
    with (
        pytest.raises(RuntimeError, match="Unexpected existing tenant context"),
        tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a),
    ):
        pytest.fail("Contaminated connection was accepted.")
    with tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s:
        assert visible_ids(s, Company) == {ids.a}


def test_runtime_refuses_disabled_rls_on_any_tenant_table(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with env.owner.begin() as conn:
        conn.execute(sa.text("ALTER TABLE sites DISABLE ROW LEVEL SECURITY"))
    with (
        pytest.raises(RuntimeError, match="Tenant row security is not active"),
        tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a),
    ):
        pytest.fail("A tenant table without RLS was accepted.")


def test_runtime_refuses_accidental_write_grant(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with env.owner.begin() as conn:
        name = conn.dialect.identifier_preparer.quote_identifier(
            env.runtime.url.username
        )
        conn.exec_driver_sql(f"GRANT UPDATE ON companies TO {name}")
    with (
        pytest.raises(RuntimeError, match="Runtime access must be read only"),
        tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a),
    ):
        pytest.fail("A runtime login with a write grant was accepted.")


def test_malformed_context_cannot_select_tenant(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with Session(env.runtime) as s:
        s.execute(
            sa.text("""
            SELECT set_config('eporedia.user_id', :user, true),
                   set_config('eporedia.company_id', 'not-a-uuid', true)
        """),
            {"user": str(ids.marta)},
        )
        with pytest.raises(DBAPIError) as exc:
            s.execute(sa.select(Company.id)).all()
        assert exc.value.orig.sqlstate == "22P02"


def test_downgrade_refuses_to_remove_policies_with_runtime_grants(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with (
        pytest.raises(DBAPIError, match="Revoke non-owner grants"),
        env.owner.begin() as conn,
    ):
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0003")
    with tenant_session(env.runtime, user_id=ids.marta, company_id=ids.a) as s:
        assert visible_ids(s, Company) == {ids.a}


def test_identity_lookup_without_owner_or_tenant_context(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    identity = VerifiedIdentity("https://demo.invalid", "Marta", None)
    assert resolve_verified_user(env.runtime, identity) == ids.marta
    with Session(env.runtime) as s:
        for table in TENANT_TABLES:
            assert s.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0


@pytest.mark.parametrize(
    "issuer,subject",
    [
        ("https://other.invalid", "Marta"),
        ("https://demo.invalid", "marta"),
        ("https://demo.invalid", "Unknown"),
    ],
)
def test_exact_verified_identity_required(isolated_runtime, issuer, subject):
    assert (
        resolve_verified_user(
            isolated_runtime.runtime, VerifiedIdentity(issuer, subject, None)
        )
        is None
    )


def test_disabled_identity_not_resolved(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    with env.owner.begin() as conn:
        conn.execute(sa.update(User).where(User.id == ids.marta).values(active=False))
    assert (
        resolve_verified_user(
            env.runtime, VerifiedIdentity("https://demo.invalid", "Marta", None)
        )
        is None
    )


def test_identity_lookup_public_execute_revoked_and_search_path_pinned(
    isolated_runtime,
):
    with isolated_runtime.owner.connect() as conn:
        result = conn.execute(sa.text("""
            SELECT p.prosecdef, p.proconfig,
                EXISTS (
                    SELECT 1 FROM aclexplode(p.proacl) acl
                    WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE'
                ) AS public_execute
            FROM pg_proc p
            WHERE p.oid = 'resolve_verified_user(text,text)'::regprocedure
        """)).one()
        assert result.prosecdef
        assert "search_path=pg_catalog, pg_temp" in result.proconfig
        assert not result.public_execute


def test_identity_lookup_rejects_owner_login(isolated_runtime):
    with pytest.raises(RuntimeError, match="Unsafe|row security|read only"):
        resolve_verified_user(
            isolated_runtime.owner,
            VerifiedIdentity("https://demo.invalid", "Marta", None),
        )


def login_as_marta(env):
    credential = issue_session(
        env.runtime, VerifiedIdentity("https://demo.invalid", "Marta", None)
    )
    assert credential is not None
    return credential.token


def test_pending_login_persists_only_binding_and_state_digests(isolated_runtime):
    env = isolated_runtime
    pending = begin_login(env.runtime)
    with Session(env.owner) as s:
        row = s.scalars(sa.select(LoginAttempt)).one()
        assert row.state_hash == secret_digest(pending.challenge.state)
        assert row.browser_hash == secret_digest(pending.browser_binding)
        assert row.nonce == pending.challenge.nonce
        assert row.code_verifier == pending.challenge.code_verifier
        assert (row.expires_at - row.created_at).total_seconds() == 300
    assert (
        consume_login(
            env.runtime,
            state=pending.challenge.state,
            browser_binding=pending.browser_binding,
        )
        == pending.challenge
    )
    with Session(env.owner) as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(LoginAttempt)) == 0


def test_login_replay_rejected_after_commit(isolated_runtime):
    env = isolated_runtime
    pending = begin_login(env.runtime)
    arguments = {
        "state": pending.challenge.state,
        "browser_binding": pending.browser_binding,
    }
    assert consume_login(env.runtime, **arguments) == pending.challenge
    assert consume_login(env.runtime, **arguments) is None


def test_login_binding_from_another_attempt_cannot_consume(isolated_runtime):
    env = isolated_runtime
    first, second = begin_login(env.runtime), begin_login(env.runtime)
    assert (
        consume_login(
            env.runtime,
            state=first.challenge.state,
            browser_binding=second.browser_binding,
        )
        is None
    )
    assert (
        consume_login(
            env.runtime,
            state=first.challenge.state,
            browser_binding=first.browser_binding,
        )
        == first.challenge
    )
    assert (
        consume_login(
            env.runtime,
            state=second.challenge.state,
            browser_binding=second.browser_binding,
        )
        == second.challenge
    )


def test_expired_login_refused(isolated_runtime):
    env = isolated_runtime
    pending = begin_login(env.runtime)
    with env.owner.begin() as conn:
        conn.execute(sa.text("""
            UPDATE auth_login_attempts
            SET created_at = now() - interval '6 minutes',
                expires_at = now() - interval '1 minute'
        """))
    assert (
        consume_login(
            env.runtime,
            state=pending.challenge.state,
            browser_binding=pending.browser_binding,
        )
        is None
    )


def test_concurrent_login_consumption_has_exactly_one_winner(isolated_runtime):
    env = isolated_runtime
    pending = begin_login(env.runtime)
    with env.runtime.connect() as conn:
        schema = conn.scalar(sa.text("SELECT current_schema()"))
    engine = sa.create_engine(
        env.runtime.url,
        hide_parameters=True,
        pool_size=2,
        max_overflow=0,
        connect_args={"options": f"-c search_path={schema}"},
    )
    barrier = Barrier(2)

    def consume():
        barrier.wait(timeout=10)
        return consume_login(
            engine,
            state=pending.challenge.state,
            browser_binding=pending.browser_binding,
        )

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(consume) for _ in range(2)]
            results = [job.result(timeout=20) for job in jobs]
        assert results.count(pending.challenge) == 1
        assert results.count(None) == 1
    finally:
        engine.dispose()


def test_session_keeps_only_hash_and_exact_identity(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with Session(env.owner) as s:
        row = s.scalars(sa.select(AuthSession)).one()
        assert row.token_hash == secret_digest(token)
        assert row.user_id == env.ids.marta
        assert row.user_revision == s.get(User, env.ids.marta).auth_revision
        assert row.last_seen_at == row.created_at
        assert row.revoked_at is None
        assert (row.expires_at - row.created_at).total_seconds() == 8 * 3600
    assert authenticate_session(env.runtime, token) == env.ids.marta
    with Session(env.runtime) as s:
        for table in TENANT_TABLES:
            assert s.scalar(sa.text(f"SELECT count(*) FROM {table}")) == 0


@pytest.mark.parametrize(
    "issuer,subject",
    [
        ("https://other.invalid", "Marta"),
        ("https://demo.invalid", "marta"),
        ("https://demo.invalid", "Unknown"),
    ],
)
def test_session_refuses_unknown_exact_identity(isolated_runtime, issuer, subject):
    env = isolated_runtime
    assert issue_session(env.runtime, VerifiedIdentity(issuer, subject, None)) is None
    with Session(env.owner) as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(AuthSession)) == 0


def test_cannot_issue_session_for_disabled_user(isolated_runtime):
    env = isolated_runtime
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(User).where(User.id == env.ids.marta).values(active=False)
        )
    assert (
        issue_session(
            env.runtime, VerifiedIdentity("https://demo.invalid", "Marta", None)
        )
        is None
    )


def test_session_creation_rejects_unverified_value(isolated_runtime):
    with pytest.raises(TypeError, match="verified identity"):
        issue_session(isolated_runtime.runtime, isolated_runtime.ids.marta)


def test_separate_sessions_and_idempotent_revocation(isolated_runtime):
    env = isolated_runtime
    first, second = login_as_marta(env), login_as_marta(env)
    assert first != second
    assert revoke_session(env.runtime, first)
    assert authenticate_session(env.runtime, first) is None
    assert not revoke_session(env.runtime, first)
    assert authenticate_session(env.runtime, second) == env.ids.marta


def test_unknown_session_cannot_authenticate_or_revoke(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    unknown = new_secret()
    assert authenticate_session(env.runtime, unknown) is None
    assert not revoke_session(env.runtime, unknown)
    assert authenticate_session(env.runtime, token) == env.ids.marta


def test_hash_is_not_a_valid_bearer_credential(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    digest_token = urlsafe_b64encode(secret_digest(token)).rstrip(b"=").decode("ascii")
    assert authenticate_session(env.runtime, digest_token) is None
    assert not revoke_session(env.runtime, digest_token)
    assert authenticate_session(env.runtime, token) == env.ids.marta


def test_idle_expiry_does_not_refresh_expired_session(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.owner.begin() as conn:
        conn.execute(sa.text("""
            UPDATE auth_sessions
            SET created_at = now() - interval '1 hour',
                last_seen_at = now() - interval '31 minutes',
                expires_at = now() + interval '7 hours'
        """))
    assert authenticate_session(env.runtime, token) is None
    with Session(env.owner) as s:
        row = s.scalars(sa.select(AuthSession)).one()
        assert row.last_seen_at < s.scalar(sa.func.now()) - timedelta(minutes=30)


def test_absolute_expiry_refuses_session_even_if_recently_active(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.owner.begin() as conn:
        conn.execute(sa.text("""
            UPDATE auth_sessions
            SET created_at = now() - interval '9 hours',
                last_seen_at = now() - interval '2 minutes',
                expires_at = now() - interval '1 minute'
        """))
    assert authenticate_session(env.runtime, token) is None


def test_session_touch_refreshes_idle_but_not_absolute_expiry(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.owner.begin() as conn:
        before = conn.execute(sa.text("""
            UPDATE auth_sessions
            SET created_at = now() - interval '10 minutes',
                last_seen_at = now() - interval '5 minutes',
                expires_at = now() + interval '7 hours 50 minutes'
            RETURNING last_seen_at, expires_at
        """)).one()
    assert authenticate_session(env.runtime, token) == env.ids.marta
    with Session(env.owner) as s:
        row = s.scalars(sa.select(AuthSession)).one()
        assert row.last_seen_at > before.last_seen_at
        assert row.expires_at == before.expires_at


def test_disabling_and_reenabling_user_never_revives_old_sessions(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(User).where(User.id == env.ids.marta).values(active=False)
        )
    assert authenticate_session(env.runtime, token) is None
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(User).where(User.id == env.ids.marta).values(active=True)
        )
    assert authenticate_session(env.runtime, token) is None
    assert authenticate_session(env.runtime, login_as_marta(env)) == env.ids.marta


def test_identity_reassignment_remains_forbidden(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with (
        pytest.raises(IntegrityError, match="User identity cannot be reassigned"),
        env.owner.begin() as conn,
    ):
        conn.execute(
            sa.update(User).where(User.id == env.ids.marta).values(subject="NewMarta")
        )
    assert authenticate_session(env.runtime, token) == env.ids.marta


def test_explicit_revision_rotation_revokes_all_user_sessions(isolated_runtime):
    env = isolated_runtime
    first, second = login_as_marta(env), login_as_marta(env)
    other = issue_session(
        env.runtime, VerifiedIdentity("https://demo.invalid", "Luca", None)
    )
    assert other is not None
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(User)
            .where(User.id == env.ids.marta)
            .values(auth_revision=uuid4())
        )
    assert authenticate_session(env.runtime, first) is None
    assert authenticate_session(env.runtime, second) is None
    assert authenticate_session(env.runtime, other.token) == env.ids.luca


def test_display_language_change_does_not_rotate_auth_revision(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(User).where(User.id == env.ids.marta).values(language="en")
        )
    assert authenticate_session(env.runtime, token) == env.ids.marta


def test_membership_revocation_still_denies_tenant_session(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(Membership)
            .where(
                Membership.user_id == env.ids.marta, Membership.company_id == env.ids.a
            )
            .values(status="suspended")
        )
    identity = authenticate_session(env.runtime, token)
    assert identity == env.ids.marta
    with (
        pytest.raises(PermissionError, match="No active company membership"),
        tenant_session(env.runtime, user_id=identity, company_id=env.ids.a),
    ):
        pytest.fail("Suspended company accepted.")
    with tenant_session(env.runtime, user_id=identity, company_id=env.ids.b) as s:
        assert visible_ids(s, Company) == {env.ids.b}


@pytest.mark.parametrize("table", PRIVATE_AUTH_TABLES)
@pytest.mark.parametrize("operation", ["SELECT * FROM", "DELETE FROM", "TRUNCATE"])
def test_runtime_cannot_directly_access_auth_tables(isolated_runtime, table, operation):
    with pytest.raises(DBAPIError) as exc, Session(isolated_runtime.runtime) as s:
        s.execute(sa.text(f"{operation} {table}"))
    assert exc.value.orig.sqlstate == "42501"


@pytest.mark.parametrize(
    "grant", ["SELECT ON auth_sessions", "SELECT (nonce) ON auth_login_attempts"]
)
def test_runtime_refuses_accidental_secret_privileges(isolated_runtime, grant):
    env = isolated_runtime
    with env.owner.begin() as conn:
        name = conn.dialect.identifier_preparer.quote_identifier(
            env.runtime.url.username
        )
        conn.exec_driver_sql(f"GRANT {grant} TO {name}")
    with pytest.raises(RuntimeError, match="private authentication tables"):
        begin_login(env.runtime)


def test_all_auth_functions_are_private_and_search_path_pinned(isolated_runtime):
    with isolated_runtime.owner.connect() as conn:
        for signature in AUTH_FUNCTIONS:
            result = conn.execute(
                sa.text("""
                SELECT p.prosecdef, p.proconfig,
                    EXISTS (
                        SELECT 1 FROM aclexplode(p.proacl) acl
                        WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE'
                    ) AS public_execute
                FROM pg_proc p WHERE p.oid = CAST(:signature AS regprocedure)
            """),
                {"signature": signature},
            ).one()
            assert result.prosecdef
            assert "search_path=pg_catalog, pg_temp" in result.proconfig
            assert not result.public_execute


def test_authentication_operations_reject_owner(isolated_runtime):
    env = isolated_runtime
    state = new_secret()
    binding = new_secret()
    calls = [
        lambda: begin_login(env.owner),
        lambda: consume_login(env.owner, state=state, browser_binding=binding),
        lambda: issue_session(
            env.owner, VerifiedIdentity("https://demo.invalid", "Marta", None)
        ),
        lambda: authenticate_session(env.owner, state),
        lambda: revoke_session(env.owner, state),
    ]
    for call in calls:
        with pytest.raises(RuntimeError, match="Unsafe|row security|read only"):
            call()


@pytest.fixture(scope="module")
def demo_login_signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def login_config():
    return ProviderConfig(
        issuer="https://demo.invalid",
        authorization_endpoint="https://demo.invalid/auth",
        token_endpoint="https://demo.invalid/token",
        jwks_uri="https://demo.invalid/keys",
        redirect_uri="https://app.demo.invalid/api/auth/callback",
        client_id="eporedia-test",
        client_secret="disposable-test-secret-only",
    )


def fake_login_provider(
    monkeypatch, config, start, signing_key, *, claims_overrides=None, outage=False
):
    """Simulate a provider transport while running real verification and PostgreSQL."""
    params = parse_qs(urlsplit(start.authorization_url).query)
    now = int(time.time())
    claims = {
        "iss": config.issuer,
        "sub": "Marta",
        "aud": config.client_id,
        "iat": now,
        "exp": now + 300,
        "nonce": params["nonce"][0],
    } | (claims_overrides or {})
    key = jwt.algorithms.RSAAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    key.update(kid="test-key", alg="RS256", use="sig")
    token = jwt.encode(
        claims, signing_key, algorithm="RS256", headers={"kid": "test-key"}
    )
    calls = []

    def request_json(request, *, media_types):
        calls.append(request)
        if outage:
            raise ProviderError("Identity provider request failed.")
        if request.full_url == config.token_endpoint:
            form = parse_qs(request.data.decode("ascii"))
            verifier = form["code_verifier"][0]
            challenge = (
                urlsafe_b64encode(sha256(verifier.encode("ascii")).digest())
                .rstrip(b"=")
                .decode("ascii")
            )
            assert challenge == params["code_challenge"][0]
            assert form == {
                "grant_type": ["authorization_code"],
                "code": ["provider-code"],
                "redirect_uri": [config.redirect_uri],
                "code_verifier": [verifier],
            }
            return {
                "id_token": token,
                "access_token": "not-an-app-session",
                "token_type": "Bearer",
            }
        assert request.full_url == config.jwks_uri
        return {"keys": [key]}

    monkeypatch.setattr(provider, "_request_json", request_json)
    return calls


def login_query(start, config, **overrides):
    args = {
        "state": parse_qs(urlsplit(start.authorization_url).query)["state"][0],
        "iss": config.issuer,
        "code": "provider-code",
    } | overrides
    return urlencode(args)


def assert_no_issued_sessions(env):
    with Session(env.owner) as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(AuthSession)) == 0


def test_complete_oidc_flow_from_attempt_to_session(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    calls = fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    query = login_query(start, config)
    credential = complete_login(
        env.runtime, config, raw_query=query, browser_binding=start.browser_binding
    )
    assert [call.full_url for call in calls] == [config.token_endpoint, config.jwks_uri]
    assert authenticate_session(env.runtime, credential.token) == env.ids.marta
    assert authenticate_session(env.runtime, "not-an-app-session") is None
    with Session(env.owner) as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(LoginAttempt)) == 0
        row = s.scalars(sa.select(AuthSession)).one()
        assert row.token_hash == secret_digest(credential.token)
        assert row.user_id == env.ids.marta
    with pytest.raises(LoginError):
        complete_login(
            env.runtime, config, raw_query=query, browser_binding=start.browser_binding
        )
    assert len(calls) == 2


def test_callback_without_correct_browser_binding_never_exchanges_code(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    calls = fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    query = login_query(start, config)
    with pytest.raises(LoginError):
        complete_login(
            env.runtime, config, raw_query=query, browser_binding=new_secret()
        )
    assert not calls
    assert_no_issued_sessions(env)
    credential = complete_login(
        env.runtime, config, raw_query=query, browser_binding=start.browser_binding
    )
    assert authenticate_session(env.runtime, credential.token) == env.ids.marta


def test_callback_with_unknown_state_never_exchanges_code(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    calls = fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    with pytest.raises(LoginError):
        complete_login(
            env.runtime,
            config,
            raw_query=login_query(start, config, state=new_secret()),
            browser_binding=start.browser_binding,
        )
    assert not calls
    assert_no_issued_sessions(env)


def test_wrong_callback_issuer_consumes_attempt_without_exchange(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    calls = fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    for query in (
        login_query(start, config, iss="https://other.invalid"),
        login_query(start, config),
    ):
        with pytest.raises(LoginError):
            complete_login(
                env.runtime,
                config,
                raw_query=query,
                browser_binding=start.browser_binding,
            )
    assert not calls
    assert_no_issued_sessions(env)


def test_provider_denial_consumes_attempt_without_exposing_error(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    calls = fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    params = parse_qs(urlsplit(start.authorization_url).query)
    error_query = urlencode(
        {
            "state": params["state"][0],
            "error": "access_denied",
            "error_description": "private",
        }
    )
    for query in (error_query, login_query(start, config)):
        with pytest.raises(LoginError, match="Login failed"):
            complete_login(
                env.runtime,
                config,
                raw_query=query,
                browser_binding=start.browser_binding,
            )
    assert not calls
    assert_no_issued_sessions(env)


@pytest.mark.parametrize(
    "claims_overrides",
    [
        {"nonce": "incorrect"},
        {"aud": "incorrect-client"},
        {"iss": "https://other.invalid"},
        {"sub": "Unknown"},
        {"sub": "marta"},
    ],
)
def test_invalid_or_unregistered_identity_never_issues_session(
    isolated_runtime,
    login_config,
    monkeypatch,
    demo_login_signing_key,
    claims_overrides,
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    calls = fake_login_provider(
        monkeypatch,
        config,
        start,
        demo_login_signing_key,
        claims_overrides=claims_overrides,
    )
    query = login_query(start, config)
    for _ in range(2):
        with pytest.raises(LoginError, match="Login failed"):
            complete_login(
                env.runtime,
                config,
                raw_query=query,
                browser_binding=start.browser_binding,
            )
    assert len(calls) == 2
    assert_no_issued_sessions(env)


def test_disabled_identity_cannot_complete_login(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(User).where(User.id == env.ids.marta).values(active=False)
        )
    with pytest.raises(LoginError):
        complete_login(
            env.runtime,
            config,
            raw_query=login_query(start, config),
            browser_binding=start.browser_binding,
        )
    assert_no_issued_sessions(env)


def test_provider_outage_requires_fresh_login_attempt(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    calls = fake_login_provider(
        monkeypatch, config, start, demo_login_signing_key, outage=True
    )
    for _ in range(2):
        with pytest.raises(LoginError, match="Login failed"):
            complete_login(
                env.runtime,
                config,
                raw_query=login_query(start, config),
                browser_binding=start.browser_binding,
            )
    assert len(calls) == 1
    assert_no_issued_sessions(env)
    new_start = start_login(env.runtime, config)
    fake_login_provider(monkeypatch, config, new_start, demo_login_signing_key)
    credential = complete_login(
        env.runtime,
        config,
        raw_query=login_query(new_start, config),
        browser_binding=new_start.browser_binding,
    )
    assert authenticate_session(env.runtime, credential.token) == env.ids.marta


def test_expired_callback_never_contacts_provider(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    calls = fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    with env.owner.begin() as conn:
        conn.execute(sa.text("""
            UPDATE auth_login_attempts
            SET created_at = now() - interval '6 minutes',
                expires_at = now() - interval '1 minute'
        """))
    with pytest.raises(LoginError):
        complete_login(
            env.runtime,
            config,
            raw_query=login_query(start, config),
            browser_binding=start.browser_binding,
        )
    assert not calls
    assert_no_issued_sessions(env)


@pytest.fixture
def auth_http_config(login_config):
    return replace(login_config, redirect_uri="https://app.demo.invalid/auth/callback")


def configure_auth_http(monkeypatch, env, config, *, owner=False):
    for field, name in provider._ENV_FIELDS.items():
        monkeypatch.setenv(name, getattr(config, field))
    engine = env.owner if owner else env.runtime
    with engine.connect() as conn:
        schema = conn.scalar(sa.text("SELECT current_schema()"))
    url = engine.url.update_query_dict({"options": f"-c search_path={schema}"})
    monkeypatch.setenv(
        "EPOREDIA_RUNTIME_DATABASE_URL", url.render_as_string(hide_password=False)
    )


@pytest.fixture
def auth_http_client(monkeypatch, isolated_runtime, auth_http_config):
    configure_auth_http(monkeypatch, isolated_runtime, auth_http_config)
    with TestClient(
        create_auth_app(), base_url="https://app.demo.invalid", follow_redirects=False
    ) as client:
        yield client


def http_begin(client):
    response = client.post(
        "/auth/login", headers={"Origin": "https://app.demo.invalid"}
    )
    assert response.status_code == 303
    return LoginStart(response.headers["location"], response.cookies[LOGIN_COOKIE])


def http_complete(client, start, config):
    return client.get("/auth/callback?" + login_query(start, config))


def test_real_database_http_login_session_and_logout(
    isolated_runtime,
    auth_http_config,
    auth_http_client,
    monkeypatch,
    demo_login_signing_key,
):
    env, config, client = isolated_runtime, auth_http_config, auth_http_client
    start = http_begin(client)
    calls = fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    response = http_complete(client, start, config)
    assert response.status_code == 303
    assert response.headers["location"] == "https://app.demo.invalid/auth/session"
    token = response.cookies[SESSION_COOKIE]
    assert secret_digest(token) is not None
    assert token not in response.text and token not in response.headers["location"]
    assert client.get("/auth/session").json() == {
        "authenticated": True,
        "user_id": str(env.ids.marta),
    }
    assert len(calls) == 2
    assert authenticate_session(env.runtime, token) == env.ids.marta
    logout = client.post("/auth/logout", headers={"Origin": "https://app.demo.invalid"})
    assert logout.status_code == 204
    assert authenticate_session(env.runtime, token) is None
    assert client.get("/auth/session").status_code == 401


def test_http_callback_replay_with_copied_binding_does_not_create_second_session(
    isolated_runtime,
    auth_http_config,
    auth_http_client,
    monkeypatch,
    demo_login_signing_key,
):
    env, config, client = isolated_runtime, auth_http_config, auth_http_client
    start = http_begin(client)
    calls = fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    first = http_complete(client, start, config)
    assert first.cookies[SESSION_COOKIE]
    second = client.get(
        "/auth/callback?" + login_query(start, config),
        headers={"Cookie": f"{LOGIN_COOKIE}={start.browser_binding}"},
    )
    assert second.headers["location"] == "https://app.demo.invalid/auth/failed"
    assert SESSION_COOKIE not in second.cookies
    assert len(calls) == 2
    with Session(env.owner) as s:
        assert s.scalar(sa.select(sa.func.count()).select_from(AuthSession)) == 1


def test_http_live_membership_not_implicitly_granted_at_login(
    isolated_runtime,
    auth_http_config,
    auth_http_client,
    monkeypatch,
    demo_login_signing_key,
):
    env, config, client = isolated_runtime, auth_http_config, auth_http_client
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(Membership)
            .where(Membership.user_id == env.ids.marta)
            .values(status="suspended")
        )
    start = http_begin(client)
    fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    response = http_complete(client, start, config)
    identity = authenticate_session(env.runtime, response.cookies[SESSION_COOKIE])
    assert identity == env.ids.marta
    with (
        pytest.raises(PermissionError, match="No active company membership"),
        tenant_session(env.runtime, user_id=identity, company_id=env.ids.a),
    ):
        pytest.fail("A login was incorrectly treated as business permission.")


def test_http_disabled_session_rejected_even_with_cookie(
    isolated_runtime,
    auth_http_config,
    auth_http_client,
    monkeypatch,
    demo_login_signing_key,
):
    env, config, client = isolated_runtime, auth_http_config, auth_http_client
    start = http_begin(client)
    fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
    response = http_complete(client, start, config)
    token = response.cookies[SESSION_COOKIE]
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(User).where(User.id == env.ids.marta).values(active=False)
        )
    rejected = client.get("/auth/session")
    assert rejected.status_code == 401
    assert SESSION_COOKIE in rejected.headers["set-cookie"]
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(User).where(User.id == env.ids.marta).values(active=True)
        )
    assert (
        client.get(
            "/auth/session", headers={"Cookie": f"{SESSION_COOKIE}={token}"}
        ).status_code
        == 401
    )


def test_http_relogin_revokes_previous_real_session(
    isolated_runtime,
    auth_http_config,
    auth_http_client,
    monkeypatch,
    demo_login_signing_key,
):
    env, config, client = isolated_runtime, auth_http_config, auth_http_client
    tokens = []
    for _ in range(2):
        start = http_begin(client)
        fake_login_provider(monkeypatch, config, start, demo_login_signing_key)
        response = http_complete(client, start, config)
        tokens.append(response.cookies[SESSION_COOKIE])
    first, second = tokens
    assert first != second
    assert authenticate_session(env.runtime, first) is None
    assert authenticate_session(env.runtime, second) == env.ids.marta
    assert auth_history(env) == [
        ("login.started", None),
        ("session.issued", env.ids.marta),
        ("login.started", None),
        ("session.issued", env.ids.marta),
        ("session.revoked", env.ids.marta),
    ]


def test_auth_factory_refuses_missing_configuration(monkeypatch):
    for name in provider._ENV_FIELDS.values():
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="needs OIDC configuration"):
        create_auth_app()


def test_auth_factory_refuses_owner_credential_at_startup(
    isolated_runtime, auth_http_config, monkeypatch
):
    configure_auth_http(monkeypatch, isolated_runtime, auth_http_config, owner=True)
    with (
        pytest.raises(RuntimeError, match="failed startup validation"),
        TestClient(create_auth_app()),
    ):
        pytest.fail("Authentication app accepted owner credentials.")


def test_auth_factory_does_not_fall_back_to_owner_url(
    isolated_runtime, auth_http_config, monkeypatch
):
    configure_auth_http(monkeypatch, isolated_runtime, auth_http_config)
    monkeypatch.delenv("EPOREDIA_RUNTIME_DATABASE_URL")
    monkeypatch.setenv(
        "EPOREDIA_DATABASE_URL",
        isolated_runtime.owner.url.render_as_string(hide_password=False),
    )
    with pytest.raises(RuntimeError, match="runtime configuration is invalid"):
        create_auth_app()


def test_auth_factory_refuses_missing_procedure_grant(
    isolated_runtime, auth_http_config, monkeypatch
):
    env = isolated_runtime
    configure_auth_http(monkeypatch, env, auth_http_config)
    with env.owner.begin() as conn:
        login = conn.dialect.identifier_preparer.quote_identifier(
            env.runtime.url.username
        )
        conn.exec_driver_sql(
            f"REVOKE EXECUTE ON FUNCTION auth_touch_session(bytea) FROM {login}"
        )
    with (
        pytest.raises(RuntimeError, match="failed startup validation"),
        TestClient(create_auth_app()),
    ):
        pytest.fail("Authentication app accepted an incomplete runtime grant.")


def expire_login_attempt(conn, digest):
    conn.execute(
        sa.update(LoginAttempt)
        .where(LoginAttempt.state_hash == digest)
        .values(
            created_at=sa.func.now() - timedelta(minutes=6),
            expires_at=sa.func.now() - timedelta(minutes=1),
        )
    )


def test_auth_purge_empty_database(isolated_runtime):
    assert purge_authentication(isolated_runtime.runtime) == PurgeCounts(0, 0)


def test_auth_purge_preserves_fresh_login_and_removes_expired(isolated_runtime):
    env = isolated_runtime
    expired = begin_login(env.runtime)
    fresh = begin_login(env.runtime)
    with env.owner.begin() as conn:
        expire_login_attempt(conn, secret_digest(expired.challenge.state))
    assert purge_authentication(env.runtime) == PurgeCounts(1, 0)
    with Session(env.owner) as s:
        assert s.scalars(sa.select(LoginAttempt.state_hash)).all() == [
            secret_digest(fresh.challenge.state)
        ]
    assert (
        consume_login(
            env.runtime,
            state=fresh.challenge.state,
            browser_binding=fresh.browser_binding,
        )
        == fresh.challenge
    )


@pytest.mark.parametrize(
    "terminal", ["revoked", "idle", "absolute", "revision", "disabled"]
)
def test_auth_purge_only_terminal_session(isolated_runtime, terminal):
    env = isolated_runtime
    token = login_as_marta(env)
    fresh = issue_session(
        env.runtime, VerifiedIdentity("https://demo.invalid", "Luca", None)
    )
    assert fresh is not None
    if terminal == "revoked":
        assert revoke_session(env.runtime, token)
    else:
        with env.owner.begin() as conn:
            now = conn.scalar(sa.func.now())
            target = sa.update(AuthSession).where(
                AuthSession.token_hash == secret_digest(token)
            )
            user = sa.update(User).where(User.id == env.ids.marta)
            if terminal == "idle":
                conn.execute(
                    target.values(
                        created_at=now - timedelta(hours=1),
                        last_seen_at=now - timedelta(minutes=31),
                        expires_at=now + timedelta(hours=7),
                    )
                )
            elif terminal == "absolute":
                conn.execute(
                    target.values(
                        created_at=now - timedelta(hours=9),
                        last_seen_at=now - timedelta(minutes=2),
                        expires_at=now - timedelta(minutes=1),
                    )
                )
            elif terminal == "revision":
                conn.execute(user.values(auth_revision=uuid4()))
            elif terminal == "disabled":
                conn.execute(user.values(active=False))
    assert purge_authentication(env.runtime) == PurgeCounts(0, 1)
    with Session(env.owner) as s:
        assert s.scalars(sa.select(AuthSession.token_hash)).all() == [
            secret_digest(fresh.token)
        ]
    assert authenticate_session(env.runtime, token) is None
    assert authenticate_session(env.runtime, fresh.token) == env.ids.luca


def test_auth_purge_batch_size_is_bounded(isolated_runtime):
    env = isolated_runtime
    fresh_attempt = begin_login(env.runtime)
    fresh_session = login_as_marta(env)
    with env.owner.begin() as conn:
        now = conn.scalar(sa.func.now())
        revision = conn.scalar(
            sa.select(User.auth_revision).where(User.id == env.ids.marta)
        )
        conn.execute(
            sa.insert(LoginAttempt.__table__),
            [
                {
                    "state_hash": sha256(f"attempt-{i}".encode()).digest(),
                    "browser_hash": sha256(f"browser-{i}".encode()).digest(),
                    "nonce": "a" * 43,
                    "code_verifier": "b" * 43,
                    "created_at": now - timedelta(minutes=6),
                    "expires_at": now - timedelta(minutes=1),
                }
                for i in range(205)
            ],
        )
        conn.execute(
            sa.insert(AuthSession.__table__),
            [
                {
                    "token_hash": sha256(f"session-{i}".encode()).digest(),
                    "user_id": env.ids.marta,
                    "user_revision": revision,
                    "created_at": now - timedelta(hours=9),
                    "last_seen_at": now - timedelta(minutes=2),
                    "expires_at": now - timedelta(minutes=1),
                }
                for i in range(205)
            ],
        )
    assert purge_authentication(env.runtime) == PurgeCounts(200, 200)
    assert purge_authentication(env.runtime) == PurgeCounts(5, 5)
    assert purge_authentication(env.runtime) == PurgeCounts(0, 0)
    assert authenticate_session(env.runtime, fresh_session) == env.ids.marta
    assert (
        consume_login(
            env.runtime,
            state=fresh_attempt.challenge.state,
            browser_binding=fresh_attempt.browser_binding,
        )
        == fresh_attempt.challenge
    )


def test_auth_purge_skips_locked_rows(isolated_runtime):
    env = isolated_runtime
    pending = begin_login(env.runtime)
    digest = secret_digest(pending.challenge.state)
    token = login_as_marta(env)
    assert revoke_session(env.runtime, token)
    with env.owner.begin() as conn:
        expire_login_attempt(conn, digest)
    with env.owner.begin() as conn:
        conn.execute(
            sa.select(LoginAttempt.state_hash)
            .where(LoginAttempt.state_hash == digest)
            .with_for_update()
        ).one()
        conn.execute(
            sa.select(AuthSession.token_hash)
            .where(AuthSession.token_hash == secret_digest(token))
            .with_for_update()
        ).one()
        assert purge_authentication(env.runtime) == PurgeCounts(0, 0)
    assert purge_authentication(env.runtime) == PurgeCounts(1, 1)


def test_auth_purge_rejects_owner(isolated_runtime):
    with pytest.raises(RuntimeError, match="Unsafe|row security|read only"):
        purge_authentication(isolated_runtime.owner)


def test_auth_factory_runs_initial_cleanup(
    isolated_runtime, auth_http_config, monkeypatch
):
    env = isolated_runtime
    pending = begin_login(env.runtime)
    token = login_as_marta(env)
    assert revoke_session(env.runtime, token)
    with env.owner.begin() as conn:
        expire_login_attempt(conn, secret_digest(pending.challenge.state))
    configure_auth_http(monkeypatch, env, auth_http_config)
    with (
        TestClient(create_auth_app(), base_url="https://app.demo.invalid"),
        Session(env.owner) as s,
    ):
        assert s.scalar(sa.select(sa.func.count()).select_from(LoginAttempt)) == 0
        assert s.scalar(sa.select(sa.func.count()).select_from(AuthSession)) == 0


def business_grant(env, *permissions, role=None):
    with Session(env.owner) as s, s.begin():
        target = s.get(Role, role or env.ids.reader)
        for permission in permissions:
            grant_permission(s, target, permission)


def choose(env, token, company=None):
    options = company_options(env.runtime, token)
    return select_company(
        env.runtime, token, UUID(options[0]["context"]), company or env.ids.a
    )


def test_company_options_only_show_active_memberships(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    options = company_options(env.runtime, token)
    assert [item["name"] for item in options] == ["Alfa", "Beta"]
    assert not any(item["selected"] for item in options)
    assert len({item["context"] for item in options}) == 1
    luca = issue_session(
        env.runtime, VerifiedIdentity("https://demo.invalid", "Luca", None)
    )
    choices = company_options(env.runtime, luca.token)
    assert [item["name"] for item in choices] == ["Alfa"]
    with pytest.raises(PermissionError):
        select_company(env.runtime, luca.token, UUID(choices[0]["context"]), env.ids.b)
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(Company).where(Company.id == env.ids.a).values(active=False)
        )
    assert company_options(env.runtime, luca.token) == []


def test_company_option_permissions_are_scoped(isolated_runtime):
    env = isolated_runtime
    business_grant(env, "assistant.generate", "documents.read")
    business_grant(env, "documents.upload", role=env.ids.mover)
    business_grant(env, "documents.ask", role=env.ids.unrelated)
    token = login_as_marta(env)
    assert all(not item["permissions"] for item in company_options(env.runtime, token))
    choose(env, token)
    a, b = company_options(env.runtime, token)
    assert a["permissions"] == [
        "assistant.generate",
        "documents.read",
        "inventory.read",
    ]
    assert b["permissions"] == []
    choose(env, token, env.ids.b)
    a, b = company_options(env.runtime, token)
    assert a["permissions"] == []
    assert b["permissions"] == ["reports.accounting.read"]


def test_company_option_permissions_require_fresh_revision(isolated_runtime):
    env = isolated_runtime
    business_grant(env, "assistant.generate")
    token = login_as_marta(env)
    context = choose(env, token)
    assert company_options(env.runtime, token)[0]["permissions"] == [
        "assistant.generate",
        "inventory.read",
    ]
    business_grant(env, "documents.read")
    assert all(
        not item["permissions"] and not item["selected"]
        for item in company_options(env.runtime, token)
    )
    with pytest.raises(PermissionError):
        authorize(env.runtime, token, context, "/generate")
    choose(env, token)
    assert company_options(env.runtime, token)[0]["permissions"] == [
        "assistant.generate",
        "documents.read",
        "inventory.read",
    ]


def test_company_selection_requires_fresh_version_on_same_session(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    context = choose(env, token)
    second = login_as_marta(env)
    with pytest.raises(PermissionError):
        select_company(env.runtime, second, context, env.ids.b)
    updated = select_company(env.runtime, token, context, env.ids.a)
    assert updated != context
    with pytest.raises(PermissionError):
        select_company(env.runtime, token, context, env.ids.b)
    assert [item["selected"] for item in company_options(env.runtime, token)] == [
        True,
        False,
    ]


def test_two_simultaneous_switches_have_one_winner(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    expected = UUID(company_options(env.runtime, token)[0]["context"])
    other = sa.create_engine(
        env.runtime.url,
        hide_parameters=True,
        connect_args={"options": "-c search_path=" + current_business_schema(env)},
    )
    barrier = Barrier(2)

    def switch(engine, company):
        barrier.wait(timeout=10)
        try:
            return select_company(engine, token, expected, company)
        except PermissionError:
            return None

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(switch, env.runtime, env.ids.a)
            b = pool.submit(switch, other, env.ids.b)
            assert sum(value is not None for value in (a.result(), b.result())) == 1
            (selection,) = audit_rows(env)
            assert selection.action == "company.select"
            assert selection.company_id == (env.ids.a if a.result() else env.ids.b)
    finally:
        other.dispose()


def current_business_schema(env):
    with env.runtime.connect() as conn:
        return conn.scalar(sa.text("SELECT current_schema()"))


def test_business_access_needs_selection_and_exact_company_grant(isolated_runtime):
    env = isolated_runtime
    business_grant(env, "assistant.generate")
    token = login_as_marta(env)
    initial = UUID(company_options(env.runtime, token)[0]["context"])
    with pytest.raises(PermissionError):
        authorize(env.runtime, token, initial, "/generate")
    context = choose(env, token)
    decision = authorize(env.runtime, token, context, "/generate")
    assert (decision.user_id, decision.company_id) == (env.ids.marta, env.ids.a)
    other = choose(env, token, env.ids.b)
    for version in (context, other):
        with pytest.raises(PermissionError):
            authorize(env.runtime, token, version, "/generate")


@pytest.mark.parametrize("role", ["mover", "unrelated", "reviewer"])
def test_other_site_user_or_company_grant_is_insufficient(isolated_runtime, role):
    env = isolated_runtime
    business_grant(env, "assistant.generate", role=getattr(env.ids, role))
    token = login_as_marta(env)
    with pytest.raises(PermissionError):
        authorize(env.runtime, token, choose(env, token), "/generate")


@pytest.mark.parametrize(
    "missing", ["documents.upload", "documents.read", "documents.ask"]
)
def test_document_question_needs_every_grant(isolated_runtime, missing):
    env = isolated_runtime
    codes = {"documents.upload", "documents.read", "documents.ask"} - {missing}
    business_grant(env, *codes)
    token = login_as_marta(env)
    context = choose(env, token)
    with pytest.raises(PermissionError):
        authorize(env.runtime, token, context, "/rag/ask")
    if missing == "documents.ask":
        assert authorize(env.runtime, token, context, "/documents/upload")
    else:
        with pytest.raises(PermissionError):
            authorize(env.runtime, token, context, "/documents/upload")


def test_company_deactivation_does_not_revive_old_decisions(isolated_runtime):
    env = isolated_runtime
    business_grant(env, "assistant.generate")
    token = login_as_marta(env)
    context = choose(env, token)
    with env.owner.begin() as conn:
        for active in (False, True):
            conn.execute(
                sa.update(Company).where(Company.id == env.ids.a).values(active=active)
            )
    with pytest.raises(PermissionError):
        authorize(env.runtime, token, context, "/generate")
    assert authorize(env.runtime, token, choose(env, token), "/generate")


def test_revoked_session_cannot_list_or_change_companies(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    context = choose(env, token)
    assert revoke_session(env.runtime, token)
    with pytest.raises(InvalidSession):
        company_options(env.runtime, token)
    with pytest.raises(InvalidSession):
        select_company(env.runtime, token, context, env.ids.b)
    with pytest.raises(InvalidSession):
        authorize(env.runtime, token, context, "/generate")


@pytest.fixture
def business_http(isolated_runtime):
    env = isolated_runtime
    api = FastAPI()
    origin = "https://app.demo.invalid"
    state = SimpleNamespace(calls=[], run=lambda: None, token=login_as_marta(env))

    @api.get("/health")
    def health():
        return {"status": "ok"}

    @api.post("/generate")
    @api.post("/rag/ask")
    @api.post("/documents/upload")
    def operation(request: Request, body: dict):
        state.calls.append((request.state.business, dict(request.headers)))
        state.run()
        return {"answer": "private result"}

    with TestClient(
        protect_business_api(api, env.runtime, origin),
        base_url=origin,
        follow_redirects=False,
    ) as client:
        client.headers.update(
            {"origin": origin, "cookie": f"{SESSION_COOKIE}={state.token}"}
        )
        state.client = client
        yield state


def test_business_http_list_select_and_run(isolated_runtime, business_http):
    env, client = isolated_runtime, business_http.client
    business_grant(
        env, "assistant.generate", "documents.upload", "documents.read", "documents.ask"
    )
    assert client.get("/health").json() == {"status": "ok"}
    choices = client.post("/business/companies").json()["companies"]
    first = choices[0]
    assert set(first) == {"name", "id", "context", "selected", "permissions"}
    headers = {
        "X-Eporedia-Context": first["context"],
        "X-Eporedia-Company": first["id"],
    }
    selected = client.post("/business/select", headers=headers)
    assert selected.status_code == 200
    assert client.post("/business/select", headers=headers).status_code == 403
    client.headers["X-Eporedia-Context"] = selected.json()["context"]
    for path in ("/generate", "/documents/upload", "/rag/ask"):
        response = client.post(path, json={}, headers={"X-User-Id": str(env.ids.luca)})
        assert response.status_code == 200
        assert response.json() == {"answer": "private result"}
        assert response.headers["cache-control"] == "no-store"
        decision, received = business_http.calls[-1]
        assert decision.company_id == env.ids.a and decision.user_id == env.ids.marta
        assert "cookie" not in received and "x-user-id" not in received


@pytest.mark.parametrize(
    "change", ["logout", "switch_back", "membership", "grant", "database"]
)
def test_business_http_withholds_pending_answer(
    isolated_runtime, business_http, change
):
    env, state = isolated_runtime, business_http
    business_grant(env, "assistant.generate")
    context = choose(env, state.token)

    def mutate():
        assert env.runtime.pool.checkedout() == 0
        if change == "logout":
            revoke_session(env.runtime, state.token)
        elif change == "switch_back":
            choose(env, state.token, env.ids.b)
            choose(env, state.token)
        elif change == "membership":
            with env.owner.begin() as conn:
                conn.execute(
                    sa.update(Membership)
                    .where(
                        Membership.company_id == env.ids.a,
                        Membership.user_id == env.ids.marta,
                    )
                    .values(status="suspended")
                )
        elif change == "grant":
            # The original grant remains. The revision alone must be sufficient.
            business_grant(env, "documents.read")
        else:
            with env.owner.begin() as conn:
                conn.exec_driver_sql("ALTER TABLE roles DISABLE ROW LEVEL SECURITY")

    state.run = mutate
    response = state.client.post(
        "/generate", headers={"X-Eporedia-Context": str(context)}, json={}
    )
    assert len(state.calls) == 1
    assert response.status_code == {"logout": 401, "database": 503}.get(change, 403)
    assert "private result" not in response.text and state.token not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert not business_events(env)


def test_business_rejects_before_parsing_upload(isolated_runtime, business_http):
    env, state = isolated_runtime, business_http
    context = str(choose(env, state.token))
    reads = []

    def body():
        reads.append(True)
        yield b"not-json"

    response = state.client.post(
        "/rag/ask",
        content=body(),
        headers={"X-Eporedia-Context": context, "Content-Type": "application/json"},
    )
    assert response.status_code == 403
    assert not reads and not state.calls


@pytest.mark.parametrize(
    "problem, status",
    [
        ("missing-cookie", 401),
        ("duplicate-cookie", 401),
        ("invalid-cookie", 401),
        ("cross-origin", 403),
        ("cross-site", 403),
        ("missing-origin", 403),
        ("duplicate-context", 403),
        ("missing-context", 403),
        ("wrong-context", 403),
        ("company-override", 403),
        ("unknown", 404),
        ("query", 400),
    ],
)
def test_business_http_fails_closed(isolated_runtime, business_http, problem, status):
    env, state = isolated_runtime, business_http
    business_grant(env, "assistant.generate")
    context = str(choose(env, state.token))
    headers = state.client.headers
    headers["X-Eporedia-Context"] = context
    path = "/generate"
    if problem == "missing-cookie":
        del headers["cookie"]
    elif problem == "duplicate-cookie":
        headers["cookie"] += "; " + headers["cookie"]
    elif problem == "invalid-cookie":
        headers["cookie"] = f"{SESSION_COOKIE}=bad"
    elif problem == "cross-origin":
        headers["origin"] = "https://other.invalid"
    elif problem == "cross-site":
        headers["sec-fetch-site"] = "cross-site"
    elif problem == "missing-origin":
        del headers["origin"]
    elif problem == "duplicate-context":
        headers["X-Eporedia-Context"] = context + "," + context
    elif problem == "missing-context":
        del headers["X-Eporedia-Context"]
    elif problem == "wrong-context":
        headers["X-Eporedia-Context"] = str(uuid4())
    elif problem == "company-override":
        headers["X-Eporedia-Company"] = str(env.ids.b)
    elif problem == "unknown":
        path = "/new-operation"
    elif problem == "query":
        path += "?test=1"
    response = state.client.post(path, json={})
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store" and not state.calls


def test_business_validation_does_not_echo_input(isolated_runtime, business_http):
    env, state = isolated_runtime, business_http
    business_grant(env, "assistant.generate")
    context = choose(env, state.token)
    response = state.client.post(
        "/generate", headers={"X-Eporedia-Context": str(context)}, json="private text"
    )
    assert response.status_code == 422
    assert "private text" not in response.text and not state.calls


def test_migration_requires_existing_sessions_to_select_company(migrated):
    conn, cfg = migrated
    command.downgrade(cfg, "0007")
    user = demo_user()
    with Session(conn, join_transaction_mode="create_savepoint") as s, s.begin():
        s.add(user)
        s.flush()
        digest = secret_digest(new_secret())
        assert (
            s.scalar(
                sa.text("SELECT auth_issue_session(:digest,:issuer,:subject)"),
                {"digest": digest, "issuer": user.issuer, "subject": user.subject},
            )
            == user.id
        )
    command.upgrade(cfg, "head")
    row = conn.execute(
        sa.text(
            "SELECT context_id, selected_company_id, selected_revision FROM auth_sessions WHERE token_hash=:token"
        ),
        {"token": digest},
    ).one()
    assert isinstance(row.context_id, UUID)
    assert row.selected_company_id is None and row.selected_revision is None


def test_business_factory_routes_with_real_entry_point(
    isolated_runtime, auth_http_config, monkeypatch
):
    from backend.app import main

    env = isolated_runtime
    configure_auth_http(monkeypatch, env, auth_http_config)
    origin = "https://app.demo.invalid"
    monkeypatch.setenv("EPOREDIA_AUTH_PUBLIC_ORIGIN", origin)
    calls = []

    def synthetic_answer(prompt):
        calls.append(prompt)
        return "Synthetic answer"

    monkeypatch.setattr(main, "generate_response", synthetic_answer)
    business_grant(
        env, "assistant.generate", "documents.upload", "documents.read", "documents.ask"
    )
    token = login_as_marta(env)
    context = choose(env, token)
    with TestClient(
        create_business_app(), base_url=origin, follow_redirects=False
    ) as client:
        assert client.get("/health").status_code == 200
        client.headers.update({"Origin": origin, "X-Eporedia-Context": str(context)})
        body = {"prompt": "A synthetic question for the assistant", "language": "en"}
        assert client.post("/generate", json=body).status_code == 401
        assert not calls
        client.headers["cookie"] = f"{SESSION_COOKIE}={token}"
        response = client.post("/generate", json=body)
        assert (
            response.status_code == 200
            and response.json()["answer"] == "Synthetic answer"
        )
        assert len(calls) == 1
        for path in ("/documents/upload", "/rag/ask"):
            # No files supplied. The protected request should reach route validation.
            assert client.post(path).status_code == 422


def test_business_preflight_checks_permission_without_execution(
    isolated_runtime, business_http
):
    env, state = isolated_runtime, business_http
    business_grant(env, "assistant.generate")
    context = choose(env, state.token)
    headers = {"X-Eporedia-Context": str(context), "X-Eporedia-Operation": "/generate"}
    allowed = state.client.post("/business/check", headers=headers)
    assert allowed.status_code == 204
    assert allowed.headers["X-Eporedia-Protected"] == "1"
    assert not state.calls
    headers["X-Eporedia-Operation"] = "/rag/ask"
    assert state.client.post("/business/check", headers=headers).status_code == 403
    headers["X-Eporedia-Operation"] = "/health"
    assert state.client.post("/business/check", headers=headers).status_code == 403
    headers["X-Eporedia-Operation"] = "/generate"
    choose(env, state.token, env.ids.b)
    assert state.client.post("/business/check", headers=headers).status_code == 403
    assert not state.calls


@pytest.fixture
def archive_case(isolated_runtime):
    env, ids = isolated_runtime, isolated_runtime.ids
    documents, versions = {}, {}
    with Session(env.owner) as s, s.begin():
        for name, company, site in (
            ("company", ids.a, None),
            ("ivrea", ids.a, ids.ivrea),
            ("turin", ids.a, ids.turin),
            ("foreign", ids.b, ids.pola),
        ):
            document = ArchiveDocument(
                company_id=company,
                site_id=site,
                created_by=ids.marta,
                title=f"Synthetic {name}",
                category="invoice",
                document_date=date(2020, 1, 1),
            )
            s.add(document)
            s.flush()
            documents[name] = document.id
            version = ArchiveVersion(
                company_id=company,
                document_id=document.id,
                created_by=ids.marta,
                version_number=1,
                original_filename="synthetic.pdf",
                content_type="application/pdf",
                byte_size=100,
                sha256_digest=sha256(b"synthetic content").digest(),
            )
            s.add(version)
            s.flush()
            versions[name] = version.id
        second = ArchiveVersion(
            company_id=ids.a,
            document_id=documents["company"],
            created_by=ids.marta,
            version_number=2,
            original_filename="revised.pdf",
            content_type="application/pdf",
            byte_size=120,
            sha256_digest=sha256(b"different synthetic content").digest(),
        )
        s.add(second)
        s.flush()
        versions["second"] = second.id
    return SimpleNamespace(env=env, documents=documents, versions=versions)


def test_archive_metadata_retains_versions_and_uses_pending_default(archive_case):
    case, env = archive_case, archive_case.env
    with Session(env.owner) as s:
        document = s.get(ArchiveDocument, case.documents["company"])
        assert document.document_date == date(2020, 1, 1)
        assert document.created_at.tzinfo
        rows = s.scalars(
            sa.select(ArchiveVersion)
            .where(ArchiveVersion.document_id == document.id)
            .order_by(ArchiveVersion.version_number)
        ).all()
        assert [row.version_number for row in rows] == [1, 2]
        assert [row.storage_state for row in rows] == ["pending", "pending"]
        assert rows[0].sha256_digest != rows[1].sha256_digest
        # Identical content in different companies remains independently addressed.
        other = s.get(ArchiveVersion, case.versions["foreign"])
        assert other.sha256_digest == rows[0].sha256_digest
        assert other.id != rows[0].id


def test_archive_permission_is_separate_from_temporary_documents(archive_case):
    env = archive_case.env
    business_grant(env, "documents.upload", "documents.read", "documents.ask")
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s:
        assert s.get(Permission, "archive.read") is not None
        assert visible_ids(s, ArchiveDocument) == set()
        assert visible_ids(s, ArchiveVersion) == set()


def test_archive_company_read_isolates_both_documents_and_versions(archive_case):
    case, env = archive_case, archive_case.env
    business_grant(env, "archive.read")
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s:
        assert visible_ids(s, ArchiveDocument) == {
            case.documents[name] for name in ("company", "ivrea", "turin")
        }
        assert visible_ids(s, ArchiveVersion) == {
            case.versions[name] for name in ("company", "ivrea", "turin", "second")
        }
        assert s.get(ArchiveDocument, case.documents["foreign"]) is None
        assert s.get(ArchiveVersion, case.versions["foreign"]) is None
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.b) as s:
        assert visible_ids(s, ArchiveDocument) == set()
        assert visible_ids(s, ArchiveVersion) == set()
    business_grant(env, "archive.read", role=env.ids.reviewer)
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.b) as s:
        assert visible_ids(s, ArchiveDocument) == {case.documents["foreign"]}
        assert visible_ids(s, ArchiveVersion) == {case.versions["foreign"]}


def test_archive_site_read_does_not_combine_roles_or_include_company_records(
    archive_case,
):
    case, env = archive_case, archive_case.env
    business_grant(env, "archive.read", role=env.ids.mover)
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s:
        assert visible_ids(s, ArchiveDocument) == {case.documents["ivrea"]}
        assert visible_ids(s, ArchiveVersion) == {case.versions["ivrea"]}
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(Site).where(Site.id == env.ids.ivrea).values(active=False)
        )
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s:
        assert visible_ids(s, ArchiveDocument) == set()
        assert visible_ids(s, ArchiveVersion) == set()
    # Company-wide readers can still consult the history of a closed site.
    business_grant(env, "archive.read")
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s:
        assert case.documents["ivrea"] in visible_ids(s, ArchiveDocument)
        assert case.versions["ivrea"] in visible_ids(s, ArchiveVersion)


def test_archive_role_grant_to_another_user_does_not_leak(archive_case):
    case, env = archive_case, archive_case.env
    business_grant(env, "archive.read", role=env.ids.unrelated)
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s:
        assert visible_ids(s, ArchiveDocument) == set()
    with tenant_session(env.runtime, user_id=env.ids.luca, company_id=env.ids.a) as s:
        assert case.documents["company"] in visible_ids(s, ArchiveDocument)
        assert case.versions["company"] in visible_ids(s, ArchiveVersion)


def test_archive_revokes_visibility_and_clears_pooled_context(archive_case):
    case, env = archive_case, archive_case.env
    business_grant(env, "archive.read")
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s:
        assert case.documents["company"] in visible_ids(s, ArchiveDocument)
    with Session(env.runtime) as s:
        assert visible_ids(s, ArchiveDocument) == set()
        assert visible_ids(s, ArchiveVersion) == set()
    with env.owner.begin() as conn:
        conn.execute(
            sa.delete(RolePermission).where(
                RolePermission.role_id == env.ids.reader,
                RolePermission.permission_code == "archive.read",
            )
        )
    with tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s:
        assert visible_ids(s, ArchiveDocument) == set()
        assert visible_ids(s, ArchiveVersion) == set()


@pytest.mark.parametrize("inactive", ["membership", "user", "company"])
def test_archive_rls_hides_inactive_context_even_without_helper(archive_case, inactive):
    env = archive_case.env
    business_grant(env, "archive.read")
    with env.owner.begin() as conn:
        if inactive == "membership":
            conn.execute(
                sa.update(Membership)
                .where(
                    Membership.company_id == env.ids.a,
                    Membership.user_id == env.ids.marta,
                )
                .values(status="suspended")
            )
        elif inactive == "user":
            conn.execute(
                sa.update(User).where(User.id == env.ids.marta).values(active=False)
            )
        else:
            conn.execute(
                sa.update(Company).where(Company.id == env.ids.a).values(active=False)
            )
    with Session(env.runtime) as s:
        s.execute(
            sa.text("""
                SELECT set_config('eporedia.user_id', :user, true),
                       set_config('eporedia.company_id', :company, true)
            """),
            {"user": str(env.ids.marta), "company": str(env.ids.a)},
        )
        assert visible_ids(s, ArchiveDocument) == set()
        assert visible_ids(s, ArchiveVersion) == set()


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", "   "),
        ("category", "BAD CATEGORY"),
        ("site_id", "foreign_site"),
        ("created_by", "unknown_user"),
    ],
)
def test_archive_document_constraints(archive_case, field, value):
    env = archive_case.env
    values = {
        "company_id": env.ids.a,
        "created_by": env.ids.marta,
        "title": "Synthetic document",
        "category": "contract",
    }
    if value == "foreign_site":
        value = env.ids.pola
    elif value == "unknown_user":
        value = uuid4()
    values[field] = value
    with pytest.raises(IntegrityError), env.owner.begin() as conn:
        conn.execute(sa.insert(ArchiveDocument).values(**values))


@pytest.mark.parametrize(
    "field,value",
    [
        ("version_number", 0),
        ("version_number", 1),
        ("byte_size", 0),
        ("sha256_digest", b"invalid"),
        ("original_filename", "../private.pdf"),
        ("original_filename", r"folder\private.pdf"),
        ("original_filename", ".."),
        ("original_filename", "line\nbreak.pdf"),
        ("content_type", "not a MIME type"),
        ("storage_state", "unknown"),
        ("document_id", "foreign_document"),
        ("created_by", "unknown_user"),
    ],
)
def test_archive_version_constraints(archive_case, field, value):
    case, env = archive_case, archive_case.env
    values = {
        "company_id": env.ids.a,
        "document_id": case.documents["company"],
        "created_by": env.ids.marta,
        "version_number": 3,
        "original_filename": "synthetic.pdf",
        "content_type": "application/pdf",
        "sha256_digest": sha256(b"example").digest(),
        "byte_size": 100,
    }
    if value == "foreign_document":
        value = case.documents["foreign"]
    elif value == "unknown_user":
        value = uuid4()
    values[field] = value
    with pytest.raises(IntegrityError), env.owner.begin() as conn:
        conn.execute(sa.insert(ArchiveVersion).values(**values))


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO archive_documents (title) VALUES ('Forbidden')",
        "INSERT INTO archive_versions (version_number) VALUES (9)",
        "UPDATE archive_documents SET title='Forbidden'",
        "UPDATE archive_versions SET storage_state='ready'",
        "DELETE FROM archive_documents",
        "DELETE FROM archive_versions",
        "TRUNCATE archive_documents CASCADE",
    ],
)
def test_archive_runtime_is_read_only(archive_case, sql):
    env = archive_case.env
    business_grant(env, "archive.read")
    with (
        pytest.raises(DBAPIError) as exc,
        tenant_session(env.runtime, user_id=env.ids.marta, company_id=env.ids.a) as s,
    ):
        s.execute(sa.text(sql))
    assert exc.value.orig.sqlstate == "42501"


def test_archive_downgrade_refuses_to_drop_historical_records(archive_case):
    env = archive_case.env
    with (
        pytest.raises(DBAPIError, match="Archive is not empty"),
        env.owner.begin() as conn,
    ):
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0008")
    with Session(env.owner) as s:
        assert s.get(ArchiveDocument, archive_case.documents["company"]) is not None


@pytest.fixture
def upload_lab(isolated_runtime, tmp_path):
    env = isolated_runtime
    root = tmp_path / "objects"
    root.mkdir(mode=0o700)
    key_id = uuid4()
    store = LocalArchiveStore(
        root, keys={key_id: AESGCM.generate_key(bit_length=256)}, active_key=key_id
    )
    return SimpleNamespace(
        env=env,
        root=root,
        store=store,
        token=login_as_marta(env),
        request_id=uuid4(),
        metadata=UploadMetadata(
            "Synthetic invoice",
            "invoice",
            "invoice.pdf",
            "application/pdf",
            document_date=date(2020, 3, 10),
        ),
        content=b"%PDF-1.7\nSynthetic bytes only; not a real invoice.",
    )


def upload_access(lab, *, role=None):
    business_grant(lab.env, "archive.read", "archive.upload", role=role)
    lab.context = choose(lab.env, lab.token)


def run_upload(lab, **overrides):
    args = {
        "token": lab.token,
        "context": lab.context,
        "request_id": lab.request_id,
        "metadata": lab.metadata,
        "content": lab.content,
        "store": lab.store,
        "engine": lab.env.runtime,
    }
    args.update(overrides)
    return store_new_document(**args)


def upload_rows(lab):
    with Session(lab.env.owner) as s:
        return (
            s.scalars(sa.select(ArchiveDocument)).all(),
            s.scalars(sa.select(ArchiveVersion)).all(),
        )


class ObservedStore:
    """Track real I/O and allow controlled synthetic interruptions."""

    def __init__(self, lab, *, after_put=None):
        self.lab = lab
        self.after_put = after_put
        self.puts = 0
        self.reads = 0

    def put(self, ref, content):
        assert self.lab.env.runtime.pool.checkedout() == 0
        self.puts += 1
        result = self.lab.store.put(ref, content)
        if self.after_put:
            self.after_put()
        return result

    def read(self, ref, info):
        assert self.lab.env.runtime.pool.checkedout() == 0
        self.reads += 1
        return self.lab.store.read(ref, info)


def test_archive_upload_persists_verified_bytes_and_catalog(upload_lab):
    lab = upload_lab
    upload_access(lab)
    observed = ObservedStore(lab)
    receipt = run_upload(lab, store=observed)
    documents, versions = upload_rows(lab)
    assert len(documents) == len(versions) == 1
    doc, version = documents[0], versions[0]
    assert (doc.id, version.id) == (receipt.document_id, receipt.version_id)
    assert doc.company_id == version.company_id == receipt.company_id == lab.env.ids.a
    assert doc.created_by == version.created_by == lab.env.ids.marta
    assert doc.document_date == lab.metadata.document_date
    assert doc.title == lab.metadata.title
    assert version.version_number == 1
    assert version.upload_request_id == lab.request_id
    assert version.storage_state == "ready"
    assert version.byte_size == len(lab.content)
    assert version.sha256_digest == sha256(lab.content).digest()
    assert observed.puts == observed.reads == 1
    ref = ArchiveObject(receipt.company_id, receipt.version_id)
    assert lab.store.read(ref, receipt.content) == lab.content
    assert (
        lab.content
        not in (
            lab.root / ref.company_id.hex / (ref.version_id.hex + ".enc")
        ).read_bytes()
    )


def test_archive_ready_retry_reuses_same_ids_without_writing(upload_lab):
    lab = upload_lab
    upload_access(lab)
    first = run_upload(lab)
    observed = ObservedStore(lab)
    second = run_upload(lab, store=observed)
    assert first == second
    assert observed.puts == 0 and observed.reads == 1
    assert all(len(rows) == 1 for rows in upload_rows(lab))


@pytest.mark.parametrize("change", ["bytes", "metadata", "site"])
def test_archive_request_id_cannot_be_reused_with_changed_input(upload_lab, change):
    lab = upload_lab
    upload_access(lab)
    receipt = run_upload(lab)
    observed = ObservedStore(lab)
    args = {}
    if change == "bytes":
        args["content"] = b"different synthetic bytes"
    elif change == "metadata":
        args["metadata"] = replace(lab.metadata, title="Changed")
    else:
        args["metadata"] = replace(lab.metadata, site_id=lab.env.ids.ivrea)
    with pytest.raises(PermissionError):
        run_upload(lab, store=observed, **args)
    assert observed.puts == observed.reads == 0
    assert all(len(rows) == 1 for rows in upload_rows(lab))
    assert upload_rows(lab)[1][0].id == receipt.version_id


def test_archive_request_id_is_not_reused_when_company_changes(upload_lab):
    lab = upload_lab
    business_grant(lab.env, "archive.read", "archive.upload", role=lab.env.ids.reviewer)
    upload_access(lab)
    first = run_upload(lab)
    other_context = choose(lab.env, lab.token, lab.env.ids.b)
    observed = ObservedStore(lab)
    for context in (lab.context, other_context):
        with pytest.raises(PermissionError):
            run_upload(lab, context=context, store=observed)
    assert observed.puts == observed.reads == 0
    assert all(len(rows) == 1 for rows in upload_rows(lab))
    assert first.company_id == lab.env.ids.a


def test_archive_same_request_key_is_independent_for_different_users(upload_lab):
    lab = upload_lab
    business_grant(
        lab.env, "archive.read", "archive.upload", role=lab.env.ids.unrelated
    )
    upload_access(lab)
    first = run_upload(lab)
    luca = issue_session(
        lab.env.runtime, VerifiedIdentity("https://demo.invalid", "Luca", None)
    )
    assert luca is not None
    other = run_upload(lab, token=luca.token, context=choose(lab.env, luca.token))
    assert first.version_id != other.version_id
    assert all(len(rows) == 2 for rows in upload_rows(lab))


@pytest.mark.parametrize(
    "grants",
    [[], ["archive.read"], ["archive.upload"], ["documents.upload", "documents.read"]],
)
def test_archive_upload_requires_both_explicit_archive_permissions(upload_lab, grants):
    lab = upload_lab
    if grants:
        business_grant(lab.env, *grants)
    lab.context = choose(lab.env, lab.token)
    observed = ObservedStore(lab)
    with pytest.raises(PermissionError):
        run_upload(lab, store=observed)
    assert observed.puts == observed.reads == 0
    assert upload_rows(lab) == ([], [])
    assert list(lab.root.iterdir()) == []


@pytest.mark.parametrize("case", ["missing", "stale", "revoked", "no_selection"])
def test_archive_upload_rejects_bad_session_or_context(upload_lab, case):
    lab = upload_lab
    if case == "no_selection":
        business_grant(lab.env, "archive.read", "archive.upload")
        lab.context = UUID(company_options(lab.env.runtime, lab.token)[0]["context"])
    else:
        upload_access(lab)
    if case == "missing":
        lab.token = "invalid"
    elif case == "stale":
        lab.context = uuid4()
    elif case == "revoked":
        assert revoke_session(lab.env.runtime, lab.token)
    observed = ObservedStore(lab)
    with pytest.raises((InvalidSession, PermissionError)):
        run_upload(lab, store=observed)
    assert observed.puts == observed.reads == 0
    assert upload_rows(lab) == ([], [])


def test_archive_site_upload_cannot_expand_site_grant_or_use_foreign_site(upload_lab):
    lab = upload_lab
    business_grant(lab.env, "archive.read")
    business_grant(lab.env, "archive.upload", role=lab.env.ids.mover)
    lab.context = choose(lab.env, lab.token)
    for site_id in (None, lab.env.ids.turin, lab.env.ids.pola):
        with pytest.raises(PermissionError):
            run_upload(lab, metadata=replace(lab.metadata, site_id=site_id))
    receipt = run_upload(lab, metadata=replace(lab.metadata, site_id=lab.env.ids.ivrea))
    assert receipt.company_id == lab.env.ids.a
    assert upload_rows(lab)[0][0].site_id == lab.env.ids.ivrea


def test_archive_does_not_upload_to_inactive_site_even_with_company_grant(upload_lab):
    lab = upload_lab
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.update(Site).where(Site.id == lab.env.ids.ivrea).values(active=False)
        )
    upload_access(lab)
    with pytest.raises(PermissionError):
        run_upload(lab, metadata=replace(lab.metadata, site_id=lab.env.ids.ivrea))
    assert upload_rows(lab) == ([], [])


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", "   "),
        ("title", "hello\nworld"),
        ("category", "BAD CATEGORY"),
        ("original_filename", "../secret.pdf"),
        ("original_filename", r"folder\secret.pdf"),
        ("content_type", "application/x-executable"),
        ("site_id", "not-a-uuid"),
        ("document_date", "2020-01-01"),
    ],
)
def test_archive_upload_metadata_validation(upload_lab, field, value):
    with pytest.raises(ValueError):
        replace(upload_lab.metadata, **{field: value})


def test_archive_storage_failure_leaves_pending_and_retry_finishes(upload_lab):
    lab = upload_lab
    upload_access(lab)

    class Unavailable:
        def put(self, *_):
            raise ArchiveStorageError("Synthetic write failure.")

        def read(self, *_):
            pytest.fail("Read after failed write")

    with pytest.raises(ArchiveStorageError):
        run_upload(lab, store=Unavailable())
    documents, versions = upload_rows(lab)
    assert len(documents) == len(versions) == 1
    assert versions[0].storage_state == "pending"
    receipt = run_upload(lab)
    assert receipt.version_id == versions[0].id
    assert upload_rows(lab)[1][0].storage_state == "ready"


def test_archive_uncertain_publication_retries_same_encrypted_object(upload_lab):
    lab = upload_lab
    upload_access(lab)

    def interrupt():
        raise ArchiveStorageError("Synthetic interruption after publication.")

    with pytest.raises(ArchiveStorageError):
        run_upload(lab, store=ObservedStore(lab, after_put=interrupt))
    version = upload_rows(lab)[1][0]
    ref = ArchiveObject(version.company_id, version.id)
    path = lab.root / ref.company_id.hex / (ref.version_id.hex + ".enc")
    before = path.read_bytes()
    assert version.storage_state == "pending"
    receipt = run_upload(lab)
    assert receipt.version_id == version.id
    assert path.read_bytes() == before
    assert upload_rows(lab)[1][0].storage_state == "ready"


@pytest.mark.parametrize(
    "change", ["logout", "switch", "grant", "membership", "company", "user"]
)
def test_archive_rechecks_live_access_after_storage_before_ready(upload_lab, change):
    lab, env = upload_lab, upload_lab.env
    upload_access(lab)

    def invalidate():
        if change == "logout":
            assert revoke_session(env.runtime, lab.token)
        elif change == "switch":
            choose(env, lab.token, env.ids.b)
        else:
            with env.owner.begin() as conn:
                if change == "grant":
                    conn.execute(
                        sa.delete(RolePermission).where(
                            RolePermission.role_id == env.ids.reader,
                            RolePermission.permission_code == "archive.upload",
                        )
                    )
                elif change == "membership":
                    conn.execute(
                        sa.update(Membership)
                        .where(
                            Membership.company_id == env.ids.a,
                            Membership.user_id == env.ids.marta,
                        )
                        .values(status="suspended")
                    )
                elif change == "company":
                    conn.execute(
                        sa.update(Company)
                        .where(Company.id == env.ids.a)
                        .values(active=False)
                    )
                else:
                    conn.execute(
                        sa.update(User)
                        .where(User.id == env.ids.marta)
                        .values(active=False)
                    )

    with pytest.raises((PermissionError, InvalidSession)):
        run_upload(lab, store=ObservedStore(lab, after_put=invalidate))
    version = upload_rows(lab)[1][0]
    assert version.storage_state == "pending"
    if change == "switch":
        lab.context = choose(env, lab.token, env.ids.a)
        receipt = run_upload(lab)
        assert receipt.version_id == version.id
        assert upload_rows(lab)[1][0].storage_state == "ready"


def test_archive_failed_verification_never_marks_ready(upload_lab):
    lab = upload_lab
    upload_access(lab)

    class BadRead(ObservedStore):
        def read(self, ref, info):
            data = super().read(ref, info)
            return b"x" * len(data)

    with pytest.raises(ArchiveIntegrityError):
        run_upload(lab, store=BadRead(lab))
    assert upload_rows(lab)[1][0].storage_state == "pending"


def test_archive_ready_retry_does_not_repair_a_missing_historical_object(upload_lab):
    lab = upload_lab
    upload_access(lab)
    receipt = run_upload(lab)
    path = lab.root / receipt.company_id.hex / (receipt.version_id.hex + ".enc")
    path.unlink()
    observed = ObservedStore(lab)
    with pytest.raises(ArchiveNotFound):
        run_upload(lab, store=observed)
    assert observed.puts == 0 and observed.reads == 1
    assert not path.exists()
    assert upload_rows(lab)[1][0].storage_state == "ready"


def test_archive_concurrent_retries_in_separate_sessions_create_one_object(upload_lab):
    lab, env = upload_lab, upload_lab.env
    upload_access(lab)
    other_token = login_as_marta(env)
    other_context = choose(env, other_token)
    other_engine = sa.create_engine(
        env.runtime.url,
        hide_parameters=True,
        connect_args={"options": "-c search_path=" + current_business_schema(env)},
    )
    barrier = Barrier(2)

    def submit(**kwargs):
        barrier.wait(timeout=10)
        return run_upload(lab, **kwargs)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(submit)
            second = pool.submit(
                submit, token=other_token, context=other_context, engine=other_engine
            )
            receipts = [first.result(timeout=20), second.result(timeout=20)]
        assert receipts[0] == receipts[1]
        assert all(len(rows) == 1 for rows in upload_rows(lab))
        directory = lab.root / receipts[0].company_id.hex
        assert len(list(directory.iterdir())) == 1
    finally:
        other_engine.dispose()


def test_archive_sql_functions_are_narrow_and_private_helper_not_granted(upload_lab):
    env = upload_lab.env
    with Session(env.runtime) as s:
        assert not s.scalar(
            sa.text(
                "SELECT has_function_privilege('archive_upload_context(bytea,uuid,uuid)', 'EXECUTE')"
            )
        )
        for signature in ARCHIVE_FUNCTIONS:
            assert s.scalar(
                sa.text("SELECT has_function_privilege(:signature, 'EXECUTE')"),
                {"signature": signature},
            )
            row = s.execute(
                sa.text("""
                SELECT p.prosecdef, p.proconfig,
                    EXISTS (SELECT 1 FROM aclexplode(p.proacl) acl
                            WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE')
                FROM pg_proc p WHERE p.oid = CAST(:signature AS regprocedure)
            """),
                {"signature": signature},
            ).one()
            assert row[0] and "search_path=pg_catalog, pg_temp" in row[1] and not row[2]
    with Session(env.runtime) as s, s.begin():
        assert not s.scalar(
            sa.text("""
            SELECT archive_confirm_upload(:token, :context, :request, NULL, :version, :size, :digest)
        """),
            {
                "token": secret_digest(upload_lab.token),
                "context": uuid4(),
                "request": uuid4(),
                "version": uuid4(),
                "size": 1,
                "digest": b"x" * 32,
            },
        )


def test_archive_upload_downgrade_refuses_to_lose_request_history(archive_case):
    # Simulate a reservation from before activity logging was introduced.
    env = archive_case.env
    version = archive_case.versions["company"]
    request = uuid4()
    with env.owner.begin() as conn:
        conn.execute(
            sa.update(ArchiveVersion)
            .where(ArchiveVersion.id == version)
            .values(upload_request_id=request)
        )
    with (
        pytest.raises(DBAPIError, match="Archive upload history exists"),
        env.owner.begin() as conn,
    ):
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0009")
    with Session(env.owner) as s:
        assert s.get(ArchiveVersion, version).upload_request_id == request


def test_audit_history_blocks_downgrade_after_upload(upload_lab):
    lab = upload_lab
    upload_access(lab)
    receipt = run_upload(lab)
    with (
        pytest.raises(DBAPIError, match="Authentication history exists"),
        lab.env.owner.begin() as conn,
    ):
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0009")
    assert upload_rows(lab)[1][0].id == receipt.version_id


def test_archive_sql_reservation_denies_stale_scope_and_invalid_media(upload_lab):
    lab = upload_lab
    upload_access(lab)
    params = {
        "token": secret_digest(lab.token),
        "context": lab.context,
        "request": lab.request_id,
        "site": None,
        "size": len(lab.content),
        "digest": sha256(lab.content).digest(),
        "media": "application/pdf",
    }
    query = sa.text("""
        SELECT * FROM archive_reserve_upload(
            :token, :context, :request, :site, 'Synthetic', 'invoice',
            NULL, 'invoice.pdf', :media, :size, :digest
        )
    """)
    for override in (
        {"context": uuid4()},
        {"site": lab.env.ids.pola},
        {"size": 10485761},
        {"media": "application/x-executable"},
    ):
        with Session(lab.env.runtime) as s, s.begin():
            assert s.execute(query, {**params, **override}).one_or_none() is None
    assert upload_rows(lab) == ([], [])


def test_archive_sql_confirmation_requires_exact_reservation(upload_lab):
    lab = upload_lab
    upload_access(lab)

    def interrupt():
        raise ArchiveStorageError("Synthetic interruption.")

    with pytest.raises(ArchiveStorageError):
        run_upload(lab, store=ObservedStore(lab, after_put=interrupt))
    version = upload_rows(lab)[1][0]
    params = {
        "token": secret_digest(lab.token),
        "context": lab.context,
        "request": lab.request_id,
        "site": None,
        "version": version.id,
        "size": version.byte_size,
        "digest": version.sha256_digest,
    }
    query = sa.text("""
        SELECT archive_confirm_upload(
            :token, :context, :request, :site, :version, :size, :digest
        )
    """)
    for override in (
        {"request": uuid4()},
        {"site": lab.env.ids.ivrea},
        {"version": uuid4()},
        {"size": 1},
        {"digest": b"x" * 32},
    ):
        with Session(lab.env.runtime) as s, s.begin():
            assert s.scalar(query, {**params, **override}) is False
    assert upload_rows(lab)[1][0].storage_state == "pending"
    assert run_upload(lab).version_id == version.id


def test_archive_write_metadata_disagreement_is_not_confirmed(upload_lab):
    lab = upload_lab
    upload_access(lab)

    class BadReceipt(ObservedStore):
        def put(self, ref, content):
            real = super().put(ref, content)
            return ContentInfo(real.byte_size, b"x" * 32)

    store = BadReceipt(lab)
    with pytest.raises(ArchiveIntegrityError):
        run_upload(lab, store=store)
    assert store.reads == 0
    assert upload_rows(lab)[1][0].storage_state == "pending"
    run_upload(lab)
    assert upload_rows(lab)[1][0].storage_state == "ready"


def archive_payload(media="application/pdf"):
    stream = BytesIO()
    if media == "application/pdf":
        writer = PdfWriter()
        writer.add_blank_page(100, 100)
        writer.write(stream)
        filename = "synthetic.pdf"
    else:
        fmt = "PNG" if media == "image/png" else "JPEG"
        Image.new("RGB", (16, 16)).save(stream, fmt)
        filename = "synthetic." + fmt.lower()
    return {
        "title": "Synthetic document",
        "category": "invoice",
        "original_filename": filename,
        "document_date": "2020-03-10",
        "content_type": media,
        "content": b64encode(stream.getvalue()).decode("ascii"),
    }


@pytest.fixture
def archive_http_lab(upload_lab):
    lab = upload_lab
    origin = "https://app.demo.invalid"
    api = FastAPI()

    @api.post("/archive/upload")
    def unguarded():
        pytest.fail("Archive must not dispatch to the prototype.")

    with TestClient(
        protect_business_api(api, lab.env.runtime, origin, archive_store=lab.store),
        base_url=origin,
    ) as client:
        client.headers.update(
            {
                "Origin": origin,
                "Cookie": f"{SESSION_COOKIE}={lab.token}",
                "X-Eporedia-Request": str(lab.request_id),
            }
        )
        lab.client = client
        yield lab


def post_archive(lab, *, body=None, headers=None, **options):
    return lab.client.post(
        "/archive/upload",
        headers={"X-Eporedia-Context": str(lab.context), **(headers or {})},
        json=archive_payload() if body is None else body,
        **options,
    )


@pytest.mark.parametrize("media", ["application/pdf", "image/png", "image/jpeg"])
def test_archive_http_valid_formats_and_exact_retry(archive_http_lab, media):
    lab = archive_http_lab
    upload_access(lab)
    payload = archive_payload(media)
    response = post_archive(lab, body=payload)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-eporedia-protected"] == "1"
    result = response.json()
    assert set(result) == {
        "document_id",
        "version_id",
        "company_id",
        "request_id",
        "state",
        "byte_size",
    }
    assert result["state"] == "ready" and result["company_id"] == str(lab.env.ids.a)
    documents, versions = upload_rows(lab)
    assert len(documents) == len(versions) == 1
    assert str(versions[0].id) == result["version_id"]
    assert versions[0].storage_state == "ready"
    assert post_archive(lab, body=payload).json() == result
    assert post_archive(lab, body={**payload, "title": "Changed"}).status_code == 403
    assert len(upload_rows(lab)[0]) == 1


@pytest.mark.parametrize(
    "case,status",
    [
        ("anonymous", 401),
        ("origin", 403),
        ("stale", 403),
        ("foreign_site", 403),
        ("company_override", 403),
        ("revoked", 401),
        ("no_grants", 403),
        ("bad_request_id", 400),
    ],
)
def test_archive_http_denies_before_body(archive_http_lab, monkeypatch, case, status):
    lab = archive_http_lab
    if case == "no_grants":
        lab.context = choose(lab.env, lab.token)
    else:
        upload_access(lab)
    headers = {}
    if case == "anonymous":
        del lab.client.headers["cookie"]
    elif case == "origin":
        headers["Origin"] = "https://other.demo.invalid"
    elif case == "stale":
        lab.context = uuid4()
    elif case == "foreign_site":
        headers["X-Eporedia-Site"] = str(lab.env.ids.pola)
    elif case == "company_override":
        headers["X-Eporedia-Company"] = str(lab.env.ids.b)
    elif case == "revoked":
        assert revoke_session(lab.env.runtime, lab.token)
    elif case == "bad_request_id":
        headers["X-Eporedia-Request"] = "invalid"

    async def forbidden(_request):
        pytest.fail("An unauthorized request read the upload body.")

    monkeypatch.setattr(archive_http, "read_envelope", forbidden)
    assert post_archive(lab, headers=headers).status_code == status
    assert upload_rows(lab) == ([], [])
    assert list(lab.root.iterdir()) == []


def test_archive_http_scope_matches_site(archive_http_lab):
    lab = archive_http_lab
    business_grant(lab.env, "archive.read")
    business_grant(lab.env, "archive.upload", role=lab.env.ids.mover)
    lab.context = choose(lab.env, lab.token)
    assert post_archive(lab).status_code == 403
    assert (
        post_archive(
            lab, headers={"X-Eporedia-Site": str(lab.env.ids.turin)}
        ).status_code
        == 403
    )
    assert (
        post_archive(
            lab, headers={"X-Eporedia-Site": str(lab.env.ids.ivrea)}
        ).status_code
        == 200
    )
    assert upload_rows(lab)[0][0].site_id == lab.env.ids.ivrea


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"content": "not-base64"}, 400),
        ({"content": ""}, 400),
        ({"original_filename": "../synthetic.pdf"}, 400),
        ({"content_type": "text/plain"}, 415),
        ({"original_filename": "synthetic.jpg"}, 415),
        ({"document_date": "2020-99-99"}, 400),
        ({"document_date": [2020, 3, 10]}, 400),
        ({"document_date": {"year": 2020}}, 400),
        ({"company_id": "forged"}, 400),
        ({"site_id": "forged"}, 400),
        ({"content": b64encode(b"%PDF-1.7\nFake\n%%EOF").decode()}, 422),
        (
            {
                "content_type": "image/png",
                "original_filename": "fake.png",
                "content": b64encode(b"\x89PNG\r\n\x1a\ninvalid").decode(),
            },
            422,
        ),
    ],
)
def test_archive_http_refuses_malformed_input(archive_http_lab, changes, status):
    lab = archive_http_lab
    upload_access(lab)
    response = post_archive(lab, body={**archive_payload(), **changes})
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert upload_rows(lab) == ([], [])


def test_archive_http_enforces_wire_limit_even_without_length(
    archive_http_lab, monkeypatch
):
    lab = archive_http_lab
    upload_access(lab)
    monkeypatch.setattr(archive_http, "MAX_ENVELOPE_BYTES", 16)
    headers = {
        "X-Eporedia-Context": str(lab.context),
        "Content-Type": "application/json",
    }
    assert (
        lab.client.post(
            "/archive/upload", headers={**headers, "Content-Length": "17"}, content=b""
        ).status_code
        == 413
    )
    assert (
        lab.client.post(
            "/archive/upload", headers=headers, content=iter([b"a" * 10, b"b" * 10])
        ).status_code
        == 413
    )
    assert upload_rows(lab) == ([], [])


def test_archive_http_refuses_duplicate_json_and_encoding(archive_http_lab):
    lab = archive_http_lab
    upload_access(lab)
    headers = {
        "X-Eporedia-Context": str(lab.context),
        "Content-Type": "application/json",
    }
    assert (
        lab.client.post(
            "/archive/upload", headers=headers, content=b'{"title":"one","title":"two"}'
        ).status_code
        == 400
    )
    assert (
        lab.client.post(
            "/archive/upload",
            headers={**headers, "Content-Encoding": "gzip"},
            content=b"",
        ).status_code
        == 415
    )
    assert upload_rows(lab) == ([], [])


def test_archive_http_is_disabled_without_store(upload_lab):
    lab = upload_lab
    with TestClient(
        protect_business_api(FastAPI(), lab.env.runtime, "https://app.demo.invalid"),
        base_url="https://app.demo.invalid",
    ) as client:
        assert client.post("/archive/upload", json={}).status_code == 404
    assert upload_rows(lab) == ([], [])


def test_archive_http_rechecks_revoked_access_after_format_check(
    archive_http_lab, monkeypatch
):
    lab = archive_http_lab
    upload_access(lab)
    original = archive_http.inspect_content

    def inspect_then_revoke(media, content):
        original(media, content)
        assert revoke_session(lab.env.runtime, lab.token)

    monkeypatch.setattr(archive_http, "inspect_content", inspect_then_revoke)
    assert post_archive(lab).status_code == 401
    assert upload_rows(lab) == ([], [])
    assert list(lab.root.iterdir()) == []


@pytest.mark.parametrize(
    "case,status",
    [
        ("granted", 204),
        ("no_grants", 403),
        ("foreign_site", 403),
        ("revoked", 401),
        ("stale", 403),
    ],
)
def test_archive_check_is_bodyless_and_authorizes_original_scope(
    archive_http_lab, monkeypatch, case, status
):
    lab = archive_http_lab
    if case == "no_grants":
        lab.context = choose(lab.env, lab.token)
    else:
        upload_access(lab)
    headers = {"X-Eporedia-Context": str(lab.context)}
    if case == "foreign_site":
        headers["X-Eporedia-Site"] = str(lab.env.ids.pola)
    elif case == "stale":
        headers["X-Eporedia-Context"] = str(uuid4())
    elif case == "revoked":
        assert revoke_session(lab.env.runtime, lab.token)

    async def forbidden(_request):
        pytest.fail("Archive check must not consume a document.")

    monkeypatch.setattr(archive_http, "read_envelope", forbidden)
    response = lab.client.post("/archive/check", headers=headers)
    assert response.status_code == status
    assert response.headers["x-eporedia-protected"] == "1"
    assert response.headers["cache-control"] == "no-store"
    if status == 204:
        assert not response.content
    assert upload_rows(lab) == ([], [])
    assert list(lab.root.iterdir()) == []


def test_archive_check_is_unavailable_without_store(upload_lab):
    lab = upload_lab
    origin = "https://app.demo.invalid"
    with TestClient(
        protect_business_api(FastAPI(), lab.env.runtime, origin), base_url=origin
    ) as client:
        assert client.post("/archive/check").status_code == 404
    assert upload_rows(lab) == ([], [])


@pytest.fixture
def catalog_http_lab(archive_case):
    lab = archive_case
    env = lab.env
    with Session(env.owner) as s, s.begin():
        for name in ("company", "second", "ivrea", "foreign"):
            s.get(ArchiveVersion, lab.versions[name]).storage_state = "ready"
        s.get(ArchiveDocument, lab.documents["ivrea"]).document_date = None
        s.add(
            ArchiveVersion(
                company_id=env.ids.a,
                document_id=lab.documents["company"],
                created_by=env.ids.marta,
                version_number=3,
                original_filename="failed.pdf",
                content_type="application/pdf",
                byte_size=100,
                sha256_digest=sha256(b"synthetic failed").digest(),
                storage_state="failed",
            )
        )

    class CatalogOnlyStore:
        def put(self, *_args):
            pytest.fail("Catalog must not write an encrypted object.")

        def read(self, *_args):
            pytest.fail("Catalog must not read an encrypted object.")

    origin = "https://app.demo.invalid"
    lab.token = login_as_marta(env)
    with TestClient(
        protect_business_api(
            FastAPI(), env.runtime, origin, archive_store=CatalogOnlyStore()
        ),
        base_url=origin,
    ) as client:
        client.headers.update(
            {"Origin": origin, "Cookie": f"{SESSION_COOKIE}={lab.token}"}
        )
        lab.client = client
        yield lab


def catalog_access(lab, *, role=None):
    business_grant(lab.env, "archive.read", role=role)
    lab.context = choose(lab.env, lab.token)


def post_catalog(lab, body=None, headers=None):
    return lab.client.post(
        "/archive/list",
        headers={"X-Eporedia-Context": str(lab.context), **(headers or {})},
        json={} if body is None else body,
    )


def test_catalog_read_only_returns_latest_ready_metadata(catalog_http_lab):
    lab = catalog_http_lab
    catalog_access(lab)
    check_headers = {"X-Eporedia-Context": str(lab.context)}
    check = lab.client.post("/archive/read-check", headers=check_headers)
    assert check.status_code == 204
    assert check.headers["x-eporedia-protected"] == "1"
    assert lab.client.post("/archive/check", headers=check_headers).status_code == 403
    response = post_catalog(lab)
    assert (
        response.status_code == 200 and response.headers["cache-control"] == "no-store"
    )
    data = response.json()
    assert set(data) == {"company_id", "documents", "next_cursor"}
    assert data["company_id"] == str(lab.env.ids.a) and data["next_cursor"] is None
    assert [row["document_id"] for row in data["documents"]] == [
        str(lab.documents["company"]),
        str(lab.documents["ivrea"]),
    ]
    first = data["documents"][0]
    assert set(first) == {
        "document_id",
        "title",
        "category",
        "document_date",
        "site_id",
        "version_id",
        "version_number",
        "original_filename",
        "content_type",
        "byte_size",
    }
    assert first["version_id"] == str(lab.versions["second"])
    assert first["version_number"] == 2 and first["original_filename"] == "revised.pdf"


def test_catalog_site_scope_requires_explicit_same_company_site(catalog_http_lab):
    lab = catalog_http_lab
    catalog_access(lab, role=lab.env.ids.mover)
    assert post_catalog(lab).status_code == 403
    assert (
        post_catalog(
            lab, headers={"X-Eporedia-Site": str(lab.env.ids.turin)}
        ).status_code
        == 403
    )
    assert (
        post_catalog(
            lab, headers={"X-Eporedia-Site": str(lab.env.ids.pola)}
        ).status_code
        == 403
    )
    result = post_catalog(lab, headers={"X-Eporedia-Site": str(lab.env.ids.ivrea)})
    assert result.status_code == 200
    assert [row["document_id"] for row in result.json()["documents"]] == [
        str(lab.documents["ivrea"])
    ]


def test_catalog_company_grant_can_filter_a_site(catalog_http_lab):
    lab = catalog_http_lab
    catalog_access(lab)
    result = post_catalog(lab, headers={"X-Eporedia-Site": str(lab.env.ids.ivrea)})
    assert result.status_code == 200
    assert len(result.json()["documents"]) == 1
    assert result.json()["documents"][0]["site_id"] == str(lab.env.ids.ivrea)


def test_catalog_switch_does_not_expose_other_company(catalog_http_lab):
    lab = catalog_http_lab
    business_grant(lab.env, "archive.read", role=lab.env.ids.reviewer)
    catalog_access(lab)
    old = lab.context
    lab.context = choose(lab.env, lab.token, lab.env.ids.b)
    assert (
        post_catalog(lab, headers={"X-Eporedia-Context": str(old)}).status_code == 403
    )
    result = post_catalog(lab)
    assert result.status_code == 200
    assert result.json()["company_id"] == str(lab.env.ids.b)
    assert [row["document_id"] for row in result.json()["documents"]] == [
        str(lab.documents["foreign"])
    ]


def test_catalog_keyset_paginates_tied_dates_and_null_dates(catalog_http_lab):
    lab = catalog_http_lab
    with Session(lab.env.owner) as s, s.begin():
        s.get(ArchiveVersion, lab.versions["turin"]).storage_state = "ready"
    catalog_access(lab)
    remaining = {str(lab.documents[name]) for name in ("company", "ivrea", "turin")}
    seen = []
    cursor = None
    for _ in range(3):
        data = post_catalog(lab, {"limit": 1, "before": cursor}).json()
        assert len(data["documents"]) == 1
        identifier = data["documents"][0]["document_id"]
        assert identifier in remaining
        remaining.remove(identifier)
        seen.append(identifier)
        cursor = data["next_cursor"]
    assert not remaining and cursor is None
    assert seen[-1] == str(lab.documents["ivrea"])
    assert seen[:2] == sorted(seen[:2], reverse=True)


@pytest.mark.parametrize(
    "filters,expected",
    [
        ({"search": "SYNTHETIC IVREA"}, ["ivrea"]),
        ({"search": "revised.pdf"}, ["company"]),
        ({"search": "synthetic.pdf"}, ["ivrea"]),
        ({"search": "%"}, []),
        ({"search": "_"}, []),
        ({"search": "failed.pdf"}, []),
        ({"search": "foreign"}, []),
        ({"category": "contract"}, []),
        (
            {"category": "invoice", "date_from": "2020-01-01", "date_to": "2020-01-01"},
            ["company"],
        ),
        ({"date_from": "2021-01-01"}, []),
    ],
)
def test_catalog_filters_are_literal_and_company_scoped(
    catalog_http_lab, filters, expected
):
    lab = catalog_http_lab
    catalog_access(lab)
    response = post_catalog(lab, filters)
    assert response.status_code == 200
    assert [row["document_id"] for row in response.json()["documents"]] == [
        str(lab.documents[name]) for name in expected
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"company_id": "forged"},
        {"search": "x" * 121},
        {"search": "line\nbreak"},
        {"category": "in valid"},
        {"limit": True},
        {"limit": 51},
        {"date_from": "2020-01-02", "date_to": "2020-01-01"},
        {"date_from": "2020-99-99"},
        {"before": {"date": None, "id": "invalid"}},
    ],
)
def test_catalog_refuses_malformed_filters(catalog_http_lab, body):
    lab = catalog_http_lab
    catalog_access(lab)
    response = post_catalog(lab, body)
    assert response.status_code == 400
    assert set(response.json()) == {"error"}


def test_catalog_checks_permission_before_reading_any_search(
    catalog_http_lab, monkeypatch
):
    lab = catalog_http_lab
    business_grant(lab.env, "archive.upload")
    lab.context = choose(lab.env, lab.token)

    async def forbidden(*_args, **_kwargs):
        pytest.fail("Unauthorized catalog input was read.")

    monkeypatch.setattr(archive_http, "read_envelope", forbidden)
    assert post_catalog(lab).status_code == 403
    assert (
        lab.client.post(
            "/archive/read-check", headers={"X-Eporedia-Context": str(lab.context)}
        ).status_code
        == 403
    )


def test_catalog_rechecks_revoked_session_after_reading_search(
    catalog_http_lab, monkeypatch
):
    lab = catalog_http_lab
    catalog_access(lab)
    original = archive_http.read_envelope

    async def read_then_revoke(request, **options):
        body = await original(request, **options)
        assert revoke_session(lab.env.runtime, lab.token)
        return body

    monkeypatch.setattr(archive_http, "read_envelope", read_then_revoke)
    assert post_catalog(lab).status_code == 401


def test_catalog_search_body_limit_and_duplicate_fields(catalog_http_lab):
    lab = catalog_http_lab
    catalog_access(lab)
    headers = {
        "X-Eporedia-Context": str(lab.context),
        "Content-Type": "application/json",
    }
    response = lab.client.post(
        "/archive/list", headers=headers, content=iter([b"a" * 2048, b"b" * 2049])
    )
    assert response.status_code == 413
    response = lab.client.post(
        "/archive/list", headers=headers, content=b'{"search":"one","search":"two"}'
    )
    assert response.status_code == 400


def test_catalog_routes_disabled_without_archive(archive_case):
    env = archive_case.env
    with TestClient(
        protect_business_api(FastAPI(), env.runtime, "https://app.demo.invalid"),
        base_url="https://app.demo.invalid",
    ) as client:
        assert client.post("/archive/list", json={}).status_code == 404
        assert client.post("/archive/read-check").status_code == 404


def test_catalog_discards_results_if_grant_changes_during_query(
    catalog_http_lab, monkeypatch
):
    lab = catalog_http_lab
    catalog_access(lab)
    original = archive_catalog._selected
    calls = 0

    def selected(session, digest, context):
        nonlocal calls
        calls += 1
        # The third decision occurs after reading the actual authorized page.
        if calls == 3:
            with lab.env.owner.begin() as conn:
                conn.execute(
                    sa.delete(RolePermission).where(
                        RolePermission.role_id == lab.env.ids.reader,
                        RolePermission.permission_code == "archive.read",
                    )
                )
        return original(session, digest, context)

    monkeypatch.setattr(archive_catalog, "_selected", selected)
    response = post_catalog(lab)
    assert calls == 3
    assert response.status_code == 403
    assert set(response.json()) == {"error"}


@pytest.fixture
def download_lab(upload_lab):
    lab = upload_lab
    upload_access(lab)
    lab.receipt = run_upload(
        lab, metadata=replace(lab.metadata, site_id=lab.env.ids.ivrea)
    )
    # Read-only users must be able to retrieve an existing original.
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.delete(RolePermission).where(
                RolePermission.role_id == lab.env.ids.reader,
                RolePermission.permission_code == "archive.upload",
            )
        )
    business_grant(lab.env, "archive.download")
    lab.context = choose(lab.env, lab.token)
    lab.observed = ObservedStore(lab)
    origin = "https://app.demo.invalid"
    with TestClient(
        protect_business_api(
            FastAPI(), lab.env.runtime, origin, archive_store=lab.observed
        ),
        base_url=origin,
    ) as client:
        client.headers.update(
            {"Origin": origin, "Cookie": f"{SESSION_COOKIE}={lab.token}"}
        )
        lab.client = client
        yield lab


def post_download(lab, **headers):
    return lab.client.post(
        "/archive/download",
        headers={
            "X-Eporedia-Context": str(lab.context),
            "X-Eporedia-Document": str(lab.receipt.document_id),
            "X-Eporedia-Version": str(lab.receipt.version_id),
            **headers,
        },
    )


def test_download_read_only_returns_exact_verified_attachment(download_lab):
    lab = download_lab
    response = post_download(lab)
    assert response.status_code == 200 and response.content == lab.content
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"] == (
        f'attachment; filename="document-{lab.receipt.version_id}.pdf"'
    )
    assert response.headers["content-length"] == str(len(lab.content))
    assert response.headers["x-eporedia-company"] == str(lab.env.ids.a)
    assert response.headers["x-eporedia-document"] == str(lab.receipt.document_id)
    assert response.headers["x-eporedia-version"] == str(lab.receipt.version_id)
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert lab.observed.reads == 1 and lab.observed.puts == 0


@pytest.mark.parametrize(
    "case",
    [
        "document",
        "version",
        "foreign",
        "stale",
        "revoked",
        "site",
        "range",
        "body",
        "company",
    ],
)
def test_download_denials_never_read_storage(download_lab, case):
    lab = download_lab
    headers = {}
    status = 403
    if case == "document":
        headers["X-Eporedia-Document"] = str(uuid4())
    elif case == "version":
        headers["X-Eporedia-Version"] = str(uuid4())
    elif case == "foreign":
        business_grant(
            lab.env, "archive.read", "archive.download", role=lab.env.ids.reviewer
        )
        lab.context = choose(lab.env, lab.token, lab.env.ids.b)
    elif case == "stale":
        headers["X-Eporedia-Context"] = str(uuid4())
    elif case == "revoked":
        assert revoke_session(lab.env.runtime, lab.token)
        status = 401
    elif case == "site":
        headers["X-Eporedia-Site"] = str(lab.env.ids.turin)
    elif case == "range":
        headers["Range"] = "bytes=0-8"
        status = 400
    elif case == "body":
        headers["Content-Length"] = "100"
        status = 400
    else:
        headers["X-Eporedia-Company"] = str(lab.env.ids.a)
    response = post_download(lab, **headers)
    assert response.status_code == status
    assert set(response.json()) == {"error"}
    assert "content-disposition" not in response.headers
    assert lab.observed.reads == 0


def test_download_site_grant_cannot_expand_scope(download_lab):
    lab = download_lab
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.delete(RolePermission).where(
                RolePermission.role_id == lab.env.ids.reader,
                RolePermission.permission_code.in_(
                    ("archive.read", "archive.download")
                ),
            )
        )
    business_grant(lab.env, "archive.read", "archive.download", role=lab.env.ids.mover)
    lab.context = choose(lab.env, lab.token)
    assert post_download(lab).status_code == 403
    assert (
        post_download(lab, **{"X-Eporedia-Site": str(lab.env.ids.turin)}).status_code
        == 403
    )
    assert lab.observed.reads == 0
    response = post_download(lab, **{"X-Eporedia-Site": str(lab.env.ids.ivrea)})
    assert response.status_code == 200 and response.content == lab.content


@pytest.mark.parametrize("state", ["pending", "failed"])
def test_download_refuses_unconfirmed_version(download_lab, state):
    lab = download_lab
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.update(ArchiveVersion)
            .where(ArchiveVersion.id == lab.receipt.version_id)
            .values(storage_state=state)
        )
    assert post_download(lab).status_code == 403
    assert lab.observed.reads == 0


def test_download_refuses_corrupt_ciphertext(download_lab):
    lab = download_lab
    path = lab.root / lab.env.ids.a.hex / (lab.receipt.version_id.hex + ".enc")
    data = path.read_bytes()
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    response = post_download(lab)
    assert response.status_code == 503
    assert set(response.json()) == {"error"}
    assert "content-disposition" not in response.headers


@pytest.mark.parametrize("change", ["logout", "switch", "grant", "bytes"])
def test_download_discards_data_after_io_if_decision_or_content_changes(
    download_lab, monkeypatch, change
):
    lab = download_lab
    original = lab.observed.read

    def read(ref, info):
        data = original(ref, info)
        if change == "logout":
            assert revoke_session(lab.env.runtime, lab.token)
        elif change == "switch":
            choose(lab.env, lab.token, lab.env.ids.b)
        elif change == "grant":
            with lab.env.owner.begin() as conn:
                conn.execute(
                    sa.delete(RolePermission).where(
                        RolePermission.role_id == lab.env.ids.reader,
                        RolePermission.permission_code == "archive.download",
                    )
                )
        else:
            return bytes([data[0] ^ 1]) + data[1:]
        return data

    monkeypatch.setattr(lab.observed, "read", read)
    response = post_download(lab)
    assert (
        response.status_code
        == {"logout": 401, "switch": 403, "grant": 403, "bytes": 503}[change]
    )
    assert set(response.json()) == {"error"}
    assert "content-disposition" not in response.headers
    assert lab.observed.reads == 1


@pytest.mark.parametrize("removed", ["archive.read", "archive.download"])
def test_download_requires_both_explicit_grants(download_lab, removed):
    lab = download_lab
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.delete(RolePermission).where(
                RolePermission.role_id == lab.env.ids.reader,
                RolePermission.permission_code == removed,
            )
        )
    lab.context = choose(lab.env, lab.token)
    assert post_download(lab).status_code == 403
    assert lab.observed.reads == 0


def ask_pair(receipt):
    return {
        "document_id": str(receipt.document_id),
        "version_id": str(receipt.version_id),
    }


@pytest.fixture
def ask_lab(download_lab, monkeypatch):
    lab = download_lab
    monkeypatch.setenv("EPOREDIA_ARCHIVE_AI_ENABLED", "1")
    business_grant(lab.env, "archive.ask", "documents.ask")
    lab.context = choose(lab.env, lab.token)
    lab.body = {
        "documents": [ask_pair(lab.receipt)],
        "question": "Scadenza?",
        "language": "it",
    }
    lab.calls = []

    def index(files):
        assert lab.env.runtime.pool.checkedout() == 0
        lab.calls.append("index")
        assert all(data == lab.content for _, data in files)
        return tuple(name for name, _ in files), {
            name: {1: "Synthetic excerpt"} for name, _ in files
        }

    def generate(names, question):
        assert lab.env.runtime.pool.checkedout() == 0
        lab.calls.append("generate")
        return SimpleNamespace(
            insufficient_information=False,
            answer="Synthetic answer",
            citations=[
                SimpleNamespace(
                    filename=name,
                    source_id=f"S{i}",
                    page_number=1,
                    text="Synthetic excerpt",
                )
                for i, name in enumerate(names, 1)
            ],
        )

    monkeypatch.setattr(archive_ask, "_index", index)
    monkeypatch.setattr(archive_ask, "_generate", generate)
    return lab


def post_ask(lab, **headers):
    return lab.client.post(
        "/archive/ask",
        headers={"X-Eporedia-Context": str(lab.context), **headers},
        json=lab.body,
    )


@pytest.mark.parametrize("language", ["it", "en"])
def test_archive_ask_exact_version_and_scoped_citations(ask_lab, language):
    lab = ask_lab
    lab.body["language"] = language
    response = post_ask(lab, **{"X-Eporedia-Site": str(lab.env.ids.ivrea)})
    assert (
        response.status_code == 200 and response.headers["cache-control"] == "no-store"
    )
    assert response.headers["x-eporedia-protected"] == "1"
    assert response.json() == {
        "company_id": str(lab.env.ids.a),
        "documents": lab.body["documents"],
        "language": language,
        "answer": "Synthetic answer",
        "insufficient_information": False,
        "citations": [
            {
                **ask_pair(lab.receipt),
                "source_id": "S1",
                "page_number": 1,
                "text": "Synthetic excerpt",
            }
        ],
    }
    assert lab.observed.reads == 1 and lab.observed.puts == 0
    assert lab.calls == ["index", "generate"]


def test_archive_ask_two_versions_same_original_name(ask_lab):
    lab = ask_lab
    business_grant(lab.env, "archive.upload")
    lab.context = choose(lab.env, lab.token)
    other = run_upload(lab, request_id=uuid4())
    lab.body["documents"].append(ask_pair(other))
    result = post_ask(lab)
    assert result.status_code == 200
    assert [item["version_id"] for item in result.json()["citations"]] == [
        str(lab.receipt.version_id),
        str(other.version_id),
    ]
    assert lab.observed.reads == 2 and lab.calls == ["index", "generate"]


@pytest.mark.parametrize(
    "permission", ["archive.read", "archive.download", "archive.ask", "documents.ask"]
)
def test_archive_ask_requires_each_permission(ask_lab, permission):
    lab = ask_lab
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.delete(RolePermission).where(
                RolePermission.role_id == lab.env.ids.reader,
                RolePermission.permission_code == permission,
            )
        )
    lab.context = choose(lab.env, lab.token)
    assert post_ask(lab).status_code == 403
    assert lab.observed.reads == 0 and not lab.calls


@pytest.mark.parametrize(
    "case", ["disabled", "foreign", "missing_second", "wrong_site", "stale", "revoked"]
)
def test_archive_ask_denied_before_any_object_read(ask_lab, monkeypatch, case):
    lab = ask_lab
    headers = {}
    if case == "disabled":
        monkeypatch.delenv("EPOREDIA_ARCHIVE_AI_ENABLED")
    elif case == "foreign":
        business_grant(
            lab.env,
            "archive.read",
            "archive.download",
            "archive.ask",
            "documents.ask",
            role=lab.env.ids.reviewer,
        )
        lab.context = choose(lab.env, lab.token, lab.env.ids.b)
    elif case == "missing_second":
        lab.body["documents"].append(
            {"document_id": str(uuid4()), "version_id": str(uuid4())}
        )
    elif case == "wrong_site":
        headers["X-Eporedia-Site"] = str(lab.env.ids.turin)
    elif case == "stale":
        lab.context = uuid4()
    else:
        assert revoke_session(lab.env.runtime, lab.token)
    reply = post_ask(lab, **headers)
    assert reply.status_code == {"disabled": 404, "revoked": 401}.get(case, 403)
    assert set(reply.json()) == {"error"} and lab.observed.reads == 0 and not lab.calls


@pytest.mark.parametrize(
    "change",
    ["duplicate", "too_many", "invalid_id", "extra", "language", "empty", "large"],
)
def test_archive_ask_strict_selection_and_question(ask_lab, change):
    lab = ask_lab
    if change == "duplicate":
        lab.body["documents"] *= 2
    elif change == "too_many":
        lab.body["documents"] *= 3
    elif change == "invalid_id":
        lab.body["documents"][0]["document_id"] = "not-a-uuid"
    elif change == "extra":
        lab.body["company_id"] = str(lab.env.ids.a)
    elif change == "language":
        lab.body["language"] = "unknown"
    elif change == "empty":
        lab.body["question"] = "   "
    else:
        lab.body["question"] = "x" * 17000
    assert post_ask(lab).status_code == (413 if change == "large" else 400)
    assert lab.observed.reads == 0 and not lab.calls


@pytest.mark.parametrize("stage", ["read", "index", "generate"])
def test_archive_ask_stops_on_company_switch(ask_lab, monkeypatch, stage):
    lab = ask_lab
    target = lab.observed if stage == "read" else archive_ask
    name = "read" if stage == "read" else "_" + stage
    original = getattr(target, name)

    def switch(*args):
        result = original(*args)
        choose(lab.env, lab.token, lab.env.ids.b)
        return result

    monkeypatch.setattr(target, name, switch)
    response = post_ask(lab)
    assert response.status_code == 403 and set(response.json()) == {"error"}
    assert (
        lab.calls
        == {"read": [], "index": ["index"], "generate": ["index", "generate"]}[stage]
    )


def test_archive_ask_withholds_result_on_revoke_during_generation(ask_lab, monkeypatch):
    lab = ask_lab
    generate = archive_ask._generate

    def revoke(*args):
        result = generate(*args)
        assert revoke_session(lab.env.runtime, lab.token)
        return result

    monkeypatch.setattr(archive_ask, "_generate", revoke)
    response = post_ask(lab)
    assert response.status_code == 401 and set(response.json()) == {"error"}


@pytest.mark.parametrize(
    "case",
    [
        "wrong_file",
        "bad_page",
        "no_citations",
        "model_error",
        "invented",
        "insufficient",
    ],
)
def test_archive_ask_never_releases_unbound_evidence(ask_lab, monkeypatch, case):
    lab = ask_lab
    generate = archive_ask._generate

    def changed(*args):
        result = generate(*args)
        if case == "wrong_file":
            result.citations[0].filename = "foreign.pdf"
        elif case == "bad_page":
            result.citations[0].page_number = 99
        elif case == "invented":
            result.citations[0].text = "Fabricated excerpt"
        elif case == "no_citations":
            result.citations = []
        elif case == "model_error":
            raise RuntimeError("private")
        else:
            result.insufficient_information = True
        return result

    monkeypatch.setattr(archive_ask, "_generate", changed)
    response = post_ask(lab)
    if case == "insufficient":
        assert response.status_code == 200
        assert (
            response.json()["insufficient_information"]
            and not response.json()["citations"]
        )
    else:
        assert response.status_code == 503 and set(response.json()) == {"error"}
    assert "private" not in response.text and "Synthetic" not in response.text


def test_archive_ask_integrity_failure_stops_before_extraction(ask_lab, monkeypatch):
    lab = ask_lab
    monkeypatch.setattr(lab.observed, "read", lambda *_: b"corrupted")
    assert post_ask(lab).status_code == 503
    assert not lab.calls


@pytest.fixture
def cached_ask_lab(ask_lab, monkeypatch):
    from backend.app.archive.index_cache import EmbeddingIdentity
    from backend.app.documents.text_chunker import TextChunk
    from backend.app.rag.vector_store import InMemoryVectorStore, VectorEntry

    lab = ask_lab
    monkeypatch.setenv("EPOREDIA_ARCHIVE_INDEX_CACHE", "1")
    lab.identity = EmbeddingIdentity(
        "http://127.0.0.1:11434", "embed:v1", "a" * 64, "1"
    )
    monkeypatch.setattr(archive_ask, "embedding_identity", lambda: lab.identity)
    original_index, original_generate = archive_ask._index, archive_ask._generate

    def index(files):
        names, pages = original_index(files)
        entries = [
            VectorEntry(
                name, TextChunk(name, 1, 1, 0, 17, "Synthetic excerpt"), (1.0, 0.0)
            )
            for name in names
        ]
        return InMemoryVectorStore(entries, "embed:v1"), pages

    def generate(index, question):
        return original_generate(
            tuple(item.chunk.filename for item in index.entries), question
        )

    monkeypatch.setattr(archive_ask, "_index", index)
    monkeypatch.setattr(archive_ask, "_generate", generate)
    return lab


def test_archive_cache_reuses_index_but_reads_and_generates_again(cached_ask_lab):
    lab = cached_ask_lab
    first = post_ask(lab)
    lab.body["question"] = "Una nuova domanda"
    lab.body["language"] = "en"
    second = post_ask(lab)
    assert first.status_code == second.status_code == 200
    assert second.json()["language"] == "en"
    assert lab.observed.reads == 2
    assert lab.calls == ["index", "generate", "generate"]


def test_archive_cache_still_refuses_corrupt_original(cached_ask_lab, monkeypatch):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    monkeypatch.setattr(lab.observed, "read", lambda *_: b"corrupted")
    assert post_ask(lab).status_code == 503
    assert lab.calls == ["index", "generate"]


def test_archive_cache_still_requires_grants(cached_ask_lab):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.delete(RolePermission).where(
                RolePermission.role_id == lab.env.ids.reader,
                RolePermission.permission_code == "archive.ask",
            )
        )
    lab.context = choose(lab.env, lab.token)
    assert post_ask(lab).status_code == 403
    assert lab.observed.reads == 1
    assert lab.calls == ["index", "generate"]


def test_archive_cache_partitions_site_scope(cached_ask_lab):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    assert (
        post_ask(lab, **{"X-Eporedia-Site": str(lab.env.ids.ivrea)}).status_code == 200
    )
    assert lab.calls == ["index", "generate", "index", "generate"]


def test_archive_cache_rebuilds_after_model_change(cached_ask_lab):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    lab.identity = replace(lab.identity, digest="b" * 64)
    assert post_ask(lab).status_code == 200
    assert lab.calls == ["index", "generate", "index", "generate"]


def test_archive_cache_does_not_reuse_without_identity(cached_ask_lab):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    lab.identity = None
    assert post_ask(lab).status_code == 200
    assert lab.calls == ["index", "generate", "index", "generate"]


def test_archive_cache_withholds_reply_when_model_changes_during_hit(
    cached_ask_lab, monkeypatch
):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    generate = archive_ask._generate

    def changed(*args):
        result = generate(*args)
        lab.identity = replace(lab.identity, digest="b" * 64)
        return result

    monkeypatch.setattr(archive_ask, "_generate", changed)
    response = post_ask(lab)
    assert response.status_code == 503 and set(response.json()) == {"error"}
    assert lab.calls == ["index", "generate", "generate"]


def test_archive_cache_withholds_reply_on_session_revocation_during_hit(
    cached_ask_lab, monkeypatch
):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    generate = archive_ask._generate

    def revoke(*args):
        result = generate(*args)
        assert revoke_session(lab.env.runtime, lab.token)
        return result

    monkeypatch.setattr(archive_ask, "_generate", revoke)
    response = post_ask(lab)
    assert response.status_code == 401 and set(response.json()) == {"error"}
    assert lab.calls == ["index", "generate", "generate"]


def test_archive_cache_is_disabled_by_default(cached_ask_lab, monkeypatch):
    lab = cached_ask_lab
    monkeypatch.delenv("EPOREDIA_ARCHIVE_INDEX_CACHE")
    assert post_ask(lab).status_code == 200
    assert post_ask(lab).status_code == 200
    assert lab.calls == ["index", "generate", "index", "generate"]


@pytest.mark.parametrize("subject", ["Marta", "Luca"])
def test_archive_cache_partitions_authenticated_sessions(cached_ask_lab, subject):
    lab = cached_ask_lab
    if subject == "Luca":
        business_grant(
            lab.env,
            "archive.read",
            "archive.download",
            "archive.ask",
            "documents.ask",
            role=lab.env.ids.unrelated,
        )
        lab.context = choose(lab.env, lab.token)
    assert post_ask(lab).status_code == 200
    other = issue_session(
        lab.env.runtime, VerifiedIdentity("https://demo.invalid", subject, None)
    )
    assert other is not None
    other_context = choose(lab.env, other.token)
    assert other_context != lab.context
    reply = post_ask(
        lab,
        **{
            "Cookie": f"{SESSION_COOKIE}={other.token}",
            "X-Eporedia-Context": str(other_context),
        },
    )
    assert reply.status_code == 200
    assert post_ask(lab).status_code == 200
    assert lab.observed.reads == 3
    assert lab.calls == ["index", "generate", "index", "generate", "generate"]


def test_archive_cache_requires_new_index_after_company_round_trip(cached_ask_lab):
    lab = cached_ask_lab
    business_grant(
        lab.env,
        "archive.read",
        "archive.download",
        "archive.ask",
        "documents.ask",
        role=lab.env.ids.reviewer,
    )
    assert post_ask(lab).status_code == 200
    old_context = lab.context
    lab.context = choose(lab.env, lab.token, lab.env.ids.b)
    stale = post_ask(lab, **{"X-Eporedia-Context": str(old_context)})
    foreign = post_ask(lab)
    assert stale.status_code == foreign.status_code == 403
    assert set(stale.json()) == set(foreign.json()) == {"error"}
    assert lab.observed.reads == 1
    assert lab.calls == ["index", "generate"]
    lab.context = choose(lab.env, lab.token, lab.env.ids.a)
    assert lab.context != old_context
    assert post_ask(lab).status_code == 200
    assert lab.observed.reads == 2
    assert lab.calls == ["index", "generate", "index", "generate"]


@pytest.mark.parametrize(
    "permission", ["archive.read", "archive.download", "archive.ask", "documents.ask"]
)
def test_archive_cache_regrant_does_not_restore_old_entry(cached_ask_lab, permission):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.delete(RolePermission).where(
                RolePermission.role_id == lab.env.ids.reader,
                RolePermission.permission_code == permission,
            )
        )
    lab.context = choose(lab.env, lab.token)
    denied = post_ask(lab)
    assert denied.status_code == 403 and set(denied.json()) == {"error"}
    assert lab.observed.reads == 1 and lab.calls == ["index", "generate"]
    business_grant(lab.env, permission)
    lab.context = choose(lab.env, lab.token)
    assert post_ask(lab).status_code == 200
    assert lab.observed.reads == 2
    assert lab.calls == ["index", "generate", "index", "generate"]


def test_archive_cache_disabling_discards_existing_entries(cached_ask_lab, monkeypatch):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    monkeypatch.delenv("EPOREDIA_ARCHIVE_INDEX_CACHE")
    assert post_ask(lab).status_code == 200
    monkeypatch.setenv("EPOREDIA_ARCHIVE_INDEX_CACHE", "1")
    assert post_ask(lab).status_code == 200
    assert post_ask(lab).status_code == 200
    assert lab.observed.reads == 4
    assert lab.calls == ["index", "generate"] * 3 + ["generate"]


def test_archive_cache_is_not_shared_between_application_instances(cached_ask_lab):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    origin = "https://app.demo.invalid"
    with TestClient(
        protect_business_api(
            FastAPI(), lab.env.runtime, origin, archive_store=lab.observed
        ),
        base_url=origin,
    ) as client:
        reply = client.post(
            "/archive/ask",
            headers={
                "Origin": origin,
                "Cookie": f"{SESSION_COOKIE}={lab.token}",
                "X-Eporedia-Context": str(lab.context),
            },
            json=lab.body,
        )
        assert reply.status_code == 200
    assert post_ask(lab).status_code == 200
    assert lab.calls == ["index", "generate", "index", "generate", "generate"]


def test_archive_cache_failed_generation_is_not_cached(cached_ask_lab, monkeypatch):
    lab = cached_ask_lab
    original = archive_ask._generate

    def fail(*args):
        original(*args)
        raise RuntimeError("Synthetic generation failure.")

    with monkeypatch.context() as scoped:
        scoped.setattr(archive_ask, "_generate", fail)
        reply = post_ask(lab)
        assert reply.status_code == 503 and set(reply.json()) == {"error"}
    assert post_ask(lab).status_code == 200
    assert post_ask(lab).status_code == 200
    assert lab.calls == ["index", "generate", "index", "generate", "generate"]


def test_archive_cache_http_logout_blocks_warm_entry(
    cached_ask_lab, monkeypatch, auth_http_config
):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    configure_auth_http(monkeypatch, lab.env, auth_http_config)
    origin = "https://app.demo.invalid"
    with TestClient(create_auth_app(), base_url=origin) as client:
        response = client.post(
            "/auth/logout",
            headers={"Origin": origin, "Cookie": f"{SESSION_COOKIE}={lab.token}"},
        )
        assert response.status_code == 204
    denied = post_ask(lab)
    assert denied.status_code == 401 and set(denied.json()) == {"error"}
    assert lab.observed.reads == 1 and lab.calls == ["index", "generate"]
    token = login_as_marta(lab.env)
    context = choose(lab.env, token)
    response = post_ask(
        lab,
        **{
            "Cookie": f"{SESSION_COOKIE}={token}",
            "X-Eporedia-Context": str(context),
        },
    )
    assert response.status_code == 200
    assert lab.calls == ["index", "generate", "index", "generate"]


@pytest.mark.parametrize("stage", ["read", "generate"])
def test_archive_cache_withholds_warm_reply_on_company_switch(
    cached_ask_lab, monkeypatch, stage
):
    lab = cached_ask_lab
    assert post_ask(lab).status_code == 200
    target = lab.observed if stage == "read" else archive_ask
    name = "read" if stage == "read" else "_generate"
    original = getattr(target, name)

    def switch(*args):
        result = original(*args)
        choose(lab.env, lab.token, lab.env.ids.b)
        return result

    monkeypatch.setattr(target, name, switch)
    reply = post_ask(lab)
    assert reply.status_code == 403 and set(reply.json()) == {"error"}
    assert lab.observed.reads == 2
    assert lab.calls == ["index", "generate"] + (
        ["generate"] if stage == "generate" else []
    )


def audit_rows(env):
    with Session(env.owner) as s:
        return s.scalars(
            sa.select(AuditEvent).order_by(AuditEvent.occurred_at, AuditEvent.id)
        ).all()


def test_audit_no_events_for_login_or_invalid_selection(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with pytest.raises(PermissionError):
        select_company(env.runtime, token, uuid4(), env.ids.a)
    with pytest.raises(PermissionError):
        recent_activity(env.runtime, token, uuid4())
    assert audit_rows(env) == []


def test_audit_selection_is_atomic(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    initial = UUID(company_options(env.runtime, token)[0]["context"])
    with env.runtime.connect() as conn:
        assert conn.scalar(
            sa.text("SELECT auth_select_company(:digest,:expected,:company)"),
            {"digest": secret_digest(token), "expected": initial, "company": env.ids.a},
        )
        conn.rollback()
    assert audit_rows(env) == []
    select_company(env.runtime, token, initial, env.ids.a)
    with pytest.raises(PermissionError):
        select_company(env.runtime, token, initial, env.ids.b)
    (event,) = audit_rows(env)
    assert event.company_id == event.resource_id == env.ids.a
    assert event.user_id == env.ids.marta and event.occurred_at.tzinfo
    assert event.action == "company.select" and event.outcome == "success"
    assert event.site_id is event.agent_id is event.delegation_id is None
    assert event.draft_id is event.approval_id is None


@pytest.mark.parametrize(
    "grant", ["none", "export", "site", "other_user", "other_company"]
)
def test_audit_denial_is_scoped_and_persists(isolated_runtime, grant):
    env = isolated_runtime
    ids = env.ids
    if grant == "export":
        business_grant(env, "audit.export")
    elif grant != "none":
        business_grant(
            env,
            "audit.read",
            role={
                "site": ids.mover,
                "other_user": ids.unrelated,
                "other_company": ids.reviewer,
            }[grant],
        )
    token = login_as_marta(env)
    context = choose(env, token)
    with pytest.raises(PermissionError):
        recent_activity(env.runtime, token, context)
    selected, denied = audit_rows(env)
    assert selected.action == "company.select"
    assert denied.action == "audit.read" and denied.outcome == "denied"
    assert denied.company_id == ids.a and denied.user_id == ids.marta


def test_audit_company_switch_excludes_prior_history(isolated_runtime):
    env = isolated_runtime
    business_grant(env, "audit.read")
    business_grant(env, "audit.read", role=env.ids.reviewer)
    token = login_as_marta(env)
    a = choose(env, token)
    (first,) = recent_activity(env.runtime, token, a)
    assert first["company_id"] == str(env.ids.a)
    b = choose(env, token, env.ids.b)
    with pytest.raises(PermissionError):
        recent_activity(env.runtime, token, a)
    (other,) = recent_activity(env.runtime, token, b)
    assert other["company_id"] == str(env.ids.b)
    assert first["id"] != other["id"]
    assert [r.outcome for r in audit_rows(env) if r.action == "audit.read"] == [
        "success",
        "success",
    ]


@pytest.mark.parametrize(
    "change",
    ["permission", "membership", "user", "company", "logout", "different_session"],
)
def test_audit_refuses_stale_authority(isolated_runtime, change):
    env = isolated_runtime
    business_grant(env, "audit.read")
    token = login_as_marta(env)
    context = choose(env, token)
    if change == "logout":
        assert revoke_session(env.runtime, token)
    elif change == "different_session":
        token = login_as_marta(env)
        choose(env, token)
    else:
        with Session(env.owner) as s, s.begin():
            if change == "permission":
                s.execute(
                    sa.delete(RolePermission).where(
                        RolePermission.permission_code == "audit.read"
                    )
                )
            elif change == "membership":
                s.get(Membership, (env.ids.a, env.ids.marta)).status = "suspended"
            elif change == "user":
                s.get(User, env.ids.marta).active = False
            else:
                s.get(Company, env.ids.a).active = False
    with pytest.raises((InvalidSession, PermissionError)):
        recent_activity(env.runtime, token, context)
    assert all(r.action == "company.select" for r in audit_rows(env))


def test_audit_ready_is_site_bound_minimal_and_idempotent(upload_lab):
    lab = upload_lab
    business_grant(lab.env, "audit.read")
    upload_access(lab)
    metadata = replace(lab.metadata, site_id=lab.env.ids.ivrea)
    receipt = run_upload(lab, metadata=metadata)
    assert run_upload(lab, metadata=metadata) == receipt
    rows = recent_activity(lab.env.runtime, lab.token, lab.context)
    assert len(rows) == 2
    event = rows[0]
    assert set(event) == {
        "id",
        "occurred_at",
        "user_id",
        "company_id",
        "site_id",
        "resource_id",
        "action",
        "outcome",
    }
    assert event["site_id"] == str(lab.env.ids.ivrea)
    assert event["resource_id"] == str(receipt.version_id)
    assert event["user_id"] == str(lab.env.ids.marta)
    assert event["action"] == "archive.ready" and event["outcome"] == "success"
    assert lab.metadata.title not in str(rows) and lab.token not in str(rows)


def test_audit_pending_is_not_success(upload_lab):
    lab = upload_lab
    upload_access(lab)

    class Unavailable:
        def put(self, *args):
            raise ArchiveStorageError("Synthetic outage")

    with pytest.raises(ArchiveStorageError):
        run_upload(lab, store=Unavailable())
    assert [r.action for r in audit_rows(lab.env)] == ["company.select"]
    run_upload(lab)
    assert [r.action for r in audit_rows(lab.env)] == [
        "company.select",
        "archive.ready",
    ]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM audit_events",
        "INSERT INTO audit_events DEFAULT VALUES",
        "UPDATE audit_events SET outcome='denied'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ],
)
def test_audit_runtime_has_no_direct_table_access(isolated_runtime, sql):
    with pytest.raises(DBAPIError) as error, isolated_runtime.runtime.begin() as conn:
        conn.exec_driver_sql(sql)
    assert error.value.orig.sqlstate == "42501"


def test_audit_runtime_detects_accidental_column_grant(isolated_runtime):
    env = isolated_runtime
    with env.owner.begin() as conn:
        role = conn.dialect.identifier_preparer.quote_identifier(
            env.runtime.url.username
        )
        conn.exec_driver_sql(f"GRANT SELECT (user_id) ON audit_events TO {role}")
    with pytest.raises(RuntimeError, match="audit history"), Session(env.runtime) as s:
        verify_runtime(s)


def test_audit_reader_private_and_limited(isolated_runtime):
    env = isolated_runtime
    with env.owner.begin() as conn:
        proc = conn.execute(sa.text("""
            SELECT p.prosecdef, p.proconfig,
                EXISTS (SELECT 1 FROM aclexplode(p.proacl) a
                WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
            FROM pg_proc p WHERE p.oid='audit_recent(bytea,uuid)'::regprocedure
        """)).one()
        assert proc[0] and "search_path=pg_catalog, pg_temp" in proc[1] and not proc[2]
        conn.execute(
            sa.text("""
            INSERT INTO audit_events(company_id,user_id,resource_id,action,outcome)
            SELECT :company,:user,:company,'company.select','success'
            FROM generate_series(1,55)
        """),
            {"company": env.ids.a, "user": env.ids.marta},
        )
    business_grant(env, "audit.read")
    token = login_as_marta(env)
    context = choose(env, token)
    expected = [str(row.id) for row in reversed(audit_rows(env)[-50:])]
    assert [r["id"] for r in recent_activity(env.runtime, token, context)] == expected


def test_audit_rejects_unknown_action(migrated):
    conn, _ = migrated
    with pytest.raises(IntegrityError) as error, conn.begin_nested():
        conn.execute(
            sa.insert(AuditEvent).values(
                company_id=uuid4(),
                user_id=uuid4(),
                resource_id=uuid4(),
                action="arbitrary",
                outcome="success",
            )
        )
    assert error.value.orig.diag.constraint_name == "ck_audit_event_shape"


def test_audit_revocation_between_session_check_and_read(isolated_runtime):
    env = isolated_runtime
    business_grant(env, "audit.read")
    token = login_as_marta(env)
    context = choose(env, token)
    revoked = []

    def revoke_before_query(conn, cursor, statement, params, execution, many):
        if "SELECT audit_recent(" in statement:
            with env.owner.begin() as owner:
                grant = sa.delete(RolePermission).where(
                    RolePermission.company_id == env.ids.a,
                    RolePermission.permission_code == "audit.read",
                )
                revoked.append(owner.execute(grant).rowcount)

    sa.event.listen(env.runtime, "before_cursor_execute", revoke_before_query)
    try:
        with pytest.raises(PermissionError):
            recent_activity(env.runtime, token, context)
    finally:
        sa.event.remove(env.runtime, "before_cursor_execute", revoke_before_query)
    assert revoked == [1]
    assert [r.action for r in audit_rows(env)] == ["company.select"]


def archive_access_rows(lab):
    return [
        row
        for row in audit_rows(lab.env)
        if row.action.startswith("archive.") and row.action != "archive.ready"
    ]


@pytest.mark.parametrize("scope", ["company", "site", "empty"])
def test_access_log_catalog_one_event_per_page(catalog_http_lab, scope):
    lab = catalog_http_lab
    ids = lab.env.ids
    site = ids.ivrea if scope == "site" else None
    catalog_access(lab, role=ids.mover if site else None)
    headers = {"X-Eporedia-Site": str(site)} if site else {}
    result = post_catalog(
        lab, {"search": "private search" if scope == "empty" else ""}, headers
    )
    assert result.status_code == 200
    assert (
        len(result.json()["documents"]) == {"company": 2, "site": 1, "empty": 0}[scope]
    )
    (event,) = archive_access_rows(lab)
    assert event.company_id == event.resource_id == ids.a
    assert event.site_id == site and event.user_id == ids.marta
    assert (event.action, event.outcome) == ("archive.list", "success")
    assert "private search" not in str(vars(event))


@pytest.mark.parametrize(
    "path,action",
    [
        ("/archive/read-check", "archive.read_check"),
        ("/archive/check", "archive.upload_check"),
        ("/archive/upload", "archive.upload"),
        ("/archive/list", "archive.list"),
        ("/archive/ask", "archive.ask"),
    ],
)
def test_access_log_scoped_denials_before_body(
    archive_http_lab, monkeypatch, path, action
):
    lab = archive_http_lab
    monkeypatch.setenv("EPOREDIA_ARCHIVE_AI_ENABLED", "1")
    context = choose(lab.env, lab.token)

    async def forbidden(*args, **kwargs):
        pytest.fail("A denied request must not read the envelope")

    monkeypatch.setattr(archive_http, "read_envelope", forbidden)
    response = lab.client.post(
        path,
        headers={
            "X-Eporedia-Context": str(context),
            "X-Eporedia-Site": str(lab.env.ids.pola),
        },
    )
    assert response.status_code == 403
    (row,) = archive_access_rows(lab)
    assert (row.action, row.outcome) == (action, "denied")
    assert row.user_id == lab.env.ids.marta
    assert row.resource_id == row.company_id == lab.env.ids.a and row.site_id is None


def test_access_log_preflight_and_retry_do_not_duplicate_upload(archive_http_lab):
    lab = archive_http_lab
    upload_access(lab)
    for path in ("/archive/read-check", "/archive/check"):
        assert (
            lab.client.post(
                path, headers={"X-Eporedia-Context": str(lab.context)}
            ).status_code
            == 204
        )
    for _ in range(2):
        assert post_archive(lab).status_code == 200
    assert [r.action for r in audit_rows(lab.env)] == [
        "company.select",
        "archive.ready",
    ]


def test_access_log_download_exact_resource_and_privacy(download_lab):
    lab = download_lab
    business_grant(lab.env, "audit.read")
    lab.context = choose(lab.env, lab.token)
    assert post_download(lab).content == lab.content
    events = recent_activity(lab.env.runtime, lab.token, lab.context)
    rows = [row for row in events if row["action"] == "archive.download"]
    (row,) = rows
    assert row["outcome"] == "success"
    assert row["site_id"] == str(lab.env.ids.ivrea)
    assert row["resource_id"] == str(lab.receipt.version_id)
    for secret in (
        lab.token,
        lab.metadata.title,
        lab.metadata.original_filename,
        lab.content.decode(),
    ):
        assert secret not in str(events)


@pytest.mark.parametrize("case", ["missing", "wrong_site", "foreign"])
def test_access_log_denied_download_does_not_copy_resource_ids(download_lab, case):
    lab = download_lab
    ids = lab.env.ids
    headers = {}
    if case == "foreign":
        business_grant(lab.env, "archive.read", "archive.download", role=ids.reviewer)
        lab.context = choose(lab.env, lab.token, ids.b)
    elif case == "wrong_site":
        headers["X-Eporedia-Site"] = str(ids.turin)
    else:
        headers["X-Eporedia-Version"] = str(uuid4())
    assert post_download(lab, **headers).status_code == 403
    (row,) = archive_access_rows(lab)
    assert row.company_id == row.resource_id == (ids.b if case == "foreign" else ids.a)
    assert row.action == "archive.download" and row.outcome == "denied"
    assert row.site_id is None and lab.observed.reads == 0


@pytest.mark.parametrize(
    "case,status",
    [
        ("stale", 403),
        ("revoked", 401),
        ("invalid", 400),
        ("integrity", 503),
        ("origin", 403),
    ],
)
def test_access_log_never_claims_release_on_failure(
    download_lab, monkeypatch, case, status
):
    lab = download_lab
    headers = {}
    if case == "stale":
        choose(lab.env, lab.token, lab.env.ids.b)
    elif case == "revoked":
        assert revoke_session(lab.env.runtime, lab.token)
    elif case == "invalid":
        headers["X-Eporedia-Version"] = "invalid"
    elif case == "integrity":
        monkeypatch.setattr(lab.observed, "read", lambda *_: b"bad")
    else:
        headers["Origin"] = "https://other.demo.invalid"
    assert post_download(lab, **headers).status_code == status
    assert archive_access_rows(lab) == []


@pytest.mark.parametrize("count", [1, 2])
def test_access_log_ask_records_versions_without_prompt_or_answer(ask_lab, count):
    lab = ask_lab
    if count == 2:
        business_grant(lab.env, "archive.upload")
        lab.context = choose(lab.env, lab.token)
        lab.body["documents"].append(ask_pair(run_upload(lab, request_id=uuid4())))
    assert post_ask(lab).status_code == 200
    rows = archive_access_rows(lab)
    assert len(rows) == count
    assert {str(r.resource_id) for r in rows} == {
        d["version_id"] for d in lab.body["documents"]
    }
    assert all(r.action == "archive.ask" and r.outcome == "success" for r in rows)
    for text in (lab.body["question"], "Synthetic answer", "Synthetic excerpt"):
        assert all(text not in str(vars(r)) for r in rows)


def test_access_log_comparison_rollback_on_second_rejection(ask_lab):
    lab = ask_lab
    first = (lab.receipt.document_id, lab.receipt.version_id)
    with pytest.raises(PermissionError):
        record_archive_access(
            lab.env.runtime,
            lab.token,
            lab.context,
            "archive.ask",
            versions=(first, (uuid4(), uuid4())),
        )
    assert archive_access_rows(lab) == []


@pytest.mark.parametrize("operation", ["switch", "revoke", "unready"])
def test_access_log_rechecks_before_response(download_lab, monkeypatch, operation):
    lab = download_lab
    original = archive_http.record_archive_access

    def change(*args, **kwargs):
        if operation == "switch":
            choose(lab.env, lab.token, lab.env.ids.b)
        elif operation == "revoke":
            with lab.env.owner.begin() as conn:
                conn.execute(
                    sa.delete(RolePermission).where(
                        RolePermission.permission_code == "archive.download"
                    )
                )
        else:
            with lab.env.owner.begin() as conn:
                conn.execute(
                    sa.update(ArchiveVersion)
                    .where(ArchiveVersion.id == lab.receipt.version_id)
                    .values(storage_state="failed")
                )
        return original(*args, **kwargs)

    monkeypatch.setattr(archive_http, "record_archive_access", change)
    response = post_download(lab)
    assert response.status_code == 403 and "content-disposition" not in response.headers
    assert lab.observed.reads == 1 and lab.content not in response.content
    assert [r.outcome for r in archive_access_rows(lab)] == (
        ["denied"] if operation == "unready" else []
    )


@pytest.mark.parametrize("path", ["list", "download", "ask"])
def test_access_log_storage_error_blocks_output(ask_lab, path):
    lab = ask_lab
    with lab.env.owner.begin() as conn:
        role = conn.dialect.identifier_preparer.quote_identifier(
            lab.env.runtime.url.username
        )
        conn.exec_driver_sql(
            "REVOKE EXECUTE ON FUNCTION audit_archive_event(bytea,uuid,text,boolean,uuid,uuid,uuid) FROM "
            + role
        )
    response = {"list": post_catalog, "download": post_download, "ask": post_ask}[path](
        lab
    )
    assert response.status_code == 503 and set(response.json()) == {"error"}
    assert "content-disposition" not in response.headers
    assert response.headers["cache-control"] == "no-store" and not archive_access_rows(
        lab
    )


@pytest.mark.parametrize(
    "case",
    [
        "unknown",
        "wrong_pair",
        "foreign_site",
        "no_ai",
        "injected_denial",
        "upload_success",
        "wrong_context",
    ],
)
def test_access_log_sql_rejects_unverified_metadata(download_lab, case):
    lab = download_lab
    params = {
        "token": secret_digest(lab.token),
        "context": lab.context,
        "action": "archive.download",
        "denied": False,
        "site": None,
        "doc": lab.receipt.document_id,
        "ver": lab.receipt.version_id,
    }
    params.update(
        {
            "unknown": {"action": "custom.action"},
            "wrong_pair": {"doc": uuid4()},
            "foreign_site": {"site": lab.env.ids.pola},
            "no_ai": {"action": "archive.ask"},
            "injected_denial": {"denied": True},
            "upload_success": {"action": "archive.upload"},
            "wrong_context": {"context": uuid4()},
        }[case]
    )
    with lab.env.runtime.begin() as conn:
        assert (
            conn.scalar(
                sa.text(
                    "SELECT audit_archive_event(:token,:context,:action,:denied,:site,:doc,:ver)"
                ),
                params,
            )
            is False
        )
    assert not archive_access_rows(lab)


def test_access_log_downgrade_preserves_events(download_lab):
    lab = download_lab
    assert post_download(lab).status_code == 200
    with (
        pytest.raises(DBAPIError, match="Authentication history exists"),
        lab.env.owner.begin() as conn,
    ):
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "0013")
    (event,) = archive_access_rows(lab)
    assert event.resource_id == lab.receipt.version_id


def auth_history(env):
    with Session(env.owner) as session:
        return session.execute(
            sa.select(AuthenticationEvent.action, AuthenticationEvent.user_id).order_by(
                AuthenticationEvent.occurred_at, AuthenticationEvent.id
            )
        ).all()


def test_auth_log_http_lifecycle(
    isolated_runtime,
    auth_http_client,
    auth_http_config,
    monkeypatch,
    demo_login_signing_key,
):
    env, client = isolated_runtime, auth_http_client
    start = http_begin(client)
    fake_login_provider(monkeypatch, auth_http_config, start, demo_login_signing_key)
    response = http_complete(client, start, auth_http_config)
    token = response.cookies[SESSION_COOKIE]
    assert client.get("/auth/session").status_code == 200
    assert (
        client.post(
            "/auth/logout", headers={"Origin": "https://app.demo.invalid"}
        ).status_code
        == 204
    )
    assert not revoke_session(env.runtime, token)
    assert purge_authentication(env.runtime) == PurgeCounts(0, 1)
    assert auth_history(env) == [
        ("login.started", None),
        ("session.issued", env.ids.marta),
        ("session.revoked", env.ids.marta),
    ]
    assert not audit_rows(env)


@pytest.mark.parametrize(
    "reason", ["malformed", "binding", "issuer", "unregistered", "replay", "outage"]
)
def test_auth_log_failed_callback_is_anonymous(
    isolated_runtime, login_config, monkeypatch, demo_login_signing_key, reason
):
    env, config = isolated_runtime, login_config
    start = start_login(env.runtime, config)
    fake_login_provider(
        monkeypatch,
        config,
        start,
        demo_login_signing_key,
        outage=reason == "outage",
        claims_overrides={"sub": "Unknown"} if reason == "unregistered" else {},
    )
    query = login_query(start, config)
    binding = start.browser_binding
    expected = [("login.started", None)]
    if reason == "malformed":
        query = "code=private-value"
    elif reason == "binding":
        binding = new_secret()
    elif reason == "issuer":
        query = login_query(start, config, iss="https://other.invalid")
    elif reason == "replay":
        complete_login(env.runtime, config, raw_query=query, browser_binding=binding)
        expected.append(("session.issued", env.ids.marta))
    with pytest.raises(LoginError):
        complete_login(env.runtime, config, raw_query=query, browser_binding=binding)
    assert auth_history(env) == expected + [("callback.failed", None)]
    assert not audit_rows(env)


def test_auth_log_company_review_sees_no_identity_history(isolated_runtime):
    env = isolated_runtime
    business_grant(env, "audit.read")
    begin_login(env.runtime)
    token = login_as_marta(env)
    context = choose(env, token)
    (selection,) = recent_activity(env.runtime, token, context)
    assert selection["action"] == "company.select"
    assert auth_history(env) == [
        ("login.started", None),
        ("session.issued", env.ids.marta),
    ]


def test_auth_log_schema_is_minimal_and_private(migrated):
    conn, _ = migrated
    assert {c["name"] for c in sa.inspect(conn).get_columns("auth_events")} == {
        "id",
        "occurred_at",
        "action",
        "user_id",
    }
    assert conn.scalar(sa.text("""
        SELECT relrowsecurity AND NOT EXISTS (
            SELECT 1 FROM pg_policy WHERE polrelid = c.oid
        ) FROM pg_class c WHERE oid = 'auth_events'::regclass
    """))


@pytest.mark.parametrize(
    "action,identified",
    [
        ("login.started", True),
        ("callback.failed", True),
        ("session.issued", False),
        ("session.revoked", False),
        ("free-text", False),
    ],
)
def test_auth_log_rejects_invalid_shapes(migrated, action, identified):
    conn, _ = migrated
    with pytest.raises(IntegrityError) as error, conn.begin_nested():
        conn.execute(
            sa.insert(AuthenticationEvent).values(
                action=action, user_id=uuid4() if identified else None
            )
        )
    assert error.value.orig.diag.constraint_name == "ck_auth_event_shape"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM auth_events",
        "INSERT INTO auth_events (action) VALUES ('login.started')",
        "UPDATE auth_events SET action='login.started'",
        "DELETE FROM auth_events",
        "TRUNCATE auth_events",
    ],
)
def test_auth_log_runtime_cannot_read_or_rewrite_history(isolated_runtime, sql):
    with pytest.raises(DBAPIError) as error, isolated_runtime.runtime.begin() as conn:
        conn.exec_driver_sql(sql)
    assert error.value.orig.sqlstate == "42501"


def test_auth_log_runtime_rejects_accidental_column_grant(isolated_runtime):
    env = isolated_runtime
    with env.owner.begin() as conn:
        role = conn.dialect.identifier_preparer.quote_identifier(
            env.runtime.url.username
        )
        conn.exec_driver_sql(f"GRANT SELECT (user_id) ON auth_events TO {role}")
    with pytest.raises(RuntimeError, match="audit history"):
        begin_login(env.runtime)


def test_auth_log_rollback_keeps_session_live(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.runtime.connect() as conn:
        assert conn.scalar(
            sa.text("SELECT auth_revoke_session(:token)"),
            {"token": secret_digest(token)},
        )
        conn.rollback()
    assert authenticate_session(env.runtime, token) == env.ids.marta
    assert auth_history(env) == [("session.issued", env.ids.marta)]


def test_auth_log_failed_write_blocks_session_and_attempt_but_allows_logout(
    isolated_runtime,
):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.owner.begin() as conn:
        conn.exec_driver_sql(
            "ALTER TABLE auth_events ADD CONSTRAINT lab_outage CHECK (false) NOT VALID"
        )
    with pytest.raises(IntegrityError):
        begin_login(env.runtime)
    with pytest.raises(IntegrityError):
        login_as_marta(env)
    assert revoke_session(env.runtime, token)
    assert authenticate_session(env.runtime, token) is None
    with env.owner.connect() as conn:
        assert conn.scalar(sa.text("SELECT count(*) FROM auth_sessions")) == 1
        assert conn.scalar(sa.text("SELECT count(*) FROM auth_login_attempts")) == 0
    assert auth_history(env) == [("session.issued", env.ids.marta)]


def test_auth_log_anonymous_history_blocks_downgrade(migrated):
    conn, cfg = migrated
    conn.execute(sa.text("SELECT auth_log_denial()"))
    with (
        pytest.raises(DBAPIError, match="Authentication history exists"),
        conn.begin_nested(),
    ):
        command.downgrade(cfg, "0014")
    assert conn.scalar(sa.text("SELECT action FROM auth_events")) == "callback.failed"


@pytest.mark.parametrize(
    "revision,action,target,match",
    [
        ("0013", "archive.ready", "0009", "Audit history exists"),
        ("0014", "archive.download", "0013", "ck_audit_before_archive"),
    ],
)
def test_auth_log_legacy_downgrade_guards(migrated, revision, action, target, match):
    # Exercise the older guards without an earlier refusal from migration 0015.
    conn, cfg = migrated
    command.downgrade(cfg, revision)
    resource = uuid4()
    conn.execute(
        sa.insert(AuditEvent).values(
            company_id=uuid4(),
            user_id=uuid4(),
            resource_id=resource,
            action=action,
            outcome="success",
        )
    )
    with pytest.raises(DBAPIError, match=match), conn.begin_nested():
        command.downgrade(cfg, target)
    assert conn.scalar(sa.select(AuditEvent.resource_id)) == resource


def test_auth_log_busy_table_does_not_prevent_revocation(isolated_runtime):
    env = isolated_runtime
    token = login_as_marta(env)
    with env.owner.begin() as conn:
        conn.exec_driver_sql("LOCK TABLE auth_events IN SHARE MODE")
        with env.runtime.begin() as runtime:
            runtime.exec_driver_sql("SET LOCAL statement_timeout = '4s'")
            assert runtime.scalar(
                sa.text("SELECT auth_revoke_session(:token)"),
                {"token": secret_digest(token)},
            )
    assert authenticate_session(env.runtime, token) is None
    assert auth_history(env) == [("session.issued", env.ids.marta)]


def test_auth_log_failed_denial_write_returns_generic_error(
    isolated_runtime, auth_http_client
):
    env, client = isolated_runtime, auth_http_client
    http_begin(client)
    with env.owner.begin() as conn:
        conn.exec_driver_sql(
            "ALTER TABLE auth_events ADD CONSTRAINT lab_outage CHECK (action <> 'callback.failed')"
        )
    response = client.get("/auth/callback?code=private-value")
    assert response.status_code == 303
    assert response.headers["location"] == "https://app.demo.invalid/auth/unavailable"
    assert SESSION_COOKIE not in response.cookies
    assert_no_issued_sessions(env)
    assert auth_history(env) == [("login.started", None)]


def business_events(env):
    return [
        row
        for row in audit_rows(env)
        if row.action.startswith(("assistant.", "documents."))
        or (row.action == "company.select" and row.outcome == "denied")
    ]


@pytest.mark.parametrize(
    "path,action",
    [
        ("/generate", "assistant.generate"),
        ("/documents/upload", "documents.upload"),
        ("/rag/ask", "documents.ask"),
    ],
)
@pytest.mark.parametrize("allowed", [True, False])
def test_business_log_operation_outcome(
    isolated_runtime, business_http, path, action, allowed
):
    env, state = isolated_runtime, business_http
    if allowed:
        business_grant(
            env,
            "assistant.generate",
            "documents.upload",
            "documents.read",
            "documents.ask",
        )
    context = choose(env, state.token)
    response = state.client.post(
        path,
        headers={"X-Eporedia-Context": str(context)},
        json={"prompt": "private prompt"},
    )
    assert response.status_code == (200 if allowed else 403)
    assert len(state.calls) == int(allowed)
    (event,) = business_events(env)
    assert (event.action, event.outcome) == (action, "success" if allowed else "denied")
    assert event.company_id == event.resource_id == env.ids.a
    assert event.user_id == env.ids.marta
    assert (
        event.site_id
        is event.agent_id
        is event.delegation_id
        is event.draft_id
        is event.approval_id
        is None
    )
    assert "private prompt" not in str(vars(event))
    assert state.token not in str(vars(event))


@pytest.mark.parametrize(
    "path,action",
    [
        ("/generate", "assistant.check"),
        ("/documents/upload", "documents.upload_check"),
        ("/rag/ask", "documents.ask_check"),
    ],
)
@pytest.mark.parametrize("allowed", [True, False])
def test_business_log_preflight_only_on_refusal(
    isolated_runtime, business_http, path, action, allowed
):
    env, state = isolated_runtime, business_http
    if allowed:
        business_grant(
            env,
            "assistant.generate",
            "documents.upload",
            "documents.read",
            "documents.ask",
        )
    context = choose(env, state.token)
    response = state.client.post(
        "/business/check",
        headers={"X-Eporedia-Context": str(context), "X-Eporedia-Operation": path},
    )
    assert response.status_code == (204 if allowed else 403)
    assert not state.calls
    assert [(r.action, r.outcome) for r in business_events(env)] == (
        [] if allowed else [(action, "denied")]
    )


def test_business_log_failed_switch_does_not_store_requested_company(
    isolated_runtime, business_http
):
    env, state = isolated_runtime, business_http
    context = choose(env, state.token)
    unknown = uuid4()
    response = state.client.post(
        "/business/select",
        headers={
            "X-Eporedia-Context": str(context),
            "X-Eporedia-Company": str(unknown),
        },
    )
    assert response.status_code == 403
    (event,) = business_events(env)
    assert event.action == "company.select" and event.outcome == "denied"
    assert event.company_id == event.resource_id == env.ids.a
    assert str(unknown) not in str(vars(event))


def test_business_log_unselected_and_stale_contexts_never_receive_events(
    isolated_runtime, business_http
):
    env, state = isolated_runtime, business_http
    initial = company_options(env.runtime, state.token)[0]["context"]
    assert (
        state.client.post(
            "/business/select",
            headers={"X-Eporedia-Context": initial, "X-Eporedia-Company": str(uuid4())},
        ).status_code
        == 403
    )
    a = choose(env, state.token)
    b = choose(env, state.token, env.ids.b)
    for context in (initial, a, str(uuid4())):
        assert (
            state.client.post(
                "/generate", headers={"X-Eporedia-Context": str(context)}, json={}
            ).status_code
            == 403
        )
    assert not business_events(env)
    assert (
        state.client.post(
            "/generate", headers={"X-Eporedia-Context": str(b)}, json={}
        ).status_code
        == 403
    )
    (event,) = business_events(env)
    assert event.company_id == event.resource_id == env.ids.b


def test_business_log_invalid_body_not_a_success(isolated_runtime, business_http):
    env, state = isolated_runtime, business_http
    business_grant(env, "assistant.generate")
    context = choose(env, state.token)
    response = state.client.post(
        "/generate",
        headers={"X-Eporedia-Context": str(context)},
        json="private invalid body",
    )
    assert response.status_code == 422
    assert not business_events(env) and not state.calls


def test_business_log_write_failure_blocks_answer(isolated_runtime, business_http):
    env, state = isolated_runtime, business_http
    business_grant(env, "assistant.generate")
    context = choose(env, state.token)
    with env.owner.begin() as conn:
        conn.exec_driver_sql(
            "ALTER TABLE audit_events ADD CONSTRAINT lab_outage CHECK (action <> 'assistant.generate')"
        )
    response = state.client.post(
        "/generate", headers={"X-Eporedia-Context": str(context)}, json={}
    )
    assert response.status_code == 503
    assert len(state.calls) == 1 and "private result" not in response.text
    assert not business_events(env)


@pytest.mark.parametrize("change", ["switch", "grant"])
def test_business_log_rechecks_authority_before_commit(
    isolated_runtime, business_http, monkeypatch, change
):
    import backend.app.business_app as business

    env, state = isolated_runtime, business_http
    business_grant(env, "assistant.generate")
    context = choose(env, state.token)
    original = business.record_business_access

    def intercepted(*args, **kwargs):
        if not kwargs.get("denied"):
            if change == "switch":
                choose(env, state.token, env.ids.b)
            else:
                business_grant(env, "documents.read")
        return original(*args, **kwargs)

    monkeypatch.setattr(business, "record_business_access", intercepted)
    response = state.client.post(
        "/generate", headers={"X-Eporedia-Context": str(context)}, json={}
    )
    assert response.status_code == 403
    assert len(state.calls) == 1 and "private result" not in response.text
    assert not business_events(env)


@pytest.mark.parametrize(
    "action,scope",
    [
        ("assistant.generate", "none"),
        ("assistant.generate", "site"),
        ("documents.upload", "partial"),
        ("documents.ask", "partial"),
        ("assistant.check", "company"),
        ("company.select", "company"),
        ("arbitrary", "company"),
    ],
)
def test_business_log_sql_rejects_forged_success(isolated_runtime, action, scope):
    env = isolated_runtime
    if scope == "site":
        business_grant(env, "assistant.generate", role=env.ids.mover)
    elif scope == "partial":
        business_grant(env, "documents.upload")
    elif scope == "company":
        business_grant(
            env,
            "assistant.generate",
            "documents.upload",
            "documents.read",
            "documents.ask",
        )
    token = login_as_marta(env)
    context = choose(env, token)
    with pytest.raises(PermissionError):
        record_business_access(env.runtime, token, context, action)
    assert not business_events(env)


def test_business_log_function_is_private(isolated_runtime):
    env = isolated_runtime
    with env.owner.connect() as conn:
        row = conn.execute(sa.text("""
            SELECT p.prosecdef, p.proconfig,
                EXISTS (SELECT 1 FROM aclexplode(p.proacl) a
                WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
            FROM pg_proc p WHERE oid='audit_business_event(bytea,uuid,text,boolean)'::regprocedure
        """)).one()
        assert row[0] and "search_path=pg_catalog, pg_temp" in row[1] and not row[2]


def test_business_log_downgrade_preserves_history(migrated):
    conn, cfg = migrated
    company = uuid4()
    conn.execute(
        sa.insert(AuditEvent).values(
            company_id=company,
            user_id=uuid4(),
            resource_id=company,
            action="assistant.generate",
            outcome="success",
        )
    )
    with (
        pytest.raises(IntegrityError, match="ck_audit_before_business"),
        conn.begin_nested(),
    ):
        command.downgrade(cfg, "0015")
    assert conn.scalar(sa.select(AuditEvent.action)) == "assistant.generate"


def audit_request(state, context, **options):
    headers = {"X-Eporedia-Context": str(context), **options.pop("headers", {})}
    return state.client.post("/audit/recent", headers=headers, **options)


def test_review_http_company_only_and_logs_each_read(isolated_runtime, business_http):
    env, state = isolated_runtime, business_http
    business_grant(env, "audit.read")
    choose(env, state.token, env.ids.b)
    context = choose(env, state.token)
    response = audit_request(state, context)
    assert response.status_code == 200 and not state.calls
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-eporedia-protected"] == "1"
    assert set(response.json()) == {"context", "events"}
    assert response.json()["context"] == str(context)
    (event,) = response.json()["events"]
    assert set(event) == {
        "id",
        "occurred_at",
        "company_id",
        "site_id",
        "user_id",
        "action",
        "outcome",
        "resource_id",
    }
    assert event["company_id"] == str(env.ids.a)
    assert event["user_id"] == str(env.ids.marta)
    assert event["action"] == "company.select"
    assert state.token not in response.text and str(env.ids.b) not in response.text
    second = audit_request(state, context).json()["events"]
    assert [row["action"] for row in second] == ["audit.read", "company.select"]
    assert sum(row.action == "audit.read" for row in audit_rows(env)) == 2


@pytest.mark.parametrize("scope", ["none", "export", "site", "other"])
def test_review_http_requires_company_read_grant(
    isolated_runtime, business_http, scope
):
    env, state = isolated_runtime, business_http
    if scope == "export":
        business_grant(env, "audit.export")
    elif scope != "none":
        business_grant(
            env,
            "audit.read",
            role=env.ids.mover if scope == "site" else env.ids.reviewer,
        )
    context = choose(env, state.token)
    response = audit_request(state, context)
    assert response.status_code == 403 and "events" not in response.json()
    assert [(row.action, row.outcome) for row in audit_rows(env)] == [
        ("company.select", "success"),
        ("audit.read", "denied"),
    ]


@pytest.mark.parametrize("change", ["switch", "logout", "revision"])
def test_review_http_rejects_stale_requests(isolated_runtime, business_http, change):
    env, state = isolated_runtime, business_http
    business_grant(env, "audit.read")
    context = choose(env, state.token)
    if change == "switch":
        choose(env, state.token, env.ids.b)
    elif change == "logout":
        revoke_session(env.runtime, state.token)
    else:
        business_grant(env, "assistant.generate")
    response = audit_request(state, context)
    assert response.status_code == (401 if change == "logout" else 403)
    assert "events" not in response.json()
    assert all(row.action == "company.select" for row in audit_rows(env))


@pytest.mark.parametrize(
    "headers,status",
    [
        ({"Origin": "https://other.invalid"}, 403),
        ({"X-Eporedia-Company": str(uuid4())}, 403),
        ({"X-Eporedia-Site": str(uuid4())}, 400),
        ({"X-Eporedia-Context": "bad"}, 403),
        ({"Cookie": ""}, 401),
    ],
)
def test_review_http_rejects_untrusted_inputs(
    isolated_runtime, business_http, headers, status
):
    env, state = isolated_runtime, business_http
    business_grant(env, "audit.read")
    context = choose(env, state.token)
    assert audit_request(state, context, headers=headers).status_code == status
    assert len(audit_rows(env)) == 1 and not state.calls


def test_review_http_no_body_query_or_get(isolated_runtime, business_http):
    env, state = isolated_runtime, business_http
    business_grant(env, "audit.read")
    context = choose(env, state.token)
    assert (
        audit_request(state, context, json={"company": str(env.ids.b)}).status_code
        == 400
    )
    assert audit_request(state, context, params={"q": "test"}).status_code == 400
    assert state.client.get("/audit/recent").status_code == 404
    assert len(audit_rows(env)) == 1


def test_review_http_write_failure_withholds_history(isolated_runtime, business_http):
    env, state = isolated_runtime, business_http
    business_grant(env, "audit.read")
    context = choose(env, state.token)
    with env.owner.begin() as conn:
        conn.exec_driver_sql(
            "ALTER TABLE audit_events ADD CONSTRAINT lab_outage CHECK (action <> 'audit.read')"
        )
    response = audit_request(state, context)
    assert response.status_code == 503 and "events" not in response.json()
    assert "company.select" not in response.text and state.token not in response.text
