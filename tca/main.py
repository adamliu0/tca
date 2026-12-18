"""Start TCA from the project folder."""

from __future__ import annotations

import logging
import multiprocessing
import os
import re
import sys
import threading
import webbrowser
from dataclasses import dataclass, field, replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

from tca import __version__, single_instance
from tca.bot import AUTH_PORT, AUTH_URL
from tca.commands import CommandFile, CommandFileError
from tca.config_store import Config, config_has_plain_secrets, load_config, save_config
from tca.now_playing import NowPlayingFeed, WidgetSite
from tca.ports import wait_until_port_open
from tca.protect import TokenStore
from tca.request_log import RequestBoard, RequestLog
from tca.service import BotService
from tca.spotify import REDIRECT_URI, SpotifyNow, SpotifyUnavailable
from tca.status import AppStatus
from tca.ui import StatusWindow
from tca.updates import UpdateChecker

logger = logging.getLogger("tca")

LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3


def project_root() -> Path:
    """Folder for config and saved logins. Next to TCA.exe when the app is packaged."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


@dataclass
class Runtime:
    root: Path
    config_path: Path
    config: Config
    commands: CommandFile
    requests: RequestLog
    status: AppStatus
    request_board: RequestBoard | None = None
    widget_feed: NowPlayingFeed | None = None
    widget: WidgetSite | None = None
    spotify: SpotifyNow | None = None
    service: BotService | None = None
    tokens: TokenStore = field(init=False)
    _twitch_lock: threading.RLock = field(init=False, default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        self.tokens = TokenStore(self.root / ".tio.tokens.json")

    def apply_startup(self) -> None:
        if self.config.twitch_ready:
            self._start_bot()
        else:
            self.status.mark_twitch_needs_app()
        if self.config.spotify_ready:
            self._use_spotify()
            spotify = self.spotify
            threading.Thread(
                target=lambda: _check_spotify(spotify, self.status),
                name="tca-spotify",
                daemon=True,
            ).start()
        else:
            self.status.mark_spotify_needs_app()

    def save_twitch(self, client_id: str, secret: str) -> None:
        client_id = client_id.strip()
        secret = secret.strip()
        changed = (
            client_id != self.config.twitch_client_id or secret != self.config.twitch_client_secret
        )
        self.config = replace(
            self.config,
            twitch_client_id=client_id,
            twitch_client_secret=secret,
        )
        save_config(self.config_path, self.config)
        logger.info("Twitch application saved.")
        # Saving the same app used to force "Checking…" and then leave it there,
        # because the chat connection was already running and nothing cleared it.
        threading.Thread(
            target=self._apply_saved_twitch,
            args=(changed,),
            name="tca-twitch-save",
            daemon=True,
        ).start()

    def save_spotify(self, client_id: str, secret: str) -> None:
        self.config = replace(
            self.config,
            spotify_client_id=client_id.strip(),
            spotify_client_secret=secret.strip(),
        )
        save_config(self.config_path, self.config)
        logger.info("Spotify application saved.")
        spotify = self._use_spotify()
        threading.Thread(
            target=lambda: _finish_spotify_setup(spotify, self.status),
            name="tca-spotify-setup",
            daemon=True,
        ).start()

    def link_spotify(self) -> None:
        if self.spotify is None:
            return
        _link_spotify(self.spotify, self.status)

    def link_twitch(self) -> None:
        threading.Thread(target=self._link_twitch_worker, name="tca-twitch-link", daemon=True).start()

    def unlink_twitch(self) -> None:
        self.status.update(
            phase="waiting",
            detail="Twitch is unlinked.",
            twitch_state="checking",
            twitch_detail="Unlinking…",
            twitch_can_link=False,
        )
        threading.Thread(target=self._unlink_twitch, name="tca-twitch-unlink", daemon=True).start()

    def unlink_spotify(self) -> None:
        self.status.update(spotify_state="checking", spotify_detail="Unlinking…", spotify_can_link=False)
        threading.Thread(target=self._unlink_spotify, name="tca-spotify-unlink", daemon=True).start()

    def _unlink_twitch(self) -> None:
        logger.info("Twitch unlinked.")
        with self._twitch_lock:
            self._stop_twitch(drop_login=True)
            if not self.config.twitch_ready:
                self.status.mark_twitch_needs_app()
                return
            # The replacement has to own the login port. Starting it while the
            # old page is still bound leaves approval pending forever.
            self._start_bot()
            service = self.service
            ready = service is not None and service.wait_until_oauth(15)
        if not ready and self.status.snapshot().twitch_state == "checking":
            self.status.mark_twitch_error("Twitch did not finish unlinking. Try Link Twitch again.", can_link=True)

    def _apply_saved_twitch(self, changed: bool) -> None:
        with self._twitch_lock:
            service = self.service
            running = service is not None and service.is_running()
            serving = bool(running and service is not None and service.accepts_oauth())
            has_user = self.tokens.user_id() is not None
            action = twitch_save_action(changed=changed, running=running, serving=serving, has_user=has_user)
            if action == "keep":
                return
            if action == "open":
                _open_twitch_login(self.status)
                return
            self.status.update(
                phase="starting",
                detail="Starting…",
                twitch_state="checking",
                twitch_detail="",
                twitch_can_link=False,
            )
            self._stop_twitch(drop_login=False)
            if not self.config.twitch_ready:
                self.status.mark_twitch_needs_app()
                return
            self._start_bot()
            service = self.service
            ready = service is not None and service.wait_until_oauth(15)
            has_user = self.tokens.user_id() is not None
        if not ready:
            if self.status.snapshot().twitch_state == "checking":
                self.status.mark_twitch_link_failed("The Twitch login page is not ready yet. Try again in a moment.")
            return
        if not has_user:
            _open_twitch_login(self.status)

    def _link_twitch_worker(self) -> None:
        with self._twitch_lock:
            service = self.service
            running = service is not None and service.is_running()
            serving = bool(running and service is not None and service.accepts_oauth())
            if twitch_link_action(running=running, serving=serving) == "restart":
                self._stop_twitch(drop_login=False)
                if not self.config.twitch_ready:
                    self.status.mark_twitch_needs_app()
                    return
                self._start_bot()
                service = self.service
                if service is None or not service.wait_until_oauth(15):
                    self.status.mark_twitch_link_failed(
                        "The Twitch login page is not ready yet. Try again in a moment."
                    )
                    return
        _open_twitch_login(self.status)

    def save_song_reward(self, cost: int) -> None:
        """Create the Spotify Song Request reward, or change its cost, without blocking the window."""
        service = self.service
        before = self.status.snapshot()
        if service is None:
            self.status.update(reward_detail="Link Twitch before creating the reward.")
            return
        self.status.update(reward_state="working", reward_detail="Saving the reward on Twitch…")

        def worker() -> None:
            try:
                note = service.call(lambda bot: bot.save_song_reward(cost))
            except Exception:
                logger.exception("Could not save the song request reward")
                self.status.update(
                    reward_state=before.reward_state,
                    reward_detail="Could not reach Twitch, so the reward was not saved. Try again.",
                )
                return
            self.status.update(reward_detail=note)

        threading.Thread(target=worker, name="tca-song-reward", daemon=True).start()

    def _stop_twitch(self, *, drop_login: bool) -> None:
        service = self.service
        self.service = None
        if service is not None:
            service.stop(save_tokens=not drop_login)
        self.status.set_reward("unknown")
        if drop_login:
            self.tokens.forget()

    def _unlink_spotify(self) -> None:
        logger.info("Spotify unlinked.")
        spotify = self.spotify
        if spotify is not None:
            spotify.forget_login()
        self.status.mark_spotify_unlinked()

    def queue_ids(self) -> tuple[list[str], dict[str, str]] | None:
        spotify = self.spotify
        if spotify is None:
            return [], {}
        try:
            return spotify.upcoming_queue()
        except SpotifyUnavailable:
            return None

    def start_request_board(self) -> None:
        self.request_board = RequestBoard(self.requests, self.queue_ids)

    def start_widget(self) -> None:
        self.widget_feed = NowPlayingFeed(lambda: self.spotify, self.requests)
        self.widget_feed.start()
        self.widget = WidgetSite(self.widget_feed)
        self.widget.start()

    def stop(self) -> None:
        if self.widget is not None:
            self.widget.stop()
        if self.widget_feed is not None:
            self.widget_feed.stop()
        if self.request_board is not None:
            self.request_board.stop()
        if self.service is not None:
            self.service.stop()

    def _use_spotify(self) -> SpotifyNow:
        spotify = SpotifyNow(
            client_id=self.config.spotify_client_id,
            client_secret=self.config.spotify_client_secret,
            redirect_uri=REDIRECT_URI,
            cache_path=self.root / ".spotify_cache",
        )
        self.spotify = spotify
        if self.service is not None:
            self.service.attach_spotify(spotify)
        return spotify

    def _start_bot(self) -> None:
        if self.service is not None and self.service.is_running():
            return
        self.service = BotService(
            client_id=self.config.twitch_client_id,
            client_secret=self.config.twitch_client_secret,
            commands=self.commands,
            status=self.status,
            user_id=self.tokens.user_id(),
            requests=self.requests,
            tokens=self.tokens,
        )
        if self.spotify is not None:
            self.service.attach_spotify(self.spotify)
        self.service.start()


def main() -> None:
    multiprocessing.freeze_support()
    root = project_root()
    os.chdir(root)
    _console_utf8()
    # Checked before logging starts, so a second copy never touches tca.log.
    if not single_instance.claim():
        single_instance.show_running_copy()
        return
    _configure_logging(root)
    logger.info("TCA %s starting.", __version__)
    status = AppStatus()

    try:
        commands = CommandFile(root / "commands.json")
    except CommandFileError as exc:
        status.mark_program_error(str(exc))
        StatusWindow(status, lambda: None, lambda: None).run()
        return

    config_path = root / "config.json"
    config = load_config(config_path)
    if config_has_plain_secrets(config_path):
        save_config(config_path, config)
        logger.info("Encrypted the saved client secrets.")
    runtime = Runtime(
        root=root,
        config_path=config_path,
        config=config,
        commands=commands,
        requests=RequestLog(root / ".song_requests.json"),
        status=status,
    )
    runtime.apply_startup()
    runtime.start_request_board()
    runtime.start_widget()
    updates = UpdateChecker(status)
    updates.start()
    window = StatusWindow(
        status,
        on_link_twitch=runtime.link_twitch,
        on_link_spotify=runtime.link_spotify,
        on_unlink_twitch=runtime.unlink_twitch,
        on_unlink_spotify=runtime.unlink_spotify,
        on_save_twitch=runtime.save_twitch,
        on_save_spotify=runtime.save_spotify,
        commands=runtime.commands,
        requests=runtime.request_board,
        on_save_reward=runtime.save_song_reward,
        widget=runtime.widget,
        widget_cache=runtime.root / ".webview",
    )
    window.prefill(
        twitch_id=runtime.config.twitch_client_id,
        twitch_secret=runtime.config.twitch_client_secret,
        spotify_id=runtime.config.spotify_client_id,
        spotify_secret=runtime.config.spotify_client_secret,
    )
    try:
        window.run()
    finally:
        updates.stop()
        runtime.stop()


def _check_spotify(spotify: SpotifyNow | None, status: AppStatus) -> None:
    if spotify is None:
        status.mark_spotify_needs_app()
        return
    try:
        linked = spotify.has_saved_login()
    except SpotifyUnavailable as exc:
        logger.error("Spotify check failed: %s", exc)
        _spotify_failure(status, exc)
        return
    if linked:
        _note_spotify_permissions(spotify, status)
    else:
        _spotify_signed_out(spotify, status)


def _finish_spotify_setup(spotify: SpotifyNow, status: AppStatus) -> None:
    try:
        linked = spotify.has_saved_login()
    except SpotifyUnavailable as exc:
        logger.error("Spotify check failed: %s", exc)
        _spotify_failure(status, exc)
        return
    if linked:
        _note_spotify_permissions(spotify, status)
        return
    _link_spotify(spotify, status)


def _link_spotify(spotify: SpotifyNow, status: AppStatus) -> None:
    status.mark_spotify_linking()

    def worker() -> None:
        try:
            spotify.link_account()
        except SpotifyUnavailable as exc:
            logger.error("Spotify link failed: %s", exc)
            _spotify_failure(status, exc)
            return
        except Exception:
            logger.exception("Spotify link failed")
            status.mark_spotify_error("Spotify login failed. Try again.")
            return
        _note_spotify_permissions(spotify, status)

    threading.Thread(target=worker, name="tca-spotify-link", daemon=True).start()


def _spotify_failure(status: AppStatus, exc: SpotifyUnavailable) -> None:
    if "invalid_client" in str(exc).casefold():
        status.mark_spotify_needs_app()
        status.update(spotify_detail="Spotify rejected the client ID or secret. Check them and save again.")
        return
    status.mark_spotify_error(str(exc) or "Spotify login failed. Try again.")


def _spotify_signed_out(spotify: SpotifyNow, status: AppStatus) -> None:
    if spotify.has_cached_login() and not spotify.has_queue_permission():
        status.mark_spotify_unlinked("Link Spotify again so the song queue can be read.")
        return
    status.mark_spotify_unlinked()


def _note_spotify_permissions(spotify: SpotifyNow, status: AppStatus) -> None:
    if spotify.has_queue_permission():
        logger.info("Spotify is signed in.")
        status.mark_spotify_connected()
        return
    logger.info("Spotify is signed in without permission to read the queue.")
    status.mark_spotify_connected()
    status.note_spotify_reauth("Link Spotify again so the song queue can be read.")


def twitch_save_action(*, changed: bool, running: bool, serving: bool, has_user: bool) -> str:
    """What saving the Twitch app should do to the connection already running.

    ``keep`` leaves a live login as it is. ``open`` asks for approval on the
    login page that is already up. ``restart`` replaces the connection first.
    """
    if changed or not running or not serving:
        return "restart"
    if not has_user:
        return "open"
    return "keep"


def twitch_link_action(*, running: bool, serving: bool) -> str:
    """Link uses the login page that is already up, or starts a new one."""
    if running and serving:
        return "open"
    return "restart"


def _open_twitch_login(status: AppStatus) -> None:
    # Always ask Twitch to show the approval page. A silent redirect after an
    # unlink can be answered by a login page that is already shutting down.
    url = f"{AUTH_URL}?force_verify=true"

    def worker() -> None:
        if not wait_until_port_open(AUTH_PORT, 15):
            status.mark_twitch_link_failed("The Twitch login page is not ready yet. Try again in a moment.")
            return
        try:
            webbrowser.open(url)
        except webbrowser.Error:
            status.mark_twitch_link_failed(f"Open {url} in a browser.")
            return
        status.note_twitch_login_open()

    threading.Thread(target=worker, name="tca-twitch-browser", daemon=True).start()


class SecretHidingFormatter(logging.Formatter):
    """TwitchIO puts the token request URL, client secret included, in its error messages."""

    _SECRET = re.compile(r"((?:client_secret|refresh_token|access_token)=)[^&\s'\"]+")

    def format(self, record: logging.LogRecord) -> str:
        return self._SECRET.sub(r"\1<hidden>", super().format(record))


def _configure_logging(root: Path) -> None:
    handler: logging.Handler
    if getattr(sys, "frozen", False):
        handler = RotatingFileHandler(root / "tca.log", maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
    else:
        handler = logging.StreamHandler()
    handler.setFormatter(SecretHidingFormatter("%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def _console_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue


if __name__ == "__main__":
    main()
