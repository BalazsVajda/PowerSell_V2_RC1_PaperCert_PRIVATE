
from __future__ import annotations

import base64
import ctypes
import getpass
import hashlib
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path
from ctypes import wintypes
from datetime import datetime, timezone
from typing import Callable

from binance_account_schema import KEY_TYPE_ED25519, KEY_TYPE_HMAC, SUPPORTED_KEY_TYPES, BinanceReadCredentials
from windows_dpapi import protect, unprotect

TARGET_NAME = "PowerSell/Binance/ReadOnly"
LOCAL_CREDENTIAL_FILE = Path(os.getenv("APPDATA", ".")) / "PowerSell" / "credentials" / "binance_readonly.dpapi"
LEGACY_CREDENTIAL_FILE = Path(os.getenv("APPDATA", ".")) / "PowerSell" / "credentials" / "binance_readonly.json"
FORMAT_VERSION = "dpapi-v1"
_LAST_REASON = ""
_LAST_ACL_WARNING = False


class CredentialStoreError(RuntimeError):
    pass


def normalize_key_type(key_type: str | None) -> str:
    normalized = str(key_type or KEY_TYPE_ED25519).strip().upper()
    if normalized not in SUPPORTED_KEY_TYPES:
        raise CredentialStoreError("BINANCE_READONLY_AUTH_FAILED")
    return normalized


def credential_store_reason() -> str:
    return _LAST_REASON


def credential_acl_warning() -> bool:
    return _LAST_ACL_WARNING


def load_binance_read_credentials(target_name: str = TARGET_NAME, *, required_key_type: str | None = None) -> BinanceReadCredentials | None:
    global _LAST_REASON
    _LAST_REASON = ""
    expected = normalize_key_type(required_key_type) if required_key_type else ""
    creds = _read_dpapi_credential()
    if _matches_required(creds, expected):
        return creds
    if LEGACY_CREDENTIAL_FILE.exists():
        _LAST_REASON = "LEGACY_CREDENTIAL_STORE_UNSAFE"
    creds = _read_env_credential()
    if _matches_required(creds, expected):
        return creds
    creds = _read_windows_credential(target_name)
    if _matches_required(creds, expected):
        return creds
    return None


def _matches_required(creds: BinanceReadCredentials | None, expected: str) -> bool:
    if creds is None:
        return False
    return not expected or creds.normalized_key_type == expected


def _read_env_credential() -> BinanceReadCredentials | None:
    requested_key_type = os.getenv("BINANCE_READ_KEY_TYPE", "").strip()
    try:
        key_type = normalize_key_type(requested_key_type or KEY_TYPE_ED25519)
    except CredentialStoreError:
        return None
    api_key = os.getenv("BINANCE_READ_API_KEY", "").strip()
    legacy_secret = os.getenv("BINANCE_READ_SECRET", "").strip()
    if not requested_key_type and legacy_secret and not os.getenv("BINANCE_READ_ED25519_PRIVATE_KEY", "").strip():
        key_type = KEY_TYPE_HMAC
    if key_type == KEY_TYPE_ED25519:
        private_key_pem = os.getenv("BINANCE_READ_ED25519_PRIVATE_KEY", "").strip()
        private_key_path = os.getenv("BINANCE_READ_ED25519_PRIVATE_KEY_FILE", "").strip()
        passphrase = os.getenv("BINANCE_READ_PRIVATE_KEY_PASSPHRASE", "")
        if api_key and (private_key_pem or private_key_path):
            return BinanceReadCredentials(
                api_key=api_key,
                source="ENV",
                key_type=KEY_TYPE_ED25519,
                private_key_pem=private_key_pem,
                private_key_passphrase=passphrase,
                encrypted_private_key_path=private_key_path,
            )
    if key_type == KEY_TYPE_HMAC:
        if api_key and legacy_secret:
            return BinanceReadCredentials(api_key=api_key, secret=legacy_secret, source="ENV", key_type=KEY_TYPE_HMAC)
    return None


def credential_audit(creds: BinanceReadCredentials | None) -> dict[str, object]:
    return {
        "key_present": bool(creds and creds.key_present),
        "key_type": creds.normalized_key_type if creds else KEY_TYPE_ED25519,
        "api_key_present": bool(creds and creds.api_key),
        "private_key_present": bool(creds and creds.private_key_present),
        "key_fingerprint": key_fingerprint(creds.api_key) if creds else "",
        "credential_source": creds.source if creds else "NONE",
    }


def key_fingerprint(api_key: str) -> str:
    last4 = (api_key or "")[-4:]
    if not last4:
        return ""
    return hashlib.sha256(last4.encode("utf-8")).hexdigest()[:12]


def redact_secret_text(text: str, creds: BinanceReadCredentials | None = None) -> str:
    safe = str(text)
    if creds:
        for value in (creds.api_key, creds.secret, creds.private_key_pem, creds.private_key_passphrase):
            if value:
                safe = safe.replace(value, "<redacted>")
    return safe


