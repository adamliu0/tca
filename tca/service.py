"""Run the Twitch chat connection on its own thread, and start it again when it drops."""

from __future__ import annotations

import asyncio
import logging
import threading

import aiohttp
from twitchio.exceptions import HTTPException, InvalidTokenException, WebsocketConnectionException

from tca.bot import AUTH_PORT, Autoreply
from tca.commands import CommandFile
from tca.ports import wait_until_port_free
from tca.protect import TokenStore
from tca.request_log import RequestLog
from tca.spotify import SpotifyNow
from tca.status import AppStatus

logger = logging.getLogger("tca")

RECONNECT_FIRST_DELAY = 5.0
RECONNECT_MAX_DELAY = 300.0


def reconnect_delay(attempt: int) -> float:
    """Seconds to wait before restart number ``attempt``, counting from 1."""
    return min(RECONNECT_FIRST_DELAY * 2 ** max(attempt - 1, 0), RECONNECT_MAX_DELAY)


def failure_action(error: BaseException, *, listened: bool) -> str:
    """What to do after the chat connection stops on its own.

    ``retry`` starts it again after a wait, ``relink`` asks for Link Twitch, and
    ``stop`` reports the problem. Before chat has ever connected only a network
    failure is retried, because a rejected client ID or secret will not fix itself.
    """
    if listened and _is_auth_error(error):
        return "relink"
    if listened or _is_network_error(error):
        return "retry"
    return "stop"


def _causes(error: BaseException) -> list[BaseException]:
    found: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and all(current is not item for item in found):
        found.append(current)
        current = current.__cause__ or current.__context__
    return found


def _is_auth_error(error: BaseException) -> bool:
    return any(
        isinstance(item, InvalidTokenException) or (isinstance(item, HTTPException) and item.status == 401)
        for item in _causes(error)
    )


def _is_network_error(error: BaseException) -> bool:
    for item in _causes(error):
        if isinstance(item, (OSError, TimeoutError, aiohttp.ClientError, WebsocketConnectionException)):
            return True
        if isinstance(item, HTTPException) and item.status >= 500:
            return True
    return False


class BotService:
    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        commands: CommandFile,
        status: AppStatus,
        user_id: str | None,
        requests: RequestLog,
        tokens: TokenStore,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.commands = commands
        self.status = status
        self.user_id = user_id
        self.requests = requests
        self.tokens = tokens
        self.spotify: SpotifyNow | None = None
        self._expect_stop = False
        self._stopping = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._bot: Autoreply | None = None
        self._guard = threading.Lock()
        self._oauth_gate = threading.Event()
        self._oauth_ok = False
        self._listened = False
        self._failures = 0

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def accepts_oauth(self) -> bool:
        """The sign-in page is up, so a browser approval can reach this connection."""
        return self._oauth_ok and self.is_running()

    def wait_until_oauth(self, timeout: float) -> bool:
        if not self._oauth_gate.wait(timeout):
            return False
        return self._oauth_ok and self.is_running()

    def _note_oauth(self, serving: bool) -> None:
        self._oauth_ok = serving
        self._oauth_gate.set()

    def _note_listening(self) -> None:
        self._listened = True
        self._failures = 0

    def attach_spotify(self, spotify: SpotifyNow) -> None:
        with self._guard:
            self.spotify = spotify
            if self._bot is not None:
                self._bot.spotify = spotify

    def call(self, work, timeout: float = 15):
        """Run ``work(bot)`` on the chat connection's loop and return its result.

        Raises RuntimeError when the connection is not running.
        """
        with self._guard:
            bot = self._bot
        loop = self._loop
        if bot is None or loop is None or not loop.is_running():
            raise RuntimeError("Twitch is not connected.")
        return asyncio.run_coroutine_threadsafe(work(bot), loop).result(timeout=timeout)

    def start(self) -> None:
        self._oauth_ok = False
        self._oauth_gate.clear()
        self._thread = threading.Thread(target=self._thread_main, name="tca-bot", daemon=True)
        self._thread.start()

    def stop(self, *, save_tokens: bool = True) -> None:
        self._expect_stop = True
        self._stopping.set()
        with self._guard:
            bot = self._bot
        loop = self._loop
        if bot is not None and loop is not None and loop.is_running():
            future = asyncio.run_coroutine_threadsafe(self._close_bot(bot, save_tokens=save_tokens), loop)
            try:
                future.result(timeout=8)
            except Exception:
                logger.exception("Error while closing the Twitch connection")
        if self._thread is not None:
            self._thread.join(timeout=8)
        if self._thread is not None and self._thread.is_alive() and self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except RuntimeError:
                pass
            self._thread.join(timeout=3)
        if not wait_until_port_free(AUTH_PORT, 5):
            logger.error("The Twitch login port is still in use.")

    async def _close_bot(self, bot: Autoreply, *, save_tokens: bool) -> None:
        if not save_tokens:
            for user_id in list(bot.tokens):
                try:
                    await bot.remove_token(user_id)
                except Exception:
                    logger.exception("Could not drop a Twitch login")
        await bot.close(save_tokens=save_tokens)

    def _thread_main(self) -> None:
        while True:
            error = self._run_once()
            if self._expect_stop:
                return
            action = failure_action(error, listened=self._listened)
            if action == "relink":
                self.status.mark_twitch_error("Twitch signed this account out. Use Link Twitch again.", can_link=True)
                return
            if action == "stop":
                self._report_stopped()
                return
            self._failures += 1
            delay = reconnect_delay(self._failures)
            message = f"The chat connection dropped. Trying again in {delay:g} seconds."
            logger.warning(message)
            self.status.mark_reconnecting(message)
            if self._stopping.wait(delay):
                return
            if not wait_until_port_free(AUTH_PORT, 5):
                logger.warning("The Twitch login port is still in use. Starting anyway.")
            self._oauth_ok = False
            self._oauth_gate.clear()

    def _run_once(self) -> BaseException:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve())
        except Exception as exc:
            if not self._expect_stop:
                logger.exception("The chat connection stopped")
            return exc
        finally:
            with self._guard:
                self._bot = None
            if not self._oauth_gate.is_set():
                self._note_oauth(False)
            loop.close()
        if not self._expect_stop:
            logger.warning("The chat connection closed without an error.")
        return ConnectionError("The chat connection closed.")

    def _report_stopped(self) -> None:
        if self.status.snapshot().phase == "running":
            self.status.mark_program_error("The chat connection stopped. Restart TCA.")
            return
        self.status.mark_twitch_needs_app()
        self.status.update(
            phase="error",
            detail="Twitch did not accept the application. Check the client ID and secret, then save again.",
        )

    async def _serve(self) -> None:
        with self._guard:
            spotify = self.spotify
        # A restart after Link Twitch has to use the account that just signed in.
        self.user_id = self.tokens.user_id() or self.user_id
        bot = Autoreply(
            login=self.user_id or "",
            commands=self.commands,
            spotify=spotify,
            status=self.status,
            client_id=self.client_id,
            client_secret=self.client_secret,
            bot_id=self.user_id,
            requests=self.requests,
            tokens=self.tokens,
            report_oauth=self._note_oauth,
            report_listening=self._note_listening,
        )
        with self._guard:
            self._bot = bot
            bot.spotify = self.spotify
        async with bot:
            await bot.start()
