"""BE tests: the /devices REST API, called over HTTP on a running app.

They read whatever data the app has right now, so they check rules ("every device
returned is Available") rather than fixed numbers. Devices the tests add are deleted
again at the end of each test. Adding and deleting run as the admin; the tester's
permissions are checked in test_02_permissions_api.py.
"""
import pytest

STATUS_FILTERS = {           # how you'd say it  ->  value in the API
    "Available": "available",
    "Booked": "booked",
    "Checked out": "checked_out",
    "Broken": "broken",
}
DEVICE_FIELDS = {"id", "name", "model", "platform", "os_version", "serial_number", "location", "status",
                 "notes", "holder", "due_at", "is_overdue", "booked_by", "booked_until", "created_at", "updated_at"}
REQUIRED_FIELDS = ["name", "model", "platform", "os_version", "serial_number"]


# ------------------------------------------------------------------------------
# BE TEST 1: Get all devices
# Request:  GET /devices
# Expected: 200, a page envelope {items, page, page_size, total}, and every
#           device has all the documented fields
# ------------------------------------------------------------------------------
def test_get_all_devices(api, record):
    """GET all devices returns 200 and a list of complete device records"""
    record.expect("HTTP 200")
    record.expect("Body has items, page, page_size, total")
    record.expect("Every device has all documented fields")
    record.note("GET /devices?page_size=100")

    r = api.get("/devices?page_size=100")

    assert r.status_code == 200, r.text
    body = r.json()
    assert {"items", "page", "page_size", "total"} <= set(body)
    assert body["total"] >= len(body["items"])
    incomplete = [d.get("id") for d in body["items"] if not DEVICE_FIELDS <= set(d)]
    assert not incomplete, f"Devices missing fields: {incomplete}"
    record.actual(f"HTTP {r.status_code}, {len(body['items'])} devices on the page, total {body['total']}")
    record.actual("All devices have the documented fields")


# ------------------------------------------------------------------------------
# BE TEST 2: Get one device
# Request:  GET /devices/{id} for the first device in the list
# Expected: 200 and exactly the same record as in the list
# ------------------------------------------------------------------------------
def test_get_one_device(api, record):
    """GET one device by id returns 200 and that device"""
    first = api.get("/devices?page_size=1").json()["items"]
    assert first, "No devices in the app to read"
    device = first[0]
    record.expect(f"HTTP 200 for device {device['id']}")
    record.expect("Same data as in the list")
    record.note(f"GET /devices/{device['id']}")

    r = api.get(f"/devices/{device['id']}")

    assert r.status_code == 200, r.text
    assert r.json() == device
    record.actual(f"HTTP {r.status_code}: '{r.json()['name']}' ({r.json()['serial_number']}), same as in the list")


# ------------------------------------------------------------------------------
# BE TEST 3: Add a new device
# Request:  POST /devices with a valid device (unique serial), as admin
# Expected: 201 Created, the device comes back with an id and status 'available',
#           and it can be read back with GET
# Note:     201 (not 200) is the REST code for "created", as defined in the PRD
# ------------------------------------------------------------------------------
def test_add_new_device(admin_api, record, new_device_payload, cleanup):
    """POST a new device returns 201 Created and the device can be read back"""
    record.expect("HTTP 201 Created")
    record.expect("Response has an id, status 'available', same name and serial")
    record.expect("GET /devices/{id} returns the new device")
    record.note(f"POST /devices  serial {new_device_payload['serial_number']}")

    r = admin_api.post("/devices", json=new_device_payload)

    assert r.status_code == 201, r.text
    created = r.json()
    cleanup.append(created["id"])
    assert created["status"] == "available"
    assert created["name"] == new_device_payload["name"]
    assert created["serial_number"] == new_device_payload["serial_number"]
    record.actual(f"HTTP {r.status_code}, id {created['id']}, status '{created['status']}'")

    assert admin_api.get(f"/devices/{created['id']}").json()["name"] == new_device_payload["name"]
    record.actual("Read back with GET: OK")
    record.note("The test deletes the device again when it ends")


# ------------------------------------------------------------------------------
# BE TEST 4: Add a device with a mandatory field missing (one test per field)
# Request:  POST /devices without <field>
# Expected: 422 VALIDATION_ERROR naming the missing field; nothing is created
# Note:     422 (not 400) is FastAPI's code for invalid input, as defined in the PRD
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("missing", REQUIRED_FIELDS)
def test_add_device_missing_mandatory_field(admin_api, record, new_device_payload, missing):
    """POST a device without '{missing}' is rejected with 422"""
    payload = {k: v for k, v in new_device_payload.items() if k != missing}
    record.expect("HTTP 422, error code VALIDATION_ERROR")
    record.expect(f"Error names the missing field '{missing}'")
    record.expect("No device is created")
    record.note(f"POST /devices without '{missing}'")

    r = admin_api.post("/devices", json=payload)

    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    fields = [f["field"] for f in err["details"]["fields"]]
    assert missing in fields
    record.actual(f"HTTP {r.status_code}, {err['code']}, field: {', '.join(fields)}")

    found = admin_api.get(f"/devices?q={new_device_payload['serial_number']}").json()["total"]
    assert found == 0
    record.actual("No device was created")


