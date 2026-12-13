import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "services"))
from common import security  # noqa: E402

def test_password_roundtrip():
    h = security.hash_password("secret123")
    assert security.check_password("secret123", h)
    assert not security.check_password("wrong", h)

def test_token_roundtrip():
    t = security.make_token("k", 7, "Aidos")
    d = security.verify_token("k", t)
    assert d["sub"] == 7 and d["name"] == "Aidos"

def test_token_bad_signature():
    t = security.make_token("k", 1, "A")
    with pytest.raises(security.AuthError):
        security.verify_token("other", t)

def test_token_expired():
    t = security.make_token("k", 1, "A", ttl=-1)
    time.sleep(0.01)
    with pytest.raises(security.AuthError):
        security.verify_token("k", t)

@pytest.mark.parametrize("raw,expected", [
    ("+7 (700) 111-22-33", "77001112233"),
    ("8 700 111 22 33", "77001112233"),
    ("77001112233", "77001112233"),
])
def test_normalize_phone(raw, expected):
    assert security.normalize_phone(raw) == expected

def test_token_role():
    assert security.verify_token("k", security.make_token("k", 1, "A", role="seller"))["role"] == "seller"
    assert security.verify_token("k", security.make_token("k", 1, "A"))["role"] == "buyer"