def prompt_binance_readonly_credential(
    *,
    key_type: str,
    private_key_file: str = "",
    input_func: Callable[[str], str] = input,
    getpass_func: Callable[[str], str] = getpass.getpass,
) -> BinanceReadCredentials:
    normalized = normalize_key_type(key_type)
    api_key = getpass_func("Binance read-only API key: ").strip()
    if normalized == KEY_TYPE_ED25519:
        key_path = private_key_file.strip() or input_func("Ed25519 private key file path: ").strip()
        private_key_pem = Path(key_path).read_text(encoding="utf-8")
        passphrase = getpass_func("Ed25519 private key passphrase (blank if none): ")
        return BinanceReadCredentials(
            api_key=api_key,
            source="INTERACTIVE",
            key_type=KEY_TYPE_ED25519,
            private_key_pem=private_key_pem,
            private_key_passphrase=passphrase,
        )
    secret = getpass_func("Binance read-only HMAC secret: ").strip()
    return BinanceReadCredentials(api_key=api_key, secret=secret, source="INTERACTIVE", key_type=KEY_TYPE_HMAC)


def store_binance_readonly_credential(
    creds: BinanceReadCredentials,
    *,
    confirm: bool = False,
    path: Path | None = None,
) -> Path:
    global _LAST_ACL_WARNING
    _LAST_ACL_WARNING = False
    if not confirm:
        raise CredentialStoreError("EXPLICIT_CONFIRMATION_REQUIRED")
    if not creds.key_present:
        raise CredentialStoreError("BINANCE_READONLY_AUTH_FAILED")
    target = path or LOCAL_CREDENTIAL_FILE
    payload = {
        "api_key": creds.api_key,
        "secret": creds.secret if creds.normalized_key_type == KEY_TYPE_HMAC else "",
        "key_type": creds.normalized_key_type,
        "private_key_pem": creds.private_key_pem,
        "private_key_passphrase": creds.private_key_passphrase,
    }
    ciphertext = protect(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    envelope = {
        "format_version": FORMAT_VERSION,
        "ciphertext_base64": base64.b64encode(ciphertext).decode("ascii"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "key_type": creds.normalized_key_type,
        "fingerprint": key_fingerprint(creds.api_key),
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    _LAST_ACL_WARNING = not _harden_file_access(target.parent)
    _atomic_write_text(target, json.dumps(envelope, sort_keys=True, indent=2))
    _LAST_ACL_WARNING = (not _harden_file_access(target)) or _LAST_ACL_WARNING
    return target


def remove_binance_readonly_credential(*, confirm: bool = False, path: Path | None = None) -> bool:
    if not confirm:
        raise CredentialStoreError("EXPLICIT_CONFIRMATION_REQUIRED")
    target = path or LOCAL_CREDENTIAL_FILE
    removed = False
    for candidate in (target, _backup_path(target), target.with_suffix(target.suffix + ".tmp")):
        if candidate.exists():
            candidate.unlink()
            removed = True
    return removed


def _read_dpapi_credential(path: Path | None = None) -> BinanceReadCredentials | None:
    global _LAST_REASON
    target = path or LOCAL_CREDENTIAL_FILE
    if not target.exists():
        return None
    try:
        envelope = json.loads(target.read_text(encoding="utf-8"))
        if envelope.get("format_version") != FORMAT_VERSION:
            raise CredentialStoreError("BINANCE_READONLY_CREDENTIAL_DECRYPT_FAILED")
        ciphertext = base64.b64decode(str(envelope.get("ciphertext_base64", "")), validate=True)
        payload = json.loads(unprotect(ciphertext).decode("utf-8"))
        key_type = normalize_key_type(payload.get("key_type"))
        creds = BinanceReadCredentials(
            api_key=str(payload.get("api_key", "")),
            secret=str(payload.get("secret", "")),
            source="WINDOWS_DPAPI",
            key_type=key_type,
            private_key_pem=str(payload.get("private_key_pem", "")),
            private_key_passphrase=str(payload.get("private_key_passphrase", "")),
        )
        if not creds.key_present:
            raise CredentialStoreError("BINANCE_READONLY_AUTH_FAILED")
        return creds
    except Exception:
        _LAST_REASON = "BINANCE_READONLY_CREDENTIAL_DECRYPT_FAILED"
        return None


def _backup_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".bak")


def _atomic_write_text(path: Path, text: str, *, retries: int = 3) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    backup = _backup_path(path)
    if path.exists():
        shutil.copy2(path, backup)
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    last_error: PermissionError | None = None
    for attempt in range(max(1, retries)):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.05 * (attempt + 1))
    if tmp.exists():
        tmp.unlink()
    if last_error:
        raise last_error


def _harden_file_access(path: Path) -> bool:
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        username = os.getenv("USERNAME", "")
        if username and os.name == "nt":
            result = subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{username}:F"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            return result.returncode == 0
        return True
    except Exception:
        return False


def _read_windows_credential(target_name: str) -> BinanceReadCredentials | None:
    if os.name != "nt":
        return None
    try:
        class CREDENTIALW(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        advapi32 = ctypes.windll.advapi32
        cred_ptr = ctypes.POINTER(CREDENTIALW)()
        if not advapi32.CredReadW(target_name, 1, 0, ctypes.byref(cred_ptr)):
            return None
        try:
            cred = cred_ptr.contents
            blob = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            secret = blob.decode("utf-16-le", errors="ignore").strip("\x00")
            api_key = str(cred.UserName or "").strip()
            if api_key and secret:
                return BinanceReadCredentials(api_key=api_key, secret=secret, source="WINDOWS_CREDENTIAL_MANAGER", key_type=KEY_TYPE_HMAC)
        finally:
            advapi32.CredFree(cred_ptr)
    except Exception:
        return None
    return None
