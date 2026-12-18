"""Local app credentials saved by the status window. Client secrets are encrypted for this Windows user."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from tca.protect import TEXT_PREFIX, ProtectError, protect_text, read_protected_json, unprotect_text

logger = logging.getLogger("tca")

_SECRETS = ("twitch_client_secret", "spotify_client_secret")


@dataclass(frozen=True)
class Config:
    twitch_client_id: str = ""
    twitch_client_secret: str = ""
    spotify_client_id: str = ""
    spotify_client_secret: str = ""

    @property
    def twitch_ready(self) -> bool:
        return bool(self.twitch_client_id and self.twitch_client_secret)

    @property
    def spotify_ready(self) -> bool:
        return bool(self.spotify_client_id and self.spotify_client_secret)


def load_config(path: Path) -> Config:
    raw = _read(path)
    if raw is None:
        return Config()
    return Config(
        twitch_client_id=_text(raw.get("twitch_client_id")),
        twitch_client_secret=_secret(raw.get("twitch_client_secret"), "Twitch"),
        spotify_client_id=_text(raw.get("spotify_client_id")),
        spotify_client_secret=_secret(raw.get("spotify_client_secret"), "Spotify"),
    )


def config_has_plain_secrets(path: Path) -> bool:
    """True when config.json still holds a secret from before encryption was added."""
    raw = _read(path)
    if raw is None:
        return False
    return any(
        isinstance(raw.get(key), str) and raw[key].strip() and not raw[key].startswith(TEXT_PREFIX)
        for key in _SECRETS
    )


def save_config(path: Path, config: Config) -> None:
    payload = {
        "twitch_client_id": config.twitch_client_id,
        "twitch_client_secret": protect_text(config.twitch_client_secret),
        "spotify_client_id": config.spotify_client_id,
        "spotify_client_secret": protect_text(config.spotify_client_secret),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def saved_twitch_user_id(path: Path) -> str | None:
    """User id already stored by Twitch login, so a restart can skip asking who to sign in."""
    raw = read_protected_json(path)
    if not isinstance(raw, dict):
        return None
    for key in raw:
        if isinstance(key, str) and key.strip():
            return key
    return None


def _read(path: Path) -> dict[str, object] | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.error("config.json could not be read. TCA will ask for setup again.")
        return None
    if not isinstance(raw, dict):
        return None
    return raw


def _secret(value: object, service: str) -> str:
    text = _text(value)
    try:
        return unprotect_text(text)
    except ProtectError:
        logger.error(
            "The saved %s client secret was encrypted by another Windows user or PC. Paste it again in the TCA window.",
            service,
        )
        return ""


def _text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()
