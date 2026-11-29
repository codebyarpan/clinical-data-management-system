import time

import jwt
import pytest

pytest.importorskip("bcrypt")

from app.security import create_token, decode_token, hash_password, verify_password  # noqa: E402


def test_password_hash_and_verify():
    h = hash_password("correct horse")
    assert h != "correct horse"
    assert verify_password("correct horse", h)
    assert not verify_password("wrong", h)  # TC-02


def test_token_roundtrip():  # TC-01
    t = create_token(7, "hardik.p", "data_manager")
    p = decode_token(t)
    assert p["sub"] == "7" and p["role"] == "data_manager"


def test_expired_token_rejected():
    t = create_token(1, "a", "admin", minutes=-1)
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(t)


def test_tampered_token_rejected():
    t = create_token(1, "a", "researcher")
    head, body, sig = t.split(".")
    with pytest.raises(jwt.PyJWTError):
        decode_token(".".join([head, body, sig[:-2] + ("AA" if sig[-2:] != "AA" else "BB")]))
