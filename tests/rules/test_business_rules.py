"""Business rules from the PRD, one section per rule ID (BR-1 .. BR-8, FR-4 booked slot).
Each test name starts with its rule ID so the traceability matrix can point to it."""
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.clock import utcnow
from app.models import Booking, Checkout
from tests.factories import due, iso_in, make_booking, make_checkout, make_device

pytestmark = pytest.mark.rules


def _err(r):
    return r.json()["error"]


# ---------- BR-1: only an Available device can be checked out ----------

def test_br01_checked_out_device_cannot_be_checked_out_again(client, client2, db):
    device = make_device(db)
    assert client2.post(f"/devices/{device.id}/checkout", json=due()).status_code == 200
    r = client.post(f"/devices/{device.id}/checkout", json=due())
    assert r.status_code == 409
    assert _err(r)["code"] == "DEVICE_NOT_AVAILABLE" and _err(r)["rule"] == "BR-1"
    assert "dana-qa" in _err(r)["message"]


def test_br01_same_user_cannot_check_out_twice(client, db):
    device = make_device(db)
    client.post(f"/devices/{device.id}/checkout", json=due())
    assert client.post(f"/devices/{device.id}/checkout", json=due()).status_code == 409


def test_br01_database_allows_only_one_open_checkout_per_device(db, tester, tester2):
    """Safety net under the service rule: a unique partial index on open checkouts."""
    device = make_device(db)
    make_checkout(db, device, tester)
    db.add(Checkout(device_id=device.id, user_id=tester2.id, checked_out_at=utcnow(),
                    due_at=utcnow() + timedelta(days=1)))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# ---------- BR-2: max 3 devices per tester ----------

def test_br02_fourth_checkout_is_rejected(client, db):
    devices = [make_device(db) for _ in range(4)]
    for d in devices[:3]:
        assert client.post(f"/devices/{d.id}/checkout", json=due()).status_code == 200
    r = client.post(f"/devices/{devices[3].id}/checkout", json=due())
    assert r.status_code == 409
    assert _err(r)["code"] == "HOLD_LIMIT_REACHED" and _err(r)["rule"] == "BR-2"
    assert _err(r)["details"] == {"held": 3, "limit": 3}
    assert client.get(f"/devices/{devices[3].id}").json()["status"] == "available"   # nothing changed


def test_br02_returning_one_frees_a_slot(client, db):
    devices = [make_device(db) for _ in range(4)]
    for d in devices[:3]:
        client.post(f"/devices/{d.id}/checkout", json=due())
    client.post(f"/devices/{devices[0].id}/return", json={})
    assert client.post(f"/devices/{devices[3].id}/checkout", json=due()).status_code == 200


def test_br02_limit_is_per_user(client, client2, db, tester2):
    for _ in range(3):
        make_checkout(db, make_device(db), tester2)          # dana is full
    device = make_device(db)
    assert client.post(f"/devices/{device.id}/checkout", json=due()).status_code == 200   # hezi is not


# ---------- BR-3: only the holder (or admin) can return ----------

def test_br03_non_holder_cannot_return(client, db, tester2):
    device = make_device(db)
    make_checkout(db, device, tester2)
    r = client.post(f"/devices/{device.id}/return", json={"condition": "ok"})
    assert r.status_code == 403
    assert _err(r)["code"] == "NOT_HOLDER" and _err(r)["rule"] == "BR-3"
    assert client.get(f"/devices/{device.id}").json()["holder"] == "dana-qa"


def test_br03_admin_can_return_for_someone_else(admin_client, db, tester2):
    device = make_device(db)
    make_checkout(db, device, tester2)
    assert admin_client.post(f"/devices/{device.id}/return", json={}).status_code == 200


# ---------- BR-4: broken / retired devices can't be checked out or booked ----------

@pytest.mark.parametrize("status", ["broken", "retired"])
def test_br04_unusable_device_cannot_be_checked_out(client, db, status):
    device = make_device(db, status=status)
    r = client.post(f"/devices/{device.id}/checkout", json=due())
    assert r.status_code == 409
    assert _err(r)["rule"] == "BR-4" and _err(r)["details"]["status"] == status


@pytest.mark.parametrize("status", ["broken", "retired"])
def test_br04_unusable_device_cannot_be_booked(client, db, status):
    device = make_device(db, status=status)
    r = client.post("/bookings", json={"device_id": device.id, "start_at": iso_in(24), "end_at": iso_in(26)})
    assert r.status_code == 409
    assert _err(r)["rule"] == "BR-4"


# ---------- BR-5: bookings on the same device can't overlap ----------

@pytest.fixture
def booked_slot(db, tester2):
    """Dana holds 10:00-12:00 tomorrow (on whole hours, so edges are exact)."""
    device = make_device(db)
    base = utcnow().replace(minute=0, second=0) + timedelta(days=1)
    db.add(Booking(device_id=device.id, user_id=tester2.id,
                   start_at=base.replace(hour=10), end_at=base.replace(hour=12)))
    db.commit()
    return device, base


def _slot(base, h1, m1, h2, m2):
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return (base.replace(hour=h1, minute=m1).strftime(fmt), base.replace(hour=h2, minute=m2).strftime(fmt))


