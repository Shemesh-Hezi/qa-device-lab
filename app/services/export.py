"""FR-2 / BR-11: download devices as CSV.

Admin: every device, whoever added it and whatever its status.
Tester: only the devices that are his right now: checked out to him, or with a
current or upcoming booking of his. Nothing else, not even a device he booked in the past.
"""
import csv
import io
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.models import Booking, Checkout, Device, User
from app.security import ADMIN_ROLE
from app.services import devices as device_service

COLUMNS = [
    ("id", "ID"), ("name", "Name"), ("model", "Model"), ("platform", "Platform"), ("os_version", "OS version"),
    ("serial_number", "Serial number"), ("location", "Location"), ("status", "Status"), ("holder", "Holder"),
    ("due_at", "Due back (UTC)"), ("is_overdue", "Overdue"), ("booked_by", "Booked by"),
    ("booked_until", "Booked until (UTC)"), ("next_booking_by", "Next booking by"),
    ("next_booking_at", "Next booking at (UTC)"), ("notes", "Notes"), ("created_at", "Added (UTC)"),
    ("updated_at", "Updated (UTC)"),
]
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")      # Excel would run these as formulas


def devices_for(db: Session, user: User) -> list[Device]:
    """The devices this user may export (BR-11)."""
    query = select(Device).order_by(Device.name, Device.id)
    if user.role != ADMIN_ROLE:
        holds = select(Checkout.device_id).where(Checkout.user_id == user.id, Checkout.returned_at.is_(None))
        booked = select(Booking.device_id).where(Booking.user_id == user.id, Booking.status == "active",
                                                 Booking.end_at > utcnow())
        query = query.where(or_(Device.id.in_(holds), Device.id.in_(booked)))
    return list(db.scalars(query))


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    text = str(value)
    return "'" + text if text.startswith(FORMULA_START) else text   # CSV injection guard


def to_csv(db: Session, user: User) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([title for _, title in COLUMNS])
    for device in devices_for(db, user):
        out = device_service.to_out(db, device).model_dump()
        writer.writerow([_cell(out[key]) for key, _ in COLUMNS])
    return "﻿" + buffer.getvalue()       # BOM: Excel then reads Hebrew and other non-ASCII text correctly


def filename_for(user: User) -> str:
    return f"qa-device-lab_devices_{user.username}_{utcnow():%Y-%m-%d}.csv"
