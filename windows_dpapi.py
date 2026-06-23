from __future__ import annotations

import ctypes
from ctypes import wintypes

CRYPTPROTECT_UI_FORBIDDEN = 0x01
DEFAULT_ENTROPY = b"PowerSell_V2_Binance_ReadOnly_DPAPI_v1"


class DpapiError(RuntimeError):
    pass


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _blob(data: bytes) -> tuple[DATA_BLOB, ctypes.Array[ctypes.c_byte]]:
    buffer = ctypes.create_string_buffer(data)
    return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte))), buffer


def protect(data: bytes, *, entropy: bytes | None = DEFAULT_ENTROPY) -> bytes:
    if not isinstance(data, bytes):
        raise TypeError("DPAPI_DATA_MUST_BE_BYTES")
    if ctypes.windll is None:
        raise DpapiError("DPAPI_NOT_AVAILABLE")
    in_blob, in_buffer = _blob(data)
    entropy_blob = None
    entropy_buffer = None
    if entropy:
        entropy_blob, entropy_buffer = _blob(entropy)
    out_blob = DATA_BLOB()
    try:
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob) if entropy_blob else None,
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise DpapiError("DPAPI_PROTECT_FAILED")
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _keepalive = (in_buffer, entropy_buffer)
        if out_blob.pbData:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def unprotect(ciphertext: bytes, *, entropy: bytes | None = DEFAULT_ENTROPY) -> bytes:
    if not isinstance(ciphertext, bytes):
        raise TypeError("DPAPI_DATA_MUST_BE_BYTES")
    if ctypes.windll is None:
        raise DpapiError("DPAPI_NOT_AVAILABLE")
    in_blob, in_buffer = _blob(ciphertext)
    entropy_blob = None
    entropy_buffer = None
    if entropy:
        entropy_blob, entropy_buffer = _blob(entropy)
    out_blob = DATA_BLOB()
    try:
        ok = ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob) if entropy_blob else None,
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise DpapiError("BINANCE_READONLY_CREDENTIAL_DECRYPT_FAILED")
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _keepalive = (in_buffer, entropy_buffer)
        if out_blob.pbData:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
