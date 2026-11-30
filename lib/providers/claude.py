from __future__ import annotations

from typing import Any, Callable, Optional

from server import auth as auth_mod
from server.agent_runner import AGENT_MODELS, AgentRunner, auth_configured


class ClaudeProvider:
    provider_id = "claude"

    def __init__(
        self,
        runner: AgentRunner,
        *,
        auth_check: Callable[[], bool] = auth_configured,
        status_check: Callable[[], dict[str, Any]] = auth_mod.status,
    ):
        self.runner = runner
        self.auth_check = auth_check
        self.status_check = status_check

    def status(self) -> dict[str, Any]:
        connected = self.auth_check()
        details = self.status_check()
        return {
            "id": self.provider_id,
            "label": "Claude",
            "configured": connected,
            "connected": connected,
            **details,
            "authenticated": connected,
            "models": [{"id": model_id, "label": label} for model_id, label in AGENT_MODELS.items()],
        }

    async def run_turn(self, project_id, message, *, on_event=None, session_id=None):
        return await self.runner.run_turn(
            project_id,
            message,
            on_event=on_event,
            session_id=session_id,
        )

    async def switch_session(self, project_id, session_id):
        await self.runner.switch_session(project_id, session_id)

    async def set_model(self, project_id, model):
        await self.runner.set_model(project_id, model)

    async def interrupt(self, project_id):
        return await self.runner.interrupt(project_id)

    async def aclose(self):
        await self.runner.aclose()

    def __getattr__(self, name: str):
        return getattr(self.runner, name)
