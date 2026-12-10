"""BE tests: Download CSV (FR-2 / BR-11), over real HTTP.

Admin: every device. Tester: only devices checked out to him or with a current / upcoming booking of his.
"""
import csv
import io
from datetime import UTC, datetime, timedelta

import httpx
import pytest

COLUMNS = ["ID", "Name", "Model", "Platform", "OS version", "Serial number", "Location", "Status", "Holder",
           "Due back (UTC)", "Overdue", "Booked by", "Booked until (UTC)", "Next booking by",
           "Next booking at (UTC)", "Notes", "Added (UTC)", "Updated (UTC)"]


def _iso(hours: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rows(r) -> list[dict]:
    assert r.status_code == 200, r.text
    return list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))


def _all_device_ids(client) -> set[int]:
    ids, page = set(), 1
    while True:
        data = client.get("/devices", params={"include_retired": True, "page_size": 100, "page": page}).json()
        ids |= {d["id"] for d in data["items"]}
        if page * 100 >= data["total"]:
            return ids
        page += 1


@pytest.fixture
def make_device(admin_api, new_device_payload, cleanup):
    """Creates fresh devices as admin (removed again after the test)."""
    def _make(**overrides) -> dict:
        payload = new_device_payload | overrides
        payload["serial_number"] = f"{payload['serial_number']}-{len(cleanup)}"
        r = admin_api.post("/devices", json=payload)
        assert r.status_code == 201, r.text
        cleanup.append(r.json()["id"])
        return r.json()
    return _make


# ------------------------------------------------------------------------------
# BE TEST 21: Admin downloads the CSV
# Request:  GET /devices/export.csv as the admin
# Expected: 200, text/csv, attachment named after the admin; one row per device (all statuses)
# ------------------------------------------------------------------------------
def test_admin_csv_has_every_device(admin_api, be, record):
    """Admin's CSV holds every device in the lab"""
    record.expect("HTTP 200, Content-Type text/csv, download named qa-device-lab_devices_<admin>_<date>.csv")
    record.expect("One row per device, retired included; same IDs as the API")
    record.note(f"GET /devices/export.csv as {be['admin_user']}")

    r = admin_api.get("/devices/export.csv")

    assert r.headers["content-type"].startswith("text/csv")
    assert f"qa-device-lab_devices_{be['admin_user']}_" in r.headers["content-disposition"]
    csv_ids = {int(row["ID"]) for row in _rows(r)}
    api_ids = _all_device_ids(admin_api)
    assert csv_ids == api_ids
    record.actual(f"HTTP {r.status_code}, {len(csv_ids)} rows = {len(api_ids)} devices in the API")


# ------------------------------------------------------------------------------
# BE TEST 22: CSV columns
# Request:  GET /devices/export.csv
# Expected: header row lists every device field
# ------------------------------------------------------------------------------
def test_csv_has_all_device_columns(admin_api, record):
    """The CSV header lists every device field"""
    record.expect(f"Header: {', '.join(COLUMNS)}")

    r = admin_api.get("/devices/export.csv")
    header = next(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))

    assert header == COLUMNS
    record.actual(f"{len(header)} columns, all as expected")


# ------------------------------------------------------------------------------
# BE TEST 23: Tester downloads the CSV
# Steps:    admin adds 3 devices; the tester checks out #1 and books #2 for tomorrow; #3 stays free
# Expected: the tester's CSV has #1 and #2 only, and no device that isn't his
# ------------------------------------------------------------------------------
def test_tester_csv_has_only_his_devices(api, admin_api, be, record, make_device):
    """Tester's CSV holds only the devices he holds or has booked"""
    held, booked, free = make_device(name="CSV held"), make_device(name="CSV booked"), make_device(name="CSV free")
    record.expect(f"'{held['name']}' (checked out) and '{booked['name']}' (booked) are in the CSV")
    record.expect(f"'{free['name']}' and every device not his are NOT in the CSV")
    record.note(f"As {be['user']}: checkout #{held['id']}, booking on #{booked['id']}")

    assert api.post(f"/devices/{held['id']}/checkout", json={"due_at": _iso(24)}).status_code == 200
    booking = api.post("/bookings", json={"device_id": booked["id"], "start_at": _iso(24), "end_at": _iso(26)})
    assert booking.status_code == 201, booking.text
    try:
        rows = _rows(api.get("/devices/export.csv"))
        ids = {int(row["ID"]) for row in rows}
        assert {held["id"], booked["id"]} <= ids and free["id"] not in ids
        mine = ({c["device_id"] for c in api.get("/me/devices").json()}
                | {b["device_id"] for b in api.get("/bookings/me").json()})
        assert ids == mine, f"CSV {sorted(ids)} vs his devices {sorted(mine)}"
        record.actual(f"{len(rows)} rows = exactly his {len(mine)} devices; '{free['name']}' not included")
    finally:
        api.post(f"/devices/{held['id']}/return", json={"condition": "ok"})
        api.delete(f"/bookings/{booking.json()['id']}")


# ------------------------------------------------------------------------------
# BE TEST 24: Download without logging in
# Request:  GET /devices/export.csv with no token
# Expected: 401, no file
# ------------------------------------------------------------------------------
def test_csv_needs_login(be, record):
    """Downloading the CSV without logging in gets 401"""
    record.expect("HTTP 401, no CSV")

    r = httpx.get(f"{be['base_url']}/devices/export.csv", timeout=60)

    assert r.status_code == 401
    assert not r.headers.get("content-type", "").startswith("text/csv")
    record.actual(f"HTTP {r.status_code}")
