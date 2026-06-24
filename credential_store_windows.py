from __future__ import annotations

import base64
import getpass
import hashlib
import json
import os
import stat
from dataclasses import asdict
from pathlib import Path
from typing import Any, Mapping

from binance_account_schema import BinanceReadCredentials, KEY_TYPE_ED25519, KEY_TYPE_HMAC

WINDOWS_CREDENTIAL_TARGET = "PowerSell/BinanceReadOnly"
_STORE_VERSION = 1
_LAST_REASON = ""
_LAST_ACL_WARNING = False


class CredentialStoreError(RuntimeError):
    pass


def _set_reason(value: str) -> None:
    global _LAST_REASON
    _LAST_REASON = value


def credential_store_reason() -> str:
    return _LAST_REASON


def _default_credential_path() -> Path:
    explicit = os.getenv("POWERSELL_BINANCE_CREDENTIAL_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    data_root = os.getenv("POWERSELL_DATA_DIR", "").strip()
    if data_root:
        return Path(data_root).expanduser() / "secure" / "binance_readonly.dpapi"
    if os.name == "nt":
        return Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "PowerSell" / "binance_readonly.dpapi"
    return Path.home() / ".local" / "share" / "powersell" / "secure" / "binance_readonly.dpapi"


def _key_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".key")


def key_fingerprint(value: str) -> str:
    cleaned = str(value or "").encode("utf-8")
    if not cleaned:
        return ""
    return hashlib.sha256(cleaned).hexdigest()[:16]


def redact_secret_text(text: str, credentials: BinanceReadCredentials | None = None) -> str:
    output = str(text)
    secrets: list[str] = []
    if credentials is not None:
        secrets.extend(
            [
                credentials.api_key,
                credentials.secret,
                credentials.private_key_pem,
                credentials.private_key_passphrase,
            ]
        )
    secrets.extend(
        [
            os.getenv("BINANCE_READ_API_KEY", ""),
            os.getenv("BINANCE_READ_SECRET", ""),
            os.getenv("BINANCE_READ_PRIVATE_KEY", ""),
            os.getenv("BINANCE_READ_PRIVATE_KEY_PASSPHRASE", ""),
        ]
    )
    for value in sorted({item for item in secrets if item}, key=len, reverse=True):
        output = output.replace(value, "<redacted>")
    return output


def credential_audit(credentials: BinanceReadCredentials | None) -> dict[str, Any]:
    if credentials is None:
        return {
            "key_present": False,
            "key_fingerprint": "",
            "key_type": "",
            "private_key_present": False,
            "secret_present": False,
            "source": "NONE",
            "execution_enabled": False,
            "can_place_live_order": False,
        }
    return {
        "key_present": credentials.key_present,
        "key_fingerprint": key_fingerprint(credentials.api_key),
        "key_type": credentials.normalized_key_type,
        "private_key_present": credentials.private_key_present,
        "secret_present": bool(credentials.secret),
        "source": credentials.source,
        "execution_enabled": False,
        "can_place_live_order": False,
    }


def _credential_payload(credentials: BinanceReadCredentials) -> bytes:
    payload = asdict(credentials)
    payload["version"] = _STORE_VERSION
    return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _credentials_from_payload(payload: Mapping[str, Any], source: str) -> BinanceReadCredentials:
    return BinanceReadCredentials(
        api_key=str(payload.get("api_key", "")),
        secret=str(payload.get("secret", "")),
        source=source,
        key_type=str(payload.get("key_type", KEY_TYPE_HMAC)),
        private_key_pem=str(payload.get("private_key_pem", "")),
        private_key_passphrase=str(payload.get("private_key_passphrase", "")),
        encrypted_private_key_path=str(payload.get("encrypted_private_key_path", "")),
    )


def _protect_windows(data: bytes) -> bytes:
    if os.name != "nt":
        raise CredentialStoreError("WINDOWS_DPAPI_UNAVAILABLE")
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

        buffer = ctypes.create_string_buffer(data)
        source = DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
        target = DATA_BLOB()
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        if not crypt32.CryptProtectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(target)):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(target.pbData, target.cbData)
        finally:
            kernel32.LocalFree(target.pbData)
    except CredentialStoreError:
        raise
    except Exception as exc:
        raise CredentialStoreError(f"WINDOWS_DPAPI_PROTECT_FAILED: {type(exc).__name__}") from exc


def _unprotect_windows(data: bytes) -> bytes:
    if os.name != "nt":
        raise CredentialStoreError("WINDOWS_DPAPI_UNAVAILABLE")
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

        buffer = ctypes.create_string_buffer(data)
        source = DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
        target = DATA_BLOB()
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        if not crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(target)):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(target.pbData, target.cbData)
        finally:
            kernel32.LocalFree(target.pbData)
    except CredentialStoreError:
        raise
    except Exception as exc:
        raise CredentialStoreError(f"WINDOWS_DPAPI_UNPROTECT_FAILED: {type(exc).__name__}") from exc