@pytest.mark.parametrize("case, slot", [
    ("same slot", (10, 0, 12, 0)),
    ("inside", (10, 30, 11, 30)),
    ("overlaps start", (9, 0, 10, 30)),
    ("overlaps end", (11, 30, 13, 0)),
    ("wraps around", (9, 0, 13, 0)),
    ("one minute overlap", (11, 59, 13, 0)),
])
def test_br05_overlapping_booking_is_rejected(client, booked_slot, case, slot):
    device, base = booked_slot
    start, end = _slot(base, *slot)
    r = client.post("/bookings", json={"device_id": device.id, "start_at": start, "end_at": end})
    assert r.status_code == 409, case
    assert _err(r)["code"] == "BOOKING_OVERLAP" and _err(r)["rule"] == "BR-5"


@pytest.mark.parametrize("case, slot", [
    ("ends exactly when existing starts", (8, 0, 10, 0)),
    ("starts exactly when existing ends", (12, 0, 14, 0)),
    ("well after", (15, 0, 16, 0)),
])
def test_br05_touching_or_separate_slots_are_allowed(client, booked_slot, case, slot):
    device, base = booked_slot
    start, end = _slot(base, *slot)
    r = client.post("/bookings", json={"device_id": device.id, "start_at": start, "end_at": end})
    assert r.status_code == 201, case


def test_br05_overlap_on_another_device_is_fine(client, booked_slot, db):
    _, base = booked_slot
    other = make_device(db)
    start, end = _slot(base, 10, 0, 12, 0)
    assert client.post("/bookings", json={"device_id": other.id, "start_at": start, "end_at": end}).status_code == 201


# ---------- BR-6: valid time ranges ----------

@pytest.mark.parametrize("start_h, end_h", [(26, 24), (24, 24)])
def test_br06_booking_end_must_be_after_start(client, db, start_h, end_h):
    device = make_device(db)
    r = client.post("/bookings", json={"device_id": device.id, "start_at": iso_in(start_h), "end_at": iso_in(end_h)})
    assert r.status_code == 422


def test_br06_booking_cannot_start_in_the_past(client, db):
    device = make_device(db)
    r = client.post("/bookings", json={"device_id": device.id, "start_at": iso_in(-1), "end_at": iso_in(2)})
    assert r.status_code == 422
    assert _err(r)["rule"] == "BR-6"


def test_br06_checkout_due_date_must_be_in_the_future(client, db):
    device = make_device(db)
    r = client.post(f"/devices/{device.id}/checkout", json=due(-1))
    assert r.status_code == 422
    assert _err(r)["rule"] == "BR-6"
    assert client.get(f"/devices/{device.id}").json()["status"] == "available"


# ---------- BR-7: overdue flag ----------

def test_br07_loan_past_due_is_flagged_overdue(client, db, tester2):
    late = make_device(db, name="Late")
    on_time = make_device(db, name="On time")
    make_checkout(db, late, tester2, due_in_hours=-1, started_hours_ago=30)
    make_checkout(db, on_time, tester2, due_in_hours=5)
    flags = {d["name"]: d["is_overdue"] for d in client.get("/devices").json()["items"]}
    assert flags == {"Late": True, "On time": False}


def test_br07_returned_device_is_never_overdue(client, db, tester):
    device = make_device(db)
    make_checkout(db, device, tester, due_in_hours=-1, started_hours_ago=30)
    client.post(f"/devices/{device.id}/return", json={})
    assert client.get(f"/devices/{device.id}").json()["is_overdue"] is False


# ---------- BR-8: unique serial numbers ----------

def test_br08_duplicate_serial_on_create(admin_client, db):
    make_device(db, serial_number="DUP-0001")
    r = admin_client.post("/devices", json={"name": "x", "model": "x", "platform": "iOS", "os_version": "18",
                                      "serial_number": "dup-0001"})              # case doesn't matter
    assert r.status_code == 409
    assert _err(r)["code"] == "DUPLICATE_SERIAL" and _err(r)["rule"] == "BR-8"


def test_br08_duplicate_serial_on_edit(client, db):
    make_device(db, serial_number="SER-0001")
    other = make_device(db, serial_number="SER-0002")
    r = client.patch(f"/devices/{other.id}", json={"serial_number": "SER-0001"})
    assert r.status_code == 409


def test_br08_saving_own_serial_again_is_fine(client, db):
    device = make_device(db, serial_number="SER-0003")
    assert client.patch(f"/devices/{device.id}", json={"serial_number": "SER-0003"}).status_code == 200


# ---------- FR-4: a booked slot belongs to its owner ----------

def test_fr04_cannot_check_out_during_someone_elses_booking(client, db, tester2):
    device = make_device(db)
    make_booking(db, device, tester2, -1, 3)        # dana's slot is running now
    r = client.post(f"/devices/{device.id}/checkout", json=due(2))
    assert r.status_code == 409
    assert _err(r)["code"] == "DEVICE_BOOKED"


def test_fr04_booking_owner_can_check_out_during_own_slot(client, db, tester):
    device = make_device(db)
    make_booking(db, device, tester, -1, 3)
    assert client.post(f"/devices/{device.id}/checkout", json=due(2)).status_code == 200
