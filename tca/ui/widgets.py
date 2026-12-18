"""Rounded cards, text bars, and purple buttons used across the status window."""

from __future__ import annotations

import base64
import tkinter as tk
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from tca.ui.theme import (
    BG,
    BUTTON_FONT,
    BUTTON_RADIUS,
    CARD,
    FIELD,
    LINE,
    MUTED,
    PURPLE,
    PURPLE_DISABLED,
    PURPLE_HOVER,
    PURPLE_PRESSED,
    TEXT,
    TONES,
    blend,
)

_NOTE_HOLD_MS = 3000
_NOTE_FADE_MS = 1000
_NOTE_FADE_STEPS = 10
_PILL_PNG: dict[tuple[int, int, str, str, int, int], bytes] = {}
_LABEL_FONTS: dict[int, ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def smooth_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, radius: float, **kwargs: object) -> int:
    """A rounded rectangle. Duplicate corners make Tk draw a smooth curve."""
    curve = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + curve, y1, x1 + curve, y1,
        x2 - curve, y1, x2 - curve, y1,
        x2, y1, x2, y1 + curve, x2, y1 + curve,
        x2, y2 - curve, x2, y2 - curve,
        x2, y2, x2 - curve, y2, x2 - curve, y2,
        x1 + curve, y2, x1 + curve, y2,
        x1, y2, x1, y2 - curve, x1, y2 - curve,
        x1, y1 + curve, x1, y1 + curve, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


def _lerp(start: tuple[int, int, int], end: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    return tuple(int(start[channel] + (end[channel] - start[channel]) * amount) for channel in range(3))


def _label_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    cached = _LABEL_FONTS.get(size)
    if cached is not None:
        return cached
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont = ImageFont.load_default()
    for name in ("segoeuisb.ttf", "segoeui.ttf"):
        path = Path(r"C:\Windows\Fonts") / name
        if path.exists():
            font = ImageFont.truetype(str(path), size)
            break
    _LABEL_FONTS[size] = font
    return font


def label_width(text: str, size: int) -> int:
    return int(_label_font(size).getlength(text))


def _pill_png(width: int, height: int, state: str, text: str, font_size: int, radius: int) -> bytes:
    """A rounded rectangle with a left-to-right purple gradient and a bright outline."""
    key = (width, height, state, text, font_size, radius)
    cached = _PILL_PNG.get(key)
    if cached is not None:
        return cached
    if state == "disabled":
        left, right = (78, 62, 112), (62, 48, 96)
        rim_top, rim_bottom = (132, 116, 168), (96, 80, 132)
    elif state == "pressed":
        left, right = (78, 28, 196), (58, 16, 168)
        rim_top, rim_bottom = (150, 110, 230), (96, 60, 190)
    elif state == "hover":
        left, right = (132, 72, 255), (104, 44, 242)
        rim_top, rim_bottom = (214, 190, 255), (156, 110, 250)
    else:
        left, right = (112, 48, 250), (86, 28, 226)
        rim_top, rim_bottom = (196, 168, 255), (140, 96, 245)
    scale = 3
    wide, tall = width * scale, height * scale
    pad = 2 * scale
    stroke = max(4, int(1.7 * scale))
    image = Image.new("RGBA", (wide, tall), (0, 0, 0, 0))
    outer = (pad, pad, wide - pad - 1, tall - pad - 1)
    radius = min(radius * scale, (outer[3] - outer[1]) / 2)
    inner = (outer[0] + stroke, outer[1] + stroke, outer[2] - stroke, outer[3] - stroke)
    outer_mask = Image.new("L", (wide, tall), 0)
    ImageDraw.Draw(outer_mask).rounded_rectangle(outer, radius=radius, fill=255)
    inner_mask = Image.new("L", (wide, tall), 0)
    ImageDraw.Draw(inner_mask).rounded_rectangle(inner, radius=max(radius - stroke, 1), fill=255)
    ring = outer_mask.copy()
    ring.paste(0, mask=inner_mask)
    shadow = Image.new("RGBA", (wide, tall), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (outer[0], outer[1] + scale, outer[2], outer[3] + scale),
        radius=radius,
        fill=(0, 0, 0, 120),
    )
    image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(2 * scale)))
    rim_color = Image.new("RGBA", (wide, tall))
    rim_px = rim_color.load()
    for y in range(tall):
        color = _lerp(rim_top, rim_bottom, y / max(tall - 1, 1))
        for x in range(wide):
            rim_px[x, y] = (*color, 255)
    blank = Image.new("RGBA", (wide, tall), (0, 0, 0, 0))
    image.alpha_composite(Image.composite(rim_color, blank, ring))
    fill = Image.new("RGBA", (wide, tall))
    fill_px = fill.load()
    for x in range(wide):
        color = _lerp(left, right, x / max(wide - 1, 1))
        for y in range(tall):
            shade = 1.06 - 0.12 * (y / max(tall - 1, 1))
            fill_px[x, y] = tuple(max(0, min(255, int(channel * shade))) for channel in color) + (255,)
    image.alpha_composite(Image.composite(fill, blank, inner_mask))
    small = image.resize((width, height), Image.Resampling.LANCZOS)
    # Draw the label after the resize so the letters are not blurred with the gradient.
    label = ImageDraw.Draw(small)
    font = _label_font(font_size)
    origin = (width / 2, height / 2 + (1 if state == "pressed" else 0))
    if state == "disabled":
        label.text(origin, text, font=font, fill=(232, 226, 240, 255), anchor="mm")
    else:
        label.text((origin[0], origin[1] + 1), text, font=font, fill=(28, 0, 56, 230), anchor="mm")
        label.text(origin, text, font=font, fill=(255, 255, 255, 255), anchor="mm")
    buffer = BytesIO()
    small.save(buffer, format="PNG")
    data = buffer.getvalue()
    _PILL_PNG[key] = data
    return data