# ------------------------------------------------------------------------------
# BE TEST 5-8: Get devices by status (Available, Booked, Checked out, Broken)
# Request:  GET /devices?status=<status>
# Expected: 200 and every device returned has that status
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("label", list(STATUS_FILTERS))
def test_get_devices_by_status(api, record, label):
    """GET only '{label}' devices returns 200 and only devices with that status"""
    status = STATUS_FILTERS[label]
    record.expect("HTTP 200")
    record.expect(f"Every device returned has status '{status}'")
    record.note(f"GET /devices?status={status}")

    r = api.get(f"/devices?status={status}&page_size=100")

    assert r.status_code == 200, r.text
    items = r.json()["items"]
    wrong = [(d["id"], d["status"]) for d in items if d["status"] != status]
    assert not wrong, f"Devices with another status: {wrong}"
    record.actual(f"HTTP {r.status_code}, {len(items)} devices, all '{status}'"
                  + (f": {', '.join(d['name'] for d in items)}" if items else " (none right now)"))


# ------------------------------------------------------------------------------
# BE TEST 9-10: Get devices by platform (iOS, Android)
# Request:  GET /devices?platform=<platform>
# Expected: 200, every device returned is that platform, and iOS + Android
#           together add up to all devices
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("platform", ["iOS", "Android"])
def test_get_devices_by_platform(api, record, platform):
    """GET only {platform} devices returns 200 and only {platform} devices"""
    record.expect("HTTP 200")
    record.expect(f"Every device returned has platform '{platform}'")
    record.expect("iOS + Android totals = all devices")
    record.note(f"GET /devices?platform={platform}")

    r = api.get(f"/devices?platform={platform}&page_size=100")

    assert r.status_code == 200, r.text
    items = r.json()["items"]
    wrong = [(d["id"], d["platform"]) for d in items if d["platform"] != platform]
    assert not wrong, f"Devices from another platform: {wrong}"
    record.actual(f"HTTP {r.status_code}, {r.json()['total']} {platform} devices")

    ios = api.get("/devices?platform=iOS").json()["total"]
    android = api.get("/devices?platform=Android").json()["total"]
    everything = api.get("/devices").json()["total"]
    assert ios + android == everything
    record.actual(f"iOS {ios} + Android {android} = {everything} (all devices)")


# ------------------------------------------------------------------------------
# BE TEST 11: Delete a device that was just added
# Request:  POST /devices (add), then DELETE /devices/{id}
# Expected: 200 with {"deleted": true}, and a GET afterwards returns 404
# Note:     only devices that were never checked out or booked can be deleted (BR-9)
# ------------------------------------------------------------------------------
def test_delete_added_device(admin_api, record, new_device_payload):
    """DELETE a device that was just added returns 200 and the device is gone"""
    record.expect("HTTP 200 with {\"deleted\": true}")
    record.expect("GET /devices/{id} afterwards returns 404")

    device_id = admin_api.post("/devices", json=new_device_payload).json()["id"]
    record.note(f"Added device {device_id}, then DELETE /devices/{device_id}")

    r = admin_api.delete(f"/devices/{device_id}")

    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": True, "id": device_id}
    record.actual(f"HTTP {r.status_code}, body {r.json()}")

    after = admin_api.get(f"/devices/{device_id}")
    assert after.status_code == 404
    record.actual(f"GET afterwards: HTTP {after.status_code} ({after.json()['error']['code']})")


# ------------------------------------------------------------------------------
# BE TEST 12: Add exactly the same device twice
# Request:  POST /devices, then POST /devices again with the identical body
# Expected: the 2nd call returns 409 DUPLICATE_SERIAL (BR-8); only one device exists
# ------------------------------------------------------------------------------
def test_add_same_device_twice_is_rejected(admin_api, record, new_device_payload, cleanup):
    """POST exactly the same device twice: the second call returns 409"""
    record.expect("1st POST: HTTP 201")
    record.expect("2nd POST with the same body: HTTP 409, code DUPLICATE_SERIAL, rule BR-8")
    record.expect("Only one device with that serial exists")
    record.note(f"POST /devices twice, serial {new_device_payload['serial_number']}")

    first = admin_api.post("/devices", json=new_device_payload)
    assert first.status_code == 201, first.text
    cleanup.append(first.json()["id"])
    record.actual(f"1st POST: HTTP {first.status_code}, id {first.json()['id']}")

    second = admin_api.post("/devices", json=new_device_payload)

    assert second.status_code == 409, second.text
    err = second.json()["error"]
    assert err["code"] == "DUPLICATE_SERIAL" and err["rule"] == "BR-8"
    record.actual(f"2nd POST: HTTP {second.status_code}, {err['code']} ({err['rule']}): {err['message']}")

    assert admin_api.get(f"/devices?q={new_device_payload['serial_number']}").json()["total"] == 1
    record.actual("Exactly one device with that serial")
