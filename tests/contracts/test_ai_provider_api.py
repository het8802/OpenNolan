from __future__ import annotations

from fastapi.testclient import TestClient

from lib.project import create_project
from server import threads as thread_store
from server.app import create_app
from server.google_auth import GoogleAuthError


CAPS = {"composition_runtimes": {}, "capabilities": [], "setup_offers": [], "runtime_warnings": []}


class FakeManager:
    def __init__(self, configured=True, *, local_default=False):
        self.configured = configured
        self.local_default = local_default
        self.calls = []

    def status(self):
        return {
            "mode": "local" if self.local_default or not self.configured else "ai",
            "default_provider": None if self.local_default else (
                "gemini" if self.configured else None
            ),
            "editor_available": True,
            "providers": {
                "gemini": {"id": "gemini", "configured": self.configured, "connected": self.configured},
                "claude": {"id": "claude", "configured": False, "connected": False},
            },
        }

    async def run_turn(self, project_id, message, **kwargs):
        self.calls.append(("run", project_id, message, kwargs))

    async def switch_session(self, project_id, session_id, **kwargs):
        self.calls.append(("session", project_id, session_id, kwargs))

    async def set_model(self, project_id, model, **kwargs):
        self.calls.append(("model", project_id, model, kwargs))

    async def interrupt(self, project_id):
        return False

    def cli_error_detail(self, detail, project_id):
        return detail


def _client(tmp_path, manager):
    app = create_app(
        projects_dir=tmp_path / "projects",
        capabilities_provider=lambda: CAPS,
        agent_runner=manager,
    )
    return TestClient(app)


def test_provider_status_keeps_editor_available_with_no_ai(tmp_path):
    response = _client(tmp_path, FakeManager(configured=False)).get("/api/ai/providers")

    assert response.status_code == 200
    assert response.json()["mode"] == "local"
    assert response.json()["editor_available"] is True


def test_chat_without_provider_returns_neutral_guidance(tmp_path):
    create_project(tmp_path / "projects", "Sky", "animated-explainer")
    response = _client(tmp_path, FakeManager(configured=False)).post(
        "/api/projects/sky/chat",
        json={"message": "hello"},
    )

    assert response.status_code == 503
    assert "AI provider" in response.json()["detail"]
    assert "Claude Code" not in response.json()["detail"]


def test_chat_routes_selected_provider_and_model(tmp_path):
    manager = FakeManager()
    create_project(tmp_path / "projects", "Sky", "animated-explainer")

    with _client(tmp_path, manager).stream(
        "POST",
        "/api/projects/sky/chat",
        json={"message": "edit", "provider": "gemini", "model": "gemini-test"},
    ) as response:
        assert response.status_code == 200
        list(response.iter_lines())

    model = next(call for call in manager.calls if call[0] == "model")
    turn = next(call for call in manager.calls if call[0] == "run")
    assert model[3] == {"provider_id": "gemini"}
    assert turn[3]["provider_id"] == "gemini"


def test_explicit_provider_runs_when_default_mode_is_local(tmp_path):
    manager = FakeManager(local_default=True)
    create_project(tmp_path / "projects", "Sky", "animated-explainer")

    with _client(tmp_path, manager).stream(
        "POST",
        "/api/projects/sky/chat",
        json={"message": "edit", "provider": "gemini"},
    ) as response:
        assert response.status_code == 200
        list(response.iter_lines())

    turn = next(call for call in manager.calls if call[0] == "run")
    assert turn[3]["provider_id"] == "gemini"


def test_oauth_callback_escapes_error_text(tmp_path):
    client = _client(tmp_path, FakeManager())

    class BrokenAuth:
        def finish_oauth(self, state, code):
            raise GoogleAuthError('<script>alert("x")</script>')

    client.app.state.google_auth = BrokenAuth()
    response = client.get(
        "/api/ai/providers/gemini/oauth/callback",
        params={"state": "state", "code": "code"},
    )

    assert response.status_code == 200
    assert "<script>" not in response.text
    assert "&lt;script&gt;" in response.text


def test_oauth_callback_handles_user_denial(tmp_path):
    response = _client(tmp_path, FakeManager()).get(
        "/api/ai/providers/gemini/oauth/callback",
        params={"error": "access_denied", "error_description": "User cancelled"},
    )

    assert response.status_code == 200
    assert "Google sign-in cancelled" in response.text
    assert "User cancelled" in response.text


def test_google_connections_can_be_disconnected_separately(tmp_path):
    client = _client(tmp_path, FakeManager())

    class TrackingAuth:
        def __init__(self):
            self.method = None

        def disconnect(self, method=None):
            self.method = method
            return {"connected": False}

    auth = TrackingAuth()
    client.app.state.google_auth = auth
    response = client.post(
        "/api/ai/providers/gemini/disconnect",
        json={"method": "oauth"},
    )

    assert response.status_code == 200
    assert auth.method == "oauth"


def test_chat_resumes_the_selected_provider_session(tmp_path):
    manager = FakeManager()
    projects = tmp_path / "projects"
    create_project(projects, "Sky", "animated-explainer")
    thread = thread_store.create_thread(projects, "sky")
    thread_store.save_thread(
        projects,
        "sky",
        thread["thread_id"],
        messages=[],
        session_id="legacy-claude",
        provider_sessions={"claude": "claude-session", "gemini": "gemini-session"},
    )

    with _client(tmp_path, manager).stream(
        "POST",
        "/api/projects/sky/chat",
        json={
            "message": "continue",
            "provider": "gemini",
            "thread_id": thread["thread_id"],
        },
    ) as response:
        assert response.status_code == 200
        list(response.iter_lines())

    session = next(call for call in manager.calls if call[0] == "session")
    assert session[2] == "gemini-session"
    assert session[3] == {"provider_id": "gemini"}