def pill_button(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    text: str,
    *,
    pressed: bool = False,
    disabled: bool = False,
    hover: bool = False,
    font_size: int = BUTTON_FONT,
    radius: int = BUTTON_RADIUS,
    tags: str = "",
) -> tuple[float, float]:
    """Draw the gradient button, with the label painted at a sharp size."""
    width = max(int(round(x2 - x1)), 8)
    height = max(int(round(y2 - y1)), 8)
    if disabled:
        state = "disabled"
    elif pressed:
        state = "pressed"
    elif hover:
        state = "hover"
    else:
        state = "normal"
    photo = tk.PhotoImage(
        data=base64.b64encode(_pill_png(width, height, state, text, font_size, radius)).decode("ascii")
    )
    faces = getattr(canvas, "_pill_faces", None)
    if faces is None:
        faces = {}
        canvas._pill_faces = faces
    faces[tags or "face"] = photo
    options: dict[str, object] = {"tags": tags} if tags else {}
    canvas.create_image(x1, y1, image=photo, anchor="nw", **options)
    return (x1 + x2) / 2, (y1 + y2) / 2 + (1.0 if pressed else 0.0)


def page_color(widget: tk.Misc) -> str:
    try:
        return str(widget.cget("bg"))
    except tk.TclError:
        return BG


class Card(tk.Frame):
    """A rounded panel. Put the contents in ``body``."""

    def __init__(self, parent: tk.Misc, *, radius: int = 18, expand: bool = False) -> None:
        page = page_color(parent)
        super().__init__(parent, bg=page, highlightthickness=0, bd=0)
        self._radius = radius
        self._expand = expand
        # Keep the contents inside the curve so the square body does not cover the corners.
        self._padx = radius
        self._pady = radius
        self._drawn: tuple[int, int] | None = None
        self._busy = False
        self._canvas = tk.Canvas(self, bg=page, highlightthickness=0, bd=0, height=48)
        self._canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self._canvas, bg=CARD, highlightthickness=0, bd=0)
        self._window = self._canvas.create_window(self._padx, self._pady, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._fit)
        self.bind("<Configure>", self._fit)

    def _fit(self, _event: object = None) -> None:
        if self._busy:
            return
        width = self.winfo_width()
        if width < 40:
            return
        self._busy = True
        try:
            inner_width = max(width - self._padx * 2, 1)
            if self._expand:
                height = self.winfo_height()
                if height < 40:
                    return
                inner_height = max(height - self._pady * 2, 1)
                self._canvas.itemconfigure(self._window, width=inner_width, height=inner_height)
            else:
                self._canvas.itemconfigure(self._window, width=inner_width)
                self.body.update_idletasks()
                height = max(self.body.winfo_reqheight() + self._pady * 2, self._radius * 2)
                if int(self._canvas.cget("height")) != height:
                    self._canvas.configure(height=height)
            if self._drawn == (width, height):
                return
            self._drawn = (width, height)
            shape = smooth_rect(
                self._canvas,
                1,
                1,
                width - 2,
                height - 2,
                self._radius,
                fill=CARD,
                outline=LINE,
                width=1,
                tags="shape",
            )
            self._canvas.tag_lower(shape)
            for older in self._canvas.find_withtag("shape"):
                if older != shape:
                    self._canvas.delete(older)
        finally:
            self._busy = False


