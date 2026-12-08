"""BR-10: only an admin can add, delete or retire a device. Marking broken / fixed is open to everyone."""
import pytest

from tests.factories import device_payload, make_device

pytestmark = pytest.mark.rules


def _assert_admin_only(r):
    assert r.status_code == 403, r.text
    err = r.json()["error"]
    assert err["code"] == "ADMIN_ONLY" and err["rule"] == "BR-10"
    assert err["message"].startswith("Admin feature")


# ---------- testers are blocked ----------

def test_br10_tester_cannot_add_a_device(client):
    _assert_admin_only(client.post("/devices", json=device_payload()))


def test_br10_tester_cannot_delete_a_device(client, db):
    device = make_device(db)
    _assert_admin_only(client.delete(f"/devices/{device.id}"))
    assert client.get(f"/devices/{device.id}").status_code == 200        # still there


@pytest.mark.parametrize("start", ["available", "broken"])
def test_br10_tester_cannot_retire_a_device(client, db, start):
    device = make_device(db, status=start)
    _assert_admin_only(client.post(f"/devices/{device.id}/status", json={"status": "retired"}))
    assert client.get(f"/devices/{device.id}").json()["status"] == start   # unchanged


def test_br10_admin_only_is_checked_before_validation(client):
    """A tester gets 403 even for an invalid body, so the API reveals nothing about what an admin could send."""
    _assert_admin_only(client.post("/devices", json={}))


# ---------- admins are allowed ----------

def test_br10_admin_can_add_delete_and_retire(admin_client, db):
    created = admin_client.post("/devices", json=device_payload())
    assert created.status_code == 201
    assert admin_client.delete(f"/devices/{created.json()['id']}").status_code == 200

    device = make_device(db)
    r = admin_client.post(f"/devices/{device.id}/status", json={"status": "retired"})
    assert r.status_code == 200 and r.json()["status"] == "retired"


# ---------- open to everyone ----------

def test_br10_tester_can_mark_broken_and_fixed(client, db):
    device = make_device(db)
    r = client.post(f"/devices/{device.id}/status", json={"status": "broken", "note": "Cracked"})
    assert r.status_code == 200 and r.json()["status"] == "broken"
    r = client.post(f"/devices/{device.id}/status", json={"status": "available"})
    assert r.status_code == 200 and r.json()["status"] == "available"


def test_br10_tester_can_still_edit_a_device(client, db):
    """Editing stays open to every user (decided in the PRD)."""
    device = make_device(db)
    assert client.patch(f"/devices/{device.id}", json={"location": "Shelf Z"}).status_code == 200


# ---------- the first version's demo users are renamed ----------

def test_legacy_demo_users_are_renamed_once(db):
    from scripts.seed import rename_legacy_users
    from tests.factories import make_user

    make_user(db, "hezi")
    make_user(db, "dana")
    assert sorted(rename_legacy_users(db)) == ["dana -> dana-qa", "hezi -> hezi-qa"]
    assert rename_legacy_users(db) == []          # second start: nothing to do


def test_legacy_rename_never_overwrites_an_existing_user(db):
    from scripts.seed import rename_legacy_users
    from tests.factories import make_user

    make_user(db, "hezi")
    make_user(db, "hezi-qa")
    assert rename_legacy_users(db) == []
