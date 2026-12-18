"""Add and remove chat commands from the status window."""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from collections.abc import Callable

from tca.commands import (
    PERMISSION_LABELS,
    PERMISSIONS,
    CommandFile,
    CommandFileError,
    TextCommand,
    parse_aliases,
)
from tca.ui.theme import CARD, FIELD, LINE, MUTED, PURPLE, SETUP_WRAP, TEXT, TONES
from tca.ui.widgets import BoundedScroll, Card, EntryBar, FadingNote, RoundButton

_COMMAND_LIST_MAX = 200
_ROWS_KEPT = 3


class CommandPanel:
    """Add and remove text commands. Built-in Spotify commands stay."""

    def __init__(
        self,
        parent: tk.Frame,
        commands: CommandFile,
        on_changed: Callable[[], None],
        *,
        wraplength: int = SETUP_WRAP,
        outer: BoundedScroll | None = None,
        expand: bool = False,
    ) -> None:
        self._commands = commands
        self._on_changed = on_changed
        self._shown: tuple[tuple[str, TextCommand], ...] | None = None
        self._handlers: tuple[str, ...] | None = None
        self._sizing = False
        self.frame = Card(parent, expand=expand)
        self._host = self.frame.body
        self._intro = tk.Frame(self._host, bg=CARD)
        self._intro.pack(fill="x")
        tk.Label(self._intro, text="Commands", bg=CARD, fg=TEXT, font=("Segoe UI", 11, "bold"), anchor="w").pack(
            fill="x"
        )
        tk.Label(
            self._intro,
            text=(
                "Add a name such as !discord and the reply chat should see. "
                "{user} is the chatter, {target} is the name after the command, and {channel} is you."
            ),
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=wraplength,
        ).pack(fill="x", pady=(4, 8))
        self._built_in = tk.Label(
            self._intro,
            text="",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=wraplength,
        )
        self._built_in.pack(fill="x", pady=(0, 6))
        self._form = tk.Frame(self._host, bg=CARD)
        self._form.pack(side="bottom", fill="x", pady=(8, 0))
        self._rows = BoundedScroll(self._host, parent.winfo_toplevel(), outer=outer)
        self._rows.frame.pack(fill="both", expand=True)
        self._list = self._rows.body
        self._name = self._field("Name")
        self._reply = self._field("Reply")
        self._name.bind("<Return>", self._add_event)
        self._reply.bind("<Return>", self._add_event)
        self._more = tk.Label(
            self._form,
            text="More options \u25b8",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9, "underline"),
            anchor="w",
            cursor="hand2",
        )
        self._more.pack(fill="x", pady=(6, 0))
        self._more.bind("<Button-1>", self._toggle_options)
        self._options = tk.Frame(self._form, bg=CARD)
        self._permission = tk.StringVar(value=PERMISSION_LABELS["everyone"])
        self._permission_menu(self._options)
        self._cooldown = self._field("Cooldown (sec)", parent=self._options)
        self._aliases = self._field("Aliases", parent=self._options)
        self._cooldown.bind("<Return>", self._add_event)
        self._aliases.bind("<Return>", self._add_event)
        self._add = RoundButton(self._form, text="Add command", command=self._add_command, size="regular")
        self._add.pack(anchor="w", pady=(8, 0))
        self._note = tk.Label(
            self._form,
            text="",
            bg=CARD,
            fg=TONES["bad"],
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=wraplength,
        )
        self._fading = FadingNote(self._note, on_changed)
        self._reserve_height()
        self.frame.bind("<Configure>", self._fit_rows, add="+")
        self._host.bind("<Configure>", self._fit_rows)
        self._form.bind("<Configure>", self._fit_rows)

    def sync(self) -> None:
        text = tuple(self._commands.text_entries())
        handlers = tuple(self._commands.handler_names())
        if text == self._shown and handlers == self._handlers:
            return
        self._shown = text
        self._handlers = handlers
        built_in = ", ".join(handlers) if handlers else "none"
        self._built_in.configure(text=f"Built in: {built_in}")
        for child in self._list.winfo_children():
            child.destroy()
        if not text:
            tk.Label(
                self._list,
                text="No extra commands yet.",
                bg=CARD,
                fg=MUTED,
                font=("Segoe UI", 9),
                anchor="w",
            ).pack(fill="x", pady=(0, 6))
        else:
            self._fill_commands(text)
        self._reserve_height()
        self._fit_rows()

    def _fill_commands(self, text: tuple[tuple[str, TextCommand], ...]) -> None:
        for name, command in text:
            row = tk.Frame(self._list, bg=CARD)
            row.pack(fill="x", pady=(0, 4))
            tk.Label(
                row,
                text=" ".join((name, *command.aliases)),
                bg=CARD,
                fg=TEXT,
                font=("Segoe UI", 9, "bold"),
                anchor="w",
            ).pack(side="left")
            tk.Label(
                row,
                text=_short_reply(command.text) + _settings_note(command),
                bg=CARD,
                fg=MUTED,
                font=("Segoe UI", 9),
                anchor="w",
            ).pack(side="left", fill="x", expand=True, padx=(8, 8))
            RoundButton(
                row,
                text="Remove",
                command=lambda command=name: self._remove(command),
            ).pack(side="right")

    def _fit_rows(self, _event: object = None) -> None:
        """Scroll the command rows inside this card. The add form stays at the bottom."""
        if self._sizing:
            return
        self._sizing = True
        try:
            self._list.update_idletasks()
            content = max(self._list.winfo_reqheight(), 1)
            if not self.frame._expand:
                self._rows.set_view(min(content, _COMMAND_LIST_MAX))
                return
            body_h = self._host.winfo_height()
            if body_h < 40:
                self._rows.set_view(min(content, _COMMAND_LIST_MAX))
                return
            room = body_h - self._intro.winfo_height() - self._form.winfo_reqheight() - 8
            self._rows.set_view(min(content, max(room, 1)))
        finally:
            self._sizing = False

    def _field(self, label: str, *, parent: tk.Frame | None = None) -> tk.Entry:
        row = tk.Frame(parent or self._form, bg=CARD)
        row.pack(fill="x", pady=(4, 0))
        tk.Label(row, text=label, bg=CARD, fg=TEXT, font=("Segoe UI", 9), width=14, anchor="w").pack(side="left")
        bar = EntryBar(row)
        bar.pack(side="left", fill="x", expand=True)
        return bar.entry

    def _permission_menu(self, parent: tk.Frame) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(4, 0))
        tk.Label(row, text="Who can use it", bg=CARD, fg=TEXT, font=("Segoe UI", 9), width=14, anchor="w").pack(
            side="left"
        )
        menu = tk.OptionMenu(row, self._permission, *(PERMISSION_LABELS[name] for name in PERMISSIONS))
        menu.configure(
            bg=FIELD,
            fg=TEXT,
            activebackground=LINE,
            activeforeground=TEXT,
            highlightthickness=0,
            relief="flat",
            bd=0,
            font=("Segoe UI", 9),
            anchor="w",
        )
        menu["menu"].configure(bg=CARD, fg=TEXT, activebackground=PURPLE, activeforeground="#ffffff", bd=0)
        menu.pack(side="left", fill="x", expand=True)

    def _reserve_height(self) -> None:
        """Keep the whole form and at least one row inside the card, growing the window if it must."""
        if not self.frame._expand:
            return
        self.frame.update_idletasks()
        # Up to three whole rows above the form. "No extra commands yet." counts as one.
        rows = self._list.winfo_children()[:_ROWS_KEPT]
        if rows:
            shown = sum(row.winfo_reqheight() + 6 for row in rows)
        else:
            shown = tkfont.Font(family="Segoe UI", size=9).metrics("linespace") + 10
        needed = self._intro.winfo_reqheight() + self._form.winfo_reqheight() + 8 + shown + self.frame._pady * 2
        self.frame._canvas.configure(height=max(needed, 48))
        top = self.frame.winfo_toplevel()
        if not top.winfo_ismapped():
            return
        top.update_idletasks()
        want = min(top.winfo_reqheight(), top.winfo_screenheight() - 96)
        if want > top.winfo_height():
            top.geometry(f"{top.winfo_width()}x{want}")

    def _toggle_options(self, _event: object = None) -> str:
        if self._options.winfo_manager():
            self._options.pack_forget()
            self._more.configure(text="More options \u25b8")
        else:
            self._options.pack(fill="x", after=self._more)
            self._more.configure(text="Fewer options \u25be")
        self._reserve_height()
        return "break"

    def _add_event(self, _event: tk.Event[tk.Misc]) -> str:
        self._add_command()
        return "break"

    def _add_command(self) -> None:
        labels = {label: name for name, label in PERMISSION_LABELS.items()}
        try:
            name = self._commands.add_text_command(
                self._name.get(),
                self._reply.get(),
                permission=labels.get(self._permission.get(), "everyone"),
                cooldown_seconds=_cooldown_value(self._cooldown.get()),
                aliases=parse_aliases(self._aliases.get()),
            )
        except CommandFileError as exc:
            self._set_note(str(exc))
            return
        for entry in (self._name, self._reply, self._cooldown, self._aliases):
            entry.delete(0, "end")
        self._permission.set(PERMISSION_LABELS["everyone"])
        self._set_note(f"Added {name}.", ok=True)
        self._on_changed()

    def _remove(self, name: str) -> None:
        try:
            self._commands.remove_text_command(name)
        except CommandFileError as exc:
            self._set_note(str(exc))
            return
        self._set_note(f"Removed {name}.", ok=True)
        self._on_changed()

    def _set_note(self, text: str, *, ok: bool = False) -> None:
        self._fading.set(text, ok=ok)


def _short_reply(text: str, limit: int = 42) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _settings_note(command: TextCommand) -> str:
    parts: list[str] = []
    if command.permission != "everyone":
        parts.append(PERMISSION_LABELS[command.permission])
    if command.cooldown_seconds is not None:
        parts.append(f"{command.cooldown_seconds:g}s")
    return "".join(f" · {part}" for part in parts)


def _cooldown_value(raw: str) -> float | None:
    text = raw.strip().removesuffix("s").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise CommandFileError("Cooldown is a number of seconds, such as 30.") from exc
