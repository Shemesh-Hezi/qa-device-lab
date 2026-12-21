"""FR-1 Device catalog: create, edit, list, status changes."""
from sqlalchemy import Float, cast, exists, func, or_, select
from sqlalchemy import update as sql_update
from sqlalchemy.orm import Session

from app.clock import utcnow
from app.errors import Conflict, NotFound
from app.models import Booking, Checkout, Device, DeviceStatus, User
from app.schemas.devices import DeviceCreate, DeviceOut, DeviceUpdate, StatusChange
from app.security import ensure_admin
from app.services import audit_report as audit

# Allowed manual status changes (check-out / return are separate flows)
_TRANSITIONS = {
    DeviceStatus.AVAILABLE: {DeviceStatus.BROKEN, DeviceStatus.RETIRED},
    DeviceStatus.BROKEN: {DeviceStatus.AVAILABLE, DeviceStatus.RETIRED},
    DeviceStatus.CHECKED_OUT: set(),      # must be returned first
    DeviceStatus.RETIRED: set(),          # final
}

def _holder_name():
    """Who has the device now, or whose booking is running now (for sorting the Holder column)."""
    now = utcnow()
    holder = (select(User.username).join(Checkout, Checkout.user_id == User.id)
              .where(Checkout.device_id == Device.id, Checkout.returned_at.is_(None))
              .limit(1).scalar_subquery())
    booked = (select(User.username).join(Booking, Booking.user_id == User.id)
              .where(Booking.device_id == Device.id, Booking.status == "active",
                     Booking.start_at <= now, Booking.end_at > now)
              .limit(1).scalar_subquery())
    return func.lower(func.coalesce(holder, booked))


# Sort keys accepted by the list (UI column headers and ?sort= in the API). "-key" = descending.
SORT_COLUMNS = {
    "name": lambda: [func.lower(Device.name)],
    "os": lambda: [Device.platform, cast(Device.os_version, Float), Device.os_version],
    "serial": lambda: [Device.serial_number],
    "location": lambda: [func.lower(Device.location)],
    "status": lambda: [Device.status],
    "holder": lambda: [_holder_name()],
    "created_at": lambda: [Device.created_at],
    "os_version": lambda: [cast(Device.os_version, Float), Device.os_version],
}
SORT_KEYS = [k for c in SORT_COLUMNS for k in (c, f"-{c}")]


def _order_by(sort: str) -> list:
    desc = sort.startswith("-")
    cols = SORT_COLUMNS[sort.lstrip("-")]()
    # empty values (no location, nobody holding it) always go last, in both directions
    return [(c.desc() if desc else c.asc()).nulls_last() for c in cols]



def get(db: Session, device_id: int) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise NotFound(f"Device {device_id} not found")
    return device


def open_checkout(db: Session, device_id: int) -> Checkout | None:
    return db.scalar(select(Checkout).where(Checkout.device_id == device_id,
                                            Checkout.returned_at.is_(None)))


def active_booking(db: Session, device_id: int) -> Booking | None:
    """The booking whose time slot is running right now, if any."""
    now = utcnow()
    return db.scalar(select(Booking).where(
        Booking.device_id == device_id, Booking.status == "active",
        Booking.start_at <= now, Booking.end_at > now))


def next_booking(db: Session, device_id: int) -> Booking | None:
    """The next active booking that hasn't started yet."""
    return db.scalar(select(Booking).where(
        Booking.device_id == device_id, Booking.status == "active", Booking.start_at > utcnow())
        .order_by(Booking.start_at).limit(1))


def _booked_now():
    """SQL condition: the device has a booking running right now."""
    now = utcnow()
    return exists().where(Booking.device_id == Device.id, Booking.status == "active",
                          Booking.start_at <= now, Booking.end_at > now)


def to_out(db: Session, device: Device) -> DeviceOut:
    """Build the API view of a device.

    "booked" is a computed status: the DB says available, but a booking slot is
    running now. It starts and ends on its own with the clock, so no background
    job is needed to flip it.
    """
    out = DeviceOut.model_validate(device, from_attributes=True)
    loan = open_checkout(db, device.id)
    if loan:
        out.holder, out.due_at, out.is_overdue = loan.user.username, loan.due_at, loan.is_overdue(utcnow())
    elif device.status == DeviceStatus.AVAILABLE and (booking := active_booking(db, device.id)):
        out.status = "booked"
        out.booked_by, out.booked_until, out.booking_id = booking.user.username, booking.end_at, booking.id
    if device.status not in (DeviceStatus.BROKEN, DeviceStatus.RETIRED) and (upcoming := next_booking(db, device.id)):
        out.next_booking_by, out.next_booking_at = upcoming.user.username, upcoming.start_at
    return out


def _check_serial_free(db: Session, serial: str, exclude_id: int | None = None) -> None:   # BR-8
    q = select(Device.id).where(Device.serial_number == serial)
    if exclude_id:
        q = q.where(Device.id != exclude_id)
    if db.scalar(q):
        raise Conflict(f"Serial number {serial} already exists", code="DUPLICATE_SERIAL", rule="BR-8")


