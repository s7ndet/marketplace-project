"""Пароли и JWT без внешних зависимостей (только stdlib)."""
import base64
import hashlib
import hmac
import json
import os
import time

ITERATIONS = 200_000

class AuthError(Exception):
    pass

def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"{_b64(salt)}${_b64(dk)}"

def check_password(password: str, stored: str) -> bool:
    try:
        salt, dk = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", password.encode(), _unb64(salt), ITERATIONS)
        return hmac.compare_digest(calc, _unb64(dk))
    except ValueError:
        return False

def make_token(secret: str, uid: int, name: str, ttl: int = 7 * 86400, role: str = "buyer") -> str:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps({"sub": uid, "name": name, "role": role, "exp": int(time.time()) + ttl}).encode())
    sig = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"

def verify_token(secret: str, token: str) -> dict:
    try:
        head, body, sig = token.split(".")
        good = _b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            raise AuthError("bad signature")
        data = json.loads(_unb64(body))
    except (ValueError, KeyError) as e:
        raise AuthError("malformed token") from e
    if data.get("exp", 0) < time.time():
        raise AuthError("token expired")
    return data

def normalize_phone(raw: str) -> str:
    """Оставляет только цифры; 8XXXXXXXXXX → 7XXXXXXXXXX."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 11 and digits[0] == "8":
        digits = "7" + digits[1:]
    return digits
