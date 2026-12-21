"""BE tests: audit trail and Audit Report (FR-5, BR-12), over real HTTP.

The tester (--user, default hezi-qa) books and edits a device; the audit API must show those events with
the right before / after values. The admin sees every user's events, the tester only his own.
"""
from datetime import UTC, datetime, timedelta

import pytest

TODAY = {"tz": "UTC"}          # default range: yesterday -> today


def _iso(hours: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _audit(client) -> dict:
    r = client.get("/audit/events", params=TODAY)
    assert r.status_code == 200, r.text
    return r.json()


def _latest(client, device_id: int, event: str) -> dict:
    found = [e for e in _audit(client)["events"] if e["device_id"] == device_id and e["event"] == event]
    assert found, f"no '{event}' event for device {device_id}"
    return found[0]


def _changes(event: dict) -> dict:
    return {c["field"]: (c["before"], c["after"]) for c in event["changes"]}


@pytest.fixture
def scratch_device(admin_api, new_device_payload, cleanup) -> dict:
    r = admin_api.post("/devices", json=new_device_payload)
    assert r.status_code == 201, r.text
    cleanup.append(r.json()["id"])
    return r.json()


# ------------------------------------------------------------------------------
# BE TEST 25: Tester books a device -> audit event
# Request:  POST /bookings as the tester, then GET /audit/events as the tester
# Expected: newest event for that device is "Booked" by the tester, with booked by / from / until
# ------------------------------------------------------------------------------
def test_tester_booking_is_written_to_the_audit(api, be, record, scratch_device):
    """Tester books a device: the booking appears as an audit event"""
    record.expect(f"Audit event 'Booked' for {scratch_device['name']}, user {be['user']}")
    record.expect(f"Booked by: (empty) -> {be['user']}; Booked from / until filled in")

    r = api.post("/bookings", json={"device_id": scratch_device["id"], "start_at": _iso(48), "end_at": _iso(50)})
    assert r.status_code == 201, r.text
    try:
        event = _latest(api, scratch_device["id"], "Booked")
        changes = _changes(event)
        assert event["user"] == be["user"]
        assert changes["Booked by"] == ("", be["user"])
        assert changes["Booked from"][1] and changes["Booked until"][1]
        record.actual(f"'{event['event']}' by {event['user']} at {event['at']}: booked "
                      f"{changes['Booked from'][1]} -> {changes['Booked until'][1]}")
    finally:
        api.delete(f"/bookings/{r.json()['id']}")


# ------------------------------------------------------------------------------
# BE TEST 26: Tester edits a device -> audit event with before / after
# Request:  PATCH /devices/{id} {"location"} as the tester, then GET /audit/events
# Expected: "Device edited" by the tester; Location before = old value, after = new value; nothing else
# ------------------------------------------------------------------------------
def test_tester_edit_is_written_to_the_audit(api, be, record, scratch_device):
    """Tester edits a device: the audit shows the field with its before and after values"""
    old, new = scratch_device["location"], "BE audit shelf"
    record.expect(f"Audit event 'Device edited' by {be['user']}")
    record.expect(f"Location: '{old}' -> '{new}', and no other field")

    assert api.patch(f"/devices/{scratch_device['id']}", json={"location": new}).status_code == 200

    event = _latest(api, scratch_device["id"], "Device edited")
    assert event["user"] == be["user"] and _changes(event) == {"Location": (old, new)}
    record.actual(f"'{event['event']}' by {event['user']}: Location '{old}' -> '{new}'")


# ------------------------------------------------------------------------------
# BE TEST 27: Admin sees every user's events
# Steps:    the tester edits a device; the admin reads the audit
# Expected: scope 'all'; the tester's edit and the admin's own 'Device added' are both there
# ------------------------------------------------------------------------------
def test_admin_sees_all_users_events(api, admin_api, be, record, scratch_device):
    """Admin's audit holds every user's events, the tester's included"""
    record.expect("Scope 'all'")
    record.expect(f"Contains the tester's edit ({be['user']}) and the admin's 'Device added' ({be['admin_user']})")

    api.patch(f"/devices/{scratch_device['id']}", json={"notes": "BE audit: admin sees this"})
    body = _audit(admin_api)
    mine = [e for e in body["events"] if e["device_id"] == scratch_device["id"]]
    users = {(e["user"], e["event"]) for e in mine}

    assert body["scope"] == "all"
    assert (be["user"], "Device edited") in users and (be["admin_user"], "Device added") in users
    record.actual(f"Scope '{body['scope']}', {body['count']} events; for this device: {sorted(users)}")


# ------------------------------------------------------------------------------
# BE TEST 28: Tester sees only his own events
# Steps:    the admin adds a device (an admin event); the tester reads the audit
# Expected: scope 'own'; every event is the tester's; the admin's 'Device added' is not there
# ------------------------------------------------------------------------------
def test_tester_sees_only_his_own_events(api, be, record, scratch_device):
    """Tester's audit holds only his own events, never another user's"""
    record.expect("Scope 'own'")
    record.expect(f"Every event's user is {be['user']}; the admin's 'Device added' is not listed")

    body = _audit(api)
    users = {e["user"] for e in body["events"]}
    admin_add = [e for e in body["events"] if e["device_id"] == scratch_device["id"] and e["event"] == "Device added"]

    assert body["scope"] == "own" and users <= {be["user"]} and admin_add == []
    record.actual(f"Scope '{body['scope']}', {body['count']} events, users: {sorted(users) or 'none'}")


# ------------------------------------------------------------------------------
# BE TEST 29: Date range validation
# Request:  GET /audit/events with To earlier than From
# Expected: 422, code INVALID_DATE_RANGE, rule BR-12
# ------------------------------------------------------------------------------
def test_to_earlier_than_from_is_rejected(api, record):
    """'To' earlier than 'From' is rejected with 422"""
    record.expect("HTTP 422, code INVALID_DATE_RANGE, rule BR-12")

    r = api.get("/audit/events", params={"date_from": "2026-12-20", "date_to": "2026-12-19", "tz": "UTC"})

    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "INVALID_DATE_RANGE" and err["rule"] == "BR-12"
    record.actual(f"HTTP {r.status_code}, {err['code']} ({err['rule']}): {err['message']}")


# ------------------------------------------------------------------------------
# BE TEST 30: HTML Audit Report, scope per role
# Request:  GET /audit/report as the tester and as the admin
# Expected: 200 HTML; tester: 'Only your own events'; admin: 'All users'
# ------------------------------------------------------------------------------
def test_html_report_scope_per_role(api, admin_api, record):
    """The HTML report says 'Only your own events' to a tester and 'All users' to the admin"""
    record.expect("HTTP 200, text/html for both")
    record.expect("Tester: 'Only your own events'; admin: 'All users'")

    tester, admin = api.get("/audit/report", params=TODAY), admin_api.get("/audit/report", params=TODAY)

    assert tester.status_code == admin.status_code == 200
    assert tester.headers["content-type"].startswith("text/html")
    assert "Only your own events" in tester.text and "All users" in admin.text
    record.actual("Tester page: 'Only your own events'; admin page: 'All users'")
