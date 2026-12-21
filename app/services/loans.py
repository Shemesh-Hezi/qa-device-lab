"""FR-3 Check-out / return and FR-4 Bookings, with business rules BR-1..BR-7."""
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.config import get_settings
from app.errors import Conflict, Forbidden, InvalidInput, NotFound
from app.models import Booking, Checkout, Device, DeviceStatus, User
from app.schemas.loans import BookingCreate, BookingOut, CheckoutOut, ReturnRequest
from app.services import audit_report as audit
from app.services import devices as device_service

# ---------- helpers ----------

def checkout_out(c: Checkout) -> CheckoutOut:
    return CheckoutOut(checkout_id=c.id, device_id=c.device_id, device_name=c.device.name,
                       user=c.user.username, checked_out_at=c.checked_out_at, due_at=c.due_at,
                       returned_at=c.returned_at, return_condition=c.return_condition,
                       is_overdue=c.is_overdue(utcnow()))


def booking_out(b: Booking) -> BookingOut:
    return BookingOut(id=b.id, device_id=b.device_id, device_name=b.device.name, user=b.user.username,
                      start_at=b.start_at, end_at=b.end_at, status=b.status, created_at=b.created_at)


def _not_usable(device: Device) -> None:
    """BR-4: broken or retired devices can't be booked or checked out."""
    if device.status in (DeviceStatus.BROKEN, DeviceStatus.RETIRED):
        raise Conflict(f"Device {device.id} is {device.status} and can't be used",
                       code="DEVICE_NOT_AVAILABLE", rule="BR-4", details={"status": device.status})


def _booking_now_for_someone_else(db: Session, device_id: int, user: User) -> Booking | None:
    now = utcnow()
    return db.scalar(select(Booking).where(
        Booking.device_id == device_id, Booking.status == "active",
        Booking.start_at <= now, Booking.end_at > now, Booking.user_id != user.id))


# ---------- FR-3 check-out / return ----------

def checkout(db: Session, device_id: int, user: User, due_at) -> Checkout:
    device = device_service.get(db, device_id)
    _not_usable(device)
    now = utcnow()

    if device.status != DeviceStatus.AVAILABLE:                                       # BR-1
        holder = device_service.open_checkout(db, device.id)
        who = f" by {holder.user.username}" if holder else ""
        raise Conflict(f"Device {device.id} is already checked out{who}",
                       code="DEVICE_NOT_AVAILABLE", rule="BR-1")

    if due_at <= now:
        raise InvalidInput("due_at must be in the future", code="VALIDATION_ERROR", rule="BR-6",
                           details={"fields": [{"field": "due_at", "message": "must be in the future"}]})

    held = db.scalar(select(func.count()).select_from(Checkout).where(
        Checkout.user_id == user.id, Checkout.returned_at.is_(None)))
    limit = get_settings().max_devices_per_user
    if held >= limit:                                                                   # BR-2
        raise Conflict(f"You already hold {held} devices; the limit is {limit}",
                       code="HOLD_LIMIT_REACHED", rule="BR-2", details={"held": held, "limit": limit})

    booked = _booking_now_for_someone_else(db, device.id, user)                        # FR-4
    if booked:
        raise Conflict(f"Device {device.id} is booked by {booked.user.username} until "
                       f"{booked.end_at:%Y-%m-%d %H:%M} UTC", code="DEVICE_BOOKED", rule="FR-4")

    loan = Checkout(device_id=device.id, user_id=user.id, checked_out_at=now, due_at=due_at)
    device.status = DeviceStatus.CHECKED_OUT
    db.add(loan)
    audit.record(db, user, "device.checked_out", device, [
        audit.change("Status", DeviceStatus.AVAILABLE, DeviceStatus.CHECKED_OUT),
        audit.change("Holder", None, user.username),
        audit.change("Due back", None, due_at),
    ])
    try:
        db.commit()
    except IntegrityError as exc:     # someone checked it out a moment ago (DB unique index)
        db.rollback()
        raise Conflict(f"Device {device.id} was just checked out by someone else",
                       code="DEVICE_NOT_AVAILABLE", rule="BR-1") from exc
    return loan


