"""Keep one copy of TCA running. Two copies would both answer chat and fight over the same ports."""

from __future__ import annotations

import ctypes
import sys

MUTEX_NAME = "Local\\TCA.TwitchChatAssistant"
_ERROR_ALREADY_EXISTS = 183
_held: list[int] = []


def claim(name: str = MUTEX_NAME) -> bool:
    """True when no other TCA is running. The claim lasts until this process exits."""
    if sys.platform != "win32":
        return True
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        # Windows would not say. Running is better than refusing to start.
        return True
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _held.append(handle)
    return True


def show_running_copy() -> None:
    """Bring the TCA window that is already open to the front, or say that TCA is running."""
    if sys.platform != "win32":
        return
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    hwnd = user32.FindWindowW("TkTopLevel", "TCA")
    if hwnd:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return
    user32.MessageBoxW(None, "TCA is already running.", "TCA", 0x40)
