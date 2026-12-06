"""Build valid objects with sensible defaults, so each test states only what matters to it."""
import itertools
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.clock import utcnow
from app.models import Booking, Checkout, Device, User
from app.security import hash_password

_seq = itertools.count(1)


def make_user(db: Session, username: str, password: str = "Secret123", role: str = "tester",
              is_active: bool = True) -> User:
    user = User(username=username, password_hash=hash_password(password), role=role, is_active=is_active)
    db.add(user)
    db.commit()
    return user


def device_payload(**overrides) -> dict:
    n = next(_seq)
    data = {"name": f"Test Phone {n}", "model": "iPhone 15", "platform": "iOS",
            "os_version": "18.1", "serial_number": f"TST-{n:05d}", "location": "Shelf T", "notes": None}
    return data | overrides


def make_device(db: Session, status: str = "available", **overrides) -> Device:
    device = Device(**device_payload(**overrides), status=status)
    db.add(device)
    db.commit()
    return device


def make_checkout(db: Session, device: Device, user: User, *, due_in_hours: float = 48,
                  started_hours_ago: float = 1) -> Checkout:
    now = utcnow()
    loan = Checkout(device_id=device.id, user_id=user.id,
                    checked_out_at=now - timedelta(hours=started_hours_ago),
                    due_at=now + timedelta(hours=due_in_hours))
    device.status = "checked_out"
    db.add(loan)
    db.commit()
    return loan


def make_booking(db: Session, device: Device, user: User, start_in_hours: float, end_in_hours: float,
                 status: str = "active") -> Booking:
    now = utcnow()
    booking = Booking(device_id=device.id, user_id=user.id, status=status,
                      start_at=now + timedelta(hours=start_in_hours), end_at=now + timedelta(hours=end_in_hours))
    db.add(booking)
    db.commit()
    return booking


def iso_in(hours: float) -> str:
    """ISO-8601 UTC string `hours` from now (negative = in the past)."""
    t = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=hours)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def due(hours: float = 48) -> dict:
    return {"due_at": iso_in(hours)}
