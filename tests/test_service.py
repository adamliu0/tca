import logging
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

import aiohttp
from twitchio.exceptions import HTTPException, InvalidTokenException

from tca import single_instance
from tca.main import SecretHidingFormatter
from tca.service import RECONNECT_MAX_DELAY, failure_action, reconnect_delay
from tca.spotify import SpotifyNow


def _http_error(status: int) -> HTTPException:
    error = HTTPException.__new__(HTTPException)
    error.status = status
    return error


class ReconnectTests(unittest.TestCase):
    def test_the_wait_doubles_and_stops_growing(self) -> None:
        self.assertEqual(reconnect_delay(1), 5)
        self.assertEqual(reconnect_delay(2), 10)
        self.assertEqual(reconnect_delay(3), 20)
        self.assertEqual(reconnect_delay(50), RECONNECT_MAX_DELAY)

    def test_a_network_failure_is_retried_even_before_chat_connected(self) -> None:
        self.assertEqual(failure_action(aiohttp.ClientConnectionError("down"), listened=False), "retry")
        self.assertEqual(failure_action(TimeoutError(), listened=False), "retry")
        self.assertEqual(failure_action(_http_error(503), listened=False), "retry")

    def test_a_wrapped_network_failure_is_found(self) -> None:
        try:
            try:
                raise ConnectionResetError("reset")
            except ConnectionResetError as inner:
                raise RuntimeError("login failed") from inner
        except RuntimeError as outer:
            self.assertEqual(failure_action(outer, listened=False), "retry")

    def test_a_rejected_app_is_not_retried(self) -> None:
        self.assertEqual(failure_action(_http_error(400), listened=False), "stop")
        self.assertEqual(failure_action(ValueError("bad"), listened=False), "stop")

    def test_a_dropped_connection_is_retried(self) -> None:
        self.assertEqual(failure_action(ValueError("anything"), listened=True), "retry")

    def test_a_revoked_login_asks_for_link_again(self) -> None:
        self.assertEqual(failure_action(_http_error(401), listened=True), "relink")
        revoked = InvalidTokenException.__new__(InvalidTokenException)
        revoked.status = 401
        self.assertEqual(failure_action(revoked, listened=True), "relink")


class _QueueClient:
    def __init__(self) -> None:
        self.calls = 0

    def queue(self) -> dict:
        self.calls += 1
        return {"queue": [{"type": "track", "id": f"song{self.calls}"}]}

    def track(self, _uri: str) -> dict:
        return {"name": "Title", "artists": [{"name": "Artist"}]}

    def add_to_queue(self, _uri: str) -> None:
        return None


class SharedQueueTests(unittest.TestCase):
    def test_two_readers_inside_the_window_share_one_spotify_call(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            now = [100.0]
            spotify = SpotifyNow("id", "secret", "http://127.0.0.1:8888/callback", Path(folder) / ".cache", clock=lambda: now[0])
            client = _QueueClient()
            spotify.client = client  # type: ignore[assignment]
            first = spotify.upcoming_queue()
            now[0] += 1.5
            second = spotify.upcoming_track_ids()
            self.assertEqual(client.calls, 1)
            self.assertEqual(first[0], second)
            first[0].append("changed")
            self.assertEqual(spotify.upcoming_track_ids(), ["song1"])
            now[0] += 2
            self.assertEqual(spotify.upcoming_track_ids(), ["song2"])
            self.assertEqual(client.calls, 2)

    def test_queueing_a_song_forces_a_fresh_read(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            spotify = SpotifyNow("id", "secret", "http://127.0.0.1:8888/callback", Path(folder) / ".cache", clock=lambda: 5.0)
            client = _QueueClient()
            spotify.client = client  # type: ignore[assignment]
            spotify.upcoming_queue()
            spotify.queue_track("4uLU6hMCjMI75M1A2tKUQC")
            spotify.upcoming_queue()
            self.assertEqual(client.calls, 2)


@unittest.skipUnless(sys.platform == "win32", "The single-instance lock is a Windows mutex.")
class SingleInstanceTests(unittest.TestCase):
    def test_a_second_claim_is_refused(self) -> None:
        name = f"Local\\TCA.Test.{uuid.uuid4()}"
        self.assertTrue(single_instance.claim(name))
        self.assertFalse(single_instance.claim(name))


class LogSecretTests(unittest.TestCase):
    def test_secrets_in_messages_and_tracebacks_are_hidden(self) -> None:
        formatter = SecretHidingFormatter("%(message)s")
        url = "https://id.twitch.tv/oauth2/token?client_id=abc&client_secret=s3cret&grant_type=refresh_token&refresh_token=r3fresh"
        try:
            raise RuntimeError(f"Request {url} failed with status 403")
        except RuntimeError:
            record = logging.LogRecord("tca", logging.ERROR, __file__, 1, "Failed: %s", (url,), sys.exc_info())
        text = formatter.format(record)
        self.assertNotIn("s3cret", text)
        self.assertNotIn("r3fresh", text)
        self.assertIn("client_id=abc", text)
        self.assertIn("client_secret=<hidden>", text)


if __name__ == "__main__":
    unittest.main()
