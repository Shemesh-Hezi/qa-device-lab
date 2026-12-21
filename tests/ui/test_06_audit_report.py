"""UI tests: the Audit Report button, its date range dialog and the HTML report (FR-5, BR-12).

The tester books and edits a device in the browser, then opens the Audit Report and must find those
events with the right before / after values. The admin's report shows every user's events.
"""
import uuid

import pytest
from playwright.sync_api import expect


@pytest.fixture
def admin_api(browser, ui):
    """An API session as the admin in its own browser context (the test page's login is untouched)."""
    context = browser.new_context(base_url=ui["base_url"])
    assert context.request.post("/auth/login",
                                data={"username": ui["admin_user"], "password": ui["admin_password"]}).ok
    yield context.request
    context.close()


@pytest.fixture
def scratch_device(admin_api) -> dict:
    """A fresh device for one test; retired afterwards (BR-9: a used device can't be deleted)."""
    tag = uuid.uuid4().hex[:5].upper()
    r = admin_api.post("/devices", data={"name": f"UI Audit {tag}", "model": "Pixel 9", "platform": "Android",
                                         "os_version": "15", "serial_number": f"UI-AUD-{tag}", "location": "Shelf U"})
    assert r.status == 201, r.text()
    device = r.json()
    yield device
    if admin_api.delete(f"/devices/{device['id']}").status == 409:
        admin_api.post(f"/devices/{device['id']}/status", data={"status": "retired"})


def _local_dates(page) -> tuple[str, str]:
    """Yesterday and today in the browser's time zone, as YYYY-MM-DD."""
    return tuple(page.evaluate("""() => {
        const pad = n => String(n).padStart(2, '0');
        const f = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
        const t = new Date();
        return [f(new Date(t.getTime() - 86400000)), f(t)]; }"""))


def _open_report(page):
    """Audit Report button -> dialog (defaults) -> Generate -> the report in a new tab."""
    page.get_by_test_id("audit-report-button").click()
    with page.expect_popup() as popup:
        page.get_by_test_id("audit-generate").click()
    report = popup.value
    report.wait_for_load_state()
    return report


def _rows_for(report, item_text: str):
    return report.get_by_test_id("audit-row").filter(has_text=item_text)


# ------------------------------------------------------------------------------
# TEST 33: 'Audit Report' button for every user
# Steps:    log in as the tester, then as the admin
# Expected: the 'Audit Report' button is visible and enabled for both
# ------------------------------------------------------------------------------
def test_audit_button_for_tester_and_admin(logged_in_page, browser, ui, record):
    """'Audit Report' button is available to testers and to the admin"""
    record.expect("Tester: 'Audit Report' visible and enabled")
    record.expect("Admin: 'Audit Report' visible and enabled")

    expect(logged_in_page.get_by_test_id("audit-report-button")).to_have_text("Audit Report")
    expect(logged_in_page.get_by_test_id("audit-report-button")).to_be_enabled()
    context = browser.new_context(base_url=ui["base_url"])
    admin = context.new_page()
    admin.context.request.post("/auth/login", data={"username": ui["admin_user"], "password": ui["admin_password"]})
    admin.goto("/")
    expect(admin.get_by_test_id("audit-report-button")).to_be_enabled()
    context.close()
    record.actual("Button shown and enabled for both users")


# ------------------------------------------------------------------------------
# TEST 34: Date range dialog with defaults
# Steps:    click 'Audit Report'
# Expected: the dialog opens with From = yesterday and To = today; no future date can be picked
# ------------------------------------------------------------------------------
def test_dialog_defaults_yesterday_to_today(logged_in_page, record):
    """Clicking 'Audit Report' opens the date range, From = yesterday, To = today"""
    page = logged_in_page
    yesterday, today = _local_dates(page)
    record.expect(f"Dialog opens; From = {yesterday}, To = {today}; max date = {today}")

    page.get_by_test_id("audit-report-button").click()

    expect(page.get_by_test_id("audit-modal")).to_be_visible()
    expect(page.get_by_test_id("audit-dialog-from")).to_have_value(yesterday)
    expect(page.get_by_test_id("audit-dialog-to")).to_have_value(today)
    expect(page.get_by_test_id("audit-dialog-to")).to_have_attribute("max", today)
    record.actual(f"From = {yesterday}, To = {today}, max = {today}")


