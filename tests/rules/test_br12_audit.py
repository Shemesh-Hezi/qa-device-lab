"""FR-5 / BR-12: the audit trail and the Audit Report.

Every change is recorded (event, user, data changed, before, after) in the same transaction;
the admin sees every user's events, a tester only his own; the date range is validated.
"""
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.clock import utcnow
from app.models import AuditEvent
from tests.factories import device_payload, due, iso_in, make_booking, make_device

pytestmark = pytest.mark.rules

UTC_TZ = {"tz": "UTC"}


def _events(client, **params) -> list[dict]:
    r = client.get("/audit/events", params=UTC_TZ | params)
    assert r.status_code == 200, r.text
    return r.json()["events"]


def _changes(event: dict) -> dict:
    return {c["field"]: (c["before"], c["after"]) for c in event["changes"]}


def _add_event(db, user, at: datetime, action="device.updated", item="Old Phone (OLD-1)"):
    db.add(AuditEvent(created_at=at, user_id=user.id, username=user.username, action=action,
                      device_id=None, item=item, changes=[{"field": "Location", "before": "A", "after": "B"}]))
    db.commit()


# ---------- every change is recorded ----------

def test_adding_a_device_is_recorded(admin_client):
    created = admin_client.post("/devices", json=device_payload(name="Audit Phone", location="Shelf Q")).json()
    event = _events(admin_client)[0]
    assert (event["event"], event["user"], event["device_id"]) == ("Device added", "admin", created["id"])
    assert _changes(event)["Name"] == ("", "Audit Phone")
    assert _changes(event)["Location"] == ("", "Shelf Q")


def test_br12_editing_records_only_the_fields_that_changed(client, db):
    device = make_device(db, location="Shelf A", name="Same Name")
    client.patch(f"/devices/{device.id}", json={"location": "Shelf Z", "name": "Same Name"})
    event = _events(client)[0]
    assert event["event"] == "Device edited" and event["user"] == "hezi-qa"
    assert _changes(event) == {"Location": ("Shelf A", "Shelf Z")}


def test_an_edit_that_changes_nothing_records_no_event(client, db):
    device = make_device(db, location="Shelf A")
    client.patch(f"/devices/{device.id}", json={"location": "Shelf A"})
    assert _events(client) == []


def test_deleting_a_device_is_recorded_with_its_last_values(admin_client, db):
    device = make_device(db, name="To Delete", serial_number="DEL-0001")
    admin_client.delete(f"/devices/{device.id}")
    event = _events(admin_client)[0]
    assert event["event"] == "Device deleted" and event["item"] == "To Delete (DEL-0001)"
    assert _changes(event)["Name"] == ("To Delete", "")


def test_checkout_and_return_are_recorded(client, db):
    device = make_device(db)
    client.post(f"/devices/{device.id}/checkout", json=due(24))
    client.post(f"/devices/{device.id}/return", json={"condition": "ok"})
    returned, checked_out = _events(client)
    assert checked_out["event"] == "Checked out"
    assert _changes(checked_out)["Status"] == ("Available", "Checked out")
    assert _changes(checked_out)["Holder"] == ("", "hezi-qa")
    assert returned["event"] == "Returned"
    assert _changes(returned)["Status"] == ("Checked out", "Available")
    assert _changes(returned)["Holder"] == ("hezi-qa", "")


def test_booking_and_cancelling_are_recorded(client, db):
    device = make_device(db)
    slot = {"device_id": device.id, "start_at": iso_in(30), "end_at": iso_in(32)}
    booking = client.post("/bookings", json=slot).json()
    client.delete(f"/bookings/{booking['id']}")
    cancelled, booked = _events(client)
    assert booked["event"] == "Booked" and _changes(booked)["Booked by"] == ("", "hezi-qa")
    assert booked["changes"][1]["after"] and booked["changes"][2]["after"]       # from / until
    assert cancelled["event"] == "Booking cancelled"
    assert _changes(cancelled)["Booking"] == ("Active", "Cancelled")


def test_status_change_records_bookings_cancelled_by_br4(client, admin_client, db, tester):
    device = make_device(db)
    make_booking(db, device, tester, 5, 6)
    client.post(f"/devices/{device.id}/status", json={"status": "broken", "note": "Cracked"})
    event = _events(client)[0]
    assert event["event"] == "Status changed"
    assert _changes(event)["Status"] == ("Available", "Broken")
    assert _changes(event)["Notes"] == ("", "Cracked")
    assert _changes(event)["Bookings cancelled (BR-4)"] == ("", "1")


def test_a_rejected_change_records_nothing(client, db):
    device = make_device(db, status="broken")
    assert client.post("/devices", json=device_payload()).status_code == 403          # BR-10
    assert client.post(f"/devices/{device.id}/checkout", json=due(24)).status_code == 409
    assert _events(client) == []


# ---------- BR-12: who sees what ----------

def test_br12_admin_sees_every_users_events(admin_client, client, client2, db):
    first, second = make_device(db), make_device(db)
    client.patch(f"/devices/{first.id}", json={"location": "By hezi-qa"})
    client2.patch(f"/devices/{second.id}", json={"location": "By dana-qa"})
    admin_client.post("/devices", json=device_payload())
    body = admin_client.get("/audit/events", params=UTC_TZ).json()
    assert body["scope"] == "all"
    assert {e["user"] for e in body["events"]} == {"hezi-qa", "dana-qa", "admin"}


