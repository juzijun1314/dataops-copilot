from typing import Protocol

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


__all__ = [
    "AccessTokenVerificationError",
    "AccessTokenVerifier",
    "AuthenticatedActor",
    "StaticAccessTokenVerifier",
]