def create(db: Session, data: DeviceCreate, actor: User) -> Device:
    _check_serial_free(db, data.serial_number)
    device = Device(**data.model_dump())
    db.add(device)
    db.flush()                                                     # gives the device its id
    audit.record(db, actor, "device.created", device, audit.diff({}, audit.snapshot(device)))
    db.commit()
    return device


def update(db: Session, device_id: int, data: DeviceUpdate, actor: User) -> Device:
    device = get(db, device_id)
    if device.status == DeviceStatus.RETIRED:
        raise Conflict("Retired devices can't be edited", code="DEVICE_RETIRED")
    changes = data.model_dump(exclude_unset=True)
    if "serial_number" in changes:
        _check_serial_free(db, changes["serial_number"], exclude_id=device.id)
    before = audit.snapshot(device)
    for field, value in changes.items():
        setattr(device, field, value)
    audit.record(db, actor, "device.updated", device, audit.diff(before, audit.snapshot(device)))
    db.commit()
    return device


def delete(db: Session, device_id: int, actor: User) -> int:
    """BR-9: only a device that was never checked out or booked can be deleted.
    A device with history must be retired instead, so the history is kept."""
    device = get(db, device_id)
    loans = db.scalar(select(func.count()).select_from(Checkout).where(Checkout.device_id == device.id))
    bookings = db.scalar(select(func.count()).select_from(Booking).where(Booking.device_id == device.id))
    if loans or bookings:
        raise Conflict(f"Device {device.id} has history ({loans} check-outs, {bookings} bookings); "
                       f"retire it instead of deleting", code="DEVICE_HAS_HISTORY", rule="BR-9",
                       details={"checkouts": loans, "bookings": bookings})
    audit.record(db, actor, "device.deleted", device,
                 [audit.change(audit.FIELDS[f], v, None) for f, v in audit.snapshot(device).items() if v])
    db.delete(device)
    db.commit()
    return device_id


def change_status(db: Session, device_id: int, data: StatusChange, actor: User) -> Device:
    """Mark broken / fixed (any user) or retire (admin only, BR-10)."""
    device = get(db, device_id)
    if data.status == DeviceStatus.RETIRED:
        ensure_admin(actor, "retire a device")
    current, target = DeviceStatus(device.status), DeviceStatus(data.status)
    if target not in _TRANSITIONS[current]:
        hint = " Return it first." if current == DeviceStatus.CHECKED_OUT else ""
        raise Conflict(f"Can't change status from {current} to {target}.{hint}",
                       code="INVALID_STATUS_TRANSITION",
                       details={"from": current, "to": target})
    before = audit.snapshot(device)
    device.status = target
    cancelled = 0
    if target in (DeviceStatus.BROKEN, DeviceStatus.RETIRED):
        # BR-4: an unusable device can't keep bookings; free the running and future slots
        cancelled = db.execute(sql_update(Booking)
                               .where(Booking.device_id == device.id, Booking.status == "active",
                                      Booking.end_at > utcnow())
                               .values(status="cancelled")).rowcount
    if data.note:
        device.notes = data.note
    changes = audit.diff(before, audit.snapshot(device))
    if cancelled:
        changes.append(audit.change("Bookings cancelled (BR-4)", None, cancelled))
    audit.record(db, actor, "device.status_changed", device, changes)
    db.commit()
    return device


def search(db: Session, *, status: str | None = None, platform: str | None = None,
           q: str | None = None, include_retired: bool = False,
           page: int = 1, page_size: int = 20, sort: str = "name") -> tuple[list[Device], int]:
    query = select(Device)
    if status == "booked":
        query = query.where(Device.status == DeviceStatus.AVAILABLE, _booked_now())
    elif status == DeviceStatus.AVAILABLE:
        query = query.where(Device.status == DeviceStatus.AVAILABLE, ~_booked_now())
    elif status:
        query = query.where(Device.status == status)
    elif not include_retired:
        query = query.where(Device.status != DeviceStatus.RETIRED)
    if platform:
        query = query.where(Device.platform == platform)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(Device.name.ilike(like), Device.model.ilike(like),
                                Device.serial_number.ilike(like), Device.os_version.ilike(like)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(*_order_by(sort), Device.id)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    return list(rows), total


def counts(db: Session) -> dict[str, int]:
    """Numbers for the summary cards on the devices page."""
    by_status = dict(db.execute(select(Device.status, func.count()).group_by(Device.status)).all())
    overdue = db.scalar(select(func.count()).select_from(Checkout).where(
        Checkout.returned_at.is_(None), Checkout.due_at < utcnow()))
    booked = db.scalar(select(func.count()).select_from(Device).where(
        Device.status == DeviceStatus.AVAILABLE, _booked_now()))
    result = {s.value: by_status.get(s.value, 0) for s in DeviceStatus}
    result["available"] -= booked
    return result | {"booked": booked, "overdue": overdue}
