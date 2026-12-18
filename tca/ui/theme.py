"""Colors, sizes, and asset paths shared by the status window."""

from __future__ import annotations

import sys
from pathlib import Path

# Twitch's dark UI colors.
BG = "#0e0e10"
CARD = "#18181b"
FIELD = "#0e0e10"
TEXT = "#efeff1"
MUTED = "#adadb8"
LINE = "#3a3a3d"
PURPLE = "#9146ff"
PURPLE_HOVER = "#772ce8"
PURPLE_PRESSED = "#5c16c5"
PURPLE_DISABLED = "#3d2866"
TONES = {
    "ok": "#00f593",
    "wait": "#ffca5f",
    "bad": "#eb0400",
    "idle": "#adadb8",
}

BUTTON_RADIUS = 10
BUTTON_FONT = 13
LIVE_WRAP = 520
SETUP_WRAP = 300


def assets_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / "assets"
    return Path(__file__).resolve().parents[2] / "assets"


def blend(start: str, end: str, amount: float) -> str:
    def channel(first: str, second: str) -> int:
        return round(int(first, 16) + (int(second, 16) - int(first, 16)) * amount)

    return f"#{channel(start[1:3], end[1:3]):02x}{channel(start[3:5], end[3:5]):02x}{channel(start[5:7], end[5:7]):02x}"
