"""FR-4: "booked" status. A device whose booking slot is running now shows status "booked".

It is computed from the bookings (the DB still stores "available"), so it starts
and ends with the clock and needs no background job.
"""
from datetime import datetime, timedelta

import pytest
from freezegun import freeze_time

from app.clock import utcnow
from app.models import Booking
from tests.factories import due, iso_in, make_booking, make_checkout, make_device

pytestmark = pytest.mark.rules


def _status(client, device_id):
    return client.get(f"/devices/{device_id}").json()


# ---------- when is a device "booked"? ----------

def test_fr04_device_is_booked_while_a_slot_is_running(client, db, tester2):
    device = make_device(db)
    booking = make_booking(db, device, tester2, -1, 3)
    d = _status(client, device.id)
    assert d["status"] == "booked"
    assert d["booked_by"] == "dana-qa"
    assert d["booking_id"] == booking.id
    assert d["booked_until"].endswith("Z")
    assert d["holder"] is None


def test_fr04_future_booking_does_not_make_device_booked_yet(client, db, tester2):
    device = make_device(db)
    make_booking(db, device, tester2, 2, 4)
    d = _status(client, device.id)
    assert d["status"] == "available" and d["booked_by"] is None


def test_fr04_cancelled_booking_does_not_count(client, db, tester2):
    device = make_device(db)
    make_booking(db, device, tester2, -1, 3, status="cancelled")
    assert _status(client, device.id)["status"] == "available"


def test_fr04_booked_starts_and_ends_with_the_clock(client, db, tester2):
    device = make_device(db)
    start = utcnow().replace(second=0) + timedelta(hours=1)    # stays inside the 12h login session
    db.add(Booking(device_id=device.id, user_id=tester2.id, start_at=start, end_at=start + timedelta(hours=2)))
    db.commit()
    with freeze_time(start - timedelta(minutes=1)):
        assert _status(client, device.id)["status"] == "available"
    with freeze_time(start):                                   # slot start is inclusive
        assert _status(client, device.id)["status"] == "booked"
    with freeze_time(start + timedelta(hours=2)):              # slot end is exclusive
        assert _status(client, device.id)["status"] == "available"


def test_fr04_cancelling_the_running_booking_frees_the_device(client, db, tester):
    device = make_device(db)
    booking = make_booking(db, device, tester, -1, 3)
    assert _status(client, device.id)["status"] == "booked"
    client.delete(f"/bookings/{booking.id}")
    assert _status(client, device.id)["status"] == "available"


def test_fr04_checked_out_wins_over_booked(client, db, tester, tester2):
    """Someone already holding the device when a booking starts: it's still checked out."""
    device = make_device(db)
    make_checkout(db, device, tester)
    make_booking(db, device, tester2, -1, 3)
    d = _status(client, device.id)
    assert d["status"] == "checked_out" and d["holder"] == "hezi-qa"


# ---------- check-out while booked ----------

def test_fr04_other_user_cannot_check_out_a_booked_device(client, db, tester2):
    device = make_device(db)
    make_booking(db, device, tester2, -1, 3)
    r = client.post(f"/devices/{device.id}/checkout", json=due(2))
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "DEVICE_BOOKED"
    assert _status(client, device.id)["status"] == "booked"


def test_fr04_booking_owner_checks_out_and_status_becomes_checked_out(client, db, tester):
    device = make_device(db)
    make_booking(db, device, tester, -1, 3)
    assert client.post(f"/devices/{device.id}/checkout", json=due(2)).status_code == 200
    d = _status(client, device.id)
    assert d["status"] == "checked_out" and d["holder"] == "hezi-qa"


# ---------- list, filter and counts ----------

def test_fr04_filter_booked_and_available_do_not_overlap(client, db, tester2):
    free = make_device(db, name="Free")
    booked = make_device(db, name="Booked")
    make_booking(db, booked, tester2, -1, 3)
    names = lambda status: [d["name"] for d in client.get(f"/devices?status={status}").json()["items"]]  # noqa: E731
    assert names("booked") == ["Booked"]
    assert names("available") == ["Free"]
    assert {d["name"] for d in client.get("/devices").json()["items"]} == {"Free", "Booked"}
    assert free.id != booked.id


