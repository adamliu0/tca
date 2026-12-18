"""Check whether a local TCP port has a listener."""

from __future__ import annotations

import socket
import struct
import sys
import time


def port_is_open(port: int) -> bool:
    # A connection probe sits in the listen backlog until the server accepts it.
    # After an unlink that backlog belongs to the page that is shutting down,
    # and a full queue looks the same as a closed port.
    if sys.platform == "win32":
        listening = _windows_port_is_listening(port)
        if listening is not None:
            return listening
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.2):
                return True
        except OSError:
            continue
    return False


def wait_until_port_open(port: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_is_open(port):
            return True
        time.sleep(0.1)
    return port_is_open(port)


def wait_until_port_free(port: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not port_is_open(port):
            return True
        time.sleep(0.1)
    return not port_is_open(port)


def _windows_port_is_listening(port: int) -> bool | None:
    """True when a TCP listener owns ``port``. None when the table cannot be read."""
    v4 = _tcp_table(socket.AF_INET, 0)
    v6 = _tcp_table(socket.AF_INET6, 3)
    if v4 is None or v6 is None:
        return None
    return _table_has_port(v4, port, row_size=20, port_offset=8) or _table_has_port(
        v6, port, row_size=56, port_offset=20
    )


def _tcp_table(family: int, table_class: int) -> bytes | None:
    import ctypes
    from ctypes import wintypes

    iphlpapi = ctypes.WinDLL("iphlpapi")
    iphlpapi.GetExtendedTcpTable.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_ulong,
    ]
    iphlpapi.GetExtendedTcpTable.restype = ctypes.c_ulong
    size = wintypes.DWORD(0)
    for _attempt in range(3):
        iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, family, table_class, 0)
        if size.value <= 0:
            return None
        buf = ctypes.create_string_buffer(size.value)
        result = iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), False, family, table_class, 0)
        if result == 0:
            return buf.raw[: size.value]
        if result != 122:
            return None
    return None


def _table_has_port(table: bytes, port: int, *, row_size: int, port_offset: int) -> bool:
    if len(table) < 4:
        return False
    count = struct.unpack_from("<I", table, 0)[0]
    for index in range(count):
        base = 4 + index * row_size
        if base + port_offset + 4 > len(table):
            return False
        local_port = struct.unpack_from("<I", table, base + port_offset)[0]
        if socket.ntohs(local_port & 0xFFFF) == port:
            return True
    return False