class EntryBar(tk.Frame):
    """A rounded text box. The entry itself is ``entry``."""

    def __init__(self, parent: tk.Misc, *, show: str = "", readonly: bool = False) -> None:
        page = page_color(parent)
        super().__init__(parent, bg=page, highlightthickness=0, bd=0)
        self._outline = LINE
        self._radius = 10
        self._pad_y = 4
        self._busy = False
        self._drawn: tuple[int, int, str] | None = None
        self._canvas = tk.Canvas(self, bg=page, highlightthickness=0, bd=0, height=32)
        self._canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self._canvas, bg=FIELD, highlightthickness=0, bd=0)
        self._window = self._canvas.create_window(self._radius, self._pad_y, window=self.body, anchor="nw")
        self.entry = tk.Entry(
            self.body,
            font=("Segoe UI", 10),
            bg=FIELD,
            fg=TEXT,
            insertbackground=TEXT,
            readonlybackground=FIELD,
            relief="flat",
            highlightthickness=0,
            show=show,
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=1)
        if readonly:
            self.entry.configure(state="readonly")
        self.entry.bind("<FocusIn>", lambda _event: self.set_outline(PURPLE))
        self.entry.bind("<FocusOut>", lambda _event: self.set_outline(LINE))
        self.body.bind("<Configure>", self._fit)
        self.bind("<Configure>", self._fit)
        _install_click_away(self.winfo_toplevel())

    def set_outline(self, color: str) -> None:
        self._outline = color
        self._drawn = None
        self._fit()

    def _fit(self, _event: object = None) -> None:
        if self._busy:
            return
        width = self.winfo_width()
        if width < 40:
            return
        self._busy = True
        try:
            self.body.update_idletasks()
            height = max(self.body.winfo_reqheight() + self._pad_y * 2, 32)
            inner_width = max(width - self._radius * 2, 1)
            self._canvas.itemconfigure(self._window, width=inner_width)
            if int(self._canvas.cget("height")) != height:
                self._canvas.configure(height=height)
            if self._drawn == (width, height, self._outline):
                return
            self._drawn = (width, height, self._outline)
            self._canvas.delete("shape")
            smooth_rect(
            self._canvas,
            1,
            1,
            width - 2,
            height - 2,
            self._radius,
            fill=FIELD,
            outline=self._outline,
            width=1,
            tags="shape",
            )
            self._canvas.tag_lower("shape")
        finally:
            self._busy = False


def _entry_bar_containing(widget: tk.Misc) -> EntryBar | None:
    current: tk.Misc | None = widget
    while current is not None:
        if isinstance(current, EntryBar):
            return current
        parent = current.winfo_parent()
        if not parent:
            return None
        try:
            current = current.nametowidget(parent)
        except tk.TclError:
            return None
    return None


def _install_click_away(root: tk.Misc) -> None:
    """Leave a text field when the click lands outside its bar."""
    # bind_all belongs to one Tk interpreter, so each Tk() needs its own binding.
    owner = root._root()
    if getattr(owner, "_tca_click_away", False):
        return
    owner._tca_click_away = True  # type: ignore[attr-defined]

    def on_click(event: tk.Event) -> None:
        widget = event.widget
        try:
            bar = _entry_bar_containing(widget)
        except tk.TclError:
            return
        if bar is not None:
            if widget is not bar.entry:
                try:
                    bar.entry.focus_set()
                except tk.TclError:
                    return
            return
        try:
            widget.winfo_toplevel().focus_set()
        except tk.TclError:
            return

    root.bind_all("<Button-1>", on_click, add="+")