# ------------------------------------------------------------------------------
# TEST 35: 'To' earlier than 'From' is blocked
# Steps:    set From = today, To = yesterday, click Generate
# Expected: message "'To' can't be earlier than 'From'"; no report opens
# ------------------------------------------------------------------------------
def test_to_earlier_than_from_shows_error(logged_in_page, record):
    """'To' earlier than 'From' shows a message and does not open the report"""
    page = logged_in_page
    yesterday, today = _local_dates(page)
    record.expect("Message: 'To' can't be earlier than 'From'")
    record.expect("No new tab opens")

    page.get_by_test_id("audit-report-button").click()
    page.get_by_test_id("audit-dialog-from").fill(today)
    page.get_by_test_id("audit-dialog-to").fill(yesterday)
    pages_before = len(page.context.pages)
    page.get_by_test_id("audit-generate").click()

    expect(page.get_by_test_id("audit-dialog-error")).to_have_text("'To' can't be earlier than 'From'")
    page.wait_for_timeout(500)
    assert len(page.context.pages) == pages_before
    record.actual("Message shown, no report opened")


# ------------------------------------------------------------------------------
# TEST 36: Tester edits a device -> it is in his Audit Report
# Steps:    as the tester, edit the device's location in the UI, then open the Audit Report
# Expected: 'Device edited' row by the tester: Location, before = old value, after = new value
# ------------------------------------------------------------------------------
def test_tester_edit_appears_in_audit_report(logged_in_page, ui, record, scratch_device):
    """Tester edits a device in the UI: the Audit Report shows it with before and after"""
    page, new_location = logged_in_page, f"Audit shelf {uuid.uuid4().hex[:4].upper()}"
    record.expect(f"Report row 'Device edited' by {ui['user']} for {scratch_device['name']}")
    record.expect(f"Location: before 'Shelf U', after '{new_location}'")

    page.goto(f"/devices/{scratch_device['id']}/view")
    page.get_by_test_id("edit-device").click()
    page.get_by_test_id("field-location").fill(new_location)
    page.get_by_test_id("device-save").click()
    expect(page.get_by_text("Device updated")).to_be_visible()
    report = _open_report(page)

    row = _rows_for(report, scratch_device["name"]).first
    expect(row.get_by_test_id("audit-event")).to_have_text("Device edited")
    expect(row.get_by_test_id("audit-user")).to_have_text(ui["user"])
    expect(row.get_by_test_id("audit-field")).to_have_text("Location")
    expect(row.get_by_test_id("audit-before")).to_have_text("Shelf U")
    expect(row.get_by_test_id("audit-after")).to_have_text(new_location)
    report.close()
    record.actual(f"Row found: Device edited by {ui['user']}, Location 'Shelf U' -> '{new_location}'")


