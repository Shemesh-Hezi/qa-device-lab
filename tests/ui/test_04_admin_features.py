"""UI tests: admin-only features (BR-10).

Testers (hezi-qa, dana-qa) see 'New device', the delete X and 'Retire' greyed out, with an
'Admin feature' tooltip. The admin can delete a device after confirming 'Are you sure?'.
Mark broken stays open to everyone.
"""
import uuid

import pytest
from playwright.sync_api import expect

from tests.ui.pages import DevicesPage


@pytest.fixture
def scratch_device(browser, ui) -> dict:
    """A fresh device with no history (so it can be deleted), created through the API as admin.

    Uses its own browser context, so the admin login here never replaces the test page's login.
    """
    context = browser.new_context(base_url=ui["base_url"])
    api = context.request
    assert api.post("/auth/login", data={"username": ui["admin_user"], "password": ui["admin_password"]}).ok
    tag = uuid.uuid4().hex[:6].upper()
    data = {"name": f"UI Delete Test {tag}", "model": "Google Pixel 9", "platform": "Android",
            "os_version": "15", "serial_number": f"UI-DEL-{tag}", "location": "UI test shelf"}
    r = api.post("/devices", data=data)
    assert r.status == 201, r.text()
    device = r.json()
    yield device
    api.delete(f"/devices/{device['id']}")          # no-op if the test already deleted it
    context.close()


# ------------------------------------------------------------------------------
# TEST 22: Tester sees 'New device' greyed out, with the 'Admin feature' tooltip
# Steps:    log in as the tester, hover 'New device', click it
# Expected: button disabled, tooltip 'Admin feature', the form does NOT open
# ------------------------------------------------------------------------------
def test_tester_sees_new_device_disabled(logged_in_page, ui, record):
    """Tester: 'New device' is greyed out with an 'Admin feature' tooltip and does nothing"""
    record.expect("'New device' is disabled (aria-disabled=true)")
    record.expect("Hover shows the tooltip 'Admin feature'")
    record.expect("Clicking it does not open the form")
    record.note(f"Logged in as {ui['user']}")

    devices = DevicesPage(logged_in_page, ui["base_url"])
    button = devices.new_device_button
    expect(button).to_have_attribute("aria-disabled", "true")
    button.hover()
    assert devices.tooltip_of(button) == "Admin feature"
    button.click(force=True)
    expect(logged_in_page.get_by_test_id("device-modal")).to_be_hidden()
    record.actual("Disabled, tooltip 'Admin feature', form stayed closed")


# ------------------------------------------------------------------------------
# TEST 23: Tester sees every delete X greyed out, with the tooltip
# Steps:    log in as the tester, look at the delete column
# Expected: every X is disabled with 'Admin feature'; clicking one opens no prompt
# ------------------------------------------------------------------------------
def test_tester_sees_delete_disabled(logged_in_page, ui, record):
    """Tester: the delete X on each row is greyed out with an 'Admin feature' tooltip"""
    record.expect("Every delete X is disabled, tooltip 'Admin feature'")
    record.expect("Clicking an X opens no 'Are you sure?' prompt")

    devices = DevicesPage(logged_in_page, ui["base_url"])
    buttons = logged_in_page.get_by_test_id("delete-device")
    count = buttons.count()
    assert count > 0
    for i in range(count):
        expect(buttons.nth(i)).to_have_attribute("aria-disabled", "true")
        assert devices.tooltip_of(buttons.nth(i)) == "Admin feature"
    buttons.first.click(force=True)
    expect(devices.confirm_dialog()).to_be_hidden()
    record.actual(f"{count} delete buttons, all disabled with the tooltip; no prompt opened")


# ------------------------------------------------------------------------------
# TEST 24: Tester sees 'Retire' greyed out, but 'Mark broken' is enabled
# Steps:    open an available device's page as the tester
# Expected: Retire disabled with 'Admin feature'; Mark broken enabled
# ------------------------------------------------------------------------------
def test_tester_retire_disabled_mark_broken_enabled(logged_in_page, ui, record, scratch_device):
    """Tester: 'Retire' is an admin feature, 'Mark broken' is open to everyone"""
    record.expect("'Retire' disabled, tooltip 'Admin feature'")
    record.expect("'Mark broken' enabled")

    logged_in_page.goto(f"/devices/{scratch_device['id']}/view")
    retire = logged_in_page.get_by_test_id("retire")
    expect(retire).to_have_attribute("aria-disabled", "true")
    assert retire.locator("xpath=..").get_attribute("data-tip") == "Admin feature"
    broken = logged_in_page.get_by_test_id("mark-broken")
    expect(broken).to_be_enabled()
    expect(broken).not_to_have_attribute("aria-disabled", "true")
    record.actual("Retire disabled with the tooltip; Mark broken enabled")


# ------------------------------------------------------------------------------
# TEST 25: Admin clicks X, then 'No'
# Steps:    log in as admin, click the X of a fresh device, click No
# Expected: 'Are you sure?' prompt naming the device; after No it closes and the device stays
# ------------------------------------------------------------------------------
def test_admin_delete_then_no_keeps_device(admin_page, ui, record, scratch_device):
    """Admin: X shows 'Are you sure?'; clicking No keeps the device"""
    name = scratch_device["name"]
    record.expect(f"Prompt 'Are you sure?' naming '{name}'")
    record.expect("After No: prompt closes, device still listed")

    devices = DevicesPage(admin_page, ui["base_url"])
    devices.search(scratch_device["serial_number"])
    devices.delete_button(name).click()
    dialog = devices.confirm_dialog()
    expect(dialog).to_be_visible()
    expect(admin_page.get_by_test_id("confirm-title")).to_have_text("Are you sure?")
    expect(dialog).to_contain_text(name)
    admin_page.get_by_test_id("confirm-no").click()
    expect(dialog).to_be_hidden()
    expect(admin_page.get_by_test_id("device-row").filter(has_text=name)).to_have_count(1)
    record.actual("Prompt shown with the name; after No the device is still listed")


# ------------------------------------------------------------------------------
# TEST 26: Admin clicks X, then 'Yes'
# Steps:    log in as admin, click the X of a fresh device, click Yes
# Expected: 'Device deleted' message; the device is gone from the list and the API (404)
# ------------------------------------------------------------------------------
def test_admin_delete_then_yes_deletes_device(admin_page, ui, record, scratch_device):
    """Admin: X then Yes deletes the device"""
    name = scratch_device["name"]
    record.expect("Message 'Device deleted'")
    record.expect("Device no longer listed; GET /devices/{id} returns 404")

    devices = DevicesPage(admin_page, ui["base_url"])
    devices.search(scratch_device["serial_number"])
    devices.delete_button(name).click()
    admin_page.get_by_test_id("confirm-yes").click()
    expect(admin_page.get_by_text("Device deleted")).to_be_visible()
    devices.search(scratch_device["serial_number"])
    expect(admin_page.get_by_test_id("device-row").filter(has_text=name)).to_have_count(0)
    assert admin_page.context.request.get(f"/devices/{scratch_device['id']}").status == 404
    record.actual("'Device deleted' shown; device gone (API 404)")