def _portable_key(path: Path, *, create: bool) -> bytes:
    key_path = _key_path(path)
    if key_path.exists():
        key = key_path.read_bytes().strip()
        if key:
            return key
    if not create:
        raise CredentialStoreError("PORTABLE_CREDENTIAL_KEY_MISSING")
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise CredentialStoreError("CRYPTOGRAPHY_REQUIRED_FOR_PORTABLE_STORE") from exc
    key = Fernet.generate_key()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_bytes(key + b"\n")
    try:
        os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return key


def _protect_portable(data: bytes, path: Path) -> bytes:
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:
        raise CredentialStoreError("CRYPTOGRAPHY_REQUIRED_FOR_PORTABLE_STORE") from exc
    return Fernet(_portable_key(path, create=True)).encrypt(data)


def _unprotect_portable(data: bytes, path: Path) -> bytes:
    try:
        from cryptography.fernet import Fernet, InvalidToken
    except ImportError as exc:
        raise CredentialStoreError("CRYPTOGRAPHY_REQUIRED_FOR_PORTABLE_STORE") from exc
    try:
        return Fernet(_portable_key(path, create=False)).decrypt(data)
    except InvalidToken as exc:
        raise CredentialStoreError("PORTABLE_CREDENTIAL_DECRYPT_FAILED") from exc


