"""BE tests: who may do what (BR-10), over real HTTP.

Tester (--user, default hezi-qa): gets 403 ADMIN_ONLY for add / delete / retire,
but may edit a device and mark it broken.
Admin (--admin-user, default admin): may add, delete and retire. Each test works on a device the admin creates for it,
and deletes it again at the end.
"""
import pytest


@pytest.fixture
def scratch_device(admin_api, new_device_payload, cleanup) -> dict:
    """A fresh device created by the admin, deleted again after the test."""
    r = admin_api.post("/devices", json=new_device_payload)
    assert r.status_code == 201, r.text
    cleanup.append(r.json()["id"])
    return r.json()


def _check_admin_only(record, r):
    assert r.status_code == 403, r.text
    err = r.json()["error"]
    assert err["code"] == "ADMIN_ONLY" and err["rule"] == "BR-10"
    record.actual(f"HTTP {r.status_code}, {err['code']} ({err['rule']}): {err['message']}")


# ------------------------------------------------------------------------------
# BE TEST 13: Tester tries to add a device
# Request:  POST /devices as the tester
# Expected: 403 ADMIN_ONLY (BR-10); nothing is created
# ------------------------------------------------------------------------------
def test_tester_cannot_add_device(api, be, record, new_device_payload):
    """Tester adding a device gets 403 (admin feature)"""
    record.expect("HTTP 403, code ADMIN_ONLY, rule BR-10")
    record.expect("No device is created")
    record.note(f"POST /devices as {be['user']}")

    r = api.post("/devices", json=new_device_payload)

    _check_admin_only(record, r)
    assert api.get(f"/devices?q={new_device_payload['serial_number']}").json()["total"] == 0
    record.actual("No device was created")


# ------------------------------------------------------------------------------
# BE TEST 14: Tester tries to delete a device
# Request:  DELETE /devices/{id} as the tester (device created by the admin)
# Expected: 403 ADMIN_ONLY (BR-10); the device is still there
# ------------------------------------------------------------------------------
def test_tester_cannot_delete_device(api, be, record, scratch_device):
    """Tester deleting a device gets 403 (admin feature)"""
    record.expect("HTTP 403, code ADMIN_ONLY, rule BR-10")
    record.expect("The device still exists")
    record.note(f"DELETE /devices/{scratch_device['id']} as {be['user']}")

    r = api.delete(f"/devices/{scratch_device['id']}")

    _check_admin_only(record, r)
    assert api.get(f"/devices/{scratch_device['id']}").status_code == 200
    record.actual("Device still exists")


# ------------------------------------------------------------------------------
# BE TEST 15: Tester tries to retire a device
# Request:  POST /devices/{id}/status {"status": "retired"} as the tester
# Expected: 403 ADMIN_ONLY (BR-10); status unchanged
# ------------------------------------------------------------------------------
def test_tester_cannot_retire_device(api, be, record, scratch_device):
    """Tester retiring a device gets 403 (admin feature)"""
    record.expect("HTTP 403, code ADMIN_ONLY, rule BR-10")
    record.expect("Status stays 'available'")
    record.note(f"POST /devices/{scratch_device['id']}/status retired, as {be['user']}")

    r = api.post(f"/devices/{scratch_device['id']}/status", json={"status": "retired"})

    _check_admin_only(record, r)
    assert api.get(f"/devices/{scratch_device['id']}").json()["status"] == "available"
    record.actual("Status still 'available'")