# ------------------------------------------------------------------------------
# TEST 37: Tester books a device -> it is in his Audit Report
# Steps:    as the tester, book the device in the UI (default: from now, 4 hours), open the Audit Report
# Expected: 'Booked' event by the tester for that device, 'Booked by' after = the tester
# ------------------------------------------------------------------------------
def test_tester_booking_appears_in_audit_report(logged_in_page, ui, record, scratch_device, admin_api):
    """Tester books a device in the UI: the Audit Report shows the booking"""
    page = logged_in_page
    record.expect(f"Report event 'Booked' by {ui['user']} for {scratch_device['name']}")
    record.expect(f"'Booked by' after = {ui['user']}; 'Booked from' and 'Booked until' filled in")

    page.goto(f"/devices/{scratch_device['id']}/view")
    page.get_by_test_id("booking-submit").click()
    expect(page.get_by_text("Booking created")).to_be_visible()
    report = _open_report(page)

    first = _rows_for(report, scratch_device["name"]).first
    expect(first.get_by_test_id("audit-event")).to_have_text("Booked")
    expect(first.get_by_test_id("audit-user")).to_have_text(ui["user"])
    rows = report.locator(f'[data-event-id="{first.get_attribute("data-event-id")}"]')   # one row per field
    fields = rows.get_by_test_id("audit-field").all_inner_texts()
    afters = rows.get_by_test_id("audit-after").all_inner_texts()
    assert fields[:3] == ["Booked by", "Booked from", "Booked until"] and afters[0] == ui["user"]
    assert afters[1] and afters[2]
    report.close()
    for b in page.context.request.get("/bookings/me").json():          # free the device again
        if b["device_id"] == scratch_device["id"]:
            page.context.request.delete(f"/bookings/{b['id']}")
    record.actual(f"Row found: Booked by {ui['user']}, {afters[1]} -> {afters[2]}")


# ------------------------------------------------------------------------------
# TEST 38: Who sees what (BR-12)
# Steps:    the tester edits a device; open the report as the admin, then as the tester
# Expected: admin: scope 'All users', the tester's edit is there; tester: scope 'Only your own events',
#           every row is the tester's (no admin events)
# ------------------------------------------------------------------------------
def test_admin_sees_all_tester_sees_own(logged_in_page, browser, ui, record, scratch_device):
    """Admin's report shows every user's events; the tester's report only his own"""
    page = logged_in_page
    record.expect("Admin report: scope 'All users', includes the tester's edit")
    record.expect(f"Tester report: scope 'Only your own events', every row by {ui['user']}")

    page.context.request.patch(f"/devices/{scratch_device['id']}", data={"notes": "UI audit visibility check"})
    tester_report = _open_report(page)
    expect(tester_report.get_by_test_id("audit-scope")).to_have_text("Only your own events")
    tester_users = set(tester_report.get_by_test_id("audit-user").all_inner_texts())
    assert tester_users <= {ui["user"]}
    tester_report.close()

    context = browser.new_context(base_url=ui["base_url"])
    admin = context.new_page()
    admin.context.request.post("/auth/login", data={"username": ui["admin_user"], "password": ui["admin_password"]})
    admin.goto("/")
    admin_report = _open_report(admin)
    expect(admin_report.get_by_test_id("audit-scope")).to_have_text("All users")
    row = _rows_for(admin_report, scratch_device["name"]).filter(has_text="Device edited").first
    expect(row.get_by_test_id("audit-user")).to_have_text(ui["user"])
    admin_users = set(admin_report.get_by_test_id("audit-user").all_inner_texts())
    context.close()
    assert ui["admin_user"] in admin_users and ui["user"] in admin_users
    record.actual(f"Tester sees users {sorted(tester_users)}; admin sees users {sorted(admin_users)}")


# ------------------------------------------------------------------------------
# TEST 39: Newest first
# Steps:    open the report
# Expected: the 'Date & time' column is in descending order
# ------------------------------------------------------------------------------
def test_report_is_sorted_newest_first(logged_in_page, record, scratch_device):
    """The Audit Report lists events newest first"""
    page = logged_in_page
    record.expect("Date & time values are in descending order")

    for location in ("Sort A", "Sort B"):
        page.context.request.patch(f"/devices/{scratch_device['id']}", data={"location": location})
    report = _open_report(page)
    times = report.locator("tr.first td:nth-child(2)").all_inner_texts()
    first = _rows_for(report, scratch_device["name"]).first

    assert times == sorted(times, reverse=True) and len(times) >= 2
    expect(first.get_by_test_id("audit-after")).to_have_text("Sort B")
    report.close()
    record.actual(f"{len(times)} events in descending order; newest is the 'Sort B' edit")
