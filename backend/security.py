import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from jose import JWTError, jwt
from sqlalchemy.orm import Session, joinedload

from database import get_db
from models import User


SESSION_COOKIE = "emae_session"
CSRF_COOKIE = "emae_csrf"
SESSION_ALGORITHM = "HS256"
SESSION_MAX_AGE = 60 * 60 * 24 * 7

_development_secret = secrets.token_bytes(48)


def _secret_key() -> bytes:
    secret = (os.getenv("AUTH_SECRET_KEY") or os.getenv("SECRET_KEY") or "").strip()
    if secret:
        key = secret.encode("utf-8")
        if len(key) < 32 and (os.getenv("APP_ENV") or "").strip().lower() == "production":
            raise RuntimeError("AUTH_SECRET_KEY must contain at least 32 bytes in production")
        return key
    if (os.getenv("APP_ENV") or "").strip().lower() == "production":
        raise RuntimeError("AUTH_SECRET_KEY must be configured in production")
    return _development_secret


def _cookie_options() -> tuple[bool, str]:
    secure = (os.getenv("AUTH_COOKIE_SECURE") or "").strip().lower() in {"1", "true", "yes", "on"}
    if not os.getenv("AUTH_COOKIE_SECURE"):
        secure = (os.getenv("APP_ENV") or "").strip().lower() == "production"
    same_site = (os.getenv("AUTH_COOKIE_SAMESITE") or "lax").strip().lower()
    if same_site not in {"lax", "strict", "none"}:
        raise RuntimeError("AUTH_COOKIE_SAMESITE must be lax, strict, or none")
    if same_site == "none" and not secure:
        raise RuntimeError("AUTH_COOKIE_SECURE must be enabled with AUTH_COOKIE_SAMESITE=none")
    return secure, same_site


def new_csrf_token() -> str:
    nonce = secrets.token_urlsafe(32)
    signature = hmac.new(_secret_key(), nonce.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{nonce}.{signature}"


def valid_csrf_token(cookie_value: str | None, header_value: str | None) -> bool:
    if not cookie_value or not header_value or not hmac.compare_digest(cookie_value, header_value):
        return False
    try:
        nonce, signature = cookie_value.rsplit(".", 1)
    except ValueError:
        return False
    expected = hmac.new(_secret_key(), nonce.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def set_session_cookies(response, user: User) -> None:
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": str(user.id),
            "iat": now,
            "exp": now + timedelta(seconds=SESSION_MAX_AGE),
        },
        _secret_key(),
        algorithm=SESSION_ALGORITHM,
    )
    csrf_token = new_csrf_token()
    secure, same_site = _cookie_options()
    common = {
        "max_age": SESSION_MAX_AGE,
        "path": "/",
        "secure": secure,
        "samesite": same_site,
    }
    response.set_cookie(SESSION_COOKIE, token, httponly=True, **common)
    set_csrf_cookie(response, csrf_token)
    response.headers["X-CSRF-Token"] = csrf_token


def set_csrf_cookie(response, token: str) -> None:
    secure, same_site = _cookie_options()
    response.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=SESSION_MAX_AGE,
        path="/",
        secure=secure,
        httponly=False,
        samesite=same_site,
    )


def clear_session_cookies(response) -> None:
    secure, same_site = _cookie_options()
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, path="/", secure=secure, samesite=same_site)


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = jwt.decode(token, _secret_key(), algorithms=[SESSION_ALGORITHM])
        user_id = int(payload.get("sub", ""))
    except (JWTError, TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
    user = db.query(User).options(joinedload(User.role)).filter(User.id == user_id).first()
    if not user or not bool(getattr(user, "is_active", True)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is not active")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    role_name = getattr(getattr(user, "role", None), "name", None)
    if role_name != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")
    return user
