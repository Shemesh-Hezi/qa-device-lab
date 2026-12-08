"""FR-3 Check-out and return: the happy paths and their side effects."""
import pytest

from tests.factories import due, make_checkout, make_device

pytestmark = pytest.mark.api


def test_checkout_marks_device_as_checked_out(client, db):
    device = make_device(db)
    r = client.post(f"/devices/{device.id}/checkout", json=due(48))
    assert r.status_code == 200
    loan = r.json()
    assert loan["device_id"] == device.id
    assert loan["user"] == "hezi-qa"
    assert loan["returned_at"] is None

    d = client.get(f"/devices/{device.id}").json()
    assert d["status"] == "checked_out"
    assert d["holder"] == "hezi-qa"
    assert d["due_at"] == loan["due_at"]


def test_due_date_with_timezone_offset_is_stored_as_utc(client, db):
    device = make_device(db)
    r = client.post(f"/devices/{device.id}/checkout", json={"due_at": "2030-06-01T12:00:00+03:00"})
    assert r.json()["due_at"] == "2030-06-01T09:00:00Z"


@pytest.mark.parametrize("body", [{}, {"due_at": "tomorrow"}, {"due_at": None}, {"due_at": "2030-01-01", "x": 1}])
def test_checkout_validation(client, db, body):
    device = make_device(db)
    assert client.post(f"/devices/{device.id}/checkout", json=body).status_code == 422


def test_checkout_unknown_device_is_404(client):
    assert client.post("/devices/99999/checkout", json=due()).status_code == 404


def test_my_devices_lists_what_i_hold(client, db, tester2):
    mine = make_device(db, name="Mine")
    theirs = make_device(db, name="Theirs")
    client.post(f"/devices/{mine.id}/checkout", json=due())
    make_checkout(db, theirs, tester2)
    names = [c["device_name"] for c in client.get("/me/devices").json()]
    assert names == ["Mine"]


def test_return_ok_makes_device_available_again(client, db):
    device = make_device(db)
    client.post(f"/devices/{device.id}/checkout", json=due())
    r = client.post(f"/devices/{device.id}/return", json={"condition": "ok"})
    assert r.status_code == 200
    assert r.json()["returned_at"] is not None
    assert r.json()["return_condition"] == "ok"
    d = client.get(f"/devices/{device.id}").json()
    assert d["status"] == "available" and d["holder"] is None
    assert client.get("/me/devices").json() == []


def test_return_as_broken_needs_a_note(client, db):
    device = make_device(db)
    client.post(f"/devices/{device.id}/checkout", json=due())
    r = client.post(f"/devices/{device.id}/return", json={"condition": "broken"})
    assert r.status_code == 422
    assert client.get(f"/devices/{device.id}").json()["status"] == "checked_out"   # nothing changed


def test_return_as_broken_marks_device_broken(client, db):
    device = make_device(db)
    client.post(f"/devices/{device.id}/checkout", json=due())
    r = client.post(f"/devices/{device.id}/return", json={"condition": "broken", "note": "Won't charge"})
    assert r.status_code == 200
    d = client.get(f"/devices/{device.id}").json()
    assert d["status"] == "broken"
    assert d["notes"] == "Won't charge"


def test_return_device_that_is_not_checked_out(client, db):
    device = make_device(db)
    r = client.post(f"/devices/{device.id}/return", json={"condition": "ok"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "NOT_CHECKED_OUT"


def test_return_twice_fails_the_second_time(client, db):
    device = make_device(db)
    client.post(f"/devices/{device.id}/checkout", json=due())
    assert client.post(f"/devices/{device.id}/return", json={}).status_code == 200
    assert client.post(f"/devices/{device.id}/return", json={}).status_code == 409


def test_device_can_be_checked_out_again_after_return(client, client2, db):
    device = make_device(db)
    client.post(f"/devices/{device.id}/checkout", json=due())
    client.post(f"/devices/{device.id}/return", json={})
    r = client2.post(f"/devices/{device.id}/checkout", json=due())
    assert r.status_code == 200
    assert r.json()["user"] == "dana-qa"


def test_overdue_loan_shows_in_my_devices(client, db, tester):
    device = make_device(db)
    make_checkout(db, device, tester, due_in_hours=-2, started_hours_ago=50)
    loans = client.get("/me/devices").json()
    assert loans[0]["is_overdue"] is True
