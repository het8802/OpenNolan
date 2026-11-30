from __future__ import annotations

import base64
import json

import pytest

from server.google_auth import GoogleAIAuth, GoogleAuthError, classify_google_error


class MemoryStore:
    def __init__(self):
        self.values = {}

    def get(self, name, *, env_var=None):
        return self.values.get(name)

    def set(self, name, value):
        self.values[name] = value

    def delete(self, name):
        return self.values.pop(name, None) is not None


class FakeCredentials:
    def __init__(self):
        self.id_token = {"email": "creator@example.com", "name": "Creator"}
        self.token = "access-token"

    def to_json(self):
        return json.dumps({"token": self.token, "refresh_token": "refresh-token"})


class FakeFlow:
    def __init__(self):
        self.credentials = FakeCredentials()
        self.code = None

    def authorization_url(self, **kwargs):
        return "https://accounts.google.com/o/oauth2/v2/auth?state=state-1", "state-1"

    def fetch_token(self, *, code):
        self.code = code


class FakeModel:
    def __init__(self, name, actions):
        self.name = name
        self.display_name = name.rsplit("/", 1)[-1]
        self.supported_actions = actions


class FakeModels:
    def __init__(self):
        self.generated = []

    def list(self):
        return [
            FakeModel("models/gemini-fast", ["generateContent", "countTokens"]),
            FakeModel("models/embedding-only", ["embedContent"]),
        ]

    def generate_content(self, **request):
        self.generated.append(request)
        return object()


class FakeClient:
    def __init__(self):
        self.models = FakeModels()


def _service(env=None, store=None, flow=None):
    flow = flow or FakeFlow()
    calls = []

    def flow_factory(config, scopes, redirect_uri):
        calls.append((config, scopes, redirect_uri))
        return flow

    return (
        GoogleAIAuth(
            store=store or MemoryStore(),
            environ=env or {},
            flow_factory=flow_factory,
            client_factory=lambda **kwargs: FakeClient(),
        ),
        flow,
        calls,
    )


def test_oauth_is_disabled_without_desktop_client_config():
    service, _, _ = _service()

    assert service.status()["oauth_available"] is False
    with pytest.raises(GoogleAuthError, match="Desktop OAuth client"):
        service.start_oauth("http://127.0.0.1/callback")


def test_oauth_start_uses_official_gemini_scope_and_pkce_flow():
    env = {"GOOGLE_OAUTH_CLIENT_ID": "client-id", "GOOGLE_OAUTH_CLIENT_SECRET": "public-secret"}
    service, _, calls = _service(env=env)

    result = service.start_oauth("http://127.0.0.1:25964/callback")

    assert result["state"] == "state-1"
    assert result["url"].startswith("https://accounts.google.com/")
    assert calls[0][1] == [
        "openid",
        "email",
        "profile",
        "https://www.googleapis.com/auth/generative-language.retriever",
    ]
    assert calls[0][2] == "http://127.0.0.1:25964/callback"


def test_oauth_finish_rejects_unknown_state_and_stores_tokens_on_success():
    env = {"GOOGLE_OAUTH_CLIENT_ID": "client-id", "GOOGLE_OAUTH_CLIENT_SECRET": "public-secret"}
    store = MemoryStore()
    service, flow, _ = _service(env=env, store=store)
    service.start_oauth("http://127.0.0.1/callback")

    with pytest.raises(GoogleAuthError, match="state"):
        service.finish_oauth("wrong", "code")
    result = service.finish_oauth("state-1", "good-code")

    assert flow.code == "good-code"
    assert json.loads(store.values["google_oauth"])["refresh_token"] == "refresh-token"
    assert result["account"]["email"] == "creator@example.com"


def test_oauth_finish_reads_account_from_a_real_jwt_string():
    def segment(value):
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    token = ".".join(
        [
            segment({"alg": "none"}),
            segment({"email": "creator@example.com", "name": "Creator"}),
            "",
        ]
    )
    flow = FakeFlow()
    flow.credentials.id_token = token
    service, _, _ = _service(
        env={"GOOGLE_OAUTH_CLIENT_ID": "id", "GOOGLE_OAUTH_CLIENT_SECRET": "secret"},
        flow=flow,
    )
    service.start_oauth("http://127.0.0.1/callback")

    result = service.finish_oauth("state-1", "code")

    assert result["account"]["email"] == "creator@example.com"


def test_api_key_is_validated_before_it_is_saved():
    store = MemoryStore()
    service, _, _ = _service(store=store)

    result = service.set_api_key("AIza-valid")

    assert result["connected"] is True
    assert store.values["gemini_api_key"] == "AIza-valid"


def test_model_list_keeps_generate_content_models_only():
    store = MemoryStore()
    store.set("gemini_api_key", "key")
    service, _, _ = _service(store=store)

    assert service.list_models() == [
        {"id": "gemini-fast", "label": "gemini-fast"},
    ]


def test_connection_calls_a_real_generate_content_model():
    store = MemoryStore()
    store.set("gemini_api_key", "key")
    client = FakeClient()
    service = GoogleAIAuth(
        store=store,
        environ={},
        client_factory=lambda **kwargs: client,
    )

    result = service.test_connection()

    assert result["tested_model"] == "gemini-fast"
    assert client.models.generated[0]["model"] == "gemini-fast"
    assert client.models.generated[0]["config"]["max_output_tokens"] == 4


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("429 RESOURCE_EXHAUSTED quota exceeded", "quota"),
        ("401 invalid authentication credentials", "auth"),
        ("deadline exceeded", "timeout"),
        ("connection reset", "transport"),
    ],
)
def test_google_errors_are_safe_and_actionable(message, kind):
    classified = classify_google_error(RuntimeError(message))

    assert classified["kind"] == kind
    assert "AIza" not in classified["message"]
