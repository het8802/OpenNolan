from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping, Optional

from server.credential_store import CredentialStore


GEMINI_SCOPE = "https://www.googleapis.com/auth/generative-language.retriever"
OAUTH_SCOPES = ["openid", "email", "profile", GEMINI_SCOPE]


class GoogleAuthError(RuntimeError):
    pass


def _id_token_claims(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value:
        return {}
    try:
        from google.auth import jwt

        claims = jwt.decode(value, verify=False)
        return claims if isinstance(claims, dict) else {}
    except Exception:
        return {}


def classify_google_error(exc: BaseException) -> dict[str, str]:
    text = str(exc or "").lower()
    if "429" in text or "resource_exhausted" in text or "quota" in text:
        kind = "quota"
        message = "Gemini quota is exhausted. Check the Google Cloud project quota and billing tier."
    elif any(token in text for token in ("401", "403", "auth", "credential", "permission")):
        kind = "auth"
        message = "Google authentication or Generative Language API permission failed."
    elif any(token in text for token in ("timeout", "deadline")):
        kind = "timeout"
        message = "The Gemini request timed out. Try again or choose a faster model."
    else:
        kind = "transport"
        message = "Could not reach the Gemini API. Check the network and try again."
    return {"kind": kind, "message": message}


def _default_flow_factory(config: dict, scopes: list[str], redirect_uri: str):
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_config(
        config,
        scopes=scopes,
        autogenerate_code_verifier=True,
    )
    flow.redirect_uri = redirect_uri
    return flow


def _default_client_factory(*, api_key: Optional[str] = None, credentials_json: Optional[str] = None):
    from google import genai

    if credentials_json:
        from google.oauth2.credentials import Credentials

        info = json.loads(credentials_json)
        credentials = Credentials.from_authorized_user_info(info, OAUTH_SCOPES)
        return genai.Client(credentials=credentials)
    return genai.Client(api_key=api_key)


class GoogleAIAuth:
    def __init__(
        self,
        *,
        store: Optional[CredentialStore] = None,
        environ: Optional[Mapping[str, str]] = None,
        flow_factory: Callable = _default_flow_factory,
        client_factory: Callable = _default_client_factory,
    ) -> None:
        self.store = store or CredentialStore()
        self.environ = environ if environ is not None else os.environ
        self.flow_factory = flow_factory
        self.client_factory = client_factory
        self._pending: dict[str, Any] = {}

    def _client_config(self, redirect_uri: str) -> Optional[dict]:
        client_id = str(self.environ.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
        client_secret = str(self.environ.get("GOOGLE_OAUTH_CLIENT_SECRET") or "").strip()
        if not client_id or not client_secret:
            return None
        return {
            "installed": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        }

    def _api_key(self) -> Optional[str]:
        return (
            self.environ.get("GEMINI_API_KEY")
            or self.environ.get("GOOGLE_API_KEY")
            or self.store.get("gemini_api_key")
        )

    def _oauth_json(self) -> Optional[str]:
        return self.store.get("google_oauth")

    def status(self) -> dict[str, Any]:
        account_raw = self.store.get("google_account")
        try:
            account = json.loads(account_raw) if account_raw else None
        except ValueError:
            account = None
        oauth_connected = bool(self._oauth_json())
        key_connected = bool(self._api_key())
        return {
            "oauth_available": self._client_config("http://127.0.0.1") is not None,
            "oauth_connected": oauth_connected,
            "api_key_configured": key_connected,
            "connected": oauth_connected or key_connected,
            "auth_method": "oauth" if oauth_connected else ("api_key" if key_connected else None),
            "account": account,
        }

    def start_oauth(self, redirect_uri: str) -> dict[str, str]:
        config = self._client_config(redirect_uri)
        if config is None:
            raise GoogleAuthError(
                "A Google Desktop OAuth client is not configured. Set GOOGLE_OAUTH_CLIENT_ID "
                "and GOOGLE_OAUTH_CLIENT_SECRET."
            )
        flow = self.flow_factory(config, OAUTH_SCOPES, redirect_uri)
        url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
        self._pending[state] = flow
        return {"url": url, "state": state}

    def finish_oauth(self, state: str, code: str) -> dict[str, Any]:
        flow = self._pending.get(state)
        if flow is None:
            raise GoogleAuthError("OAuth state is missing or expired")
        if not code:
            raise GoogleAuthError("OAuth authorization code is required")
        flow.fetch_token(code=code)
        credentials = flow.credentials
        self.store.set("google_oauth", credentials.to_json())
        claims = _id_token_claims(credentials.id_token)
        account = {
            key: claims[key]
            for key in ("email", "name", "picture")
            if claims.get(key)
        }
        if account:
            self.store.set("google_account", json.dumps(account, separators=(",", ":")))
        self._pending.pop(state, None)
        return {**self.status(), "account": account or None}

    def _client(self, *, api_key: Optional[str] = None):
        oauth_json = self._oauth_json()
        if oauth_json and api_key is None:
            return self.client_factory(credentials_json=oauth_json)
        selected_key = api_key or self._api_key()
        if not selected_key:
            raise GoogleAuthError("Gemini is not connected")
        return self.client_factory(api_key=selected_key)

    def client(self):
        return self._client()

    def list_models(self) -> list[dict[str, str]]:
        try:
            models = self._client().models.list()
            result = []
            for model in models:
                actions = set(getattr(model, "supported_actions", None) or [])
                if "generateContent" not in actions:
                    continue
                model_id = str(model.name).removeprefix("models/")
                result.append(
                    {
                        "id": model_id,
                        "label": str(getattr(model, "display_name", None) or model_id),
                    }
                )
            return result
        except GoogleAuthError:
            raise
        except Exception as exc:
            safe = classify_google_error(exc)
            raise GoogleAuthError(safe["message"]) from exc

    def set_api_key(self, key: str) -> dict[str, Any]:
        key = str(key or "").strip()
        if not key:
            raise GoogleAuthError("Gemini API key is required")
        try:
            list(self.client_factory(api_key=key).models.list())
        except Exception as exc:
            safe = classify_google_error(exc)
            raise GoogleAuthError(safe["message"]) from exc
        self.store.set("gemini_api_key", key)
        return self.status()

    def test_connection(self) -> dict[str, Any]:
        models = self.list_models()
        if not models:
            raise GoogleAuthError("No Gemini generateContent models are available to this project")
        model_id = models[0]["id"]
        try:
            self._client().models.generate_content(
                model=model_id,
                contents="Reply with OK.",
                config={"max_output_tokens": 4, "temperature": 0},
            )
        except Exception as exc:
            safe = classify_google_error(exc)
            raise GoogleAuthError(safe["message"]) from exc
        return {
            "connected": True,
            "models": models,
            "model_count": len(models),
            "tested_model": model_id,
        }

    def disconnect(self, method: Optional[str] = None) -> dict[str, Any]:
        if method in (None, "oauth"):
            token_json = self._oauth_json()
            if token_json:
                try:
                    saved = json.loads(token_json)
                    token = saved.get("refresh_token") or saved.get("token")
                    if token:
                        data = urllib.parse.urlencode({"token": token}).encode("ascii")
                        urllib.request.urlopen(
                            "https://oauth2.googleapis.com/revoke",
                            data=data,
                            timeout=10,
                        ).close()
                except Exception:
                    pass
            self.store.delete("google_oauth")
            self.store.delete("google_account")
        if method in (None, "api_key"):
            self.store.delete("gemini_api_key")
        return self.status()