def _write_secure(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_bytes(data)
    try:
        os.chmod(temporary, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    os.replace(temporary, path)
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def store_binance_readonly_credential(
    credentials: BinanceReadCredentials,
    *,
    confirm: bool = False,
    path: str | Path | None = None,
) -> Path:
    if not confirm:
        raise CredentialStoreError("EXPLICIT_CONFIRMATION_REQUIRED")
    if not credentials.api_key.strip():
        raise CredentialStoreError("BINANCE_READ_API_KEY_REQUIRED")
    key_type = credentials.normalized_key_type
    if key_type == KEY_TYPE_HMAC and not credentials.secret:
        raise CredentialStoreError("BINANCE_READ_SECRET_REQUIRED")
    if key_type == KEY_TYPE_ED25519 and not credentials.private_key_present:
        raise CredentialStoreError("BINANCE_READ_PRIVATE_KEY_REQUIRED")
    if key_type not in {KEY_TYPE_HMAC, KEY_TYPE_ED25519}:
        raise CredentialStoreError("BINANCE_READ_KEY_TYPE_UNSUPPORTED")

    target = Path(path).expanduser() if path is not None else _default_credential_path()
    payload = _credential_payload(credentials)
    if os.name == "nt":
        encrypted = b"DPAPI1\n" + base64.b64encode(_protect_windows(payload))
    else:
        encrypted = b"FERNET1\n" + _protect_portable(payload, target)
    _write_secure(target, encrypted)
    _set_reason("BINANCE_READONLY_CREDENTIAL_STORED")
    return target


def _read_path_credential(path: Path) -> BinanceReadCredentials | None:
    if not path.exists():
        return None
    try:
        raw = path.read_bytes()
        if raw.startswith(b"DPAPI1\n"):
            payload = _unprotect_windows(base64.b64decode(raw.split(b"\n", 1)[1]))
            source = "WINDOWS_DPAPI"
        elif raw.startswith(b"FERNET1\n"):
            payload = _unprotect_portable(raw.split(b"\n", 1)[1], path)
            source = "PORTABLE_ENCRYPTED_STORE"
        else:
            raise CredentialStoreError("CREDENTIAL_STORE_FORMAT_UNSUPPORTED")
        decoded = json.loads(payload.decode("utf-8"))
        if not isinstance(decoded, dict):
            raise CredentialStoreError("CREDENTIAL_STORE_PAYLOAD_INVALID")
        return _credentials_from_payload(decoded, source)
    except CredentialStoreError:
        raise
    except Exception as exc:
        raise CredentialStoreError(f"CREDENTIAL_STORE_READ_FAILED: {type(exc).__name__}") from exc


def _read_dpapi_credential(path: str | Path | None = None) -> BinanceReadCredentials | None:
    target = Path(path).expanduser() if path is not None else _default_credential_path()
    return _read_path_credential(target)


def _read_windows_credential(_target: str) -> BinanceReadCredentials | None:
    return None


def _coerce_credentials(value: Any, source: str) -> BinanceReadCredentials | None:
    if value is None:
        return None
    if isinstance(value, BinanceReadCredentials):
        return BinanceReadCredentials(
            api_key=value.api_key,
            secret=value.secret,
            source=value.source or source,
            key_type=value.key_type,
            private_key_pem=value.private_key_pem,
            private_key_passphrase=value.private_key_passphrase,
            encrypted_private_key_path=value.encrypted_private_key_path,
        )
    if isinstance(value, Mapping):
        return _credentials_from_payload(value, source)
    if isinstance(value, (tuple, list)) and len(value) >= 2:
        return BinanceReadCredentials(str(value[0]), str(value[1]), source=source)
    return None


def _environment_credentials() -> BinanceReadCredentials | None:
    api_key = os.getenv("BINANCE_READ_API_KEY", "").strip()
    secret = os.getenv("BINANCE_READ_SECRET", "")
    key_type = os.getenv("BINANCE_READ_KEY_TYPE", KEY_TYPE_HMAC).strip().upper() or KEY_TYPE_HMAC
    private_key_pem = os.getenv("BINANCE_READ_PRIVATE_KEY", "")
    private_key_file = os.getenv("BINANCE_READ_PRIVATE_KEY_FILE", "").strip()
    if not private_key_pem and private_key_file:
        try:
            private_key_pem = Path(private_key_file).expanduser().read_text(encoding="utf-8")
        except OSError:
            _set_reason("BINANCE_READ_PRIVATE_KEY_FILE_UNREADABLE")
            return None
    passphrase = os.getenv("BINANCE_READ_PRIVATE_KEY_PASSPHRASE", "")
    if not api_key:
        return None
    credentials = BinanceReadCredentials(
        api_key=api_key,
        secret=secret,
        source="ENV",
        key_type=key_type,
        private_key_pem=private_key_pem,
        private_key_passphrase=passphrase,
        encrypted_private_key_path=private_key_file,
    )
    return credentials if credentials.key_present else None


def load_binance_read_credentials(
    *,
    required_key_type: str | None = None,
    path: str | Path | None = None,
) -> BinanceReadCredentials | None:
    expected = str(required_key_type or "").strip().upper()
    try:
        stored = _coerce_credentials(_read_dpapi_credential(path), "WINDOWS_DPAPI")
    except CredentialStoreError as exc:
        _set_reason(str(exc))
        stored = None
    if stored is None:
        try:
            stored = _coerce_credentials(_read_windows_credential(WINDOWS_CREDENTIAL_TARGET), "WINDOWS_CREDENTIAL_MANAGER")
        except Exception:
            stored = None
    credentials = stored or _environment_credentials()
    if credentials is None:
        if not credential_store_reason():
            _set_reason("BINANCE_READONLY_CREDENTIALS_MISSING")
        return None
    if expected and credentials.normalized_key_type != expected:
        _set_reason("BINANCE_READONLY_KEY_TYPE_MISMATCH")
        return None
    _set_reason("")
    return credentials


def remove_binance_readonly_credential(
    *,
    confirm: bool = False,
    path: str | Path | None = None,
) -> bool:
    if not confirm:
        raise CredentialStoreError("EXPLICIT_CONFIRMATION_REQUIRED")
    target = Path(path).expanduser() if path is not None else _default_credential_path()
    removed = False
    for candidate in (target, _key_path(target)):
        if candidate.exists():
            candidate.unlink()
            removed = True
    _set_reason("BINANCE_READONLY_CREDENTIAL_REMOVED" if removed else "BINANCE_READONLY_CREDENTIAL_NOT_FOUND")
    return removed


def credential_acl_warning(path: str | Path | None = None) -> bool:
    global _LAST_ACL_WARNING
    target = Path(path).expanduser() if path is not None else _default_credential_path()
    warning = False
    if target.exists() and os.name != "nt":
        try:
            warning = bool(stat.S_IMODE(target.stat().st_mode) & (stat.S_IRWXG | stat.S_IRWXO))
        except OSError:
            warning = True
    _LAST_ACL_WARNING = warning
    return warning


def prompt_binance_readonly_credential(
    *,
    key_type: str = KEY_TYPE_ED25519,
    private_key_file: str | Path | None = None,
) -> BinanceReadCredentials:
    normalized = str(key_type or KEY_TYPE_ED25519).strip().upper()
    api_key = getpass.getpass("Binance read-only API key: ").strip()
    if normalized == KEY_TYPE_ED25519:
        path = Path(private_key_file).expanduser() if private_key_file else Path(
            input("Encrypted Ed25519 private key file: ").strip()
        ).expanduser()
        try:
            pem = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CredentialStoreError("BINANCE_READ_PRIVATE_KEY_FILE_UNREADABLE") from exc
        passphrase = getpass.getpass("Private key passphrase (optional): ")
        return BinanceReadCredentials(
            api_key=api_key,
            source="PROMPT",
            key_type=KEY_TYPE_ED25519,
            private_key_pem=pem,
            private_key_passphrase=passphrase,
            encrypted_private_key_path=str(path),
        )
    if normalized == KEY_TYPE_HMAC:
        secret = getpass.getpass("Binance read-only API secret: ")
        return BinanceReadCredentials(api_key=api_key, secret=secret, source="PROMPT", key_type=KEY_TYPE_HMAC)
    raise CredentialStoreError("BINANCE_READ_KEY_TYPE_UNSUPPORTED")
