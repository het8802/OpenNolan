from __future__ import annotations

import base64
import ctypes
import json
import os
import tempfile
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Optional

from lib import app_paths


class CredentialStoreUnavailable(RuntimeError):
    pass


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _blob(raw: bytes) -> tuple[_DataBlob, object]:
    buffer = ctypes.create_string_buffer(raw)
    return _DataBlob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer


def _dpapi_protect(raw: bytes) -> bytes:
    if os.name != "nt":
        raise CredentialStoreUnavailable("Windows DPAPI is unavailable on this platform")
    source, source_buffer = _blob(raw)
    output = _DataBlob()
    crypt32 = ctypes.windll.crypt32
    if not crypt32.CryptProtectData(
        ctypes.byref(source),
        "OpenNolan",
        None,
        None,
        None,
        0,
        ctypes.byref(output),
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)
        del source_buffer


def _dpapi_unprotect(raw: bytes) -> bytes:
    if os.name != "nt":
        raise CredentialStoreUnavailable("Windows DPAPI is unavailable on this platform")
    source, source_buffer = _blob(raw)
    output = _DataBlob()
    crypt32 = ctypes.windll.crypt32
    if not crypt32.CryptUnprotectData(
        ctypes.byref(source),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(output),
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(output.pbData)
        del source_buffer


class CredentialStore:
    def __init__(
        self,
        *,
        path: Optional[Path] = None,
        protect: Callable[[bytes], bytes] = _dpapi_protect,
        unprotect: Callable[[bytes], bytes] = _dpapi_unprotect,
    ) -> None:
        self.path = Path(path) if path else app_paths.home() / "credentials.dpapi.json"
        self._protect = protect
        self._unprotect = unprotect

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {"version": 1, "secrets": {}}
        if data.get("version") != 1 or not isinstance(data.get("secrets"), dict):
            return {"version": 1, "secrets": {}}
        return data

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            dir=str(self.path.parent),
            prefix=".credentials.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, separators=(",", ":"), sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self.path)
        finally:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass

    def get(self, name: str, *, env_var: Optional[str] = None) -> Optional[str]:
        if env_var and os.environ.get(env_var):
            return os.environ[env_var]
        encoded = self._read()["secrets"].get(name)
        if not isinstance(encoded, str):
            return None
        try:
            protected = base64.b64decode(encoded, validate=True)
            return self._unprotect(protected).decode("utf-8")
        except (ValueError, UnicodeError, OSError, CredentialStoreUnavailable):
            return None

    def set(self, name: str, value: str) -> None:
        if not name or not value:
            raise ValueError("credential name and value are required")
        data = self._read()
        protected = self._protect(value.encode("utf-8"))
        data["secrets"][name] = base64.b64encode(protected).decode("ascii")
        self._write(data)

    def delete(self, name: str) -> bool:
        data = self._read()
        if name not in data["secrets"]:
            return False
        del data["secrets"][name]
        self._write(data)
        return True
