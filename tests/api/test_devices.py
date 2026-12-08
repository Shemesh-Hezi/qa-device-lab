"""FR-1 Device catalog: create, read, list/filter, edit, status changes."""
import pytest

from tests.factories import device_payload, make_booking, make_checkout, make_device

pytestmark = pytest.mark.api


# ---------- create ----------

def test_create_device_returns_201_and_the_device(admin_client):
    payload = device_payload(name="iPhone 15 #3", serial_number="ip15-0003")
    r = admin_client.post("/devices", json=payload)
    assert r.status_code == 201
    body = r.json()
    assert body["id"] > 0
    assert body["name"] == "iPhone 15 #3"
    assert body["serial_number"] == "IP15-0003"            # stored upper-case
    assert body["status"] == "available"
    assert body["holder"] is None and body["is_overdue"] is False
    assert body["created_at"].endswith("Z")


def test_created_device_can_be_read_back(admin_client):
    created = admin_client.post("/devices", json=device_payload()).json()
    r = admin_client.get(f"/devices/{created['id']}")
    assert r.status_code == 200
    assert r.json() == created


def test_text_fields_are_trimmed(admin_client):
    r = admin_client.post("/devices", json=device_payload(name="  Pixel 9  ", location="  Shelf C "))
    assert r.json()["name"] == "Pixel 9"
    assert r.json()["location"] == "Shelf C"


@pytest.mark.parametrize("field, value", [
    ("name", ""),
    ("name", "x" * 101),
    ("model", ""),
    ("platform", "Windows"),
    ("platform", "ios"),                 # exact values only
    ("os_version", "eighteen"),
    ("os_version", "18.1.2.3"),
    ("serial_number", "AB"),             # too short
    ("serial_number", "AB 12"),          # space not allowed
    ("serial_number", "X" * 51),
    ("location", "x" * 101),
    ("notes", "x" * 501),
])
def test_create_rejects_invalid_field(admin_client, field, value):
    r = admin_client.post("/devices", json=device_payload(**{field: value}))
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"]["fields"][0]["field"] == field


@pytest.mark.parametrize("missing", ["name", "model", "platform", "os_version", "serial_number"])
def test_create_rejects_missing_required_field(admin_client, missing):
    payload = device_payload()
    del payload[missing]
    r = admin_client.post("/devices", json=payload)
    assert r.status_code == 422
    assert r.json()["error"]["details"]["fields"][0]["field"] == missing


def test_create_rejects_unknown_fields(admin_client):
    r = admin_client.post("/devices", json=device_payload(status="broken"))   # status can't be set on create
    assert r.status_code == 422


def test_get_unknown_device_is_404(client):
    r = client.get("/devices/99999")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


# ---------- list / filter / paginate ----------

def test_list_returns_page_envelope(client, db):
    for _ in range(3):
        make_device(db)
    body = client.get("/devices").json()
    assert set(body) == {"items", "page", "page_size", "total"}
    assert body["total"] == 3 and len(body["items"]) == 3
    assert body["page"] == 1 and body["page_size"] == 20


def test_list_filters_by_status_and_platform(client, db):
    make_device(db, platform="iOS")
    make_device(db, platform="Android", os_version="14")
    make_device(db, platform="Android", os_version="15", status="broken")

    android = client.get("/devices?platform=Android").json()
    assert android["total"] == 2
    broken_android = client.get("/devices?platform=Android&status=broken").json()
    assert broken_android["total"] == 1
    assert broken_android["items"][0]["status"] == "broken"


def test_search_matches_name_model_serial_and_os(client, db):
    make_device(db, name="Galaxy S24", model="Samsung Galaxy S24", serial_number="GS24-0001")
    make_device(db, name="Pixel 9", model="Google Pixel 9", serial_number="PX9-0001")
    assert client.get("/devices?q=galaxy").json()["total"] == 1      # case-insensitive
    assert client.get("/devices?q=PX9").json()["total"] == 1
    assert client.get("/devices?q=nothing-like-this").json()["total"] == 0


def test_retired_devices_are_hidden_unless_asked(client, db):
    make_device(db)
    make_device(db, status="retired")
    assert client.get("/devices").json()["total"] == 1
    assert client.get("/devices?include_retired=true").json()["total"] == 2
    assert client.get("/devices?status=retired").json()["total"] == 1


def test_pagination(client, db):
    for i in range(25):
        make_device(db, name=f"Device {i:02d}")
    p1 = client.get("/devices?page=1&page_size=10").json()
    p3 = client.get("/devices?page=3&page_size=10").json()
    assert p1["total"] == 25 and len(p1["items"]) == 10
    assert len(p3["items"]) == 5
    assert p1["items"][0]["name"] == "Device 00"


def test_sort_by_name_descending(client, db):
    make_device(db, name="alpha")
    make_device(db, name="Bravo")
    names = [d["name"] for d in client.get("/devices?sort=-name").json()["items"]]
    assert names == ["Bravo", "alpha"]


@pytest.mark.parametrize("query", [
    "page=0", "page_size=0", "page_size=101", "status=lost", "platform=Windows", "sort=price",
])
def test_list_rejects_bad_query_params(client, query):
    assert client.get(f"/devices?{query}").status_code == 422


def test_list_shows_holder_and_due_date(client, db, tester2):
    device = make_device(db)
    make_checkout(db, device, tester2)
    item = client.get("/devices").json()["items"][0]
    assert item["status"] == "checked_out"
    assert item["holder"] == "dana-qa"
    assert item["due_at"].endswith("Z")


# ---------- edit ----------

