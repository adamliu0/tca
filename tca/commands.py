"""Load chat commands from commands.json and reload them when the file changes."""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from tca.replies import TWITCH_MESSAGE_LIMIT

logger = logging.getLogger("tca")

HANDLERS = {"spotify_song", "spotify_playlist", "spotify_queue"}

# Lowest to highest. A chatter may use a command at their rank or below.
PERMISSIONS = ("everyone", "subscriber", "vip", "moderator", "broadcaster")
PERMISSION_LABELS = {
    "everyone": "Everyone",
    "subscriber": "Subscribers",
    "vip": "VIPs",
    "moderator": "Moderators",
    "broadcaster": "Only me",
}
_PERMISSION_WORDS = {
    **{name: name for name in PERMISSIONS},
    "subscribers": "subscriber",
    "subs": "subscriber",
    "vips": "vip",
    "mod": "moderator",
    "mods": "moderator",
    "moderators": "moderator",
    "streamer": "broadcaster",
}
_SETTINGS = {"reply", "handler", "permission", "cooldown_seconds", "aliases"}

DEFAULT_COMMANDS: dict[str, object] = {
    "cooldown_seconds": 10,
    "!song": {"handler": "spotify_song"},
    "!playlist": {"handler": "spotify_playlist"},
    "!queue": {"handler": "spotify_queue"},
}

_PLACEHOLDER = re.compile(r"\{(user|target|channel)\}", re.IGNORECASE)
_USERNAME = re.compile(r"@?([A-Za-z0-9_]{1,25})")


class CommandFileError(Exception):
    """commands.json could not be used."""


@dataclass(frozen=True)
class TextCommand:
    text: str
    permission: str = "everyone"
    cooldown_seconds: float | None = None
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class HandlerCommand:
    handler: str
    permission: str = "everyone"
    cooldown_seconds: float | None = None
    aliases: tuple[str, ...] = ()


Command = TextCommand | HandlerCommand


@dataclass(frozen=True)
class CommandBook:
    cooldown_seconds: float
    commands: dict[str, Command]
    aliases: dict[str, str] = field(default_factory=dict)

    def match(self, text: str) -> tuple[str, Command] | None:
        """The command name and command for this message. An alias returns the name it points to."""
        token = command_token(text)
        if token is None:
            return None
        name = self.aliases.get(token, token)
        command = self.commands.get(name)
        if command is None:
            return None
        return name, command

    def cooldown_for(self, command: Command) -> float:
        if command.cooldown_seconds is not None:
            return command.cooldown_seconds
        return self.cooldown_seconds


def command_token(text: str) -> str | None:
    stripped = text.strip()
    if not stripped.startswith("!"):
        return None
    return stripped.split(maxsplit=1)[0].casefold()


def command_name(raw: str) -> str:
    """The stored form of a command name: !discord."""
    name = raw.strip()
    if not name:
        raise CommandFileError("Write a command name, such as !discord.")
    if any(char.isspace() for char in name):
        raise CommandFileError("A command name is one word, such as !discord.")
    if not name.startswith("!"):
        name = f"!{name}"
    if name == "!":
        raise CommandFileError("A command name looks like !discord.")
    return name.casefold()


def parse_aliases(raw: str) -> tuple[str, ...]:
    """Aliases typed in the window, separated by spaces or commas."""
    return tuple(command_name(part) for part in re.split(r"[\s,]+", raw) if part.strip())


def permission_name(raw: object) -> str:
    if raw is None:
        return "everyone"
    if not isinstance(raw, str) or raw.strip().casefold() not in _PERMISSION_WORDS:
        allowed = ", ".join(PERMISSIONS)
        raise CommandFileError(f"permission must be one of: {allowed}.")
    return _PERMISSION_WORDS[raw.strip().casefold()]


def chatter_rank(*, broadcaster: bool, moderator: bool, vip: bool, subscriber: bool) -> str:
    if broadcaster:
        return "broadcaster"
    if moderator:
        return "moderator"
    if vip:
        return "vip"
    if subscriber:
        return "subscriber"
    return "everyone"


def permits(permission: str, rank: str) -> bool:
    return PERMISSIONS.index(rank) >= PERMISSIONS.index(permission)


