"""Container/API composition root with explicit external adapters."""

from app.clients.embedding_client import OpenAICompatibleEmbeddingProvider
from app.core.settings import get_settings
from app.main import create_app
from app.security.authentication import (
    AuthenticatedActor,
    StaticAccessTokenVerifier,
)


settings = get_settings()
token_verifier = (
    StaticAccessTokenVerifier(
        {settings.local_access_token: AuthenticatedActor(actor_id="local-user")}
    )
    if settings.local_access_token
    else None
)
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
