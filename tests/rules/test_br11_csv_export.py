"""FR-2 / BR-11: Download CSV.

Admin: every device. Tester: only devices checked out to him or with a current / upcoming booking of his.
"""
import csv
import io

import pytest

from tests.factories import make_booking, make_checkout, make_device

pytestmark = pytest.mark.rules

HEADER = ["ID", "Name", "Model", "Platform", "OS version", "Serial number", "Location", "Status", "Holder",
          "Due back (UTC)", "Overdue", "Booked by", "Booked until (UTC)", "Next booking by",
          "Next booking at (UTC)", "Notes", "Added (UTC)", "Updated (UTC)"]


def _rows(r) -> list[dict]:
    assert r.status_code == 200, r.text
    text = r.content.decode("utf-8-sig")              # strip the BOM
    return list(csv.DictReader(io.StringIO(text)))


def _names(r) -> set[str]:
    return {row["Name"] for row in _rows(r)}


@pytest.fixture
def lab(db, tester, tester2):
    """A small lab: two devices tied to the tester, the rest not."""
    return {
        "held": make_checkout(db, make_device(db, name="Held by me"), tester).device,
        "booked_now": make_booking(db, make_device(db, name="Booked by me now"), tester, -1, 2).device,
        "booked_later": make_booking(db, make_device(db, name="Booked by me later"), tester, 24, 26).device,
        "past_booking": make_booking(db, make_device(db, name="My past booking"), tester, -5, -3).device,
        "cancelled": make_booking(db, make_device(db, name="My cancelled booking"), tester, 5, 6,
                                  status="cancelled").device,
        "others": make_checkout(db, make_device(db, name="Held by Dana"), tester2).device,
        "free": make_device(db, name="Free device"),
        "retired": make_device(db, status="retired", name="Retired device"),
    }


# ---------- the file itself ----------

def test_csv_is_a_download_with_a_named_file(client, tester):
    r = client.get("/devices/export.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    disposition = r.headers["content-disposition"]
    assert disposition.startswith("attachment;") and "qa-device-lab_devices_hezi-qa_" in disposition
    assert r.content.startswith(b"\xef\xbb\xbf")                     # BOM, so Excel shows non-ASCII text right


def test_csv_has_every_device_column(admin_client, db):
    make_device(db)
    r = admin_client.get("/devices/export.csv")
    header = next(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert header == HEADER


def test_csv_needs_login(anon_client):
    assert anon_client.get("/devices/export.csv").status_code == 401


# ---------- BR-11: who sees what ----------

def test_br11_admin_gets_every_device(admin_client, lab):
    assert _names(admin_client.get("/devices/export.csv")) == {d.name for d in lab.values()}


def test_br11_tester_gets_only_devices_he_holds_or_has_booked(client, lab):
    assert _names(client.get("/devices/export.csv")) == {"Held by me", "Booked by me now", "Booked by me later"}


def test_br11_tester_with_nothing_gets_only_the_header(client2, db):
    make_device(db, name="Not mine")
    r = client2.get("/devices/export.csv")
    assert _rows(r) == []
    assert r.content.decode("utf-8-sig").startswith("ID,Name,")


def test_br11_returned_device_drops_out_of_the_tester_csv(client, db, tester):
    loan = make_checkout(db, make_device(db, name="Returned"), tester)
    assert _names(client.get("/devices/export.csv")) == {"Returned"}
    client.post(f"/devices/{loan.device_id}/return", json={"condition": "ok"})
    assert _names(client.get("/devices/export.csv")) == set()


# ---------- the values ----------

def test_csv_values_match_the_api(client, db, tester):
    device = make_device(db, name="Values check", location="Shelf Q", notes="Has a case")
    make_checkout(db, device, tester, started_hours_ago=5, due_in_hours=-2)   # overdue
    row = _rows(client.get("/devices/export.csv"))[0]
    api = client.get(f"/devices/{device.id}").json()
    assert row["ID"] == str(device.id) and row["Serial number"] == api["serial_number"]
    assert row["Status"] == "checked_out" and row["Holder"] == "hezi-qa"
    assert row["Overdue"] == "Yes" and row["Location"] == "Shelf Q" and row["Notes"] == "Has a case"


def test_csv_shows_the_computed_booked_status(client, db, tester):
    make_booking(db, make_device(db, name="Booked now"), tester, -1, 3)
    row = _rows(client.get("/devices/export.csv"))[0]
    assert row["Status"] == "booked" and row["Booked by"] == "hezi-qa" and row["Booked until (UTC)"]


@pytest.mark.parametrize("dangerous", ["=HYPERLINK(\"http://x\")", "+1+1", "-2", "@SUM(A1)"])
def test_csv_cells_cannot_run_as_excel_formulas(admin_client, db, dangerous):
    make_device(db, name="Formula test", notes=dangerous)
    row = next(r for r in _rows(admin_client.get("/devices/export.csv")) if r["Name"] == "Formula test")
    assert row["Notes"] == "'" + dangerous
