import os

import pytest

from windows_dpapi import DpapiError, protect, unprotect


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI only")


def test_dpapi_round_trip_current_user():
    plaintext = b"api-key-and-private-key-payload"

    ciphertext = protect(plaintext)

    assert ciphertext != plaintext
    assert unprotect(ciphertext) == plaintext


def test_dpapi_tampered_blob_fails_closed():
    ciphertext = bytearray(protect(b"payload"))
    ciphertext[-1] ^= 0x01

    with pytest.raises(DpapiError) as exc:
        unprotect(bytes(ciphertext))

    assert str(exc.value) == "BINANCE_READONLY_CREDENTIAL_DECRYPT_FAILED"


def test_dpapi_wrong_entropy_fails_closed():
    ciphertext = protect(b"payload", entropy=b"correct-entropy")

    with pytest.raises(DpapiError) as exc:
        unprotect(ciphertext, entropy=b"wrong-entropy")

    assert str(exc.value) == "BINANCE_READONLY_CREDENTIAL_DECRYPT_FAILED"
