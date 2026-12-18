"""Small status window. Updates never pull this window in front of a game."""

from __future__ import annotations

import base64
import ctypes
import sys
import tkinter as tk
import webbrowser
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from tkinter import ttk

from PIL import Image

from tca import __version__
from tca.bot import REDIRECT_URL as TWITCH_REDIRECT
from tca.commands import CommandFile
from tca.now_playing import WidgetSite
from tca.request_log import RequestBoard
from tca.spotify import REDIRECT_URI as SPOTIFY_REDIRECT
from tca.status import AppStatus, StatusRow, status_rows
from tca.updates import RELEASES_PAGE
from tca.ui.commands_panel import CommandPanel
from tca.ui.connections import CredentialForm, SaveCallback
from tca.ui.now_playing_panel import NowPlayingPanel
from tca.ui.requests_panel import RequestPanel
from tca.ui.theme import (
    BG,
    CARD,
    LIVE_WRAP,
    MUTED,
    PURPLE,
    PURPLE_DISABLED,
    PURPLE_HOVER,
    PURPLE_PRESSED,
    SETUP_WRAP,
    TEXT,
    TONES,
    assets_dir,
)
from tca.ui.widgets import Card, Disclosure, RoundButton, show_row_button

GOLDEN = (1 + 5 ** 0.5) / 2
_LIVE_MIN = 560
_SETUP_MIN = 348
_LOGO = assets_dir() / "tca.png"
_LOGO_SIZE = 48


def _header_logo(path: Path, size: int) -> tk.PhotoImage | None:
    """Shrink the app logo so the header can show it beside the title."""
    try:
        image = Image.open(path).convert("RGBA")
    except OSError:
        return None
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return tk.PhotoImage(data=base64.b64encode(buffer.getvalue()).decode("ascii"))


def _offscreen_origin() -> str:
    """A spot past every monitor, so the window can be measured before it is shown."""
    if sys.platform == "win32":
        metrics = ctypes.windll.user32.GetSystemMetrics
        x = int(metrics(76) + metrics(78) + 80)
        y = int(metrics(77))
        return f"+{x}+{y}"
    return "+10000+0"


def golden_window(needed_w: int, needed_h: int, screen_w: int, screen_h: int) -> tuple[int, int]:
    """Smallest golden rectangle that holds the content and still fits on the screen."""
    width = max(needed_w, round(needed_h * GOLDEN))
    height = max(needed_h, round(width / GOLDEN))
    screen_w = max(screen_w, 1)
    screen_h = max(screen_h, 1)
    if width <= screen_w and height <= screen_h:
        return width, height
    scale = min(screen_w / width, screen_h / height)
    return max(1, round(width * scale)), max(1, round(height * scale))


