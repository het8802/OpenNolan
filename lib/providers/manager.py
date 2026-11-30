from __future__ import annotations

from typing import Any, Iterable, Optional

from lib.providers.base import AIProvider, EventHandler, ProviderUnavailable


class AIProviderManager:
    def __init__(
        self,
        providers: Iterable[AIProvider],
        *,
        default_provider: Optional[str] = None,
    ) -> None:
        self._providers = {provider.provider_id: provider for provider in providers}
        self._preferred = default_provider
        self._active_by_project: dict[str, str] = {}

    @property
    def default_provider_id(self) -> Optional[str]:
        if self._is_ready(self._preferred):
            return self._preferred
        for provider_id in ("gemini", "gemini_api", "claude"):
            if self._is_ready(provider_id):
                return provider_id
        for provider_id in self._providers:
            if self._is_ready(provider_id):
                return provider_id
        return None

    def _is_ready(self, provider_id: Optional[str]) -> bool:
        if not provider_id or provider_id not in self._providers:
            return False
        return bool(self._providers[provider_id].status().get("configured"))

    def set_default(self, provider_id: str) -> None:
        if provider_id not in self._providers:
            raise ProviderUnavailable(f"Unknown AI provider: {provider_id}")
        self._preferred = provider_id

    def status(self) -> dict[str, Any]:
        providers = {
            provider_id: provider.status()
            for provider_id, provider in self._providers.items()
        }
        default = self.default_provider_id
        return {
            "mode": "ai" if default else "local",
            "default_provider": default,
            "editor_available": True,
            "providers": providers,
        }

    def _provider(self, project_id: str, provider_id: Optional[str] = None) -> AIProvider:
        selected = provider_id or self._active_by_project.get(project_id) or self.default_provider_id
        if not self._is_ready(selected):
            raise ProviderUnavailable(
                "Connect an AI provider in Settings > AI Providers. "
                "The video editor remains available without AI."
            )
        self._active_by_project[project_id] = str(selected)
        return self._providers[str(selected)]

    async def run_turn(
        self,
        project_id: str,
        message: str,
        *,
        provider_id: Optional[str] = None,
        on_event: Optional[EventHandler] = None,
        session_id: Optional[str] = None,
    ) -> Any:
        provider = self._provider(project_id, provider_id)
        return await provider.run_turn(
            project_id,
            message,
            on_event=on_event,
            session_id=session_id,
        )

    async def switch_session(
        self,
        project_id: str,
        session_id: Optional[str],
        *,
        provider_id: Optional[str] = None,
    ) -> None:
        await self._provider(project_id, provider_id).switch_session(project_id, session_id)

    async def set_model(
        self,
        project_id: str,
        model: Optional[str],
        *,
        provider_id: Optional[str] = None,
    ) -> None:
        await self._provider(project_id, provider_id).set_model(project_id, model)

    async def interrupt(self, project_id: str) -> bool:
        provider_id = self._active_by_project.get(project_id)
        if not provider_id:
            return False
        return await self._providers[provider_id].interrupt(project_id)

    async def aclose(self) -> None:
        for provider in self._providers.values():
            await provider.aclose()
