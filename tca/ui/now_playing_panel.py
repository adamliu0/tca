"""The now-playing card preview and its OBS address."""

from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path

from tca.now_playing import WidgetSite
from tca.ui.theme import CARD, LIVE_WRAP, MUTED, TEXT
from tca.ui.widgets import Card, EntryBar, RoundButton, add_reveal_eye

logger = logging.getLogger("tca")


class NowPlayingPanel:
    """The song card, plus the address OBS uses for a browser source."""

    def __init__(self, parent: tk.Frame, root: tk.Tk, site: WidgetSite, cache: Path, *, wraplength: int = LIVE_WRAP) -> None:
        self._root = root
        self._site = site
        self._cache = cache
        self._copy_after: str | None = None
        self.frame = Card(parent)
        host = self.frame.body
        tk.Label(host, text="Now playing", bg=CARD, fg=TEXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(
            fill="x"
        )
        self._note = tk.Label(
            host,
            text="",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=wraplength,
        )
        # A container frame has its own window, so the preview cannot cover the rest of TCA.
        if site.error:
            self._holder = None
            self._note.configure(text=site.error)
            self._note.pack(fill="x", pady=(8, 8))
        else:
            self._holder = tk.Frame(host, height=200, bg=CARD, highlightthickness=0, container=True)
            self._holder.pack(fill="x", pady=(8, 8))
            self._holder.pack_propagate(False)

        address = tk.Frame(host, bg=CARD)
        self._address = address
        address.pack(fill="x")
        self._copy_button = RoundButton(address, text="Copy", command=self._copy)
        self._copy_button.pack(side="right", padx=(8, 0))
        tk.Label(address, text="Browser Source Link", bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(side="left")
        address_bar = EntryBar(address, show="*")
        address_bar.pack(side="left", fill="x", expand=True, padx=(8, 0))
        entry = address_bar.entry
        entry.configure(width=1)
        entry.insert(0, site.url)
        entry.configure(state="readonly", font=("Segoe UI", 9))
        self._address_entry = entry
        add_reveal_eye(address_bar)

    def attach(self) -> None:
        holder = self._holder
        if holder is None:
            return
        self.frame.update_idletasks()
        width = holder.winfo_width()
        if width < 40:
            width = max(self.frame.winfo_width() - self.frame._padx * 2, 1)
        try:
            from tca.preview import embed_preview

            embed_preview(holder, self._site.preview_url, self._cache, width=width, height=200)
        except Exception:
            logger.exception("Could not open the song widget preview")
            holder.pack_forget()
            self._note.configure(
                text="The preview needs the WebView2 runtime. Copy the address below into OBS."
            )
            self._note.pack(fill="x", pady=(8, 8), before=self._address)

    def _copy(self) -> None:
        self._root.clipboard_clear()
        self._root.clipboard_append(self._site.url)
        self._copy_button.configure(text="Copied")
        if self._copy_after is not None:
            self._root.after_cancel(self._copy_after)
        self._copy_after = self._root.after(2000, self._reset_copy)

    def _reset_copy(self) -> None:
        self._copy_after = None
        try:
            self._copy_button.configure(text="Copy")
        except tk.TclError:
            return