class RoundButton(tk.Canvas):
    """A purple rounded rectangle: a left-to-right gradient with a bright outline."""

    def __init__(self, parent: tk.Misc, *, text: str, command: Callable[[], None] | None, size: str = "small") -> None:
        self._page = page_color(parent)
        self._text = text
        self._command = command
        self._state = "normal"
        self._pressed = False
        self._inside = False
        self._font_size = BUTTON_FONT
        self._pad_x = 28 if size == "regular" else 22
        self._height = 40
        self._radius = BUTTON_RADIUS
        super().__init__(parent, bg=self._page, highlightthickness=0, bd=0, cursor="hand2")
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self._resize()
        self._draw()

    def cget(self, key: str) -> str:
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return str(super().cget(key))

    def configure(self, cnf: dict[str, object] | None = None, **kwargs: object) -> None:  # type: ignore[override]
        if cnf:
            kwargs.update(cnf)
        text = kwargs.pop("text", None)
        state = kwargs.pop("state", None)
        if kwargs:
            super().configure(**kwargs)  # type: ignore[arg-type]
        if text is not None:
            self._text = str(text)
        if state is not None:
            self._state = "disabled" if str(state) == tk.DISABLED else "normal"
        self._resize()
        self._draw()

    config = configure

    def _resize(self) -> None:
        width = label_width(self._text, self._font_size) + self._pad_x * 2
        super().configure(
            width=max(width, self._height),
            height=self._height,
            cursor="hand2" if self._state == "normal" else "arrow",
        )

    def _colors(self) -> tuple[str, str, str]:
        if self._state != "normal":
            return PURPLE_DISABLED, PURPLE_DISABLED, MUTED
        if self._pressed:
            return PURPLE_PRESSED, PURPLE_PRESSED, "#ffffff"
        if self._inside:
            return PURPLE_HOVER, PURPLE_HOVER, "#ffffff"
        return PURPLE, PURPLE, "#ffffff"

    def _draw(self) -> None:
        self.delete("all")
        width = max(int(self.cget("width")), 2)
        height = max(int(self.cget("height")), 2)
        _fill, _outline, _text_color = self._colors()
        pill_button(
            self,
            1,
            1,
            width - 2,
            height - 2,
            self._text,
            pressed=self._pressed,
            disabled=self._state != "normal",
            hover=self._inside and self._state == "normal",
            font_size=self._font_size,
            radius=self._radius,
        )

    def _enter(self, _event: object) -> None:
        self._inside = True
        self._draw()

    def _leave(self, _event: object) -> None:
        self._inside = False
        if not self._pressed:
            self._draw()

    def _press(self, _event: object) -> None:
        if self._state != "normal":
            return
        self._pressed = True
        self._draw()

    def _release(self, event: tk.Event) -> None:
        pressed = self._pressed
        self._pressed = False
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self._inside = inside
        self._draw()
        if pressed and inside and self._state == "normal" and self._command is not None:
            self._command()


class FadingNote:
    """A status line that stays readable, then fades into the card."""

    def __init__(self, note: tk.Label, on_changed: Callable[[], None]) -> None:
        self._note = note
        self._on_changed = on_changed
        self._note_color = TONES["ok"]
        self._fade_after: str | None = None

    def set(self, text: str, *, ok: bool = False) -> None:
        self._cancel()
        if not text:
            if self._note.winfo_ismapped():
                self._note.pack_forget()
            return
        self._note_color = TONES["ok"] if ok else TONES["bad"]
        self._note.configure(text=text, fg=self._note_color)
        if not self._note.winfo_ismapped():
            self._note.pack(fill="x", pady=(6, 0))
        self._fade_after = self._note.after(_NOTE_HOLD_MS, self._fade_step)

    def _fade_step(self, step: int = 1) -> None:
        self._fade_after = None
        try:
            if not self._note.winfo_exists():
                return
        except tk.TclError:
            return
        if step > _NOTE_FADE_STEPS:
            if self._note.winfo_ismapped():
                self._note.pack_forget()
            self._on_changed()
            return
        self._note.configure(fg=blend(self._note_color, CARD, step / _NOTE_FADE_STEPS))
        self._fade_after = self._note.after(
            _NOTE_FADE_MS // _NOTE_FADE_STEPS,
            lambda next_step=step + 1: self._fade_step(next_step),
        )

    def _cancel(self) -> None:
        after_id = self._fade_after
        self._fade_after = None
        if after_id is None:
            return
        try:
            self._note.after_cancel(after_id)
        except tk.TclError:
            return


