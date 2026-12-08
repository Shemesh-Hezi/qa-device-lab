"""Phase 1 login: hashed passwords + server-side session tokens.

The token is accepted from the `session` cookie (web UI) or an
`Authorization: Bearer <token>` header (API clients, Postman, tests).
Phase 2 replaces this with JWT and Admin/Tester roles.
"""
import hashlib
import hmac
import secrets

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.database import get_db
from app.errors import Forbidden, NotAuthenticated
from app.models import SessionToken, User

COOKIE_NAME = "session"
_ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _ITERATIONS).hex()
    return f"pbkdf2_sha256${_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations)).hex()
    return hmac.compare_digest(check, digest)


def token_from_request(request: Request) -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return request.cookies.get(COOKIE_NAME)


def user_from_token(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    session = db.get(SessionToken, token)
    if session is None or session.expires_at <= utcnow() or not session.user.is_active:
        return None
    return session.user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Dependency for every protected API endpoint: 401 when not logged in."""
    user = user_from_token(db, token_from_request(request))
    if user is None:
        raise NotAuthenticated("Log in first: missing, invalid or expired session")
    return user


ADMIN_ROLE = "admin"


def ensure_admin(user: User, action: str) -> None:
    """BR-10: only an admin may add, delete or retire devices."""
    if user.role != ADMIN_ROLE:
        raise Forbidden(f"Admin feature: only an admin can {action}", code="ADMIN_ONLY", rule="BR-10")


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Dependency for admin-only endpoints: 401 when not logged in, 403 for non-admins."""
    if user.role != ADMIN_ROLE:
        raise Forbidden("Admin feature: only an admin can do this", code="ADMIN_ONLY", rule="BR-10")
    return user
