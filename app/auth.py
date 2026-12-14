"""Small password and bearer-token primitives for the local MVP."""
import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User

bearer = HTTPBearer(auto_error=False)
TOKEN_LIFETIME_SECONDS = 12 * 60 * 60
SCRYPT_N = 2**14


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=8, p=1, dklen=64)
    return f"scrypt${SCRYPT_N}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, salt, expected = encoded.split("$", 3)
        if scheme != "scrypt" or int(n) != SCRYPT_N:
            return False
        actual = hashlib.scrypt(password.encode("utf-8"), salt=_unb64(salt), n=SCRYPT_N, r=8, p=1, dklen=64)
        return hmac.compare_digest(actual, _unb64(expected))
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: str) -> str:
    payload = _b64(json.dumps({"sub": user_id, "exp": int(time.time()) + TOKEN_LIFETIME_SECONDS}, separators=(",", ":")).encode())
    signature = _b64(hmac.new(get_settings().auth_secret, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{signature}"


def _token_user_id(token: str) -> str | None:
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(get_settings().auth_secret, payload.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(signature)):
            return None
        claims = json.loads(_unb64(payload))
        if int(claims["exp"]) <= int(time.time()):
            return None
        return str(uuid.UUID(claims["sub"]))
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def get_current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    token = credentials.credentials if credentials and credentials.scheme.lower() == "bearer" else request.cookies.get("docuintel_session")
    if not token:
        raise HTTPException(401, "Authentication required.", headers={"WWW-Authenticate": "Bearer"})
    user_id = _token_user_id(token)
    user = db.scalar(select(User).where(User.id == user_id, User.active.is_(True))) if user_id else None
    if not user:
        raise HTTPException(401, "Invalid or expired access token.", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_roles(*roles: str):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, "Your role cannot perform this action.")
        return user
    return dependency
