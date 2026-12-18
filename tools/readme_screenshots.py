"""Save the setup guide screenshots in docs/images.

Run from the repository root with TCA closed, because the song card needs port 8756:

    .\\.venv\\Scripts\\python.exe tools\\readme_screenshots.py

Every account, song, and ID shown is made up.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
import tempfile
import time
import tkinter as tk
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# TCA is not DPI aware, so Windows draws it at 100% and stretches it. Capture
# the stretched pixels, then shrink them back so the image matches the window.
SCALE = ctypes.windll.shcore.GetScaleFactorForDevice(0) / 100

from PIL import Image, ImageDraw, ImageFilter, ImageGrab  # noqa: E402

from tca.commands import CommandFile  # noqa: E402
from tca.now_playing import NowPlaying, NowPlayingFeed, WidgetSite  # noqa: E402
from tca.song_reward import DEFAULT_COST, MANAGED, MISSING  # noqa: E402
from tca.status import AppStatus  # noqa: E402
from tca.ui.window import StatusWindow  # noqa: E402

OUT = ROOT / "docs" / "images"
CHANNEL = "yourchannel"
FAKE_ID = "k3x9example0clientid0abc12"
FAKE_SECRET = "s3cr3texample0value0hidden0"
ART_URL = "https://i.scdn.co/image/example-cover"


class SampleBoard:
    def __init__(self, rows: tuple[tuple[int, str, str, str, str, str], ...] = ()) -> None:
        self.rows = rows

    def snapshot(self) -> tuple[tuple[int, str, str, str, str, str], ...]:
        return self.rows

    def remove(self, _index: int) -> None:
        return None


SONGS = (
    (1, "track1", "Neon Skyline", "The Night Owls", "pixel_fox", ART_URL),
    (2, "track2", "Paper Planes at Dawn", "Lumen Drift", "cozy_mae", ART_URL + "-2"),
    (3, "track3", "Static Hearts", "Velvet Arcade", "dj_turtle", ART_URL + "-3"),
)
COVERS = {
    ART_URL: ((100, 30, 160), "#ff7ac6", "#2a0f4f"),
    ART_URL + "-2": ((40, 90, 150), "#ffd36e", "#0f2a4f"),
    ART_URL + "-3": ((150, 40, 70), "#7af0ff", "#3f0f22"),
}


def sample_cover(url: str = ART_URL) -> bytes:
    (red, green, blue), sun, ground = COVERS[url]
    image = Image.new("RGB", (300, 300))
    draw = ImageDraw.Draw(image)
    for y in range(300):
        lift = y // 3
        draw.line([(0, y), (300, y)], fill=(min(red + lift, 255), green, min(blue + lift, 255)))
    draw.ellipse((70, 60, 230, 220), fill=sun)
    draw.rectangle((0, 190, 300, 300), fill=ground)
    for x in range(0, 300, 28):
        draw.rectangle((x, 150 + (x * 7) % 50, x + 18, 300), fill="#120726")
    image = image.filter(ImageFilter.GaussianBlur(1.2))
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def start_song_card() -> WidgetSite:
    site = WidgetSite(NowPlayingFeed(lambda: None, None))  # type: ignore[arg-type]
    site.start()
    if site.error:
        raise SystemExit(site.error + " Close TCA first.")
    return site


def play_sample(site: WidgetSite) -> None:
    site.feed._publish(
        NowPlaying(
            track_id="track0",
            title="Neon Skyline",
            artist="The Night Owls",
            requester="pixel_fox",
            image_url=ART_URL,
            progress_ms=74_000,
            duration_ms=213_000,
            is_playing=True,
            polled_at_ms=int(time.time() * 1000),
        ),
        (sample_cover(), "image/jpeg"),
    )


def settle(window: StatusWindow, seconds: float = 1.0) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        window.root.update()
        time.sleep(0.03)


def show(window: StatusWindow, taller: float = 1.0) -> None:
    """Open at the size TCA picks itself, optionally taller so a whole form fits."""
    window._sync()
    window._reveal()
    root = window.root
    if taller != 1.0:
        root.geometry(f"{root.winfo_width()}x{round(root.winfo_height() * taller)}+40+40")
    root.attributes("-topmost", True)
    root.lift()
    settle(window, 1.5)


def refresh(window: StatusWindow, seconds: float = 0.6) -> None:
    window._sync()
    settle(window, seconds)


def window_box(window: StatusWindow) -> tuple[int, int, int, int]:
    hwnd = ctypes.windll.user32.GetParent(window.root.winfo_id()) or window.root.winfo_id()
    rect = ctypes.wintypes.RECT()
    # The visible frame, without the invisible resize border.
    ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def widget_box(widget: tk.Misc, pad: int = 6) -> tuple[int, int, int, int]:
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    box = (x - pad, y - pad, x + widget.winfo_width() + pad, y + widget.winfo_height() + pad)
    return tuple(round(value * SCALE) for value in box)  # type: ignore[return-value]


def save(box: tuple[int, int, int, int], name: str, *, max_width: int = 1280) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    image = ImageGrab.grab(box, all_screens=True)
    if SCALE > 1:
        size = (round(image.width / SCALE), round(image.height / SCALE))
        image = image.resize(size, Image.Resampling.LANCZOS)
    if image.width > max_width:
        image = image.resize((max_width, round(image.height * max_width / image.width)), Image.Resampling.LANCZOS)
    image.save(OUT / name, optimize=True)
    print("Saved", OUT / name, image.size)


def new_window(status: AppStatus, folder: Path, **extra: object) -> StatusWindow:
    commands = CommandFile(folder / "commands.json")
    commands.reload_if_changed()
    return StatusWindow(status, lambda: None, lambda: None, commands=commands, **extra)  # type: ignore[arg-type]


def first_launch(folder: Path, site: WidgetSite) -> None:
    status = AppStatus()
    status.mark_twitch_needs_app()
    status.mark_spotify_needs_app()
    window = new_window(status, folder, requests=SampleBoard(), widget=site, widget_cache=folder / ".webview")
    try:
        show(window)
        settle(window, 1.5)
        save(window_box(window), "01-first-launch.png")
        window.root.geometry(f"{window.root.winfo_width()}x{round(window.root.winfo_height() * 1.3)}")
        window._twitch_form.prefill(FAKE_ID, FAKE_SECRET)
        refresh(window, 1.0)
        save(widget_box(window._connections.panel), "02-twitch-app.png")
    finally:
        window.root.destroy()


def spotify_app(folder: Path) -> None:
    status = AppStatus()
    status.mark_listening(CHANNEL)
    status.mark_spotify_needs_app()
    window = new_window(status, folder)
    try:
        window._twitch_form.prefill(FAKE_ID, FAKE_SECRET)
        window._spotify_form.prefill(FAKE_ID[::-1], FAKE_SECRET[::-1])
        show(window, taller=1.3)
        form = window._spotify_form.frame
        list_body = form.master
        list_body.master.yview_moveto(max(form.winfo_y() - 8, 0) / max(list_body.winfo_height(), 1))
        settle(window, 0.5)
        save(widget_box(window._connections.panel), "03-spotify-app.png")
    finally:
        window.root.destroy()


def running(folder: Path, site: WidgetSite) -> None:
    folder.joinpath("commands.json").write_text(
        """{
  "cooldown_seconds": 10,
  "!discord": "https://discord.gg/example",
  "!hug": {"reply": "{user} hugs {target}!", "aliases": ["!cuddle"]},
  "!so": {"reply": "Go follow {target} at https://twitch.tv/{target}", "permission": "moderator", "cooldown_seconds": 30},
  "!song": {"handler": "spotify_song"},
  "!playlist": {"handler": "spotify_playlist"},
  "!queue": {"handler": "spotify_queue"}
}
""",
        encoding="utf-8",
    )
    status = AppStatus()
    status.mark_listening(CHANNEL)
    status.mark_spotify_connected()
    status.set_reward("managed", MANAGED, DEFAULT_COST)
    window = new_window(
        status,
        folder,
        requests=SampleBoard(SONGS),
        widget=site,
        widget_cache=folder / ".webview",
        on_save_reward=lambda _cost: None,
    )
    assert window._requests is not None
    window._requests._art_bytes.update({url: sample_cover(url) for url in COVERS})
    try:
        show(window)
        settle(window, 2.5)
        save(window_box(window), "04-running.png")

        status.set_reward("missing", MISSING, DEFAULT_COST)
        refresh(window)
        assert window._requests is not None
        save(widget_box(window._requests.frame), "05-song-reward.png")

        panel = window._commands
        assert panel is not None
        panel._toggle_options()
        panel._name.insert(0, "!lurk")
        panel._reply.insert(0, "{user} is lurking. Enjoy the stream!")
        panel._permission.set("Subscribers")
        panel._cooldown.insert(0, "60")
        panel._aliases.insert(0, "!afk !brb")
        refresh(window, 0.8)
        save(widget_box(panel.frame), "06-command-options.png")
    finally:
        window.root.destroy()


def main() -> None:
    # WebView2 can still hold its cache for a moment after the window closes.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        folder = Path(temp)
        site = start_song_card()
        try:
            first_launch(folder, site)
            spotify_app(folder)
            play_sample(site)
            running(folder, site)
        finally:
            site.stop()


if __name__ == "__main__":
    main()