def test_br12_tester_sees_only_his_own_events(admin_client, client, client2, db):
    device = make_device(db)
    client.patch(f"/devices/{device.id}", json={"location": "By hezi-qa"})
    client2.patch(f"/devices/{device.id}", json={"location": "By dana-qa"})
    admin_client.post("/devices", json=device_payload())
    body = client.get("/audit/events", params=UTC_TZ).json()
    assert body["scope"] == "own" and body["count"] == 1
    assert [e["user"] for e in body["events"]] == ["hezi-qa"]


def test_br12_user_a_never_sees_user_b_events(client, client2, db):
    device = make_device(db)
    client2.patch(f"/devices/{device.id}", json={"notes": "dana-qa's private change"})
    assert _events(client) == []                                                     # hezi-qa sees nothing
    assert "dana-qa's private change" not in client.get("/audit/report", params=UTC_TZ).text


def test_report_needs_login(anon_client):
    assert anon_client.get("/audit/events").status_code == 401
    r = anon_client.get("/audit/report", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


# ---------- order and date range ----------

def test_events_are_sorted_newest_first(db, client, tester):
    now = utcnow()
    for minutes in (30, 10, 20):
        _add_event(db, tester, now - timedelta(minutes=minutes), item=f"Phone {minutes}")
    assert [e["item"] for e in _events(client)] == ["Phone 10", "Phone 20", "Phone 30"]


def test_default_range_is_yesterday_to_today(db, client, tester):
    today = utcnow().date()
    start_of_yesterday = datetime.combine(today - timedelta(days=1), datetime.min.time())
    _add_event(db, tester, start_of_yesterday, item="Yesterday 00:00")
    _add_event(db, tester, start_of_yesterday - timedelta(seconds=1), item="Day before")
    _add_event(db, tester, utcnow(), item="Today")
    body = client.get("/audit/events", params=UTC_TZ).json()
    assert (body["date_from"], body["date_to"]) == ((today - timedelta(days=1)).isoformat(), today.isoformat())
    assert [e["item"] for e in body["events"]] == ["Today", "Yesterday 00:00"]


def test_one_day_range_and_time_zone(db, client, tester):
    """An event at 23:30 UTC on day D is on day D+1 in Israel (UTC+2), and only there."""
    day = utcnow().date() - timedelta(days=3)
    _add_event(db, tester, datetime.combine(day, datetime.min.time()) + timedelta(hours=23, minutes=30), item="Late")
    next_day = (day + timedelta(days=1)).isoformat()
    in_israel = client.get("/audit/events", params={"date_from": next_day, "date_to": next_day,
                                                     "tz": "Asia/Jerusalem"}).json()
    in_utc = client.get("/audit/events", params={"date_from": next_day, "date_to": next_day, "tz": "UTC"}).json()
    assert [e["item"] for e in in_israel["events"]] == ["Late"] and in_utc["events"] == []


@pytest.mark.parametrize("params, code, field", [
    ({"date_from": "2026-12-20", "date_to": "2026-12-19"}, "INVALID_DATE_RANGE", "date_to"),   # To < From
    ({"date_from": "not-a-date"}, "VALIDATION_ERROR", "date_from"),
    ({"date_to": "2026-02-30"}, "VALIDATION_ERROR", "date_to"),
    ({"tz": "Mars/Olympus"}, "VALIDATION_ERROR", "tz"),
])
def test_br12_wrong_dates_are_rejected(client, params, code, field):
    r = client.get("/audit/events", params={"tz": "UTC"} | params)
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == code and err["details"]["fields"][0]["field"] == field


def test_br12_future_dates_and_too_long_ranges_are_rejected(client):
    today = utcnow().date()
    future = client.get("/audit/events", params=UTC_TZ | {"date_to": (today + timedelta(days=1)).isoformat()})
    too_long = client.get("/audit/events", params=UTC_TZ | {"date_from": (today - timedelta(days=366)).isoformat()})
    assert future.status_code == too_long.status_code == 422
    assert "future" in future.json()["error"]["message"] and "366" in too_long.json()["error"]["message"]


# ---------- the HTML report ----------

def test_html_report_shows_the_change_and_the_scope(client, db):
    device = make_device(db, location="Shelf A")
    client.patch(f"/devices/{device.id}", json={"location": "Shelf Z"})
    html = client.get("/audit/report", params=UTC_TZ).text
    assert "Audit Report" in html and "Only your own events" in html
    assert "Device edited" in html and "Shelf A" in html and "Shelf Z" in html


def test_html_report_for_admin_says_all_users(admin_client):
    assert "All users" in admin_client.get("/audit/report", params=UTC_TZ).text


def test_html_report_with_wrong_range_shows_the_message(client):
    r = client.get("/audit/report", params={"date_from": "2026-12-20", "date_to": "2026-12-19", "tz": "UTC"})
    assert r.status_code == 422 and "can&#x27;t be earlier than" in r.text


def test_html_report_escapes_what_users_typed(client, db):
    device = make_device(db)
    client.patch(f"/devices/{device.id}", json={"notes": "<script>alert(1)</script>"})
    html = client.get("/audit/report", params=UTC_TZ).text
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_utc_timestamps_are_shown_in_the_chosen_time_zone(db, client, tester):
    at = datetime.now(UTC).replace(tzinfo=None, microsecond=0) - timedelta(hours=1)
    _add_event(db, tester, at, item="Zone check")
    event = client.get("/audit/events", params={"tz": "Asia/Tokyo"}).json()["events"][0]
    tokyo = at.replace(tzinfo=UTC).astimezone(ZoneInfo("Asia/Tokyo"))
    assert event["at"] == tokyo.strftime("%Y-%m-%d %H:%M:%S")
