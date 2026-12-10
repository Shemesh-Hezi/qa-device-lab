"""UI tests: the green 'Download CSV' button (FR-2 / BR-11).

Admin downloads every device; a tester downloads only the devices he holds or has booked.
"""
import csv
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from playwright.sync_api import expect

GREEN = "rgb(31, 138, 91)"          # --ok in app.css


def _iso(hours: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _download(page, tmp_path) -> tuple[str, list[dict]]:
    """Clicks 'Download CSV', saves the file, returns (file name, rows)."""
    with page.expect_download() as info:
        page.get_by_test_id("download-csv").click()
    download = info.value
    path = tmp_path / download.suggested_filename
    download.save_as(path)
    with open(path, encoding="utf-8-sig", newline="") as f:
        return download.suggested_filename, list(csv.DictReader(f))


@pytest.fixture
def admin_api(browser, ui):
    """An API session as the admin, in its own browser context (doesn't touch the test page's login)."""
    context = browser.new_context(base_url=ui["base_url"])
    assert context.request.post("/auth/login",
                                data={"username": ui["admin_user"], "password": ui["admin_password"]}).ok
    yield context.request
    context.close()


# ------------------------------------------------------------------------------
# TEST 30: Tester sees the green 'Download CSV' button
# Steps:    log in as the tester, look at the devices page header
# Expected: 'Download CSV' is visible, enabled and green (not an admin-only feature)
# ------------------------------------------------------------------------------
def test_download_csv_button_is_green_for_everyone(logged_in_page, ui, record):
    """'Download CSV' is a green button available to testers too"""
    record.expect("Button 'Download CSV' visible and enabled")
    record.expect(f"Background is green ({GREEN}); no 'Admin feature' tooltip")
    record.note(f"Logged in as {ui['user']}")

    button = logged_in_page.get_by_test_id("download-csv")
    expect(button).to_be_visible()
    expect(button).to_have_text("Download CSV")
    expect(button).to_have_css("background-color", GREEN)
    assert button.locator("xpath=..").get_attribute("data-tip") is None
    record.actual("Visible, enabled, green, no tooltip")


# ------------------------------------------------------------------------------
# TEST 31: Admin downloads the CSV
# Steps:    log in as admin, click 'Download CSV', open the file
# Expected: file qa-device-lab_devices_<admin>_<date>.csv with one row per device (retired included)
# ------------------------------------------------------------------------------
def test_admin_downloads_every_device(admin_page, ui, record, tmp_path):
    """Admin: the downloaded CSV has every device"""
    record.expect("File name qa-device-lab_devices_<admin>_<date>.csv")
    record.expect("Rows = every device in the lab (same IDs as the API)")
    record.note(f"Logged in as {ui['admin_user']}")

    name, rows = _download(admin_page, tmp_path)

    assert name.startswith(f"qa-device-lab_devices_{ui['admin_user']}_") and name.endswith(".csv")
    api_ids, page_no = set(), 1
    while True:
        data = admin_page.context.request.get(
            f"/devices?include_retired=true&page_size=100&page={page_no}").json()
        api_ids |= {d["id"] for d in data["items"]}
        if page_no * 100 >= data["total"]:
            break
        page_no += 1
    assert {int(r["ID"]) for r in rows} == api_ids
    record.actual(f"Downloaded {name}: {len(rows)} rows = {len(api_ids)} devices")


# ------------------------------------------------------------------------------
# TEST 32: Tester downloads the CSV
# Steps:    admin adds 2 devices; the tester checks out one; tester clicks 'Download CSV'
# Expected: the file has the device he checked out, not the other one, and nothing that isn't his
# ------------------------------------------------------------------------------
def test_tester_downloads_only_his_devices(logged_in_page, ui, record, tmp_path, admin_api):
    """Tester: the downloaded CSV has only the devices he holds or has booked"""
    tag = uuid.uuid4().hex[:5].upper()
    created = []
    for label in ("mine", "not-mine"):
        r = admin_api.post("/devices", data={"name": f"UI CSV {label} {tag}", "model": "iPhone 15", "platform": "iOS",
                                             "os_version": "18", "serial_number": f"UI-CSV-{label}-{tag}"})
        assert r.status == 201, r.text()
        created.append(r.json())
    mine, other = created
    record.expect(f"'{mine['name']}' (checked out by the tester) is in the file")
    record.expect(f"'{other['name']}' is not; every row is one of his devices")
    record.note(f"Logged in as {ui['user']}")

    page = logged_in_page
    assert page.context.request.post(f"/devices/{mine['id']}/checkout", data={"due_at": _iso(24)}).ok
    try:
        page.reload()
        name, rows = _download(page, tmp_path)
        ids = {int(r["ID"]) for r in rows}
        his = ({c["device_id"] for c in page.context.request.get("/me/devices").json()}
               | {b["device_id"] for b in page.context.request.get("/bookings/me").json()})
        assert name.startswith(f"qa-device-lab_devices_{ui['user']}_")
        assert mine["id"] in ids and other["id"] not in ids and ids == his
        record.actual(f"Downloaded {name}: {len(rows)} rows, exactly his devices")
    finally:
        page.context.request.post(f"/devices/{mine['id']}/return", data={"condition": "ok"})
        for device in created:                     # BR-9: a used device can't be deleted, so retire it
            if admin_api.delete(f"/devices/{device['id']}").status == 409:
                admin_api.post(f"/devices/{device['id']}/status", data={"status": "retired"})