def render_reply(text: str, *, user: str, channel: str, message: str) -> str:
    """Fill in {user}, {target}, and {channel}.

    {target} is the first word after the command when it looks like a Twitch
    name, such as @friend, and otherwise the chatter. Other text a viewer types
    is never copied into the reply, so chat cannot make the account say it.
    """
    values = {"user": user, "target": target_name(message) or user, "channel": channel}
    return _PLACEHOLDER.sub(lambda found: values[found.group(1).casefold()], text)


def target_name(message: str) -> str | None:
    parts = message.split(maxsplit=2)
    if len(parts) < 2:
        return None
    found = _USERNAME.fullmatch(parts[1])
    return found.group(1) if found else None


def on_cooldown(last_sent_at: float | None, now: float, cooldown_seconds: float) -> bool:
    if cooldown_seconds <= 0 or last_sent_at is None:
        return False
    return now - last_sent_at < cooldown_seconds


def parse_commands(raw: object) -> CommandBook:
    if not isinstance(raw, dict):
        raise CommandFileError("commands.json must be a JSON object.")

    cooldown = _cooldown(raw.get("cooldown_seconds", 10), "cooldown_seconds")
    if cooldown is None:
        cooldown = 10.0

    commands: dict[str, Command] = {}
    for key, value in raw.items():
        if key == "cooldown_seconds":
            continue
        if not isinstance(key, str) or not key.startswith("!") or any(char.isspace() for char in key):
            raise CommandFileError(f"{key!r} is not a command name. Names look like !song.")

        name = key.casefold()
        if name in commands:
            raise CommandFileError(f"{key} repeats another command once case is ignored.")

        if isinstance(value, str):
            commands[name] = TextCommand(_reply_text(value, key))
            continue
        if isinstance(value, dict):
            commands[name] = _command_object(key, value)
            continue
        raise CommandFileError(f"{key} must be a text reply or a settings object.")

    aliases: dict[str, str] = {}
    for name, command in commands.items():
        for alias in command.aliases:
            if alias in commands or alias in aliases:
                raise CommandFileError(f"{alias} is used by more than one command.")
            aliases[alias] = name

    return CommandBook(cooldown_seconds=cooldown, commands=commands, aliases=aliases)


def _command_object(key: str, value: dict[str, object]) -> Command:
    unknown = sorted(str(item) for item in value if item not in _SETTINGS)
    if unknown:
        raise CommandFileError(f"{key} has a setting TCA does not know: {', '.join(unknown)}.")
    try:
        permission = permission_name(value.get("permission"))
    except CommandFileError as exc:
        raise CommandFileError(f"{key} {exc}") from exc
    cooldown = _cooldown(value.get("cooldown_seconds"), f"{key} cooldown_seconds")
    aliases = _aliases(value.get("aliases"), key)
    has_reply = "reply" in value
    has_handler = "handler" in value
    if has_reply == has_handler:
        raise CommandFileError(f"{key} needs either a reply or a handler.")
    if has_reply:
        reply = value["reply"]
        if not isinstance(reply, str):
            raise CommandFileError(f"{key} reply must be text.")
        return TextCommand(_reply_text(reply, key), permission, cooldown, aliases)
    handler = value["handler"]
    if not isinstance(handler, str) or handler not in HANDLERS:
        allowed = ", ".join(sorted(HANDLERS))
        raise CommandFileError(f"{key} handler must be one of: {allowed}.")
    return HandlerCommand(handler, permission, cooldown, aliases)


def _reply_text(value: str, key: str) -> str:
    text = " ".join(value.split())
    if not text:
        raise CommandFileError(f"{key} has an empty reply.")
    return text


