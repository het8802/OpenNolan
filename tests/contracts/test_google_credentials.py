from __future__ import annotations

import json

from server.credential_store import CredentialStore


def _protect(raw: bytes) -> bytes:
    return bytes(value ^ 0xA5 for value in raw)


def _unprotect(raw: bytes) -> bytes:
    return _protect(raw)


def test_secret_is_encrypted_at_rest_and_round_trips(tmp_path):
    path = tmp_path / "credentials.json"
    store = CredentialStore(path=path, protect=_protect, unprotect=_unprotect)

    store.set("gemini_api_key", "AIza-secret-value")

    assert store.get("gemini_api_key") == "AIza-secret-value"
    assert "AIza-secret-value" not in path.read_text(encoding="utf-8")
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1


def test_environment_override_wins_without_being_written(tmp_path, monkeypatch):
    path = tmp_path / "credentials.json"
    store = CredentialStore(path=path, protect=_protect, unprotect=_unprotect)
    store.set("gemini_api_key", "stored")
    monkeypatch.setenv("GEMINI_API_KEY", "from-environment")

    assert store.get("gemini_api_key", env_var="GEMINI_API_KEY") == "from-environment"
    assert "from-environment" not in path.read_text(encoding="utf-8")


def test_delete_removes_only_the_named_secret(tmp_path):
    store = CredentialStore(
        path=tmp_path / "credentials.json",
        protect=_protect,
        unprotect=_unprotect,
    )
    store.set("gemini_api_key", "key")
    store.set("google_oauth", '{"refresh_token":"refresh"}')

    assert store.delete("gemini_api_key") is True
    assert store.get("gemini_api_key") is None
    assert store.get("google_oauth") == '{"refresh_token":"refresh"}'
    assert store.delete("gemini_api_key") is False


def test_corrupt_ciphertext_fails_closed(tmp_path):
    path = tmp_path / "credentials.json"
    path.write_text('{"version":1,"secrets":{"google_oauth":"%%%"}}', encoding="utf-8")
    store = CredentialStore(path=path, protect=_protect, unprotect=_unprotect)

    assert store.get("google_oauth") is None