# ------------------------------------------------------------------------------
# BE TEST 16: Tester marks a device broken (allowed for everyone)
# Request:  POST /devices/{id}/status {"status": "broken"} as the tester
# Expected: 200 and status 'broken'
# ------------------------------------------------------------------------------
def test_tester_can_mark_device_broken(api, be, record, scratch_device):
    """Tester marking a device broken is allowed (200)"""
    record.expect("HTTP 200, status 'broken', note saved")
    record.note(f"POST /devices/{scratch_device['id']}/status broken, as {be['user']}")

    r = api.post(f"/devices/{scratch_device['id']}/status", json={"status": "broken", "note": "BE test: cracked"})

    assert r.status_code == 200, r.text
    assert r.json()["status"] == "broken" and r.json()["notes"] == "BE test: cracked"
    record.actual(f"HTTP {r.status_code}, status '{r.json()['status']}', note '{r.json()['notes']}'")


# ------------------------------------------------------------------------------
# BE TEST 17: Admin retires a device
# Request:  POST /devices/{id}/status {"status": "retired"} as the admin
# Expected: 200 and status 'retired'
# ------------------------------------------------------------------------------
def test_admin_can_retire_device(admin_api, be, record, scratch_device):
    """Admin retiring a device is allowed (200)"""
    record.expect("HTTP 200, status 'retired'")
    record.note(f"POST /devices/{scratch_device['id']}/status retired, as {be['admin_user']}")

    r = admin_api.post(f"/devices/{scratch_device['id']}/status", json={"status": "retired"})

    assert r.status_code == 200, r.text
    assert r.json()["status"] == "retired"
    record.actual(f"HTTP {r.status_code}, status '{r.json()['status']}'")


# ------------------------------------------------------------------------------
# BE TEST 18: Tester edits a device (allowed for everyone)
# Request:  PATCH /devices/{id} {"location", "notes"} as the tester
# Expected: 200; the new location and notes are saved
# ------------------------------------------------------------------------------
def test_tester_can_edit_device(api, be, record, scratch_device):
    """Tester editing a device is allowed (200) and the change is saved"""
    changes = {"location": "BE test shelf Z", "notes": "Edited by the tester"}
    record.expect("HTTP 200")
    record.expect(f"GET shows location '{changes['location']}' and the new notes")
    record.note(f"PATCH /devices/{scratch_device['id']} as {be['user']}")

    r = api.patch(f"/devices/{scratch_device['id']}", json=changes)

    assert r.status_code == 200, r.text
    saved = api.get(f"/devices/{scratch_device['id']}").json()
    assert saved["location"] == changes["location"] and saved["notes"] == changes["notes"]
    record.actual(f"HTTP {r.status_code}; location '{saved['location']}', notes '{saved['notes']}'")


# ------------------------------------------------------------------------------
# BE TEST 19: Admin adds a device
# Request:  POST /devices as the admin
# Expected: 201 Created; the device can be read back
# ------------------------------------------------------------------------------
def test_admin_can_add_device(admin_api, be, record, new_device_payload, cleanup):
    """Admin adding a device is allowed (201)"""
    record.expect("HTTP 201 Created, device readable with GET")
    record.note(f"POST /devices as {be['admin_user']}")

    r = admin_api.post("/devices", json=new_device_payload)

    assert r.status_code == 201, r.text
    cleanup.append(r.json()["id"])
    assert admin_api.get(f"/devices/{r.json()['id']}").status_code == 200
    record.actual(f"HTTP {r.status_code}, device id {r.json()['id']} readable")


# ------------------------------------------------------------------------------
# BE TEST 20: Admin deletes a device
# Request:  DELETE /devices/{id} as the admin (device has no history)
# Expected: 200; GET afterwards returns 404
# ------------------------------------------------------------------------------
def test_admin_can_delete_device(admin_api, be, record, scratch_device):
    """Admin deleting a device is allowed (200) and the device is gone"""
    record.expect("HTTP 200, then GET returns 404")
    record.note(f"DELETE /devices/{scratch_device['id']} as {be['admin_user']}")

    r = admin_api.delete(f"/devices/{scratch_device['id']}")

    assert r.status_code == 200, r.text
    assert admin_api.get(f"/devices/{scratch_device['id']}").status_code == 404
    record.actual(f"HTTP {r.status_code}; GET afterwards: 404")
