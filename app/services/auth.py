import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.config import get_settings
from app.errors import NotAuthenticated
from app.models import SessionToken, User
from app.security import hash_password, verify_password


def create_user(db: Session, username: str, password: str, role: str = "tester") -> User:
    user = User(username=username, password_hash=hash_password(password), role=role)
    db.add(user)
    db.commit()
    return user


def login(db: Session, username: str, password: str) -> tuple[SessionToken, int]:
    user = db.scalar(select(User).where(User.username == username))
    # Same message for "no such user" and "wrong password": don't leak which usernames exist
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        raise NotAuthenticated("Wrong username or password", code="INVALID_CREDENTIALS")
    hours = get_settings().session_hours
    session = SessionToken(token=secrets.token_urlsafe(32), user_id=user.id,
                           expires_at=utcnow() + timedelta(hours=hours))
    db.add(session)
    db.commit()
    return session, hours * 3600


def logout(db: Session, token: str | None) -> None:
    if token and (session := db.get(SessionToken, token)):
        db.delete(session)
        db.commit()