def test_fr04_counts_split_available_and_booked(db, tester2):
    from app.services import devices as device_service
    make_device(db)
    booked = make_device(db)
    make_booking(db, booked, tester2, -1, 3)
    counts = device_service.counts(db)
    assert counts["available"] == 1 and counts["booked"] == 1


def test_fr04_status_cannot_be_set_to_booked_by_hand(client, db):
    device = make_device(db)
    assert client.post(f"/devices/{device.id}/status", json={"status": "booked"}).status_code == 422


# ---------- BR-4: broken / retired devices lose their bookings ----------

@pytest.mark.parametrize("target", ["broken", "retired"])
def test_br04_marking_unusable_cancels_running_and_future_bookings(admin_client, db, tester2, target):
    device = make_device(db)
    running = make_booking(db, device, tester2, -1, 3)
    future = make_booking(db, device, tester2, 24, 26)
    past = make_booking(db, device, tester2, -30, -28)
    assert admin_client.post(f"/devices/{device.id}/status", json={"status": target}).status_code == 200
    db.expire_all()
    assert db.get(Booking, running.id).status == "cancelled"
    assert db.get(Booking, future.id).status == "cancelled"
    assert db.get(Booking, past.id).status == "active"         # history is left alone
    assert admin_client.get(f"/devices/{device.id}/bookings").json() == []


# ---------- book from now (BR-6 grace) ----------

def test_br06_booking_that_starts_moments_ago_is_accepted_and_starts_now(client, db):
    device = make_device(db)
    r = client.post("/bookings", json={"device_id": device.id, "start_at": iso_in(-2 / 60), "end_at": iso_in(4)})
    assert r.status_code == 201
    started = datetime.strptime(r.json()["start_at"], "%Y-%m-%dT%H:%M:%SZ")
    assert abs((started - utcnow()).total_seconds()) < 5        # moved to "now"
    assert _status(client, device.id)["status"] == "booked"     # and it's booked right away


def test_br06_booking_more_than_5_minutes_in_the_past_is_rejected(client, db):
    device = make_device(db)
    r = client.post("/bookings", json={"device_id": device.id, "start_at": iso_in(-6 / 60), "end_at": iso_in(4)})
    assert r.status_code == 422
    assert r.json()["error"]["rule"] == "BR-6"


def test_br06_booking_that_already_ended_is_rejected(client, db):
    device = make_device(db)
    r = client.post("/bookings", json={"device_id": device.id, "start_at": iso_in(-4 / 60), "end_at": iso_in(-1 / 60)})
    assert r.status_code == 422
    assert r.json()["error"]["details"]["fields"][0]["field"] == "end_at"


# ---------- next booking ----------

def test_fr04_available_device_shows_its_next_booking(client, db, tester, tester2):
    device = make_device(db)
    later = make_booking(db, device, tester, 30, 32)
    sooner = make_booking(db, device, tester2, 5, 7)
    d = _status(client, device.id)
    assert d["status"] == "available"
    assert d["next_booking_by"] == "dana-qa"
    assert d["next_booking_at"] == sooner.start_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert later.id != sooner.id


def test_fr04_running_booking_is_not_the_next_booking(client, db, tester, tester2):
    device = make_device(db)
    make_booking(db, device, tester2, -1, 3)                    # running now -> "booked"
    make_booking(db, device, tester, 5, 7)                      # next one
    d = _status(client, device.id)
    assert d["status"] == "booked" and d["booked_by"] == "dana-qa"
    assert d["next_booking_by"] == "hezi-qa"


def test_fr04_no_next_booking_when_none_are_coming(client, db, tester):
    device = make_device(db)
    make_booking(db, device, tester, 5, 7, status="cancelled")
    make_booking(db, device, tester, -10, -8)                   # already over
    d = _status(client, device.id)
    assert d["next_booking_by"] is None and d["next_booking_at"] is None


def test_fr04_next_booking_shows_in_the_list(client, db, tester2):
    device = make_device(db)
    make_booking(db, device, tester2, 5, 7)
    item = client.get("/devices").json()["items"][0]
    assert item["next_booking_by"] == "dana-qa"