def test_patch_changes_only_sent_fields(client, db):
    device = make_device(db, name="Old name", location="Shelf A")
    r = client.patch(f"/devices/{device.id}", json={"name": "New name"})
    assert r.status_code == 200
    assert r.json()["name"] == "New name"
    assert r.json()["location"] == "Shelf A"


def test_patch_can_clear_optional_field(client, db):
    device = make_device(db, location="Shelf A")
    assert client.patch(f"/devices/{device.id}", json={"location": None}).json()["location"] is None


def test_patch_rejects_invalid_value(client, db):
    device = make_device(db)
    assert client.patch(f"/devices/{device.id}", json={"platform": "Symbian"}).status_code == 422


def test_patch_unknown_device_is_404(client):
    assert client.patch("/devices/99999", json={"name": "x"}).status_code == 404


def test_retired_device_cannot_be_edited(client, db):
    device = make_device(db, status="retired")
    r = client.patch(f"/devices/{device.id}", json={"name": "x"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "DEVICE_RETIRED"


# ---------- status changes ----------

@pytest.mark.parametrize("start, target", [
    ("available", "broken"),
    ("available", "retired"),
    ("broken", "available"),
    ("broken", "retired"),
])
def test_allowed_status_changes(admin_client, db, start, target):
    device = make_device(db, status=start)
    r = admin_client.post(f"/devices/{device.id}/status", json={"status": target})
    assert r.status_code == 200
    assert r.json()["status"] == target


@pytest.mark.parametrize("start, target", [
    ("retired", "available"),     # retired is final
    ("retired", "broken"),
    ("checked_out", "available"),  # must be returned first
    ("checked_out", "broken"),
    ("available", "available"),
])
def test_blocked_status_changes(admin_client, db, tester2, start, target):
    device = make_device(db, status=start)
    if start == "checked_out":
        make_checkout(db, device, tester2)
    r = admin_client.post(f"/devices/{device.id}/status", json={"status": target})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"


def test_status_cannot_be_set_to_checked_out_directly(client, db):
    device = make_device(db)
    assert client.post(f"/devices/{device.id}/status", json={"status": "checked_out"}).status_code == 422


def test_mark_broken_saves_the_note(client, db):
    device = make_device(db)
    r = client.post(f"/devices/{device.id}/status", json={"status": "broken", "note": "Cracked screen"})
    assert r.json()["notes"] == "Cracked screen"


# ---------- delete (BR-9) ----------

def test_delete_unused_device(admin_client, db):
    device = make_device(db)
    r = admin_client.delete(f"/devices/{device.id}")
    assert r.status_code == 200
    assert r.json() == {"deleted": True, "id": device.id}
    assert admin_client.get(f"/devices/{device.id}").status_code == 404


def test_delete_unknown_device_is_404(admin_client):
    assert admin_client.delete("/devices/99999").status_code == 404


def test_br09_device_with_checkout_history_cannot_be_deleted(admin_client, db, tester):
    device = make_device(db)
    make_checkout(db, device, tester)
    r = admin_client.delete(f"/devices/{device.id}")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "DEVICE_HAS_HISTORY" and r.json()["error"]["rule"] == "BR-9"
    assert admin_client.get(f"/devices/{device.id}").status_code == 200


def test_br09_device_with_booking_history_cannot_be_deleted(admin_client, db, tester):
    device = make_device(db)
    make_booking(db, device, tester, 24, 26, status="cancelled")      # even a cancelled booking is history
    assert admin_client.delete(f"/devices/{device.id}").status_code == 409


def test_serial_can_be_reused_after_delete(admin_client, db):
    device = make_device(db, serial_number="REUSE-0001")
    admin_client.delete(f"/devices/{device.id}")
    assert admin_client.post("/devices", json=device_payload(serial_number="REUSE-0001")).status_code == 201


# ---------- sorting (column headers in the UI use these) ----------

@pytest.mark.parametrize("sort, field", [("serial", "serial_number"), ("location", "location"), ("status", "status")])
def test_sort_ascending_and_descending(client, db, sort, field):
    make_device(db, serial_number="SRT-B", location="Shelf B", status="broken")
    make_device(db, serial_number="SRT-A", location="Shelf A", status="available")
    make_device(db, serial_number="SRT-C", location="Shelf C", status="retired")
    up = [d[field] for d in client.get(f"/devices?sort={sort}&include_retired=true").json()["items"]]
    down = [d[field] for d in client.get(f"/devices?sort=-{sort}&include_retired=true").json()["items"]]
    assert up == sorted(up) and down == sorted(down, reverse=True) and up == down[::-1]


def test_sort_by_os_compares_versions_as_numbers(client, db):
    for v in ["18.1", "9", "17.6"]:
        make_device(db, platform="iOS", os_version=v)
    versions = [d["os_version"] for d in client.get("/devices?sort=os").json()["items"]]
    assert versions == ["9", "17.6", "18.1"]          # not "17.6", "18.1", "9"


def test_sort_by_holder_puts_free_devices_last_both_ways(client, db, tester, tester2):
    free = make_device(db, name="Free")
    make_checkout(db, make_device(db, name="Held by dana"), tester2)
    make_checkout(db, make_device(db, name="Held by hezi"), tester)
    up = [d["name"] for d in client.get("/devices?sort=holder").json()["items"]]
    down = [d["name"] for d in client.get("/devices?sort=-holder").json()["items"]]
    assert up == ["Held by dana", "Held by hezi", "Free"]
    assert down == ["Held by hezi", "Held by dana", "Free"]
    assert free.id


def test_sort_by_holder_includes_running_bookings(client, db, tester2):
    make_device(db, name="Free")
    make_booking(db, make_device(db, name="Booked by dana"), tester2, -1, 3)
    assert client.get("/devices?sort=holder").json()["items"][0]["name"] == "Booked by dana"
