from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional, Protocol


EventHandler = Callable[[dict[str, Any]], Awaitable[None] | None]


class ProviderUnavailable(RuntimeError):
    pass


class AIProvider(Protocol):
    provider_id: str

    def status(self) -> dict[str, Any]: ...

    async def run_turn(
        self,
        project_id: str,
        message: str,
        *,
        on_event: Optional[EventHandler] = None,
        session_id: Optional[str] = None,
    ) -> Any: ...

    async def switch_session(self, project_id: str, session_id: Optional[str]) -> None: ...

    async def set_model(self, project_id: str, model: Optional[str]) -> None: ...

    async def interrupt(self, project_id: str) -> bool: ...

    async def aclose(self) -> None: ...