def return_device(db: Session, device_id: int, user: User, data: ReturnRequest) -> Checkout:
    device = device_service.get(db, device_id)
    loan = device_service.open_checkout(db, device.id)
    if loan is None:
        raise Conflict(f"Device {device.id} is not checked out", code="NOT_CHECKED_OUT")
    if loan.user_id != user.id and user.role != "admin":                               # BR-3
        raise Forbidden(f"Only {loan.user.username} (the holder) can return this device",
                        code="NOT_HOLDER", rule="BR-3")
    before = audit.snapshot(device)
    loan.returned_at = utcnow()
    loan.return_condition = data.condition
    loan.return_note = data.note
    device.status = DeviceStatus.BROKEN if data.condition == "broken" else DeviceStatus.AVAILABLE
    if data.condition == "broken":
        device.notes = data.note
    changes = [audit.change("Holder", loan.user.username, None), audit.change("Condition", None, data.condition)]
    if data.note:
        changes.append(audit.change("Return note", None, data.note))
    audit.record(db, user, "device.returned", device, audit.diff(before, audit.snapshot(device)) + changes)
    db.commit()
    return loan


def my_checkouts(db: Session, user: User) -> list[Checkout]:
    return list(db.scalars(select(Checkout).where(
        Checkout.user_id == user.id, Checkout.returned_at.is_(None)).order_by(Checkout.due_at)))


# ---------- FR-4 bookings ----------

# A start up to 5 minutes in the past is accepted and moved to "now", so "book from now"
# still works after the time it took to fill the form and send it.
START_GRACE = timedelta(minutes=5)

def create_booking(db: Session, user: User, data: BookingCreate) -> Booking:
    device = device_service.get(db, data.device_id)
    _not_usable(device)
    now = utcnow()
    if data.start_at < now - START_GRACE:                                               # BR-6
        raise InvalidInput("start_at can't be in the past", rule="BR-6",
                           details={"fields": [{"field": "start_at", "message": "can't be in the past"}]})
    start_at = max(data.start_at, now)   # "book from now" sent a few seconds late starts now
    if data.end_at <= start_at:
        raise InvalidInput("end_at must be in the future", rule="BR-6",
                           details={"fields": [{"field": "end_at", "message": "must be in the future"}]})

    # BR-5: two slots overlap when new.start < existing.end AND new.end > existing.start
    clash = db.scalar(select(Booking).where(
        Booking.device_id == device.id, Booking.status == "active",
        Booking.start_at < data.end_at, Booking.end_at > start_at).limit(1))
    if clash:
        raise Conflict(f"Device {device.id} is already booked by {clash.user.username} "
                       f"from {clash.start_at:%Y-%m-%d %H:%M} to {clash.end_at:%Y-%m-%d %H:%M} UTC",
                       code="BOOKING_OVERLAP", rule="BR-5", details={"conflicting_booking_id": clash.id})

    booking = Booking(device_id=device.id, user_id=user.id, start_at=start_at, end_at=data.end_at)
    db.add(booking)
    audit.record(db, user, "booking.created", device, [
        audit.change("Booked by", None, user.username),
        audit.change("Booked from", None, start_at),
        audit.change("Booked until", None, data.end_at),
    ])
    db.commit()
    return booking


def cancel_booking(db: Session, booking_id: int, user: User) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise NotFound(f"Booking {booking_id} not found")
    if booking.user_id != user.id and user.role != "admin":
        raise Forbidden("You can cancel only your own bookings", code="NOT_BOOKING_OWNER")
    if booking.status == "cancelled":
        raise Conflict(f"Booking {booking_id} is already cancelled", code="ALREADY_CANCELLED")
    booking.status = "cancelled"
    audit.record(db, user, "booking.cancelled", booking.device, [
        audit.change("Booking", "active", "cancelled"),
        audit.change("Booked by", booking.user.username, None),
        audit.change("Booked from", booking.start_at, None),
        audit.change("Booked until", booking.end_at, None),
    ])
    db.commit()
    return booking


def upcoming_bookings(db: Session, *, device_id: int | None = None, user: User | None = None) -> list[Booking]:
    q = select(Booking).where(Booking.status == "active", Booking.end_at > utcnow())
    if device_id:
        q = q.where(Booking.device_id == device_id)
    if user:
        q = q.where(Booking.user_id == user.id)
    return list(db.scalars(q.order_by(Booking.start_at)))
