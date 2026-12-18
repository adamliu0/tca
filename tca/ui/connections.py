"""Client ID and secret forms for the Twitch and Spotify applications."""

from __future__ import annotations

import tkinter as tk
import webbrowser
from collections.abc import Callable

from tca.ui.theme import CARD, MUTED, SETUP_WRAP, TEXT, TONES
from tca.ui.widgets import Card, EntryBar, RoundButton, add_reveal_eye

SaveCallback = Callable[[str, str], None]


class CredentialForm:
    def __init__(
        self,
        parent: tk.Frame,
        root: tk.Tk,
        *,
        title: str,
        body: str,
        redirect: str,
        open_label: str,
        open_url: str,
        save_label: str,
        on_save: SaveCallback,
        on_saved: Callable[[], None],
        wraplength: int = SETUP_WRAP,
    ) -> None:
        self._root = root
        self._redirect = redirect
        self._open_url = open_url
        self._on_save = on_save
        self._on_saved = on_saved
        self._before: tk.Widget | None = None
        self._setup_shown = True
        self._copy_after: dict[RoundButton, str] = {}
        self.frame = Card(parent)
        host = self.frame.body
        tk.Label(host, text=title, bg=CARD, fg=TEXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        self._body = tk.Label(
            host,
            text=body,
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=wraplength,
        )
        self._body.pack(fill="x", pady=(4, 8))

        self._redirect_row = tk.Frame(host, bg=CARD)
        self._redirect_row.pack(fill="x")
        self._copy_button = RoundButton(self._redirect_row, text="Copy", command=self._copy_redirect)
        self._copy_button.pack(side="right", padx=(8, 0))
        redirect_bar = EntryBar(self._redirect_row, readonly=True)
        redirect_bar.pack(side="left", fill="x", expand=True)
        redirect_bar.entry.configure(font=("Segoe UI", 9), width=1)
        redirect_bar.entry.configure(state="normal")
        redirect_bar.entry.insert(0, redirect)
        redirect_bar.entry.configure(state="readonly")

        self._open = RoundButton(host, text=open_label, command=self._open)
        self._open.pack(anchor="w", pady=(8, 4))
        self._client_id = self._secret_field("Client ID")
        self._secret = self._secret_field("Client secret")
        RoundButton(host, text=save_label, command=self._save, size="regular").pack(anchor="w", pady=(8, 0))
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

    def anchor(self, before: tk.Widget) -> None:
        self._before = before

    def prefill(self, client_id: str, secret: str) -> None:
        if client_id and not self._client_id.get():
            self._client_id.insert(0, client_id)
        if secret and not self._secret.get():
            self._secret.insert(0, secret)

    def present(self, *, setup: bool) -> None:
        """Keep the client ID and secret bars on screen. Setup instructions show until the app is saved."""
        if not self.frame.winfo_manager() and self._before is not None:
            self.frame.pack(fill="x", pady=(4, 8), before=self._before)
        if setup == self._setup_shown:
            return
        self._setup_shown = setup
        if setup:
            if not self._open.winfo_manager():
                self._open.pack(anchor="w", pady=(8, 4), before=self._id_row)
            if not self._redirect_row.winfo_manager():
                self._redirect_row.pack(fill="x", before=self._open)
            if not self._body.winfo_manager():
                self._body.pack(fill="x", pady=(4, 8), before=self._redirect_row)
            return
        for widget in (self._body, self._redirect_row, self._open):
            if widget.winfo_manager():
                widget.pack_forget()

    def _secret_field(self, label: str) -> tk.Entry:
        row = tk.Frame(self.frame.body, bg=CARD)
        row.pack(fill="x", pady=(4, 0))
        if not hasattr(self, "_id_row"):
            self._id_row = row
        tk.Label(row, text=label, bg=CARD, fg=TEXT, font=("Segoe UI", 9), width=14, anchor="w").pack(side="left")
        copy = RoundButton(row, text="Copy", command=lambda: self._copy_text(entry.get(), row))
        copy.pack(side="right", padx=(8, 0))
        bar = EntryBar(row, show="*")
        bar.pack(side="left", fill="x", expand=True)
        entry = bar.entry
        entry.configure(width=1)
        add_reveal_eye(bar)
        return entry

    def _copy_redirect(self) -> None:
        self._copy_text(self._redirect, self._redirect_row)

    def _copy_text(self, text: str, owner: tk.Widget) -> None:
        self._root.clipboard_clear()
        self._root.clipboard_append(text)
        button = next(
            (child for child in owner.winfo_children() if isinstance(child, RoundButton) and child.cget("text") in {"Copy", "Copied"}),
            None,
        )
        if button is None:
            return
        button.configure(text="Copied")
        previous = self._copy_after.pop(button, None)
        if previous is not None:
            self._root.after_cancel(previous)

        def reset(target: RoundButton = button) -> None:
            self._copy_after.pop(target, None)
            try:
                target.configure(text="Copy")
            except tk.TclError:
                return

        self._copy_after[button] = self._root.after(2000, reset)

    def _open(self) -> None:
        try:
            webbrowser.open(self._open_url)
        except webbrowser.Error:
            self._set_note(f"Open {self._open_url} in a browser.")

    def _save(self) -> None:
        client_id = self._client_id.get().strip()
        secret = self._secret.get().strip()
        if not client_id or not secret:
            self._set_note("Paste both the client ID and the client secret.")
            return
        self._set_note("")
        self._on_save(client_id, secret)
        self._on_saved()

    def _set_note(self, text: str) -> None:
        if text:
            self._note.configure(text=text)
            if not self._note.winfo_ismapped():
                self._note.pack(fill="x", pady=(6, 0))
        elif self._note.winfo_ismapped():
            self._note.pack_forget()
