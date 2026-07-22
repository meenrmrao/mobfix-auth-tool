"""
Authentication utilities: password hashing, JWT issue/verify,
and a lightweight CSRF token scheme for the admin panel forms.
"""
import os
import secrets
import time
from datetime import datetime, timedelta

import jwt
from passlib.hash import bcrypt
from fastapi import Request, HTTPException, status

JWT_SECRET = os.getenv("JWT_SECRET", secrets.token_hex(32))
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "120"))
JWT_EXPIRE_MINUTES_REMEMBER = int(os.getenv("JWT_EXPIRE_MINUTES_REMEMBER", "43200"))  # 30 days

COOKIE_NAME = "mobfix_session"
CSRF_COOKIE_NAME = "mobfix_csrf"


def hash_password(plain: str) -> str:
    return bcrypt.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.verify(plain, hashed)
    except Exception:
        return False


def create_jwt(username: str, remember: bool = False) -> str:
    minutes = JWT_EXPIRE_MINUTES_REMEMBER if remember else JWT_EXPIRE_MINUTES
    payload = {
        "sub": username,
        "exp": datetime.utcnow() + timedelta(minutes=minutes),
        "iat": datetime.utcnow(),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_jwt(token: str):
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return None


def generate_csrf_token() -> str:
    return secrets.token_hex(24)


def get_current_username(request: Request) -> str:
    """Dependency: pulls JWT from cookie, validates it, returns username."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    payload = decode_jwt(token)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
    return payload["sub"]


def verify_csrf(request: Request, form_token: str):
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    if not cookie_token or not form_token or cookie_token != form_token:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token")


# --- simple in-memory rate limiter (per-process; fine for single-instance deploys) ---
_rate_buckets = {}


def rate_limit(key: str, max_attempts: int = 5, window_seconds: int = 60):
    now = time.time()
    bucket = _rate_buckets.setdefault(key, [])
    # drop old entries
    while bucket and bucket[0] < now - window_seconds:
        bucket.pop(0)
    if len(bucket) >= max_attempts:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please wait and try again.",
        )
    bucket.append(now)
