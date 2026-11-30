from typing import Protocol


class AuthorizationService(Protocol):
    async def is_allowed(self, actor_id: str, permission: str) -> bool: ...


class InMemoryAuthorizationService:
    """Mutable teaching implementation that models live permission checks."""

    def __init__(self) -> None:
        self._permissions: dict[str, set[str]] = {}

    def grant(self, actor_id: str, permission: str) -> None:
        self._permissions.setdefault(actor_id, set()).add(permission)

    def revoke(self, actor_id: str, permission: str) -> None:
        self._permissions.get(actor_id, set()).discard(permission)

    async def is_allowed(self, actor_id: str, permission: str) -> bool:
        return permission in self._permissions.get(actor_id, set())


__all__ = ["AuthorizationService", "InMemoryAuthorizationService"]
