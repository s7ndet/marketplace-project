import hmac
import os
from fastapi import Header, HTTPException
from common import security

def _secret() -> str:
    s = os.environ.get("JWT_SECRET", "")
    if not s:
        raise HTTPException(503, "auth disabled: JWT_SECRET is not set")
    return s

def issue(uid: int, name: str, role: str = "buyer") -> str:
    return security.make_token(_secret(), uid, name, role=role)

def current_user(authorization: str = Header(default="")) -> dict:
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "login required")
    try:
        return security.verify_token(_secret(), authorization[7:])
    except security.AuthError as e:
        raise HTTPException(401, str(e))

def require_admin(x_admin_token: str = Header(default="")):
    expected = os.environ.get("ADMIN_TOKEN", "")
    if not expected:
        raise HTTPException(503, "admin disabled: ADMIN_TOKEN is not set")
    if not hmac.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(403, "invalid admin token")

def require_seller(user: dict = None) -> dict:  # используется как обычная функция
    if (user or {}).get("role") != "seller":
        raise HTTPException(403, "только для аккаунта продавца")
    return user