def _cooldown(value: object, label: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise CommandFileError(f"{label} must be a number that is zero or greater.")
    return float(value)


def _aliases(value: object, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise CommandFileError(f"{key} aliases must be a list of names, such as [\"!dc\"].")
    names = tuple(command_name(item) for item in value)
    if key.casefold() in names or len(set(names)) != len(names):
        raise CommandFileError(f"{key} lists the same name twice.")
    return names


def _stored_value(command: TextCommand) -> object:
    """A plain reply stays a string in commands.json. Settings make it an object."""
    settings: dict[str, object] = {}
    if command.permission != "everyone":
        settings["permission"] = command.permission
    if command.cooldown_seconds is not None:
        cooldown = command.cooldown_seconds
        settings["cooldown_seconds"] = int(cooldown) if cooldown.is_integer() else cooldown
    if command.aliases:
        settings["aliases"] = list(command.aliases)
    if not settings:
        return command.text
    return {"reply": command.text, **settings}


class CommandFile:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._mtime: float | None = None
        self._lock = threading.Lock()
        self.book = CommandBook(cooldown_seconds=10, commands={})
        self._reload()

    def text_commands(self) -> list[tuple[str, str]]:
        return [(name, command.text) for name, command in self.text_entries()]

    def text_entries(self) -> list[tuple[str, TextCommand]]:
        with self._lock:
            return sorted(
                (name, command)
                for name, command in self.book.commands.items()
                if isinstance(command, TextCommand)
            )

    def handler_names(self) -> list[str]:
        with self._lock:
            return sorted(
                name for name, command in self.book.commands.items() if isinstance(command, HandlerCommand)
            )

    def add_text_command(
        self,
        name: str,
        reply: str,
        *,
        permission: str = "everyone",
        cooldown_seconds: float | None = None,
        aliases: Iterable[str] = (),
    ) -> str:
        """Save a text reply under this command name. Returns the stored name."""
        stored = command_name(name)
        text = " ".join(reply.split())
        if not text:
            raise CommandFileError("Write the reply chat should see.")
        if len(text) > TWITCH_MESSAGE_LIMIT:
            raise CommandFileError(f"A reply can be at most {TWITCH_MESSAGE_LIMIT} characters.")
        if cooldown_seconds is not None and cooldown_seconds < 0:
            raise CommandFileError("A cooldown is zero seconds or more.")
        alias_names = tuple(command_name(alias) for alias in aliases)
        if stored in alias_names:
            raise CommandFileError(f"{stored} cannot be its own alias.")
        command = TextCommand(text, permission_name(permission), cooldown_seconds, alias_names)
        with self._lock:
            raw = self._read_raw()
            existing = {key.casefold() for key in raw if key != "cooldown_seconds"}
            if stored in existing:
                raise CommandFileError(f"{stored} already exists.")
            raw[stored] = _stored_value(command)
            book = parse_commands(raw)
            self._write(raw)
            self.book = book
            self._mtime = self.path.stat().st_mtime
        logger.info("Added command %s.", stored)
        return stored

    def remove_text_command(self, name: str) -> None:
        """Remove a text command. Built-in handler commands stay."""
        stored = command_name(name)
        with self._lock:
            raw = self._read_raw()
            key = next((item for item in raw if isinstance(item, str) and item.casefold() == stored), None)
            if key is None:
                raise CommandFileError(f"{stored} is not a command.")
            value = raw[key]
            if isinstance(value, dict) and "handler" in value:
                raise CommandFileError(f"{stored} is built in and stays in the list.")
            del raw[key]
            book = parse_commands(raw)
            self._write(raw)
            self.book = book
            self._mtime = self.path.stat().st_mtime
        logger.info("Removed command %s.", stored)

    def reload_if_changed(self) -> bool:
        with self._lock:
            try:
                mtime = self.path.stat().st_mtime
            except OSError:
                logger.exception("Could not read %s", self.path)
                return False
            if self._mtime is not None and mtime == self._mtime:
                return False
            try:
                self._reload()
            except CommandFileError as exc:
                logger.error("Left the previous commands in place. %s", exc)
                self._mtime = mtime
                return False
            return True

    def reload(self) -> None:
        with self._lock:
            self._reload()

    def _reload(self) -> None:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._write(dict(DEFAULT_COMMANDS))
            logger.info("Created %s", self.path)

        self.book = parse_commands(self._read_raw())
        self._mtime = self.path.stat().st_mtime
        names = ", ".join(sorted(self.book.commands)) or "(none)"
        logger.info("Loaded commands from %s: %s", self.path.name, names)

    def _read_raw(self) -> dict[str, object]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CommandFileError(f"{self.path} is not valid JSON: {exc}") from exc
        except OSError as exc:
            raise CommandFileError(f"Could not read {self.path.name}.") from exc
        if not isinstance(raw, dict):
            raise CommandFileError("commands.json must be a JSON object.")
        return raw

    def _write(self, raw: dict[str, object]) -> None:
        temporary = self.path.with_suffix(".json.tmp")
        try:
            temporary.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            temporary.replace(self.path)
        except OSError as exc:
            raise CommandFileError("Could not save commands.json.") from exc
