from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.security.authentication import (
    AccessTokenVerificationError,
    JWTAccessTokenVerifier,
)


def _token(*, audience: str = "dataops-api") -> tuple[str, object]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "operator-1",
            "iss": "https://issuer.example.test",
            "aud": audience,
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    return token, private_key.public_key()


def _verifier(public_key: object) -> JWTAccessTokenVerifier:
    jwks_client = SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=public_key)
    )
    return JWTAccessTokenVerifier(
        jwks_url="https://issuer.example.test/.well-known/jwks.json",
        issuer="https://issuer.example.test",
        audience="dataops-api",
        jwks_client=jwks_client,
    )


def test_jwt_verifier_checks_signature_issuer_audience_and_actor() -> None:
    token, public_key = _token()

    actor = _verifier(public_key).verify(token)

    assert actor.actor_id == "operator-1"


def test_jwt_verifier_rejects_wrong_audience() -> None:
    token, public_key = _token(audience="different-api")

    with pytest.raises(AccessTokenVerificationError):
        _verifier(public_key).verify(token)
