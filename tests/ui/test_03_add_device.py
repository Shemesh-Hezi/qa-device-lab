"""UI tests: adding a device through the 'New device' form (an admin feature, so these log in as the admin)."""
import random
import re
import uuid

from playwright.sync_api import expect

from tests.ui.pages import DevicePage, DevicesPage


def random_device() -> dict:
    """A valid device with random values; the serial is unique so the test can find it again."""
    platform, model, os_version = random.choice([
        ("iOS", "iPhone 15", "18.1"), ("iOS", "iPhone 16 Pro", "18.2"), ("iOS", "iPad Air", "17.6"),
        ("Android", "Google Pixel 9", "15"), ("Android", "Samsung Galaxy S24", "14"),
    ])
    tag = uuid.uuid4().hex[:6].upper()
    return {
        "name": f"UI Test {model} {tag}",
        "model": model,
        "platform": platform,
        "os_version": os_version,
        "serial_number": f"UI-{tag}",
        "location": "UI test shelf",
        "notes": "Created by the Playwright UI tests",
    }


# ------------------------------------------------------------------------------
# TEST 20: Fill in the 'New device' form, then click Cancel
# Steps:    click 'New device', fill every field with random data, click Cancel
# Expected: the form closes and NO device was added (searching its serial finds nothing)
# ------------------------------------------------------------------------------
def test_add_device_then_cancel_does_not_add_it(admin_page, ui, record):
    """Fill in a new random device and click Cancel: the device is not added"""
    data = random_device()
    record.expect("The 'New device' form closes")
    record.expect(f"No device with serial {data['serial_number']} exists afterwards")

    devices = DevicesPage(admin_page, ui["base_url"])
    total_before = devices.count_from_label()
    form = devices.open_new_device_form()
    form.fill(data)
    form.cancel()

    expect(form.modal).to_be_hidden()
    record.actual("Form closed")

    devices.search(data["serial_number"])
    expect(devices.rows).to_have_count(0)
    devices.open()
    assert devices.count_from_label() == total_before
    record.actual(f"Search for {data['serial_number']} found nothing; total still {total_before}")
    record.note(f"Random device: {data['name']} ({data['platform']} {data['os_version']})")


# ------------------------------------------------------------------------------
# TEST 21: Fill in the 'New device' form, then click Save
# Steps:    click 'New device', fill every field with random data, click 'Add device'
# Expected: the new device's page opens with a 'Device added' message, the right name
#           and serial, status Available; and it shows up when searching the list
# ------------------------------------------------------------------------------
def test_add_device_then_save_adds_it(admin_page, ui, record):
    """Fill in a new random device and click Save: the device is added"""
    data = random_device()
    record.expect("Message 'Device added' and the new device's page opens")
    record.expect(f"Page shows name '{data['name']}', serial {data['serial_number']}, status Available")
    record.expect("The device is found when searching the list by its serial")

    devices = DevicesPage(admin_page, ui["base_url"])
    total_before = devices.count_from_label()
    form = devices.open_new_device_form()
    form.fill(data)
    form.save()

    device = DevicePage(admin_page)
    expect(admin_page).to_have_url(re.compile(r"/devices/\d+/view$"))
    expect(device.title).to_have_text(data["name"])
    expect(device.toast_ok).to_have_text("Device added")
    record.actual(f"Opened {admin_page.url} with message 'Device added'")

    expect(device.serial).to_have_text(data["serial_number"])
    expect(device.status_badge).to_have_text("Available")
    record.actual(f"Name '{device.title.inner_text()}', serial {device.serial.inner_text()}, status Available")

    devices.open()
    assert devices.count_from_label() == total_before + 1
    devices.search(data["serial_number"])
    expect(devices.rows).to_have_count(1)
    expect(devices.rows.first.get_by_test_id("device-name")).to_have_text(data["name"])
    record.actual(f"Found by serial in the list; total went from {total_before} to {total_before + 1}")
    record.note("This test adds a real device to the app under test (name starts with 'UI Test')")
