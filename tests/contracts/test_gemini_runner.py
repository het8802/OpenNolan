from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from lib.providers.gemini import GeminiProvider


class FakeAuth:
    def __init__(self, client):
        self._client = client
        self.list_model_calls = 0

    def status(self):
        return {"connected": True, "auth_method": "api_key"}

    def client(self):
        return self._client

    def list_models(self):
        self.list_model_calls += 1
        return [{"id": "gemini-test", "label": "Gemini Test"}]


@dataclass
class FakeCall:
    name: str
    args: dict
    id: str = "call-1"


class FakeChunk:
    def __init__(self, text="", calls=None):
        self.text = text
        self.function_calls = calls or []


class FakeModels:
    def __init__(self, rounds, delay=0):
        self.rounds = list(rounds)
        self.delay = delay
        self.requests = []

    async def generate_content_stream(self, **request):
        self.requests.append(request)
        if self.delay:
            await asyncio.sleep(self.delay)
        for chunk in self.rounds.pop(0):
            yield chunk


class FakeFiles:
    def __init__(self):
        self.uploads = []

    async def upload(self, *, file, config=None):
        self.uploads.append((str(file), config))
        return SimpleNamespace(
            name="files/video-1",
            uri="gemini://video-1",
            mime_type="video/mp4",
        )


class FakeClient:
    def __init__(self, rounds, delay=0):
        self.aio = SimpleNamespace(
            models=FakeModels(rounds, delay=delay),
            files=FakeFiles(),
        )


def _provider(tmp_path, rounds, *, delay=0, timeout_s=5, render_store=None):
    projects = tmp_path / "projects"
    project = projects / "demo"
    (project / "artifacts").mkdir(parents=True)
    client = FakeClient(rounds, delay=delay)
    provider = GeminiProvider(
        repo_root=tmp_path,
        projects_dir=projects,
        auth=FakeAuth(client),
        model="gemini-test",
        timeout_s=timeout_s,
        render_store=render_store,
    )
    return provider, client, project


def test_streams_text_and_persists_session(tmp_path):
    provider, _, project = _provider(
        tmp_path,
        [[FakeChunk("Xin chao "), FakeChunk("ban")]],
    )
    events = []

    result = asyncio.run(
        provider.run_turn("demo", "viet kich ban", on_event=lambda event: events.append(event))
    )

    assert result.text == "Xin chao ban"
    streamed = [item["text"] for event in events if event["type"] == "assistant" for item in event["items"]]
    assert streamed == ["Xin chao ", "ban"]
    history_path = next((project / ".mc").glob("gemini-*.json"))
    history = json.loads(history_path.read_text(encoding="utf-8"))
    assert history["messages"][-1] == {"role": "model", "text": "Xin chao ban"}


def test_function_call_writes_real_timeline_then_continues(tmp_path):
    provider, client, project = _provider(
        tmp_path,
        [
            [
                FakeChunk(
                    calls=[
                        FakeCall(
                            "write_project_file",
                            {
                                "path": "artifacts/edit_decisions.json",
                                "content": '{"cuts":[{"start":0,"end":1.5}]}',
                            },
                        )
                    ]
                )
            ],
            [FakeChunk("Timeline da cap nhat")],
        ],
    )

    result = asyncio.run(provider.run_turn("demo", "cat canh dau"))

    assert result.text == "Timeline da cap nhat"
    assert json.loads((project / "artifacts" / "edit_decisions.json").read_text()) == {
        "cuts": [{"start": 0, "end": 1.5}]
    }
    assert len(client.aio.models.requests) == 2


def test_uploaded_video_is_sent_through_gemini_files_api(tmp_path):
    provider, client, project = _provider(tmp_path, [[FakeChunk("Da phan tich")]])
    video = project / "assets" / "video" / "clip.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    prompt = f"phan tich\n\n[MENTIONED PROJECT ASSETS:\n - clip.mp4\n   {video.resolve()}]"

    asyncio.run(provider.run_turn("demo", prompt))

    assert client.aio.files.uploads[0][0] == str(video.resolve())
    user_content = client.aio.models.requests[0]["contents"][-1]
    assert user_content.parts[1].file_data.file_uri == "gemini://video-1"


def test_turn_timeout_is_reported_without_leaking_prompt(tmp_path):
    provider, _, _ = _provider(
        tmp_path,
        [[FakeChunk("late")]],
        delay=0.1,
        timeout_s=0.01,
    )

    with pytest.raises(TimeoutError, match="Gemini request timed out"):
        asyncio.run(provider.run_turn("demo", "private product details"))


def test_function_round_limit_stops_an_infinite_tool_loop(tmp_path):
    calls = [[FakeChunk(calls=[FakeCall("list_project_files", {})])] for _ in range(3)]
    provider, _, _ = _provider(tmp_path, calls)
    provider.max_tool_rounds = 2

    with pytest.raises(RuntimeError, match="tool-call limit"):
        asyncio.run(provider.run_turn("demo", "loop"))


def test_model_selection_reuses_the_cached_live_model_list(tmp_path):
    provider, _, _ = _provider(tmp_path, [[FakeChunk("ok")]])

    provider.status()
    asyncio.run(provider.set_model("demo", "gemini-test"))

    assert provider.auth.list_model_calls == 1
    assert provider._models["demo"] == "gemini-test"


def test_agent_cannot_read_secret_files_or_inherit_secret_environment(tmp_path, monkeypatch):
    provider, _, _ = _provider(tmp_path, [[FakeChunk("ok")]])
    (tmp_path / ".env").write_text("GEMINI_API_KEY=secret", encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.setenv("PATH", "safe-path")

    read = asyncio.run(
        provider._tool("demo", "read_workspace_file", {"path": ".env"})
    )
    command = asyncio.run(
        provider._tool("demo", "run_command", {"command": "type .env"})
    )

    assert read == {
        "success": False,
        "error": "credential files cannot be read by the agent",
    }
    assert command == {
        "success": False,
        "error": "commands cannot read credential files",
    }
    command_env = provider._tool_executor.safe_command_env()
    assert "GEMINI_API_KEY" not in command_env
    assert command_env["PATH"] == "safe-path"


def test_gemini_render_tool_uses_the_shared_editor_render_store(tmp_path):
    render_store = object()
    provider, _, _ = _provider(
        tmp_path,
        [[FakeChunk("ok")]],
        render_store=render_store,
    )

    assert provider._tools.render_store is render_store
