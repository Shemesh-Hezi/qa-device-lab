"""FR-4 Bookings: create, list, cancel."""
import pytest

from tests.factories import iso_in, make_booking, make_device

pytestmark = pytest.mark.api


def _book(client, device_id, start_h=24, end_h=28):
    return client.post("/bookings", json={"device_id": device_id, "start_at": iso_in(start_h), "end_at": iso_in(end_h)})


def test_create_booking(client, db):
    device = make_device(db)
    r = _book(client, device.id)
    assert r.status_code == 201
    b = r.json()
    assert b["device_id"] == device.id and b["user"] == "hezi-qa" and b["status"] == "active"
    assert b["start_at"].endswith("Z") and b["end_at"].endswith("Z")


def test_device_can_be_booked_while_checked_out(client, client2, db):
    device = make_device(db)
    client2.post(f"/devices/{device.id}/checkout", json={"due_at": iso_in(2)})
    assert _book(client, device.id, 24, 28).status_code == 201


def test_bookings_listed_for_device_in_time_order(client, client2, db):
    device = make_device(db)
    _book(client2, device.id, 48, 50)
    _book(client, device.id, 24, 26)
    rows = client.get(f"/devices/{device.id}/bookings").json()
    assert [b["user"] for b in rows] == ["hezi-qa", "dana-qa"]


def test_my_bookings_shows_only_mine_and_only_upcoming(client, db, tester, tester2):
    device = make_device(db)
    make_booking(db, device, tester, 24, 26)
    make_booking(db, device, tester2, 30, 32)
    make_booking(db, device, tester, -10, -8)                      # already over
    make_booking(db, device, tester, 40, 42, status="cancelled")
    rows = client.get("/bookings/me").json()
    assert len(rows) == 1 and rows[0]["user"] == "hezi-qa"


def test_cancel_own_booking(client, db):
    device = make_device(db)
    booking_id = _book(client, device.id).json()["id"]
    assert client.delete(f"/bookings/{booking_id}").status_code == 204
    assert client.get("/bookings/me").json() == []


def test_cancelled_slot_can_be_booked_again(client, client2, db):
    device = make_device(db)
    booking_id = _book(client, device.id, 24, 28).json()["id"]
    client.delete(f"/bookings/{booking_id}")
    assert _book(client2, device.id, 24, 28).status_code == 201


def test_cannot_cancel_someone_elses_booking(client, db, tester2):
    device = make_device(db)
    booking = make_booking(db, device, tester2, 24, 26)
    r = client.delete(f"/bookings/{booking.id}")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "NOT_BOOKING_OWNER"


def test_admin_can_cancel_any_booking(admin_client, db, tester2):
    device = make_device(db)
    booking = make_booking(db, device, tester2, 24, 26)
    assert admin_client.delete(f"/bookings/{booking.id}").status_code == 204


def test_cancel_twice(client, db):
    device = make_device(db)
    booking_id = _book(client, device.id).json()["id"]
    client.delete(f"/bookings/{booking_id}")
    r = client.delete(f"/bookings/{booking_id}")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "ALREADY_CANCELLED"


def test_cancel_unknown_booking_is_404(client):
    assert client.delete("/bookings/99999").status_code == 404


def test_book_unknown_device_is_404(client):
    assert _book(client, 99999).status_code == 404


def test_bookings_of_unknown_device_is_404(client):
    assert client.get("/devices/99999/bookings").status_code == 404


@pytest.mark.parametrize("body", [
    {},
    {"device_id": 1, "start_at": "2030-01-01T10:00:00Z"},
    {"device_id": 0, "start_at": "2030-01-01T10:00:00Z", "end_at": "2030-01-01T12:00:00Z"},
    {"device_id": "abc", "start_at": "2030-01-01T10:00:00Z", "end_at": "2030-01-01T12:00:00Z"},
    {"device_id": 1, "start_at": "not a date", "end_at": "2030-01-01T12:00:00Z"},
])
def test_booking_validation(client, body):
    assert client.post("/bookings", json=body).status_code == 422