def show_row_button(button: ttk.Button, label: str | None, enabled: bool, *, before: ttk.Button | None = None) -> None:
    if label:
        state = tk.NORMAL if enabled else tk.DISABLED
        # Configuring a button on every refresh cancels a click that is already in progress.
        if button.cget("text") != label or str(button.cget("state")) != state:
            button.configure(text=label, state=state)
        if not button.winfo_ismapped():
            options: dict[str, object] = {"side": "left", "padx": (6, 0)}
            if before is not None and before.winfo_ismapped():
                options["before"] = before
            button.pack(**options)
    elif button.winfo_ismapped():
        button.pack_forget()


def paint_eye(canvas: tk.Canvas, *, revealed: bool) -> None:
    """Open eye while the secret is visible, and a crossed eye while it is hidden.

    These are the Windows icon-font glyphs, drawn in the theme grey. A canvas
    stroke at this size turns into a stair-step.
    """
    canvas.delete("all")
    canvas.create_text(
        int(canvas.cget("width")) / 2,
        int(canvas.cget("height")) / 2,
        text="\uE7B3" if revealed else "\uED1A",
        fill=MUTED,
        font=("Segoe MDL2 Assets", 14),
        anchor="center",
    )


def add_reveal_eye(bar: EntryBar) -> None:
    """An eye at the end of a masked bar that shows or hides its text."""
    entry = bar.entry
    eye = tk.Canvas(bar.body, width=28, height=22, bg=FIELD, highlightthickness=0, cursor="hand2")
    eye.pack(side="right", padx=(0, 2))
    revealed = False

    def toggle(_event: object) -> None:
        nonlocal revealed
        revealed = not revealed
        entry.configure(show="" if revealed else "*")
        paint_eye(eye, revealed=revealed)

    eye.bind("<Button-1>", toggle)
    paint_eye(eye, revealed=False)


class BoundedScroll:
    """A vertical list whose scroll range is the rows, and no empty space past them."""

    def __init__(
        self,
        parent: tk.Misc,
        root: tk.Misc,
        *,
        bg: str = CARD,
        outer: BoundedScroll | None = None,
    ) -> None:
        self._root = root
        self._outer = outer
        self._fitting = False
        self._fitted: tuple[int, int] | None = None
        self.frame = tk.Frame(parent, bg=bg, highlightthickness=0, bd=0)
        self.canvas = tk.Canvas(self.frame, bg=bg, highlightthickness=0, bd=0)
        self.canvas.pack(side="left", fill="both", expand=True)
        self._bar = ttk.Scrollbar(
            self.frame,
            orient="vertical",
            style="Queue.Vertical.TScrollbar",
            command=self.canvas.yview,
        )
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.body = tk.Frame(self.canvas, bg=bg, highlightthickness=0, bd=0)
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda _event: self.fit())
        self.canvas.bind("<Configure>", lambda _event: self.fit())
        self.frame.bind("<Enter>", self._bind_wheel)
        self.frame.bind("<Leave>", self._unbind_wheel)
        style_queue_scrollbar(root.winfo_toplevel())

    def set_view(self, height: int) -> None:
        """Show only this many pixels. A short list stays short, so it cannot scroll."""
        height = max(int(height), 1)
        self.frame.pack_propagate(False)
        if int(self.frame.cget("height")) != height:
            self.frame.configure(height=height)
        self.fit()

    def fit(self) -> None:
        if self._fitting:
            return
        width = int(self.canvas.winfo_width())
        if width < 2:
            return
        self.body.update_idletasks()
        content = max(self.body.winfo_reqheight(), 1)
        if self._fitted == (width, content) and content <= self.canvas.winfo_height() + 1:
            return
        self._fitting = True
        try:
            self.canvas.itemconfigure(self._window, width=width, height=content)
            self.canvas.configure(scrollregion=(0, 0, width, content))
            if content <= self.canvas.winfo_height() + 1:
                self.canvas.yview_moveto(0)
            self._fitted = (width, content)
        finally:
            self._fitting = False

    def _on_scroll(self, first: str, last: str) -> None:
        self._bar.set(first, last)
        needed = float(first) > 0.001 or float(last) < 0.999
        if needed and not self._bar.winfo_ismapped():
            self._bar.pack(side="right", fill="y")
        elif not needed and self._bar.winfo_ismapped():
            self._bar.pack_forget()

    def _bind_wheel(self, _event: object) -> None:
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _unbind_wheel(self, _event: object) -> None:
        x, y = self._root.winfo_pointerxy()
        widget = self._root.winfo_containing(x, y)
        if widget is not None and str(widget).startswith(str(self.frame)):
            return
        self.canvas.unbind_all("<MouseWheel>")
        outer = self._outer
        if outer is not None and widget is not None and str(widget).startswith(str(outer.frame)):
            outer.canvas.bind_all("<MouseWheel>", outer._wheel)

    def _wheel(self, event: tk.Event) -> None:
        if self.body.winfo_reqheight() <= self.canvas.winfo_height() + 1:
            if self._outer is not None:
                self._outer._wheel(event)
            return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")


