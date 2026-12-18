"""Listen to Twitch chat and answer commands as the signed-in user."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

import twitchio
from twitchio import eventsub
from twitchio.exceptions import HTTPException, InvalidTokenException

from tca.commands import (
    CommandFile,
    HandlerCommand,
    TextCommand,
    chatter_rank,
    on_cooldown,
    permits,
    render_reply,
)
from tca.protect import TokenStore
from tca.replies import ReplyMemory, clamp_message
from tca.request_log import RequestLog, SongRequest, format_request_queue
from tca.song_request import is_song_request_reward, track_id_from_text
from tca.song_reward import (
    MANAGE_SCOPE,
    NEEDS_LINK,
    REFUNDED,
    REWARD_PROMPT,
    REWARD_TITLE,
    RewardCheck,
    classify_rewards,
    reward_problem,
)
from tca.spotify import QueuedTrack, SpotifyNow, SpotifyUnavailable
from tca.status import AppStatus

logger = logging.getLogger("tca")

AUTH_URL = "http://localhost:4343/oauth"
AUTH_PORT = 4343
REDIRECT_URL = "http://localhost:4343/oauth/callback"


class Autoreply(twitchio.Client):
    def __init__(
        self,
        *,
        login: str,
        commands: CommandFile,
        spotify: SpotifyNow | None,
        status: AppStatus,
        client_id: str,
        client_secret: str,
        bot_id: str | None,
        requests: RequestLog,
        tokens: TokenStore,
        report_oauth: Callable[[bool], None] | None = None,
        report_listening: Callable[[], None] | None = None,
    ) -> None:
        scopes = twitchio.Scopes(
            user_read_chat=True,
            user_write_chat=True,
            channel_read_redemptions=True,
            channel_manage_redemptions=True,
        )
        super().__init__(
            client_id=client_id,
            client_secret=client_secret,
            bot_id=bot_id,
            scopes=scopes,
        )
        self.account = login
        self._account_id = bot_id
        self.commands = commands
        self.spotify = spotify
        self.status = status
        self._listen_error: str | None = None
        self._recent = ReplyMemory()
        self._cooldowns: dict[str, float] = {}
        self._listening = False
        self._song_requests = False
        self._redemptions = ReplyMemory(limit=200)
        self._spotify_lock = asyncio.Lock()
        self._requests = requests
        self._token_store = tokens
        self._tokens_loaded = False
        self._scopes: set[str] = set()
        self._managed_reward_id: str | None = None
        self._report_oauth = report_oauth
        self._report_listening = report_listening
        self._handlers: dict[str, Callable[[], str]] = {
            "spotify_song": self._song_reply,
            "spotify_playlist": self._playlist_reply,
            "spotify_queue": self._queue_reply,
        }

    def _song_reply(self) -> str:
        spotify = self.spotify
        if spotify is None:
            raise SpotifyUnavailable("Spotify is not set up yet. Add it in the TCA window.")
        return spotify.song_reply()

    def _playlist_reply(self) -> str:
        spotify = self.spotify
        if spotify is None:
            raise SpotifyUnavailable("Spotify is not set up yet. Add it in the TCA window.")
        return spotify.playlist_reply()

    def _queue_reply(self) -> str:
        spotify = self.spotify
        if spotify is None:
            raise SpotifyUnavailable("Spotify is not set up yet. Add it in the TCA window.")
        waiting = self._requests.upcoming(spotify.upcoming_track_ids())
        return format_request_queue(waiting)

    async def setup_hook(self) -> None:
        self._remember_login()
        await self._listen()

    async def event_ready(self) -> None:
        logger.info("TCA is running. Leave the status window in the background.")
        logger.info("Replies go out through Twitch's API and do not use your keyboard or mouse.")
        self._remember_login()
        serving = await self._oauth_page_is_up()
        if serving and not self._listening and not self._listen_error:
            if not self.bot_id or self.bot_id not in self.tokens:
                logger.info("Twitch is not linked. Use Link Twitch in the status window.")
                self.status.mark_twitch_unlinked()
        elif not serving and not self._listening:
            logger.error("The Twitch login page did not start.")
            self.status.mark_twitch_error("Twitch login could not start. Try Link Twitch again.", can_link=True)
        if self._report_oauth is not None:
            self._report_oauth(serving)

    async def _oauth_page_is_up(self) -> bool:
        """True once the local sign-in page has bound its port.

        TwitchIO marks the client ready before that bind finishes, and a failed
        bind only shows up on the background task. Relinking has to talk to the
        page that is actually listening.
        """
        task = getattr(self._adapter, "_runner_task", None)
        if task is None:
            return False
        try:
            # shield keeps a slow bind alive; wait_for would cancel the server.
            await asyncio.wait_for(asyncio.shield(task), timeout=5)
        except Exception:
            logger.exception("The Twitch login page did not start")
            return False
        return True

    async def event_oauth_authorized(self, payload: twitchio.authentication.UserTokenPayload) -> None:
        if not payload.user_id:
            self.status.mark_twitch_error("Twitch did not say which account signed in.", can_link=True)
            return
        if self._account_id and payload.user_id != self._account_id:
            who = payload.user_login or "that account"
            message = f"Twitch signed in {who}. This program is already linked to a different account."
            logger.error(message)
            self.status.mark_twitch_error(message, can_link=True)
            return
        try:
            validated = await self.add_token(payload.access_token, payload.refresh_token)
            self._scopes = set(validated.scopes)
            await self.save_tokens()
        except Exception:
            logger.exception("Could not save the Twitch login")
            self.status.mark_twitch_error(
                "Twitch signed in, but the login was not saved. Try Link Twitch again.",
                can_link=True,
            )
            return
        self._bot_id = payload.user_id
        self._account_id = payload.user_id
        if payload.user_login:
            self.account = payload.user_login
        logger.info("Twitch login saved for %s.", self.account or payload.user_id)
        await self._listen(required=True)
        if self._song_requests:
            await self.refresh_song_reward()

    async def event_token_refreshed(self, payload: twitchio.TokenRefreshedPayload) -> None:
        del payload
        await self.save_tokens()

    async def load_tokens(self, path: str | None = None, /) -> None:
        del path
        plain = self._token_store.needs_encryption()
        for user_id, value in self._token_store.load().items():
            token, refresh = value.get("token"), value.get("refresh")
            if not isinstance(token, str) or not isinstance(refresh, str):
                continue
            try:
                validated = await self.add_token(token, refresh)
            except InvalidTokenException:
                logger.warning("The saved Twitch login for %s is no longer valid.", user_id)
                continue
            self._scopes.update(validated.scopes)
        self._tokens_loaded = True
        if plain:
            await self.save_tokens()

    async def save_tokens(self, path: str | None = None, /) -> None:
        del path
        # Saving before the file was read would replace the saved login with nothing.
        if not self._tokens_loaded:
            return
        try:
            self._token_store.save(self.tokens)
        except OSError:
            logger.exception("Could not save the Twitch login")

    async def event_message(self, payload: twitchio.ChatMessage) -> None:
        text = payload.text.strip()
        if not text or self._recent.seen(text):
            return
        if self.commands.reload_if_changed():
            logger.info("Command list updated.")

        book = self.commands.book
        matched = book.match(text)
        if matched is None:
            return
        name, command = matched
        chatter = payload.chatter
        rank = chatter_rank(
            broadcaster=bool(chatter.broadcaster),
            moderator=bool(chatter.moderator),
            vip=bool(chatter.vip),
            subscriber=bool(chatter.subscriber),
        )
        if not permits(command.permission, rank):
            logger.info("Ignored %s from %s because it is for %s.", name, _chatter_name(payload), command.permission)
            return
        now = time.monotonic()
        if on_cooldown(self._cooldowns.get(name), now, book.cooldown_for(command)):
            logger.info("Ignored %s from %s because that command is on cooldown.", name, _chatter_name(payload))
            return

        if isinstance(command, TextCommand):
            reply = render_reply(
                command.text,
                user=chatter.display_name or chatter.name or "",
                channel=self.account or "",
                message=text,
            )
        else:
            try:
                async with self._spotify_lock:
                    reply = await asyncio.to_thread(self._handler_reply, command)
            except SpotifyUnavailable as exc:
                logger.exception("Spotify request failed")
                if exc.needs_login:
                    self.status.note_spotify_reauth(str(exc) or "Link Spotify again.")
                    reply = str(exc) or "Spotify needs to be linked again."
                else:
                    reply = "Spotify isn't available right now."

        self._cooldowns[name] = now
        if await self._say(reply):
            logger.info("Replied to %s from %s: %s", name, _chatter_name(payload), clamp_message(reply))

    async def event_custom_redemption_add(self, payload: twitchio.ChannelPointsRedemptionAdd) -> None:
        # Chat messages are handled above and never reach this. A Spotify link in chat is not queued.
        if payload.status == "canceled":
            return
        reward = payload.reward.title
        user_input = payload.user_input or ""
        if not is_song_request_reward(reward):
            if track_id_from_text(user_input):
                logger.info("Ignored a Spotify link from the %r reward. Only Spotify Song Request is queued.", reward)
            return
        if self._redemptions.seen(payload.id):
            return
        self._redemptions.remember(payload.id)
        viewer = payload.user.name or payload.user.id
        # Only a reward this app created can be refunded or marked complete.
        settle = (
            self._managed_reward_id is not None
            and payload.reward.id == self._managed_reward_id
            and payload.status == "unfulfilled"
        )
        track_id = track_id_from_text(user_input)
        if track_id is None:
            logger.info("Song request from %s had no Spotify song link.", viewer)
            refunded = settle and await self._settle(payload, refund=True)
            await self._say("That song request needs a Spotify song link." + (REFUNDED if refunded else ""))
            return
        try:
            async with self._spotify_lock:
                queued = await asyncio.to_thread(self._queue_track, track_id)
                self._requests.add(
                    SongRequest(
                        track_id=queued.track_id,
                        title=queued.title,
                        artist=queued.artist,
                        viewer=viewer,
                    )
                )
        except SpotifyUnavailable as exc:
            logger.exception("Could not queue a song request from %s", viewer)
            if exc.needs_login:
                self.status.note_spotify_reauth("Link Spotify again so song requests can be queued.")
            refunded = settle and await self._settle(payload, refund=True)
            await self._say((str(exc) or "Spotify isn't available right now.") + (REFUNDED if refunded else ""))
            return

        if settle:
            await self._settle(payload, refund=False)
        if await self._say(f"Queued: {queued.label}"):
            logger.info("Queued %s for %s.", queued.label, viewer)

    async def _settle(self, payload: twitchio.ChannelPointsRedemptionAdd, *, refund: bool) -> bool:
        """Refund a failed request, or mark a queued one complete. True when Twitch accepted it."""
        if not self.bot_id:
            return False
        try:
            if refund:
                await payload.refund(token_for=self.bot_id)
            else:
                await payload.fulfill(token_for=self.bot_id)
        except HTTPException as exc:
            logger.exception("Twitch did not %s the song request", "refund" if refund else "complete")
            if exc.status in {401, 403}:
                self.status.note_twitch_reauth(NEEDS_LINK)
            return False
        if refund:
            logger.info("Refunded a song request from %s.", payload.user.name or payload.user.id)
        return True

    async def refresh_song_reward(self) -> RewardCheck:
        """Find out whether the Spotify Song Request reward is one TCA can refund."""
        if not self.bot_id:
            check = RewardCheck("unknown", "")
        elif MANAGE_SCOPE not in self._scopes:
            check = RewardCheck("needs_link", NEEDS_LINK)
            self.status.note_twitch_reauth(NEEDS_LINK)
        else:
            user = self.create_partialuser(self.bot_id)
            try:
                every = await user.fetch_custom_rewards()
                mine = await user.fetch_custom_rewards(manageable=True)
            except HTTPException as exc:
                logger.warning("Could not read the channel point rewards: %s", exc)
                check = reward_problem(exc.status, _twitch_message(exc))
            except Exception:
                logger.exception("Could not read the channel point rewards")
                check = reward_problem(0, "")
            else:
                check = classify_rewards(every, mine)
        self._managed_reward_id = check.reward_id
        self.status.set_reward(check.state, check.detail, check.cost)
        return check

    async def save_song_reward(self, cost: int) -> str:
        """Create the reward, or change the cost of the one TCA made. Returns a note for the window."""
        check = await self.refresh_song_reward()
        if check.state not in {"managed", "missing"} or not self.bot_id:
            return check.detail
        user = self.create_partialuser(self.bot_id)
        try:
            if check.state == "managed":
                found = await user.fetch_custom_rewards(ids=[check.reward_id or ""], manageable=True)
                if not found:
                    return (await self.refresh_song_reward()).detail
                await found[0].update(cost=cost)
                note = f"Saved. The reward costs {cost} points, and refunds are on."
            else:
                await user.create_custom_reward(REWARD_TITLE, cost, prompt=REWARD_PROMPT)
                note = f"Created the {REWARD_TITLE} reward for {cost} points. Refunds are on."
        except HTTPException as exc:
            logger.exception("Twitch did not save the song request reward")
            return reward_problem(exc.status, _twitch_message(exc)).detail
        await self.refresh_song_reward()
        logger.info(note)
        return note

    def _queue_track(self, track_id: str) -> QueuedTrack:
        spotify = self.spotify
        if spotify is None:
            raise SpotifyUnavailable("Spotify is not set up yet. Add it in the TCA window.")
        return spotify.queue_track(track_id)

    async def _say(self, text: str) -> bool:
        reply = clamp_message(text)
        if not reply:
            return False
        # Record the reply before sending so the echo of this message cannot run another command.
        self._recent.remember(reply)
        if not self.bot_id:
            logger.error("No Twitch user id is set, so the reply was not sent.")
            return False
        channel = self.create_partialuser(self.bot_id)
        try:
            # HTTPS request to Twitch. This does not type into chat or touch the keyboard.
            await channel.send_message(reply, self.bot_id, token_for=self.bot_id)
        except (HTTPException, twitchio.MessageRejectedError):
            logger.exception("Twitch rejected a reply")
            return False
        return True

    def _handler_reply(self, command: HandlerCommand) -> str:
        handler = self._handlers.get(command.handler)
        if handler is None:
            return "That command is not set up."
        return handler()

    async def _listen(self, *, required: bool = False) -> None:
        if not self.bot_id or self.bot_id not in self.tokens:
            if required:
                message = "Twitch signed in, but the login was not saved. Try Link Twitch again."
                logger.error(message)
                self.status.mark_twitch_error(message, can_link=True)
            return
        if self._listening:
            await self._listen_for_song_requests()
            return
        try:
            await self.subscribe_websocket(
                eventsub.ChatMessageSubscription(
                    broadcaster_user_id=self.bot_id,
                    user_id=self.bot_id,
                ),
                token_for=self.bot_id,
            )
        except HTTPException:
            self._listen_error = "Twitch did not allow chat access. Link the account again."
            logger.exception(self._listen_error)
            self.status.mark_twitch_error(self._listen_error, can_link=True)
            return
        except Exception:
            self._listen_error = "Twitch signed in, but chat did not connect. Try Link Twitch again."
            logger.exception(self._listen_error)
            self.status.mark_twitch_error(self._listen_error, can_link=True)
            return
        self._listen_error = None
        self._listening = True
        account = self.account or "your account"
        self.status.mark_listening(account)
        logger.info("Listening in %s's chat.", account)
        if self._report_listening is not None:
            self._report_listening()
        await self._listen_for_song_requests()

    async def _listen_for_song_requests(self) -> None:
        if self._song_requests or not self.bot_id:
            return
        try:
            await self.subscribe_websocket(
                eventsub.ChannelPointsRedeemAddSubscription(broadcaster_user_id=self.bot_id),
                token_for=self.bot_id,
            )
        except HTTPException as exc:
            if exc.status in {401, 403}:
                message = "Link Twitch again so song requests can be read."
                logger.warning(message)
                self.status.note_twitch_reauth(message)
                return
            logger.exception("Twitch did not allow song request redemptions.")
            return
        self._song_requests = True
        self.status.clear_twitch_reauth()
        logger.info("Listening for Spotify Song Request redemptions.")
        await self.refresh_song_reward()

    def _remember_login(self) -> None:
        user = self.user
        name = getattr(user, "name", None) if user is not None else None
        if isinstance(name, str) and name:
            self.account = name


def _chatter_name(payload: twitchio.ChatMessage) -> str:
    return payload.chatter.name or payload.chatter.id


def _twitch_message(exc: HTTPException) -> str:
    extra = exc.extra.get("message", "") if isinstance(exc.extra, dict) else ""
    return f"{exc} {extra}"
