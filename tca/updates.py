"""Check GitHub for a newer TCA release, so the window can offer the download."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable

import requests

from tca import __version__
from tca.status import AppStatus

logger = logging.getLogger("tca")

REPOSITORY = "adamliu0/tca"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases/latest"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
CHECK_INTERVAL = 6 * 60 * 60

_VERSION = re.compile(r"v?(\d+(?:\.\d+)*)")


def parse_version(text: object) -> tuple[int, ...] | None:
    if not isinstance(text, str):
        return None
    found = _VERSION.fullmatch(text.strip())
    if found is None:
        return None
    parts = [int(part) for part in found.group(1).split(".")]
    # 1.2 and 1.2.0 are the same release.
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def newer_release(payload: object, current: str) -> tuple[str, str] | None:
    """The version and download page of a GitHub release newer than ``current``."""
    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        return None
    tag = payload.get("tag_name")
    latest = parse_version(tag)
    mine = parse_version(current)
    if latest is None or mine is None or latest <= mine:
        return None
    page = payload.get("html_url")
    if not isinstance(page, str) or not page.startswith(f"https://github.com/{REPOSITORY}/"):
        page = RELEASES_PAGE
    return str(tag).strip().lstrip("v"), page


def fetch_latest_release(timeout: float = 10) -> object | None:
    try:
        response = requests.get(
            LATEST_RELEASE_API,
            headers={"Accept": "application/vnd.github+json", "User-Agent": f"TCA/{__version__}"},
            timeout=timeout,
        )
    except requests.RequestException:
        logger.info("Could not reach GitHub to check for a TCA update.")
        return None
    if response.status_code != 200:
        logger.info("GitHub did not return the latest TCA release (%s).", response.status_code)
        return None
    try:
        return response.json()
    except ValueError:
        return None


class UpdateChecker:
    """Checks at startup, then every few hours while TCA stays open."""

    def __init__(
        self,
        status: AppStatus,
        *,
        current: str = __version__,
        fetch: Callable[[], object | None] = fetch_latest_release,
        interval: float = CHECK_INTERVAL,
    ) -> None:
        self._status = status
        self._current = current
        self._fetch = fetch
        self._interval = interval
        self._stop = threading.Event()
        self._announced: str | None = None
        self._thread = threading.Thread(target=self._loop, name="tca-updates", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def check(self) -> None:
        found = newer_release(self._fetch(), self._current)
        if found is None:
            return
        version, page = found
        if version != self._announced:
            self._announced = version
            logger.info("TCA %s is available: %s", version, page)
        self._status.note_update(version, page)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:
                logger.exception("The update check failed")
            self._stop.wait(self._interval)
