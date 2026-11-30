from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from lib.providers.base import ProviderUnavailable
from lib.providers.claude import ClaudeProvider
from lib.providers.manager import AIProviderManager


@dataclass
class FakeProvider:
    provider_id: str
    ready: bool = True
    models: list[dict] = field(default_factory=list)
    calls: list[tuple] = field(default_factory=list)

    def status(self) -> dict:
        return {
            "id": self.provider_id,
            "configured": self.ready,
            "connected": self.ready,
            "models": self.models,
        }

    async def run_turn(self, project_id, message, **kwargs):
        self.calls.append(("run", project_id, message, kwargs))
        return {"provider": self.provider_id}

    async def switch_session(self, project_id, session_id):
        self.calls.append(("session", project_id, session_id))

    async def set_model(self, project_id, model):
        self.calls.append(("model", project_id, model))

    async def interrupt(self, project_id):
        self.calls.append(("interrupt", project_id))
        return True

    async def aclose(self):
        self.calls.append(("close",))


def test_gemini_is_preferred_when_no_default_is_saved():
    claude = FakeProvider("claude")
    gemini = FakeProvider("gemini")
    manager = AIProviderManager([claude, gemini])

    assert manager.default_provider_id == "gemini"
    assert manager.status()["default_provider"] == "gemini"


def test_saved_default_wins_when_it_is_connected():
    manager = AIProviderManager(
        [FakeProvider("claude"), FakeProvider("gemini")],
        default_provider="claude",
    )

    assert manager.default_provider_id == "claude"


def test_unconfigured_saved_default_falls_back_without_blocking_editor():
    manager = AIProviderManager(
        [FakeProvider("claude"), FakeProvider("gemini", ready=False)],
        default_provider="gemini",
    )

    snapshot = manager.status()
    assert manager.default_provider_id == "claude"
    assert snapshot["editor_available"] is True
    assert snapshot["providers"]["gemini"]["configured"] is False


def test_no_provider_reports_local_mode_and_chat_is_unavailable():
    manager = AIProviderManager(
        [FakeProvider("claude", ready=False), FakeProvider("gemini", ready=False)]
    )

    assert manager.status()["mode"] == "local"
    with pytest.raises(ProviderUnavailable, match="Connect an AI provider"):
        asyncio.run(manager.run_turn("p", "hello"))


def test_user_can_choose_local_mode_even_when_ai_is_connected():
    manager = AIProviderManager([FakeProvider("claude"), FakeProvider("gemini")])

    manager.set_default("local")

    assert manager.default_provider_id is None
    assert manager.status()["mode"] == "local"


def test_explicit_provider_routes_turn_session_model_and_interrupt():
    claude = FakeProvider("claude")
    gemini = FakeProvider("gemini")
    manager = AIProviderManager([claude, gemini])

    result = asyncio.run(
        manager.run_turn("p", "edit", provider_id="claude", session_id="ui-session")
    )
    asyncio.run(manager.switch_session("p", "thread-1", provider_id="claude"))
    asyncio.run(manager.set_model("p", "claude-model", provider_id="claude"))
    assert asyncio.run(manager.interrupt("p")) is True

    assert result == {"provider": "claude"}
    assert [call[0] for call in claude.calls] == ["run", "session", "model", "interrupt"]
    assert gemini.calls == []


def test_provider_switch_does_not_modify_project_files(tmp_path: Path):
    project = tmp_path / "projects" / "demo" / "artifacts"
    project.mkdir(parents=True)
    timeline = project / "edit_decisions.json"
    timeline.write_text('{"cuts":[{"start":0,"end":2}]}', encoding="utf-8")
    before = timeline.read_bytes()
    manager = AIProviderManager([FakeProvider("claude"), FakeProvider("gemini")])

    asyncio.run(manager.run_turn("demo", "one", provider_id="claude"))
    asyncio.run(manager.run_turn("demo", "two", provider_id="gemini"))

    assert timeline.read_bytes() == before


def test_claude_adapter_preserves_existing_auth_status_fields():
    provider = ClaudeProvider(
        object(),
        auth_check=lambda: True,
        status_check=lambda: {
            "authenticated": True,
            "method": "oauth",
            "needs_reauth": True,
        },
    )

    status = provider.status()

    assert status["connected"] is True
    assert status["method"] == "oauth"
    assert status["needs_reauth"] is True
