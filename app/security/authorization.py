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


class AllowlistedAuthorizationService:
    """Fail-closed production policy backed by an explicit actor allowlist."""

    def __init__(self, actors_by_permission: dict[str, set[str]]) -> None:
        self._actors_by_permission = {
            permission: frozenset(actors)
            for permission, actors in actors_by_permission.items()
        }

    async def is_allowed(self, actor_id: str, permission: str) -> bool:
        return actor_id in self._actors_by_permission.get(permission, frozenset())


__all__ = [
    "AllowlistedAuthorizationService",
    "AuthorizationService",
    "InMemoryAuthorizationService",
]
