"""Encrypt saved secrets with Windows DPAPI, so only this Windows user on this PC can read them.

Files written before encryption was added are still read, and are encrypted the
next time they are saved.
"""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import sys
from collections.abc import Mapping
from pathlib import Path

logger = logging.getLogger("tca")

TEXT_PREFIX = "dpapi:"
FILE_MAGIC = b"TCA-DPAPI\n"
_ENTROPY = b"TCA Twitch Chat Assistant"


class ProtectError(Exception):
    """A saved secret could not be decrypted, for example after moving TCA to another PC."""


def protect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    return _crypt(data, encrypt=True)


def unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return data
    return _crypt(data, encrypt=False)


def protect_text(text: str) -> str:
    if not text:
        return ""
    return TEXT_PREFIX + base64.b64encode(protect(text.encode("utf-8"))).decode("ascii")


def unprotect_text(value: str) -> str:
    """The plain text of a saved value. A value saved before encryption is returned as is."""
    if not value.startswith(TEXT_PREFIX):
        return value
    try:
        blob = base64.b64decode(value[len(TEXT_PREFIX) :], validate=True)
        return unprotect(blob).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise ProtectError("A saved secret could not be read.") from exc


def is_protected_file(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(len(FILE_MAGIC)) == FILE_MAGIC
    except OSError:
        return False


def read_protected_json(path: Path) -> object | None:
    """The JSON stored in ``path``, or None when it is missing or cannot be read."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        logger.error("Could not read %s.", path.name)
        return None
    try:
        if raw.startswith(FILE_MAGIC):
            raw = unprotect(raw[len(FILE_MAGIC) :])
        return json.loads(raw.decode("utf-8"))
    except ProtectError:
        logger.error("%s was saved by another Windows user or PC, so it was ignored.", path.name)
    except (UnicodeDecodeError, json.JSONDecodeError):
        logger.error("%s is damaged, so it was ignored.", path.name)
    return None


def write_protected_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = FILE_MAGIC + protect(json.dumps(data).encode("utf-8"))
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(payload)
    temporary.replace(path)


class TokenStore:
    """Twitch logins, saved in .tio.tokens.json and encrypted for this Windows user."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, dict[str, str]]:
        raw = read_protected_json(self.path)
        if not isinstance(raw, dict):
            return {}
        return {
            key: value
            for key, value in raw.items()
            if isinstance(key, str) and key.strip() and isinstance(value, dict)
        }

    def needs_encryption(self) -> bool:
        return self.path.exists() and not is_protected_file(self.path)

    def save(self, tokens: Mapping[str, Mapping[str, object]]) -> None:
        write_protected_json(self.path, {key: dict(value) for key, value in tokens.items()})

    def user_id(self) -> str | None:
        """The account already signed in, so a restart can skip asking who to sign in."""
        for key in self.load():
            return key
        return None

    def forget(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove the Twitch login.")


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _crypt(data: bytes, *, encrypt: bool) -> bytes:
    from ctypes import wintypes

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    function = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    function.argtypes = [
        ctypes.POINTER(_Blob),
        ctypes.c_void_p,
        ctypes.POINTER(_Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_Blob),
    ]
    function.restype = wintypes.BOOL

    source_buffer = ctypes.create_string_buffer(data, len(data))
    entropy_buffer = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    source = _Blob(len(data), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_char)))
    entropy = _Blob(len(_ENTROPY), ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    # CRYPTPROTECT_UI_FORBIDDEN: never show a prompt.
    if not function(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0x1, ctypes.byref(result)):
        error = ctypes.get_last_error()
        if encrypt:
            raise OSError(error, "Windows could not encrypt a saved secret.")
        raise ProtectError(f"Windows could not decrypt a saved secret (error {error}).")
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))