class StatusWindow:
    def __init__(
        self,
        status: AppStatus,
        on_link_twitch: Callable[[], None],
        on_link_spotify: Callable[[], None],
        on_save_twitch: SaveCallback | None = None,
        on_save_spotify: SaveCallback | None = None,
        on_unlink_twitch: Callable[[], None] | None = None,
        on_unlink_spotify: Callable[[], None] | None = None,
        commands: CommandFile | None = None,
        requests: RequestBoard | None = None,
        widget: WidgetSite | None = None,
        widget_cache: Path | None = None,
        on_save_reward: Callable[[int], None] | None = None,
    ) -> None:
        self._status = status
        self._update_shown: str | None = None
        self._needed_setup = False
        self._actions = {"Twitch": on_link_twitch, "Spotify": on_link_spotify}
        self._unlink_actions = {"Twitch": on_unlink_twitch, "Spotify": on_unlink_spotify}
        if sys.platform == "win32":
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TCA.TwitchChatAssistant")
        self.root = tk.Tk()
        # Stay invisible until the cards have their final size. Showing earlier
        # paints every resize as the rounded panels measure themselves.
        try:
            self.root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.root.withdraw()
        self.root.title("TCA")
        self.root.configure(bg=BG)
        self._apply_icon()
        self.root.resizable(True, True)
        self.root.minsize(760, 480)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)
        self._styles()

        shell = tk.Frame(self.root, bg=BG, padx=18, pady=16)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(2, weight=1)

        header = tk.Frame(shell, bg=BG)
        header.grid(row=0, column=0, sticky="ew")
        self._mark_image = _header_logo(_LOGO, _LOGO_SIZE)
        if self._mark_image is not None:
            tk.Label(
                header,
                image=self._mark_image,
                bg=BG,
                bd=0,
                highlightthickness=0,
            ).pack(side="left", padx=(0, 10))
        else:
            mark = tk.Frame(header, bg=PURPLE, width=14, height=14, highlightthickness=0)
            mark.pack(side="left", padx=(0, 8), pady=(6, 0))
            mark.pack_propagate(False)
        titles = tk.Frame(header, bg=BG)
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text="TCA", bg=BG, fg=TEXT, font=("Segoe UI", 18, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            titles,
            text="Twitch Chat Assistant",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 10),
            anchor="w",
        ).pack(fill="x")
        version = tk.Frame(header, bg=BG)
        version.pack(side="right", anchor="n")
        self._update_button = RoundButton(version, text="Download update", command=self._open_update)
        self._version_label = tk.Label(
            version,
            text=f"Version {__version__}",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="e",
        )
        self._version_label.pack(side="right", padx=(8, 0))
        tk.Frame(shell, bg=PURPLE, height=2, highlightthickness=0).grid(row=1, column=0, sticky="ew", pady=(12, 12))

        body = tk.Frame(shell, bg=BG)
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=618, minsize=_LIVE_MIN)
        body.columnconfigure(1, weight=382, minsize=_SETUP_MIN)
        body.rowconfigure(0, weight=1)
        live = tk.Frame(body, bg=BG)
        live.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        setup = tk.Frame(body, bg=BG)
        setup.grid(row=0, column=1, sticky="nsew")

        self._rows: dict[str, dict[str, tk.Widget]] = {}
        accounts_card = Card(setup)
        accounts_card.pack(fill="x", pady=(0, 8))
        accounts = accounts_card.body
        tk.Label(accounts, text="Status", bg=CARD, fg=TEXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x", pady=(0, 8))
        for name in ("Program", "Twitch", "Spotify"):
            self._rows[name] = self._build_row(accounts, name, bg=CARD)

        self._footer = tk.Label(
            shell,
            text="Leave this window running in the background to maintain TCA Bot functions and commands.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=1100,
        )
        self._connections = Disclosure(setup, self.root, "Connections")
        self._connections.frame.pack(fill="x", pady=(0, 8))
        connection_tail = tk.Frame(self._connections.body, bg=CARD)
        self._twitch_form = CredentialForm(
            self._connections.body,
            self.root,
            title="Twitch connection",
            body=(
                "Twitch requires an application before a sign-in can work. Create one in category "
                "Chat Bot with this redirect URL. Any unused name works, such as TCA and your channel name. "
                "This is once for this copy of TCA. Afterward, Link Twitch is the sign-in."
            ),
            redirect=TWITCH_REDIRECT,
            open_label="Open the Twitch console",
            open_url="https://dev.twitch.tv/console/apps",
            save_label="Save Twitch app",
            on_save=on_save_twitch or _noop_save,
            on_saved=self._sync,
            wraplength=SETUP_WRAP,
        )
        self._spotify_form = CredentialForm(
            self._connections.body,
            self.root,
            title="Spotify connection",
            body=(
                "Create an app on your Spotify account, add this redirect URL, and paste the client ID "
                "and secret. TCA will then ask you to approve Spotify."
            ),
            redirect=SPOTIFY_REDIRECT,
            open_label="Open the Spotify dashboard",
            open_url="https://developer.spotify.com/dashboard",
            save_label="Save Spotify app",
            on_save=on_save_spotify or _noop_save,
            on_saved=self._sync,
            wraplength=SETUP_WRAP,
        )
        self._requests = (
            RequestPanel(
                live,
                requests,
                on_changed=self._sync,
                root=self.root,
                wraplength=LIVE_WRAP,
                on_save_reward=on_save_reward,
            )
            if requests is not None
            else None
        )
        self._widget = (
            NowPlayingPanel(live, self.root, widget, widget_cache or Path("."), wraplength=LIVE_WRAP)
            if widget is not None
            else None
        )
        self._twitch_form.anchor(connection_tail)
        self._spotify_form.anchor(connection_tail)
        connection_tail.pack(fill="x")
        self._commands = (
            CommandPanel(setup, commands, on_changed=self._sync, wraplength=SETUP_WRAP, expand=True)
            if commands is not None
            else None
        )
        live.columnconfigure(0, weight=1)
        live.rowconfigure(1, weight=1)
        if self._widget is not None:
            self._widget.frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        if self._requests is not None:
            self._requests.frame.grid(row=1, column=0, sticky="nsew")
        # Commands is placed first so a shorter window keeps that section intact.
        accounts_card.pack_forget()
        self._connections.frame.pack_forget()
        if self._commands is not None:
            self._commands.frame.pack(side="bottom", fill="both", expand=True)
            self._connections.cover(self._commands.frame)
        accounts_card.pack(side="top", fill="x", pady=(0, 8))
        self._connections.frame.pack(side="top", fill="x", pady=(0, 8))
        self._footer.grid(row=3, column=0, sticky="ew", pady=(14, 0))

        self._placed = False
        self._size: tuple[int, int] | None = None
        self._offscreen = _offscreen_origin()
        self.root.geometry(f"1100x680{self._offscreen}")
        self._map_hidden()
        if self._widget is not None:
            self._widget.attach()

    def prefill(
        self,
        *,
        twitch_id: str = "",
        twitch_secret: str = "",
        spotify_id: str = "",
        spotify_secret: str = "",
    ) -> None:
        self._twitch_form.prefill(twitch_id, twitch_secret)
        self._spotify_form.prefill(spotify_id, spotify_secret)

    def run(self) -> None:
        self._sync()
        self._dark_title_bar()
        icon_ico = assets_dir() / "tca.ico"
        if icon_ico.exists():
            self._set_windows_icon(icon_ico)
        self._reveal()
        self._bring_forward()
        self.root.after(400, self._refresh)
        self.root.mainloop()

    def _apply_icon(self) -> None:
        icon_png = assets_dir() / "tca.png"
        if not icon_png.exists():
            return
        self._icon_image = tk.PhotoImage(file=str(icon_png))
        self.root.iconphoto(True, self._icon_image)
        icon_ico = icon_png.with_suffix(".ico")
        if icon_ico.exists():
            try:
                self.root.iconbitmap(default=str(icon_ico))
            except tk.TclError:
                pass
            self._set_windows_icon(icon_ico)

    def _set_windows_icon(self, icon_ico: Path) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        user32.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        user32.SendMessageW.restype = ctypes.c_void_p
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        big = user32.LoadImageW(None, str(icon_ico), 1, 32, 32, 0x10)
        small = user32.LoadImageW(None, str(icon_ico), 1, 16, 16, 0x10)
        if not big and not small:
            return
        self.root.update_idletasks()
        hwnds = [int(self.root.winfo_id())]
        parent = user32.GetParent(hwnds[0])
        if parent:
            hwnds.append(int(parent))
        for hwnd in hwnds:
            if big:
                user32.SendMessageW(hwnd, 0x0080, 1, big)
            if small:
                user32.SendMessageW(hwnd, 0x0080, 0, small)

    def _styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self._purple_button(style, "Link.TButton", padding=(10, 2))
        self._purple_button(style, "Primary.TButton", padding=(12, 6))
        self._purple_button(style, "Ghost.TButton", padding=(10, 4))

    def _purple_button(self, style: ttk.Style, name: str, *, padding: tuple[int, int]) -> None:
        """Flat Twitch purple, the same color as the logo and the header line.

        The clam theme lightens a button unless the border shades match the face.
        """
        style.configure(
            name,
            padding=padding,
            background=PURPLE,
            foreground="#ffffff",
            borderwidth=0,
            relief="flat",
            focusthickness=0,
            focuscolor=PURPLE,
            bordercolor=PURPLE,
            lightcolor=PURPLE,
            darkcolor=PURPLE,
            font=("Segoe UI", 9),
        )
        style.map(
            name,
            background=[("pressed", PURPLE_PRESSED), ("active", PURPLE_HOVER), ("disabled", PURPLE_DISABLED)],
            foreground=[("disabled", MUTED)],
            bordercolor=[("pressed", PURPLE_PRESSED), ("active", PURPLE_HOVER), ("disabled", PURPLE_DISABLED)],
            lightcolor=[("pressed", PURPLE_PRESSED), ("active", PURPLE_HOVER), ("disabled", PURPLE_DISABLED)],
            darkcolor=[("pressed", PURPLE_PRESSED), ("active", PURPLE_HOVER), ("disabled", PURPLE_DISABLED)],
            focuscolor=[("pressed", PURPLE_PRESSED), ("active", PURPLE_HOVER), ("disabled", PURPLE_DISABLED)],
        )

    def _build_row(self, parent: tk.Frame, name: str, *, bg: str = BG) -> dict[str, tk.Widget]:
        frame = tk.Frame(parent, bg=bg)
        frame.pack(fill="x", pady=(0, 6))
        frame.columnconfigure(1, weight=1)

        dot = tk.Canvas(frame, width=12, height=12, bg=bg, highlightthickness=0, bd=0)
        dot.create_oval(1, 1, 11, 11, fill=TONES["wait"], outline="", tags="mark")
        dot.grid(row=0, column=0, rowspan=2, padx=(0, 8), sticky="nw", pady=(4, 0))

        tk.Label(frame, text=name, bg=bg, fg=TEXT, font=("Segoe UI", 11, "bold"), anchor="w").grid(
            row=0, column=1, sticky="w"
        )
        actions = tk.Frame(frame, bg=bg)
        actions.grid(row=0, column=2, sticky="e")
        button = RoundButton(actions, text="Link", command=self._actions.get(name))
        button.pack(side="left")
        button.pack_forget()
        unlink = RoundButton(actions, text="Unlink", command=self._unlink_actions.get(name))
        unlink.pack(side="left", padx=(6, 0))
        unlink.pack_forget()

        value = tk.Label(frame, text="…", bg=bg, fg=TONES["wait"], font=("Segoe UI", 10), anchor="w")
        value.grid(row=1, column=1, columnspan=2, sticky="w")

        detail = tk.Label(
            frame,
            text="",
            bg=bg,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=SETUP_WRAP,
        )
        detail.grid(row=2, column=1, columnspan=2, sticky="ew", pady=(2, 0))
        detail.grid_remove()
        return {"dot": dot, "value": value, "button": button, "unlink": unlink, "detail": detail}

    def _refresh(self) -> None:
        try:
            if not self.root.winfo_exists():
                return
            self._sync()
            # Reschedule only. Do not lift or focus the window.
            self.root.after(400, self._refresh)
        except tk.TclError:
            return

    def _sync(self) -> None:
        snapshot = self._status.snapshot()
        self._apply(status_rows(snapshot))
        self._twitch_form.present(setup=snapshot.twitch_state == "needs_setup")
        self._spotify_form.present(setup=snapshot.spotify_state == "needs_setup")
        needs_setup = "needs_setup" in (snapshot.twitch_state, snapshot.spotify_state)
        # Open the forms when setup becomes needed. Closing them afterward sticks.
        if needs_setup and not self._needed_setup:
            self._connections.open(True)
        self._needed_setup = needs_setup
        if self._requests is not None:
            self._requests.sync()
            self._requests.show_reward(snapshot.reward_state, snapshot.reward_detail, snapshot.reward_cost)
        if self._commands is not None:
            self._commands.sync()
        self._show_update(snapshot.update_version)
        self._fit()

    def _show_update(self, version: str) -> None:
        if version == self._update_shown:
            return
        self._update_shown = version
        if not version:
            self._update_button.pack_forget()
            self._version_label.configure(text=f"Version {__version__}", fg=MUTED)
            return
        self._version_label.configure(text=f"Version {version} is available", fg=PURPLE)
        if not self._update_button.winfo_manager():
            self._update_button.pack(side="right")

    def _open_update(self) -> None:
        url = self._status.snapshot().update_url or RELEASES_PAGE
        try:
            webbrowser.open(url)
        except webbrowser.Error:
            self._version_label.configure(text=f"Open {url} in a browser.")

    def _fit(self) -> None:
        # The first show uses a golden rectangle. Later status updates must not
        # pull the window back, or a resize the user just made would not stick.
        if self._placed:
            return
        self._settle_layout()
        needed_w = max(self.root.winfo_reqwidth(), 1)
        needed_h = max(self.root.winfo_reqheight(), 1)
        screen_w = max(self.root.winfo_screenwidth() - 48, 1)
        screen_h = max(self.root.winfo_screenheight() - 96, 1)
        width, height = golden_window(needed_w, needed_h, screen_w, screen_h)
        self._size = (width, height)
        self._placed = True
        # Keep the measured window off-screen. _reveal moves it into place.
        self.root.geometry(f"{width}x{height}{self._offscreen}")
        self._settle_layout()
        grown_w = max(self.root.winfo_reqwidth(), 1)
        grown_h = max(self.root.winfo_reqheight(), 1)
        if grown_w > width or grown_h > height:
            width, height = golden_window(grown_w, grown_h, screen_w, screen_h)
            self._size = (width, height)
            self.root.geometry(f"{width}x{height}{self._offscreen}")
            self._settle_layout()

    def _settle_layout(self) -> None:
        """Let the rounded cards finish measuring before anything is painted."""
        previous: tuple[object, ...] | None = None
        for _ in range(8):
            self.root.update()
            signature = self._shape_signature()
            if signature == previous:
                return
            previous = signature

    def _shape_signature(self) -> tuple[object, ...]:
        found: list[object] = []

        def walk(widget: tk.Misc) -> None:
            canvas = getattr(widget, "_canvas", None)
            if isinstance(canvas, tk.Canvas):
                found.append((int(canvas.cget("height")), widget.winfo_width(), widget.winfo_reqheight()))
            for child in widget.winfo_children():
                walk(child)

        walk(self.root)
        found.append(
            (
                self.root.winfo_width(),
                self.root.winfo_height(),
                self.root.winfo_reqwidth(),
                self.root.winfo_reqheight(),
            )
        )
        return tuple(found)

    def _map_hidden(self) -> None:
        """Map the window so Tk can measure it without bringing it forward."""
        self.root.update_idletasks()
        if sys.platform != "win32":
            self.root.deiconify()
            return
        user32 = ctypes.windll.user32
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.ShowWindow.restype = ctypes.c_bool
        child = int(self.root.winfo_id())
        parent = user32.GetParent(child) or child
        user32.ShowWindow(parent, 4)

    def _reveal(self) -> None:
        """Move the finished window into place and show it in one step."""
        if not self._placed:
            self._fit()
        width, height = self._size or (max(self.root.winfo_width(), 1), max(self.root.winfo_height(), 1))
        self.root.geometry(f"{width}x{height}+120+120")
        self._settle_layout()
        try:
            self.root.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        self.root.deiconify()

    def _bring_forward(self) -> None:
        self.root.lift()
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        user32.SetForegroundWindow.restype = ctypes.c_bool
        child = int(self.root.winfo_id())
        user32.SetForegroundWindow(user32.GetParent(child) or child)

    def _apply(self, rows: list[StatusRow]) -> None:
        for row in rows:
            widgets = self._rows[row.name]
            color = TONES[row.tone]
            value: tk.Label = widgets["value"]  # type: ignore[assignment]
            dot: tk.Canvas = widgets["dot"]  # type: ignore[assignment]
            detail: tk.Label = widgets["detail"]  # type: ignore[assignment]
            button: ttk.Button = widgets["button"]  # type: ignore[assignment]
            unlink: ttk.Button = widgets["unlink"]  # type: ignore[assignment]

            if value.cget("text") != row.value or value.cget("fg") != color:
                value.configure(text=row.value, fg=color)
            if str(dot.itemcget("mark", "fill")) != color:
                dot.itemconfigure("mark", fill=color)

            if row.detail:
                detail.configure(text=row.detail)
                if not detail.winfo_ismapped():
                    detail.grid()
            elif detail.winfo_ismapped():
                detail.grid_remove()

            show_row_button(button, row.button, row.button_enabled, before=unlink)
            show_row_button(unlink, row.unlink, row.unlink_enabled)

    def _dark_title_bar(self) -> None:
        if sys.platform != "win32":
            return
        try:
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            value = ctypes.c_int(1)
            for attribute in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
            # Windows 11 rounds the window. Older Windows ignores this attribute.
            corners = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corners), ctypes.sizeof(corners))
        except (AttributeError, OSError):
            return


def _noop_save(_client_id: str, _secret: str) -> None:
    return