def style_queue_scrollbar(root: tk.Tk) -> None:
    style = ttk.Style(root)
    style.configure(
        "Queue.Vertical.TScrollbar",
        background="#2a2a2e",
        troughcolor=CARD,
        bordercolor=CARD,
        arrowcolor=MUTED,
        lightcolor="#2a2a2e",
        darkcolor="#2a2a2e",
        gripcount=0,
    )
    style.map("Queue.Vertical.TScrollbar", background=[("active", "#3a3a3d")])


class Disclosure:
    """A heading that opens its body over the section underneath."""

    def __init__(self, parent: tk.Misc, root: tk.Misc, title: str) -> None:
        self.frame = Card(parent)
        self._open = False
        self._cover: tk.Widget | None = None
        header = tk.Frame(self.frame.body, bg=CARD, cursor="hand2")
        header.pack(fill="x")
        self._mark = tk.Label(
            header,
            text="\uE76C",
            bg=CARD,
            fg=MUTED,
            font=("Segoe MDL2 Assets", 11),
            cursor="hand2",
        )
        self._mark.pack(side="right")
        label = tk.Label(
            header,
            text=title,
            bg=CARD,
            fg=TEXT,
            font=("Segoe UI", 11, "bold"),
            anchor="w",
            cursor="hand2",
        )
        label.pack(side="left", fill="x", expand=True)
        self.panel = tk.Frame(parent, bg=CARD, highlightthickness=0, bd=0)
        sheet = Card(self.panel, expand=True)
        sheet.pack(fill="both", expand=True)
        scroll = BoundedScroll(sheet.body, root, bg=CARD)
        scroll.frame.pack(fill="both", expand=True)
        self.body = scroll.body
        for widget in (header, self._mark, label):
            widget.bind("<Button-1>", self._toggle)

    def cover(self, target: tk.Widget) -> None:
        """Open across this widget instead of pushing it down."""
        self._cover = target
        target.bind("<Configure>", lambda _event: self._follow(), add="+")

    def _toggle(self, _event: object = None) -> str:
        self.open(not self._open)
        return "break"

    def open(self, shown: bool) -> None:
        self._open = shown
        self._mark.configure(text="\uE70D" if shown else "\uE76C")
        if shown:
            self._place_over()
            return
        self.panel.place_forget()

    def _follow(self) -> None:
        if self._open:
            self._place_over()

    def _place_over(self) -> None:
        parent = self.frame.master
        self.frame.update_idletasks()
        cover = self._cover
        if cover is not None and cover.winfo_manager():
            x, y = cover.winfo_x(), cover.winfo_y()
            width, height = cover.winfo_width(), cover.winfo_height()
        else:
            x = self.frame.winfo_x()
            y = self.frame.winfo_y() + self.frame.winfo_height()
            width = parent.winfo_width() - x
            height = parent.winfo_height() - y
        if width < 40 or height < 40:
            return
        self.panel.place(in_=parent, x=x, y=y, width=width, height=height)
        self.panel.lift()
