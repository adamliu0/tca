"""Song requests still waiting in Spotify's queue."""

from __future__ import annotations

import base64
import logging
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from collections.abc import Callable

from tca.artwork import card_images, fetch_album_art
from tca.request_log import RequestBoard, RequestLogError
from tca.ui.theme import BUTTON_FONT, BUTTON_RADIUS, CARD, LIVE_WRAP, MUTED, TEXT, TONES
from tca.ui.widgets import BoundedScroll, Card, EntryBar, FadingNote, RoundButton, label_width, pill_button

logger = logging.getLogger("tca")


class RequestPanel:
    """Waiting song requests, each on a card washed with its album colors."""

    _CARD_HEIGHT = 96
    _ART_SIZE = 72

    def __init__(
        self,
        parent: tk.Frame,
        requests: RequestBoard,
        on_changed: Callable[[], None],
        root: tk.Tk,
        *,
        wraplength: int = LIVE_WRAP,
        on_save_reward: Callable[[int], None] | None = None,
    ) -> None:
        self._requests = requests
        self._on_changed = on_changed
        self._on_save_reward = on_save_reward
        self._reward_shown: tuple[str, str, int] | None = None
        self._root = root
        self._shown: tuple[tuple[int, str, str, str, str, str], ...] | None = None
        self._art_bytes: dict[str, bytes] = {}
        self._art_ready: queue.Queue[tuple[str, bytes | None]] = queue.Queue()
        self._loading: set[str] = set()
        self._photos: dict[tuple[str, int, str], tk.PhotoImage] = {}
        self._cards: list[tk.Canvas] = []
        self._width = 0
        self._title_font = tkfont.Font(family="Segoe UI", size=12, weight="bold")
        self._artist_font = tkfont.Font(family="Segoe UI", size=10)
        self._by_font = tkfont.Font(family="Segoe UI", size=9)
        self._button_font_size = BUTTON_FONT
        self.frame = Card(parent, expand=True)
        self._sizing = False
        host = self.frame.body
        self._intro = tk.Frame(host, bg=CARD)
        self._intro.pack(fill="x")
        tk.Label(self._intro, text="Song requests", bg=CARD, fg=TEXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(
            fill="x"
        )
        tk.Label(
            self._intro,
            text="Viewers' songs still waiting. Remove drops one from this list and from !queue.",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=wraplength,
        ).pack(fill="x", pady=(4, 8))
        self._reward = tk.Frame(self._intro, bg=CARD)
        self._reward_text = tk.Label(
            self._reward,
            text="",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=wraplength,
        )
        self._reward_text.pack(fill="x")
        self._reward_form = tk.Frame(self._reward, bg=CARD)
        tk.Label(self._reward_form, text="Cost in points", bg=CARD, fg=TEXT, font=("Segoe UI", 9)).pack(side="left")
        self._reward_button = RoundButton(self._reward_form, text="Create reward", command=self._save_reward)
        self._reward_button.pack(side="right", padx=(8, 0))
        cost_bar = EntryBar(self._reward_form)
        cost_bar.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self._cost = cost_bar.entry
        self._cost.configure(width=1)
        self._cost.bind("<Return>", lambda _event: self._save_reward() or "break")
        self._rows = BoundedScroll(host, root)
        self._rows.frame.pack(fill="x", anchor="nw")
        self._scroll = self._rows.canvas
        self._list = self._rows.body
        self._scroll.bind("<Configure>", self._fit_width, add="+")
        self.frame.bind("<Configure>", self._fit_rows, add="+")
        host.bind("<Configure>", self._fit_rows)
        self._note = tk.Label(
            host,
            text="",
            bg=CARD,
            fg=TONES["bad"],
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=wraplength,
        )
        self._note.bind("<Map>", self._fit_rows)
        self._note.bind("<Unmap>", self._fit_rows)
        self._fading = FadingNote(self._note, on_changed)

    def sync(self) -> None:
        self._take_art()
        shown = self._requests.snapshot()
        if shown == self._shown:
            return
        self._shown = shown
        self._rebuild()

    def show_reward(self, state: str, detail: str, cost: int) -> None:
        """Whether failed requests are refunded, with a way to create the reward or change its cost."""
        shown = (state, detail, cost)
        if shown == self._reward_shown:
            return
        previous = self._reward_shown
        self._reward_shown = shown
        if state == "unknown" or self._on_save_reward is None:
            if self._reward.winfo_manager():
                self._reward.pack_forget()
                self._fit_rows()
            return
        self._reward_text.configure(text=detail, fg=TONES["ok"] if state == "managed" else MUTED)
        if not self._reward.winfo_manager():
            self._reward.pack(fill="x", pady=(0, 8))
        if state in {"managed", "missing", "unmanaged"}:
            label = "Save cost" if state == "managed" else "Create reward"
            self._reward_button.configure(text=label, state=tk.NORMAL)
            if cost and (previous is None or previous[2] != cost or previous[0] != state):
                self._cost.delete(0, "end")
                self._cost.insert(0, str(cost))
            if not self._reward_form.winfo_manager():
                self._reward_form.pack(fill="x", pady=(6, 0))
        elif state == "working":
            self._reward_button.configure(state=tk.DISABLED)
        elif self._reward_form.winfo_manager():
            self._reward_form.pack_forget()
        self._fit_rows()

    def _save_reward(self) -> None:
        if self._on_save_reward is None:
            return
        try:
            cost = int(self._cost.get().strip().replace(",", ""))
        except ValueError:
            cost = 0
        if cost < 1:
            self._set_note("The cost is a whole number of channel points, such as 500.")
            return
        self._on_save_reward(cost)

    def _fit_rows(self, _event: object = None) -> None:
        """Keep the list as tall as its cards, and no taller than the room under the heading."""
        if self._sizing:
            return
        self._sizing = True
        try:
            self.frame.update_idletasks()
            body_h = self.frame.body.winfo_height()
            content = max(self._list.winfo_reqheight(), 1)
            if body_h < 40:
                self._rows.set_view(content)
                return
            note_h = self._note.winfo_height() + 6 if self._note.winfo_ismapped() else 0
            available = body_h - self._intro.winfo_height() - note_h
            self._rows.set_view(min(content, max(available, 1)))
        finally:
            self._sizing = False

    def _fit_width(self, event: tk.Event) -> None:
        width = int(event.width)
        if abs(width - self._width) < 4:
            return
        self._width = width
        self._rebuild()

    def _rebuild(self) -> None:
        for child in self._list.winfo_children():
            child.destroy()
        self._cards = []
        shown = self._shown or ()
        if not shown:
            tk.Label(
                self._list,
                text="No song requests are waiting.",
                bg=CARD,
                fg=MUTED,
                font=("Segoe UI", 9),
                anchor="w",
            ).pack(fill="x")
            self._fit_rows()
            return
        width = max(self._width, self._scroll.winfo_width(), 280)
        for index, _track_id, title, artist, viewer, image_url in shown:
            card = tk.Canvas(
                self._list,
                width=width,
                height=self._CARD_HEIGHT,
                bg=CARD,
                highlightthickness=0,
                bd=0,
            )
            card.pack(fill="x", pady=(0, 8))
            card.index = index  # type: ignore[attr-defined]
            card.art_url = image_url  # type: ignore[attr-defined]
            card.details = (title, artist, viewer)  # type: ignore[attr-defined]
            card.hover = False  # type: ignore[attr-defined]
            card.bind("<Motion>", lambda event, target=card: self._hover(target, event))
            card.bind("<Leave>", lambda _event, target=card: self._hover(target, None))
            card.bind("<Button-1>", lambda event, target=card: self._click(target, event))
            self._cards.append(card)
            self._paint(card)
            if image_url:
                self._want_art(image_url)
        self._fit_rows()

    def _paint(self, card: tk.Canvas) -> None:
        width = max(int(card.cget("width")), 280)
        title, artist, viewer = card.details  # type: ignore[attr-defined]
        url = str(card.art_url)  # type: ignore[attr-defined]
        wash, thumb = self._photos_for(url, width)
        card.delete("all")
        card.create_image(0, 0, image=wash, anchor="nw")
        card.wash = wash  # type: ignore[attr-defined]
        if thumb is not None:
            card.create_image(12, 12, image=thumb, anchor="nw")
            card.thumb = thumb  # type: ignore[attr-defined]
        button = self._remove_box(width)
        text_width = max(button[0] - 108, 40)
        card.create_text(
            96,
            24,
            text=_fit_text(title, self._title_font, text_width),
            anchor="w",
            fill="#f4f4f5",
            font=self._title_font,
        )
        card.create_text(
            96,
            48,
            text=_fit_text(artist, self._artist_font, text_width),
            anchor="w",
            fill="#d4d4dc",
            font=self._artist_font,
        )
        card.create_text(
            96,
            70,
            text=_fit_text(f"Requested by {viewer}", self._by_font, text_width),
            anchor="w",
            fill="#c8c8d0",
            font=self._by_font,
        )
        self._draw_remove(card, button, bool(card.hover))  # type: ignore[attr-defined]
        card.remove_box = button  # type: ignore[attr-defined]

    def _photos_for(self, url: str, width: int) -> tuple[tk.PhotoImage, tk.PhotoImage | None]:
        data = self._art_bytes.get(url) if url else None
        key = (url if data else "", width)
        wash = self._photos.get((*key, "wash"))
        thumb = self._photos.get((*key, "thumb"))
        if wash is not None and (data is None or thumb is not None):
            return wash, thumb
        wash_png, thumb_png = card_images(data, width=width, height=self._CARD_HEIGHT, art_size=self._ART_SIZE)
        wash = tk.PhotoImage(data=base64.b64encode(wash_png).decode("ascii"))
        self._photos[(*key, "wash")] = wash
        if thumb_png is None:
            return wash, None
        thumb = tk.PhotoImage(data=base64.b64encode(thumb_png).decode("ascii"))
        self._photos[(*key, "thumb")] = thumb
        return wash, thumb

    def _want_art(self, url: str) -> None:
        if url in self._art_bytes or url in self._loading:
            return
        self._loading.add(url)

        def work() -> None:
            try:
                data = fetch_album_art(url)
            except Exception:
                logger.exception("Could not load album art.")
                data = None
            self._art_ready.put((url, data))

        threading.Thread(target=work, name="tca-request-art", daemon=True).start()

    def _take_art(self) -> None:
        """Apply pictures fetched off the UI thread. Tk cannot be touched from that thread."""
        try:
            while True:
                url, data = self._art_ready.get_nowait()
                self._loading.discard(url)
                if not data:
                    continue
                self._art_bytes[url] = data
                for card in list(self._cards):
                    try:
                        exists = bool(card.winfo_exists())
                    except tk.TclError:
                        continue
                    if exists and getattr(card, "art_url", "") == url:
                        self._paint(card)
        except queue.Empty:
            return

    def _remove_box(self, width: int) -> tuple[int, int, int, int]:
        button_w = label_width("Remove", self._button_font_size) + 44
        button_h = 36
        x2 = width - 14
        x1 = x2 - button_w
        y1 = (self._CARD_HEIGHT - button_h) / 2
        return int(x1), int(y1), int(x2), int(y1 + button_h)

    def _draw_remove(self, card: tk.Canvas, box: tuple[int, int, int, int], hovered: bool) -> None:
        x1, y1, x2, y2 = box
        pill_button(
            card,
            x1,
            y1,
            x2,
            y2,
            "Remove",
            hover=hovered,
            font_size=self._button_font_size,
            radius=BUTTON_RADIUS,
            tags="remove",
        )

    def _hover(self, card: tk.Canvas, event: tk.Event | None) -> None:
        box = getattr(card, "remove_box", None)
        inside = event is not None and box is not None and _inside(box, event.x, event.y)
        if inside == bool(getattr(card, "hover", False)):
            return
        card.hover = inside  # type: ignore[attr-defined]
        card.delete("remove")
        if box is not None:
            self._draw_remove(card, box, inside)
        card.configure(cursor="hand2" if inside else "")

    def _click(self, card: tk.Canvas, event: tk.Event) -> None:
        box = getattr(card, "remove_box", None)
        if box is None or not _inside(box, event.x, event.y):
            return
        self._remove(int(card.index))  # type: ignore[attr-defined]

    def _remove(self, index: int) -> None:
        try:
            removed = self._requests.remove(index)
        except RequestLogError as exc:
            self._set_note(str(exc))
            return
        self._set_note(f"Removed {removed.title}. Spotify may still play it.", ok=True)
        self._on_changed()

    def _set_note(self, text: str, *, ok: bool = False) -> None:
        self._fading.set(text, ok=ok)


def _inside(box: tuple[int, int, int, int], x: int, y: int) -> bool:
    x1, y1, x2, y2 = box
    return x1 <= x <= x2 and y1 <= y <= y2


def _fit_text(text: str, font: tkfont.Font, width: int) -> str:
    if font.measure(text) <= width:
        return text
    trimmed = text
    while trimmed and font.measure(trimmed + "…") > width:
        trimmed = trimmed[:-1]
    return (trimmed.rstrip() or text[:1]) + "…"
