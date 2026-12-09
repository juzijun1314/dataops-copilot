"""Container/API composition root with explicit external adapters."""

from app.clients.embedding_client import OpenAICompatibleEmbeddingProvider
from app.core.settings import get_settings, validate_api_startup
from app.main import create_app
from app.security.authentication import (
    AuthenticatedActor,
    JWTAccessTokenVerifier,
    StaticAccessTokenVerifier,
)


settings = get_settings()
validate_api_startup(settings)
auth_jwt_values = (
    settings.auth_jwks_url,
    settings.auth_issuer,
    settings.auth_audience,
)
if any(auth_jwt_values) and not all(auth_jwt_values):
    raise RuntimeError(
        "AUTH_JWKS_URL, AUTH_ISSUER, and AUTH_AUDIENCE must be configured together"
    )
if all(auth_jwt_values):
    token_verifier = JWTAccessTokenVerifier(
        jwks_url=settings.auth_jwks_url,
        issuer=settings.auth_issuer,
        audience=settings.auth_audience,
        actor_claim=settings.auth_actor_claim,
    )
elif settings.local_access_token:
    token_verifier = StaticAccessTokenVerifier(
        {settings.local_access_token: AuthenticatedActor(actor_id="local-user")}
    )
else:
    token_verifier = None
embedding_provider = (
    OpenAICompatibleEmbeddingProvider(
        base_url=settings.embedding_base_url,
        model=settings.embedding_model,
        api_key=settings.embedding_api_key,
    )
    if settings.embedding_base_url and settings.embedding_model
    else None
)

app = create_app(
    settings=settings,
    token_verifier=token_verifier,
    embedding_provider=embedding_provider,
    embedding_model_name=settings.embedding_model or "unconfigured",
)


__all__ = ["app"]
