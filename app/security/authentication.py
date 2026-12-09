from typing import Any, Protocol

import jwt
from jwt import PyJWKClient

from pydantic import BaseModel, Field


class AccessTokenVerificationError(Exception):
    """The presented bearer token cannot establish an identity."""


class AuthenticatedActor(BaseModel):
    actor_id: str = Field(min_length=1, max_length=200)


class AccessTokenVerifier(Protocol):
    def verify(self, access_token: str) -> AuthenticatedActor: ...


class StaticAccessTokenVerifier:
    """Deterministic test adapter; production should verify JWT/JWKS claims."""

    def __init__(self, actors_by_token: dict[str, AuthenticatedActor]) -> None:
        self._actors_by_token = dict(actors_by_token)

    def verify(self, access_token: str) -> AuthenticatedActor:
        actor = self._actors_by_token.get(access_token)
        if actor is None:
            raise AccessTokenVerificationError("access token is invalid")
        return actor.model_copy(deep=True)


class JWTAccessTokenVerifier:
    """Verify asymmetric JWTs against an issuer's cached JWKS."""

    def __init__(
        self,
        *,
        jwks_url: str,
        issuer: str,
        audience: str,
        actor_claim: str = "sub",
        jwks_client: Any | None = None,
    ) -> None:
        if not all((jwks_url, issuer, audience, actor_claim)):
            raise ValueError("JWT verifier configuration must be complete")
        self._issuer = issuer
        self._audience = audience
        self._actor_claim = actor_claim
        self._jwks_client = jwks_client or PyJWKClient(
            jwks_url,
            cache_jwk_set=True,
            lifespan=300,
        )

    def verify(self, access_token: str) -> AuthenticatedActor:
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(access_token)
            claims = jwt.decode(
                access_token,
                signing_key.key,
                algorithms=["RS256", "ES256"],
                issuer=self._issuer,
                audience=self._audience,
                options={"require": ["exp", "iat", self._actor_claim]},
            )
            actor_id = claims.get(self._actor_claim)
            if not isinstance(actor_id, str) or not actor_id:
                raise AccessTokenVerificationError(
                    "access token actor claim is invalid"
                )
            return AuthenticatedActor(actor_id=actor_id)
        except AccessTokenVerificationError:
            raise
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise AccessTokenVerificationError(
                "access token is invalid"
            ) from exc


__all__ = [
    "AccessTokenVerificationError",
    "AccessTokenVerifier",
    "AuthenticatedActor",
    "JWTAccessTokenVerifier",
    "StaticAccessTokenVerifier",
]
