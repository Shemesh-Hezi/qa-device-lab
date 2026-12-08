"""BE tests: who may do what (BR-10), over real HTTP.

The tester (--user, default hezi-qa) must get 403 ADMIN_ONLY for add / delete / retire,
and may mark a device broken. Each test works on a device the admin creates for it,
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
