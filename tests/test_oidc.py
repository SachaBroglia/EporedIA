"""Offline OIDC verification cases using disposable, locally generated keys."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from backend.app.auth.oidc import (
    IdentityVerificationError,
    LoginChallenge,
    VerifiedIdentity,
    new_login_challenge,
    verify_id_token,
)

ISSUER = "https://identity.example.invalid/realms/eporedia"
CLIENT = "eporedia-web"
NONCE = "integration-test-only-nonce-0123456789"


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def jwks(signing_key):
    key = jwt.algorithms.RSAAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    key.update(kid="demo-key", alg="RS256", use="sig")
    return {"keys": [key]}


@pytest.fixture
def claims():
    now = int(time.time())
    return {
        "iss": ISSUER,
        "sub": "Marta",
        "aud": CLIENT,
        "iat": now,
        "exp": now + 300,
        "nonce": NONCE,
    }


def signed(signing_key, claims, **headers):
    return jwt.encode(
        claims,
        signing_key,
        algorithm="RS256",
        headers={"kid": "demo-key", **headers},
    )


def verify(token, jwks, **overrides):
    options = {
        "issuer": ISSUER,
        "client_id": CLIENT,
        "expected_nonce": NONCE,
        "trusted_jwks": jwks,
    }
    return verify_id_token(token, **(options | overrides))


@pytest.mark.parametrize("aud", [CLIENT, [CLIENT]])
def test_valid_identity_preserves_exact_subject_and_ignores_roles(
    signing_key, jwks, claims, aud
):
    claims.update(
        aud=aud,
        azp=CLIENT,
        company_id="untrusted-company",
        roles=["administrator"],
        auth_time=claims["iat"] - 60,
    )
    verified = verify(signed(signing_key, claims), jwks)
    assert verified == VerifiedIdentity(ISSUER, "Marta", claims["auth_time"])
    assert not hasattr(verified, "roles")
    assert not hasattr(verified, "company_id")


def test_optional_authentication_time(signing_key, jwks, claims):
    assert verify(signed(signing_key, claims), jwks).authenticated_at is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("iss", ISSUER + "/"),
        ("aud", "different-client"),
        ("aud", [CLIENT, "untrusted-client"]),
        ("azp", "different-client"),
        ("nonce", "wrong-nonce"),
        ("nonce", 123),
        ("sub", ""),
        ("sub", " "),
        ("sub", "Márta"),
        ("sub", "x" * 256),
        ("iat", "123"),
        ("iat", True),
        ("exp", "123"),
        ("exp", True),
        ("nbf", "123"),
        ("auth_time", "123"),
        ("auth_time", True),
        ("auth_time", -1),
    ],
)
def test_invalid_claims_rejected(signing_key, jwks, claims, field, value):
    claims[field] = value
    with pytest.raises(IdentityVerificationError, match="Invalid ID token"):
        verify(signed(signing_key, claims), jwks)


@pytest.mark.parametrize("missing", ["iss", "sub", "aud", "exp", "iat", "nonce"])
def test_missing_required_claim_rejected(signing_key, jwks, claims, missing):
    del claims[missing]
    with pytest.raises(IdentityVerificationError):
        verify(signed(signing_key, claims), jwks)


@pytest.mark.parametrize(
    "scenario",
    [
        "expired",
        "future_iat",
        "stale_iat",
        "long_lifetime",
        "nbf_future",
        "future_auth_time",
        "exp_before_iat",
        "non_integer_exp",
        "non_integer_iat",
    ],
)
def test_time_constraints(signing_key, jwks, claims, scenario):
    now = claims["iat"]
    updates = {
        "expired": {"iat": now - 200, "exp": now - 60},
        "future_iat": {"iat": now + 120, "exp": now + 300},
        "stale_iat": {"iat": now - 400, "exp": now + 100},
        "long_lifetime": {"exp": now + 601},
        "nbf_future": {"nbf": now + 120},
        "future_auth_time": {"auth_time": now + 120},
        "exp_before_iat": {"exp": now - 1},
        "non_integer_exp": {"exp": now + 300.5},
        "non_integer_iat": {"iat": now + 0.5},
    }
    claims.update(updates[scenario])
    with pytest.raises(IdentityVerificationError):
        verify(signed(signing_key, claims), jwks)


@pytest.mark.parametrize(
    "headers",
    [
        {"kid": "unknown"},
        {"typ": "at+jwt"},
        {"typ": "application/at+jwt"},
        {"jku": "https://untrusted.invalid/keys"},
        {"jwk": {"kty": "oct", "k": "fake"}},
        {"x5u": "https://untrusted.invalid/cert"},
        {"crit": ["unknown"]},
    ],
)
def test_untrusted_or_wrong_type_headers_rejected(signing_key, jwks, claims, headers):
    with pytest.raises(IdentityVerificationError):
        verify(signed(signing_key, claims, **headers), jwks)


@pytest.mark.parametrize("algorithm,key", [("none", None), ("HS256", "Z" * 40)])
def test_wrong_algorithms_rejected(claims, jwks, algorithm, key):
    token = jwt.encode(claims, key, algorithm=algorithm, headers={"kid": "demo-key"})
    with pytest.raises(IdentityVerificationError):
        verify(token, jwks)


def test_wrong_signature_rejected(jwks, claims):
    different = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(IdentityVerificationError):
        verify(signed(different, claims), jwks)


def test_duplicate_trusted_kid_rejected(signing_key, jwks, claims):
    jwks["keys"].append(jwks["keys"][0].copy())
    with pytest.raises(IdentityVerificationError):
        verify(signed(signing_key, claims), jwks)


@pytest.mark.parametrize(
    "change",
    [
        {"use": "enc"},
        {"alg": "HS256"},
        {"key_ops": ["encrypt"]},
        {"n": "broken"},
        {"d": "private-material"},
    ],
)
def test_unsuitable_jwk_rejected(signing_key, jwks, claims, change):
    jwks["keys"][0].update(change)
    with pytest.raises(IdentityVerificationError):
        verify(signed(signing_key, claims), jwks)


def test_invalid_or_oversized_token_rejected(jwks):
    for token in ("", "not-a-token", "x" * 16_385):
        with pytest.raises(IdentityVerificationError):
            verify(token, jwks)


@pytest.mark.parametrize(
    "issuer",
    [
        "http://identity.example.invalid",
        "https://user@identity.example.invalid",
        ISSUER + "?query",
        ISSUER + "#fragment",
        "",
    ],
)
def test_invalid_issuer_configuration(signing_key, claims, jwks, issuer):
    with pytest.raises(ValueError, match="HTTPS issuer"):
        verify(signed(signing_key, claims), jwks, issuer=issuer)


def test_server_nonce_must_be_present(signing_key, claims, jwks):
    with pytest.raises(ValueError, match="server-generated"):
        verify(signed(signing_key, claims), jwks, expected_nonce="")


def test_independent_login_challenge_values():
    first = new_login_challenge()
    second = new_login_challenge()
    assert (
        len(
            {
                first.state,
                first.nonce,
                first.code_verifier,
                second.state,
                second.nonce,
                second.code_verifier,
            }
        )
        == 6
    )
    assert all(
        len(value) >= 43 for value in (first.state, first.nonce, first.code_verifier)
    )
    assert first.state not in repr(first)
    assert first.code_verifier not in repr(first)


def test_pkce_s256_reference_vector():
    challenge = LoginChallenge(
        state="test-only",
        nonce="test-only",
        code_verifier="dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk",
    )
    assert challenge.code_challenge == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
