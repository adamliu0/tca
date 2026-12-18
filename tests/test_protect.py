import json
import tempfile
import unittest
from pathlib import Path

from tca.config_store import Config, config_has_plain_secrets, load_config, save_config, saved_twitch_user_id
from tca.protect import (
    FILE_MAGIC,
    TEXT_PREFIX,
    ProtectError,
    TokenStore,
    protect_text,
    read_protected_json,
    unprotect_text,
    write_protected_json,
)
from tca.spotify import ProtectedCacheHandler


class ProtectTests(unittest.TestCase):
    def test_text_round_trip_hides_the_secret(self) -> None:
        stored = protect_text("hunter2")
        self.assertTrue(stored.startswith(TEXT_PREFIX))
        self.assertNotIn("hunter2", stored)
        self.assertEqual(unprotect_text(stored), "hunter2")
        self.assertEqual(protect_text(""), "")

    def test_a_value_saved_before_encryption_is_read_as_is(self) -> None:
        self.assertEqual(unprotect_text("plain-secret"), "plain-secret")

    def test_a_damaged_value_is_an_error(self) -> None:
        with self.assertRaises(ProtectError):
            unprotect_text(TEXT_PREFIX + "bm90IGEgYmxvYg==")

    def test_json_files_are_encrypted_and_old_files_still_load(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "secret.json"
            write_protected_json(path, {"token": "abc123"})
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(FILE_MAGIC))
            self.assertNotIn(b"abc123", raw)
            self.assertEqual(read_protected_json(path), {"token": "abc123"})

            path.write_text(json.dumps({"token": "old"}), encoding="utf-8")
            self.assertEqual(read_protected_json(path), {"token": "old"})
            self.assertIsNone(read_protected_json(Path(folder) / "missing.json"))

            path.write_bytes(FILE_MAGIC + b"garbage")
            self.assertIsNone(read_protected_json(path))


class ConfigEncryptionTests(unittest.TestCase):
    def test_client_secrets_are_not_saved_in_plain_text(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            config = Config("twitch-id", "twitch-secret", "spotify-id", "spotify-secret")
            save_config(path, config)
            text = path.read_text(encoding="utf-8")
            self.assertIn("twitch-id", text)
            self.assertNotIn("twitch-secret", text)
            self.assertNotIn("spotify-secret", text)
            self.assertFalse(config_has_plain_secrets(path))
            self.assertEqual(load_config(path), config)

    def test_an_old_plain_config_is_flagged_for_encryption(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps({"twitch_client_id": "id", "twitch_client_secret": "plain"}), encoding="utf-8")
            self.assertTrue(config_has_plain_secrets(path))
            self.assertEqual(load_config(path).twitch_client_secret, "plain")

    def test_a_secret_from_another_pc_asks_for_setup_again(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(
                json.dumps({"twitch_client_id": "id", "twitch_client_secret": TEXT_PREFIX + "bm90IGEgYmxvYg=="}),
                encoding="utf-8",
            )
            config = load_config(path)
            self.assertEqual(config.twitch_client_id, "id")
            self.assertFalse(config.twitch_ready)


class TokenStoreTests(unittest.TestCase):
    def test_twitch_logins_are_encrypted(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = TokenStore(Path(folder) / ".tio.tokens.json")
            self.assertIsNone(store.user_id())
            store.save({"12345": {"user_id": "12345", "token": "tok", "refresh": "ref"}})
            self.assertNotIn(b"tok", store.path.read_bytes())
            self.assertFalse(store.needs_encryption())
            self.assertEqual(store.user_id(), "12345")
            self.assertEqual(saved_twitch_user_id(store.path), "12345")
            self.assertEqual(store.load()["12345"]["refresh"], "ref")
            store.forget()
            self.assertFalse(store.path.exists())

    def test_an_old_plain_login_is_read_and_flagged(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = TokenStore(Path(folder) / ".tio.tokens.json")
            store.path.write_text(json.dumps({"999": {"token": "t", "refresh": "r"}}), encoding="utf-8")
            self.assertTrue(store.needs_encryption())
            self.assertEqual(store.user_id(), "999")


class SpotifyCacheTests(unittest.TestCase):
    def test_an_old_spotify_login_is_encrypted_in_place(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".spotify_cache"
            path.write_text(json.dumps({"access_token": "a", "refresh_token": "r"}), encoding="utf-8")
            cache = ProtectedCacheHandler(path)
            cache.encrypt_existing()
            self.assertNotIn(b"refresh_token", path.read_bytes())
            self.assertEqual(cache.get_cached_token(), {"access_token": "a", "refresh_token": "r"})


if __name__ == "__main__":
    unittest.main()
