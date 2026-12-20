"""Pure authentication secret checks; no network or database required."""

import hashlib

import pytest

from backend.app.auth.oidc import new_login_challenge
from backend.app.auth.sessions import (
    PendingLogin,
    SessionCredential,
    new_secret,
    secret_digest,
)


def test_generated_secrets_are_independent_and_hashable():
    values = {new_secret() for _ in range(100)}
    assert len(values) == 100
    for value in values:
        assert len(value) == 43
        assert secret_digest(value) == hashlib.sha256(value.encode("ascii")).digest()


@pytest.mark.parametrize(
    "value",
    [
        None,
        42,
        False,
        b"a" * 43,
        "",
        "a" * 42,
        "a" * 44,
        "é" * 43,
        "a" * 42 + "=",
        "a" * 42 + "\n",
        "a" * 42 + " ",
        "a" * 10_000,
    ],
)
def test_malformed_secret_is_rejected(value):
    assert secret_digest(value) is None


def test_secret_wrappers_do_not_repr_sensitive_values():
    challenge = new_login_challenge()
    binding, token = new_secret(), new_secret()
    pending_repr = repr(PendingLogin(challenge, binding))
    assert all(
        value not in pending_repr
        for value in (
            challenge.state,
            challenge.nonce,
            challenge.code_verifier,
            binding,
        )
    )
    assert token not in repr(SessionCredential(token))
