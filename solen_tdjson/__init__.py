"""Prebuilt TDLib 1.8.72 (tdjson) ctypes bindings."""

from __future__ import annotations

import ctypes
import math
import sys
import threading
from pathlib import Path
from typing import Final

__version__: Final[str] = "1.8.72"
__all__ = [
    "__version__",
    "td_create_client_id",
    "td_execute",
    "td_receive",
    "td_send",
]

_LIB_LOCK = threading.Lock()
_LIB: ctypes.CDLL | None = None
_C_INT_MIN: Final[int] = -(1 << 31)
_C_INT_MAX: Final[int] = (1 << 31) - 1


def _library_filename() -> str:
    if sys.platform == "darwin":
        return "libtdjson.dylib"
    if sys.platform == "win32":
        return "tdjson.dll"
    return "libtdjson.so"


def _load_library() -> ctypes.CDLL:
    global _LIB
    lib = _LIB
    if lib is not None:
        return lib

    with _LIB_LOCK:
        if _LIB is not None:
            return _LIB

        lib_path = Path(__file__).resolve().parent / "_lib" / _library_filename()
        if not lib_path.is_file():
            raise FileNotFoundError(f"Bundled tdjson native library not found: {lib_path}")

        loaded = ctypes.CDLL(str(lib_path))

        loaded.td_create_client_id.argtypes = []
        loaded.td_create_client_id.restype = ctypes.c_int

        loaded.td_send.argtypes = [ctypes.c_int, ctypes.c_char_p]
        loaded.td_send.restype = None

        loaded.td_receive.argtypes = [ctypes.c_double]
        loaded.td_receive.restype = ctypes.c_char_p

        loaded.td_execute.argtypes = [ctypes.c_char_p]
        loaded.td_execute.restype = ctypes.c_char_p

        _LIB = loaded
        return loaded


def _validate_request(request: object) -> bytes:
    if not isinstance(request, bytes):
        raise TypeError(f"request must be bytes, got {type(request).__name__}")
    if b"\x00" in request:
        raise ValueError("request must not contain NUL bytes")
    return request


def td_create_client_id() -> int:
    """Create a new TDLib client identifier."""
    lib = _load_library()
    return int(lib.td_create_client_id())


def td_send(client_id: int, request: bytes) -> None:
    """Send a JSON-encoded request to a TDLib client."""
    if isinstance(client_id, bool) or not isinstance(client_id, int):
        raise TypeError(f"client_id must be int, got {type(client_id).__name__}")
    if not (_C_INT_MIN <= client_id <= _C_INT_MAX):
        raise ValueError(f"client_id out of 32-bit signed int range: {client_id}")
    payload = _validate_request(request)
    lib = _load_library()
    lib.td_send(client_id, payload)


def td_receive(timeout: float) -> bytes | None:
    """Wait up to ``timeout`` seconds for a JSON-encoded response or update."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise TypeError(f"timeout must be float or int, got {type(timeout).__name__}")
    timeout_f = float(timeout)
    if not math.isfinite(timeout_f) or timeout_f < 0.0:
        raise ValueError("timeout must be a finite non-negative number")
    lib = _load_library()
    result: bytes | None = lib.td_receive(timeout_f)
    return result


def td_execute(request: bytes) -> bytes | None:
    """Synchronously execute a TDLib request."""
    payload = _validate_request(request)
    lib = _load_library()
    result: bytes | None = lib.td_execute(payload)
    return result
