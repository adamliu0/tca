import json
import tempfile
import unittest
from pathlib import Path

from tca.commands import (
    CommandFile,
    CommandFileError,
    HandlerCommand,
    TextCommand,
    chatter_rank,
    command_name,
    on_cooldown,
    parse_aliases,
    parse_commands,
    permits,
    render_reply,
)


class CommandTests(unittest.TestCase):
    def test_parse_text_and_handlers(self) -> None:
        book = parse_commands(
            {
                "cooldown_seconds": 10,
                "!Discord": " https://discord.gg/example ",
                "!song": {"handler": "spotify_song"},
            }
        )
        self.assertEqual(book.cooldown_seconds, 10)
        self.assertEqual(book.match("!discord")[1].text, "https://discord.gg/example")  # type: ignore[union-attr]
        matched = book.match("  !SONG now  ")
        self.assertIsNotNone(matched)
        assert matched is not None
        self.assertIsInstance(matched[1], HandlerCommand)
        self.assertIsNone(book.match("play !song"))
        self.assertIsNone(book.match("hello"))

    def test_rejects_bad_entries(self) -> None:
        with self.assertRaises(CommandFileError):
            parse_commands({"!song": {"handler": "delete_everything"}})
        with self.assertRaises(CommandFileError):
            parse_commands({"song": "missing the bang"})
        with self.assertRaises(CommandFileError):
            parse_commands([])

    def test_cooldown(self) -> None:
        self.assertFalse(on_cooldown(None, 100, 10))
        self.assertTrue(on_cooldown(95, 100, 10))
        self.assertFalse(on_cooldown(90, 100, 10))
        self.assertFalse(on_cooldown(95, 100, 0))

    def test_file_reloads_and_keeps_the_previous_list_when_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "commands.json"
            path.write_text(
                json.dumps({"!song": {"handler": "spotify_song"}}) + "\n",
                encoding="utf-8",
            )
            commands = CommandFile(path)
            self.assertIsInstance(commands.book.commands["!song"], HandlerCommand)

            path.write_text("{", encoding="utf-8")
            commands._mtime = 0
            self.assertFalse(commands.reload_if_changed())
            self.assertIn("!song", commands.book.commands)

            path.write_text(json.dumps({"!discord": "hello"}) + "\n", encoding="utf-8")
            commands._mtime = 0
            self.assertTrue(commands.reload_if_changed())
            self.assertIsInstance(commands.book.commands["!discord"], TextCommand)
            self.assertNotIn("!song", commands.book.commands)

    def test_command_name_accepts_a_word_with_or_without_a_bang(self) -> None:
        self.assertEqual(command_name("Discord"), "!discord")
        self.assertEqual(command_name("  !Song  "), "!song")
        with self.assertRaises(CommandFileError):
            command_name("my command")
        with self.assertRaises(CommandFileError):
            command_name("!")

    def test_add_and_remove_a_text_command_without_touching_built_ins(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "commands.json"
            path.write_text(
                json.dumps({"cooldown_seconds": 10, "!song": {"handler": "spotify_song"}}) + "\n",
                encoding="utf-8",
            )
            commands = CommandFile(path)
            self.assertEqual(commands.add_text_command("discord", " https://discord.gg/example "), "!discord")
            self.assertEqual(commands.text_commands(), [("!discord", "https://discord.gg/example")])
            self.assertEqual(commands.handler_names(), ["!song"])
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["cooldown_seconds"], 10)
            self.assertEqual(saved["!song"], {"handler": "spotify_song"})
            self.assertEqual(saved["!discord"], "https://discord.gg/example")

            with self.assertRaises(CommandFileError):
                commands.add_text_command("!song", "nope")
            with self.assertRaises(CommandFileError):
                commands.add_text_command("!discord", "again")
            with self.assertRaises(CommandFileError):
                commands.add_text_command("!empty", "   ")
            with self.assertRaises(CommandFileError):
                commands.remove_text_command("!song")

            commands.remove_text_command("!discord")
            self.assertEqual(commands.text_commands(), [])
            self.assertIn("!song", commands.book.commands)
            self.assertNotIn("!discord", json.loads(path.read_text(encoding="utf-8")))

    def test_settings_objects_add_permission_cooldown_and_aliases(self) -> None:
        book = parse_commands(
            {
                "cooldown_seconds": 10,
                "!so": {"reply": "Go follow {target}!", "permission": "mods", "cooldown_seconds": 3, "aliases": ["shoutout"]},
                "!song": {"handler": "spotify_song", "aliases": ["!music"]},
                "!discord": "https://discord.gg/example",
            }
        )
        matched = book.match("!SHOUTOUT @friend")
        assert matched is not None
        name, command = matched
        self.assertEqual(name, "!so")
        self.assertIsInstance(command, TextCommand)
        self.assertEqual(command.permission, "moderator")
        self.assertEqual(book.cooldown_for(command), 3)
        self.assertEqual(book.match("!music")[0], "!song")  # type: ignore[index]
        self.assertEqual(book.cooldown_for(book.commands["!discord"]), 10)

    def test_bad_settings_are_rejected(self) -> None:
        for bad in (
            {"!a": {"reply": "x", "permission": "admins"}},
            {"!a": {"reply": "x", "cooldown_seconds": -1}},
            {"!a": {"reply": "x", "handler": "spotify_song"}},
            {"!a": {"permision": "mods", "reply": "x"}},
            {"!a": {"reply": "x", "aliases": "!b"}},
            {"!a": {"reply": "x", "aliases": ["!b"]}, "!b": "y"},
            {"!a": {"reply": "x", "aliases": ["!c"]}, "!b": {"reply": "y", "aliases": ["!c"]}},
        ):
            with self.subTest(bad=bad), self.assertRaises(CommandFileError):
                parse_commands(bad)

    def test_permission_ranks(self) -> None:
        viewer = chatter_rank(broadcaster=False, moderator=False, vip=False, subscriber=False)
        mod = chatter_rank(broadcaster=False, moderator=True, vip=False, subscriber=True)
        me = chatter_rank(broadcaster=True, moderator=False, vip=False, subscriber=False)
        self.assertTrue(permits("everyone", viewer))
        self.assertFalse(permits("subscriber", viewer))
        self.assertTrue(permits("vip", mod))
        self.assertFalse(permits("broadcaster", mod))
        self.assertTrue(permits("broadcaster", me))

    def test_placeholders_fill_names_but_never_copy_viewer_text(self) -> None:
        text = "Hi {user}, check out {target} on {channel}'s stream"
        self.assertEqual(
            render_reply(text, user="Ada", channel="Streamer", message="!so @Friend_1 extra words"),
            "Hi Ada, check out Friend_1 on Streamer's stream",
        )
        self.assertEqual(
            render_reply("{target}", user="Ada", channel="me", message="!so /ban someone"),
            "Ada",
        )
        self.assertEqual(render_reply("{TARGET} {unknown}", user="Ada", channel="me", message="!so"), "Ada {unknown}")

    def test_added_settings_are_saved_and_removable(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "commands.json"
            commands = CommandFile(path)
            commands.add_text_command("lurk", "{user} is lurking", permission="subscriber", cooldown_seconds=30, aliases=["!l"])
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(
                saved["!lurk"],
                {"reply": "{user} is lurking", "permission": "subscriber", "cooldown_seconds": 30, "aliases": ["!l"]},
            )
            name, command = commands.text_entries()[0]
            self.assertEqual((name, command.aliases), ("!lurk", ("!l",)))
            self.assertEqual(commands.book.match("!l")[0], "!lurk")  # type: ignore[index]
            with self.assertRaises(CommandFileError):
                commands.add_text_command("!other", "x", aliases=["!song"])
            commands.remove_text_command("!lurk")
            self.assertNotIn("!lurk", json.loads(path.read_text(encoding="utf-8")))
            self.assertEqual(parse_aliases("dc, !Discord2  x"), ("!dc", "!discord2", "!x"))

    def test_missing_file_is_created(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "commands.json"
            commands = CommandFile(path)
            self.assertTrue(path.exists())
            self.assertIn("!playlist", commands.book.commands)
            self.assertIn("!queue", commands.book.commands)


if __name__ == "__main__":
    unittest.main()
