"""Demo data: 3 users and 12 devices.

Runs automatically on app start when the DB is empty (SEED_DEMO_DATA=true),
or by hand:  python -m scripts.seed
"""
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.models import AuditEvent, Booking, Checkout, Device, User
from app.security import hash_password
from app.services import audit_report as audit

USERS = [("admin", "admin123", "admin"), ("hezi-qa", "hezi123", "tester"), ("dana-qa", "dana123", "tester")]
RENAMED_USERS = {"hezi": "hezi-qa", "dana": "dana-qa"}       # first version's names -> current names

DEVICES = [
    # name, model, platform, os, serial, location
    ("iPhone 16 Pro #1", "iPhone 16 Pro", "iOS", "18.1", "IP16P-0001", "Shelf A"),
    ("iPhone 16 #1", "iPhone 16", "iOS", "18.0", "IP16-0001", "Shelf A"),
    ("iPhone 15 #1", "iPhone 15", "iOS", "17.6", "IP15-0001", "Shelf A"),
    ("iPhone 15 #2", "iPhone 15", "iOS", "18.1", "IP15-0002", "Shelf A"),
    ("iPhone SE 3", "iPhone SE (3rd gen)", "iOS", "16.7", "IPSE3-0001", "Shelf B"),
    ("iPad Air 11", "iPad Air (M2)", "iOS", "18.1", "IPADA-0001", "Shelf B"),
    ("Pixel 9", "Google Pixel 9", "Android", "15", "PX9-0001", "Shelf C"),
    ("Pixel 8a", "Google Pixel 8a", "Android", "14", "PX8A-0001", "Shelf C"),
    ("Galaxy S24", "Samsung Galaxy S24", "Android", "14", "GS24-0001", "Shelf C"),
    ("Galaxy A54", "Samsung Galaxy A54", "Android", "13", "GA54-0001", "Shelf D"),
    ("Xiaomi 14", "Xiaomi 14", "Android", "14", "XM14-0001", "Shelf D"),
    ("OnePlus 12", "OnePlus 12", "Android", "15", "OP12-0001", "Shelf D"),
]


def seed(db: Session) -> None:
    users = {}
    for username, password, role in USERS:
        users[username] = User(username=username, password_hash=hash_password(password), role=role)
        db.add(users[username])
    devices = [Device(name=n, model=m, platform=p, os_version=o, serial_number=s, location=loc)
               for n, m, p, o, s, loc in DEVICES]
    db.add_all(devices)
    db.flush()

    now = utcnow()
    # A few realistic states: one on loan, one overdue, one broken, one retired, a booking
    db.add(Checkout(device_id=devices[0].id, user_id=users["dana-qa"].id,
                    checked_out_at=now - timedelta(days=1), due_at=now + timedelta(days=2)))
    devices[0].status = "checked_out"
    db.add(Checkout(device_id=devices[6].id, user_id=users["dana-qa"].id,
                    checked_out_at=now - timedelta(days=5), due_at=now - timedelta(days=1)))
    devices[6].status = "checked_out"
    devices[8].status, devices[8].notes = "broken", "Battery swells, don't charge"
    devices[11].status = "retired"
    booking = Booking(device_id=devices[1].id, user_id=users["dana-qa"].id,
                      start_at=(now + timedelta(days=1)).replace(hour=9, minute=0, second=0),
                      end_at=(now + timedelta(days=1)).replace(hour=13, minute=0, second=0))
    db.add(booking)
    _seed_audit(db, users, devices, booking, now)
    db.commit()


def _seed_audit(db: Session, users: dict, devices: list[Device], booking: Booking, now) -> None:
    """FR-5: audit events for the demo history, so the Audit Report has content on a fresh start."""
    admin, dana = users["admin"], users["dana-qa"]

    def event(at, user, action, device, changes):
        db.add(AuditEvent(created_at=at, user_id=user.id, username=user.username, action=action,
                          device_id=device.id, item=audit.item_of(device), changes=changes))

    for i, device in enumerate(devices):                                   # the admin added the devices
        values = audit.snapshot(device) | {"status": "available", "notes": None}
        event(now - timedelta(days=6, minutes=30 - i), admin, "device.created", device, audit.diff({}, values))
    event(now - timedelta(days=5), dana, "device.checked_out", devices[6], [
        audit.change("Status", "available", "checked_out"), audit.change("Holder", None, dana.username),
        audit.change("Due back", None, now - timedelta(days=1))])
    event(now - timedelta(days=1), dana, "device.checked_out", devices[0], [
        audit.change("Status", "available", "checked_out"), audit.change("Holder", None, dana.username),
        audit.change("Due back", None, now + timedelta(days=2))])
    event(now - timedelta(hours=20), admin, "device.status_changed", devices[8], [
        audit.change("Status", "available", "broken"), audit.change("Notes", None, devices[8].notes)])
    event(now - timedelta(hours=19), admin, "device.status_changed", devices[11], [
        audit.change("Status", "available", "retired")])
    event(now - timedelta(hours=2), dana, "booking.created", devices[1], [
        audit.change("Booked by", None, dana.username), audit.change("Booked from", None, booking.start_at),
        audit.change("Booked until", None, booking.end_at)])


def rename_legacy_users(db: Session) -> list[str]:
    """One-time rename of the first version's demo users (hezi -> hezi-qa, dana -> dana-qa).
    Safe to run on every start: does nothing once they are renamed."""
    renamed = []
    for old, new in RENAMED_USERS.items():
        user = db.scalar(select(User).where(User.username == old))
        if user and not db.scalar(select(User).where(User.username == new)):
            user.username = new
            renamed.append(f"{old} -> {new}")
    db.commit()
    return renamed


def seed_if_empty(db: Session) -> bool:
    if db.scalar(select(func.count()).select_from(User)):
        return False
    seed(db)
    return True


if __name__ == "__main__":
    from app import models  # noqa: F401
    from app.database import Base, SessionLocal, engine

    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        print("Seeded demo data" if seed_if_empty(session) else "DB already has data; nothing to do")
