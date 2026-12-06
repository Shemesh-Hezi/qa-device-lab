"""UI tests: the Devices list page (search, status tabs, summary cards, platform filter, Clear).

These tests read whatever data the app has right now (demo data or real use),
so they check rules ("every row shown is Available") rather than fixed numbers.
"""
import re
import uuid

import pytest
from playwright.sync_api import expect

from tests.ui.pages import STATUS_LABELS, DevicesPage

STATUSES = ["available", "booked", "checked_out", "broken", "retired"]

# summary card test-id  ->  (status filter it opens, label on the card)
CARDS = {
    "available": ("available", "Available"),
    "booked": ("booked", "Booked"),
    "checked-out": ("checked_out", "Checked out"),
    "broken": ("broken", "Broken"),
    "retired": ("retired", "Retired"),
}


# ------------------------------------------------------------------------------
# TEST 4: Search for a device by name
# Steps:    take the first device in the list, type its name in Search, press Enter
# Expected: that device is in the results, and every result matches the search text
# ------------------------------------------------------------------------------
def test_search_finds_device_by_name(logged_in_page, ui, record):
    """Search by device name shows that device, and only matching devices"""
    devices = DevicesPage(logged_in_page, ui["base_url"])
    names = devices.row_names()
    assert names, "There are no devices in the list to search for"
    term = names[0]
    record.expect(f"Searching '{term}' shows the device '{term}'")
    record.expect("Every row in the results contains the search text")

    devices.search(term)

    results = devices.row_names()
    assert term in results
    record.actual(f"Results ({len(results)}): {', '.join(results)}")

    not_matching = [t for t in devices.row_texts() if term.lower() not in t.lower()]
    assert not not_matching, f"Rows that don't match '{term}': {not_matching}"
    record.actual("All rows contain the search text")
    expect(devices.search_box).to_have_value(term)


# ------------------------------------------------------------------------------
# TEST 5: Search with text that matches nothing
# Steps:    search for random text
# Expected: empty table with the message "No devices match these filters." and "0 devices"
# ------------------------------------------------------------------------------
def test_search_with_no_match_shows_empty_state(logged_in_page, ui, record):
    """Search with text that matches nothing shows the empty state"""
    term = f"zz-no-such-device-{uuid.uuid4().hex[:6]}"
    record.expect("No rows in the table")
    record.expect("Message 'No devices match these filters.' and count '0 devices'")

    devices = DevicesPage(logged_in_page, ui["base_url"])
    devices.search(term)

    expect(devices.rows).to_have_count(0)
    expect(devices.empty_state).to_have_text("No devices match these filters.")
    expect(devices.result_count).to_have_text("0 devices")
    record.actual(f"0 rows, empty-state message shown, count label: '{devices.result_count.inner_text()}'")
    record.note(f"Search text: {term}")


# ------------------------------------------------------------------------------
# TEST 6-10: Status tabs (one test per tab)
# Steps:    click the status tab above the table (Available / Booked / Checked out / ...)
# Expected: the tab is selected, every row shows that status, and the device count
#           matches the number on the summary card for that status
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("status", STATUSES)
def test_status_tab_shows_only_devices_with_that_status(logged_in_page, ui, record, status):
    """Status tab '{status}' lists only devices with that status"""
    label = STATUS_LABELS[status]
    card = status.replace("_", "-")
    devices = DevicesPage(logged_in_page, ui["base_url"])
    card_value = devices.summary_card_value(card)
    record.expect(f"Tab '{label}' is selected")
    record.expect(f"Every row has the status badge '{label}'")
    record.expect(f"Device count = {card_value} (the '{label}' summary card)")

    devices.click_status_tab(status)

    expect(logged_in_page).to_have_url(f"{ui['base_url']}/?status={status}&platform=&q=")
    expect(logged_in_page.get_by_test_id(f"tab-{status}")).to_have_class(re.compile(r"\bon\b"))
    record.actual(f"Tab '{label}' selected")

    statuses = devices.row_statuses()
    wrong = [s for s in statuses if s != label]
    assert not wrong, f"Rows with another status: {wrong}"
    count = devices.count_from_label()
    assert count == card_value, f"List says {count} devices, the summary card says {card_value}"
    if count == 0:
        expect(devices.empty_state).to_be_visible()
        record.actual("0 devices: empty state shown")
    else:
        record.actual(f"{len(statuses)} rows on the page, all '{label}'; total {count} matches the card")
    if devices.has_more_pages():
        record.note("More than one page: rows checked on page 1, total checked from the count label")


# ------------------------------------------------------------------------------
# TEST 11-15: Summary cards at the top (one test per card)
# Steps:    read the number on the card, then click the card
# Expected: the list filters to that status, shows exactly that many devices,
#           and every row has that status
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("card", list(CARDS))
def test_summary_card_opens_matching_list(logged_in_page, ui, record, card):
    """Summary card '{card}' opens the list of exactly those devices"""
    status, label = CARDS[card]
    devices = DevicesPage(logged_in_page, ui["base_url"])
    value = devices.summary_card_value(card)
    record.expect(f"Clicking the '{label}' card filters the list to status '{status}'")
    record.expect(f"The list shows {value} devices (the number on the card), all '{label}'")

    devices.click_summary_card(card)

    expect(logged_in_page).to_have_url(f"{ui['base_url']}/?status={status}")
    record.actual(f"Opened {logged_in_page.url}")
    assert devices.count_from_label() == value
    statuses = devices.row_statuses()
    assert all(s == label for s in statuses), f"Unexpected statuses: {statuses}"
    record.actual(f"List shows {devices.count_from_label()} devices, all '{label}'")


# ------------------------------------------------------------------------------
# TEST 16: The 'Overdue' summary card
# Steps:    read the number on the Overdue card, then click it
# Expected: opens the Checked out list; the number of rows with an 'Overdue' badge
#           equals the number on the card
# ------------------------------------------------------------------------------
def test_overdue_card_opens_checked_out_list_with_overdue_devices(logged_in_page, ui, record):
    """Summary card 'Overdue' opens the checked-out list with that many overdue devices"""
    devices = DevicesPage(logged_in_page, ui["base_url"])
    value = devices.summary_card_value("overdue")
    record.expect("Clicking 'Overdue' opens the Checked out list")
    record.expect(f"{value} rows carry the 'Overdue' badge (the number on the card)")

    devices.click_summary_card("overdue")

    expect(logged_in_page).to_have_url(f"{ui['base_url']}/?status=checked_out")
    overdue = devices.overdue_badges()
    if devices.has_more_pages():
        assert overdue <= value
        record.note("More than one page: only page 1 counted")
    else:
        assert overdue == value, f"{overdue} overdue badges, the card says {value}"
    record.actual(f"Checked out list opened, {overdue} rows marked Overdue")


# ------------------------------------------------------------------------------
# TEST 17-18: Filter by platform (iOS, Android)
# Steps:    choose the platform in the 'All platforms' dropdown
# Expected: the dropdown shows the platform and every row is that platform
# ------------------------------------------------------------------------------
@pytest.mark.parametrize("platform", ["iOS", "Android"])
def test_platform_filter_shows_only_that_platform(logged_in_page, ui, record, platform):
    """Platform filter '{platform}' lists only {platform} devices"""
    record.expect(f"Dropdown shows '{platform}'")
    record.expect(f"Every row is a {platform} device (OS column starts with '{platform}')")

    devices = DevicesPage(logged_in_page, ui["base_url"])
    total_before = devices.count_from_label()
    devices.select_platform(platform)

    expect(devices.platform_select).to_have_value(platform)
    os_cells = devices.row_os_cells()
    wrong = [c for c in os_cells if not c.startswith(platform)]
    assert not wrong, f"Rows from another platform: {wrong}"
    assert devices.count_from_label() <= total_before
    record.actual(f"Dropdown = '{platform}', {len(os_cells)} rows, all {platform}: "
                  f"{', '.join(os_cells) or 'no devices'}")


# ------------------------------------------------------------------------------
# TEST 19: The 'Clear' link removes the platform filter
# Steps:    note the total, filter by iOS, then click 'Clear'
# Expected: back to all devices: dropdown 'All platforms', same total as before,
#           and the Clear link is gone
# ------------------------------------------------------------------------------
def test_clear_link_removes_platform_filter(logged_in_page, ui, record):
    """'Clear' after filtering by platform shows all devices again"""
    devices = DevicesPage(logged_in_page, ui["base_url"])
    total = devices.count_from_label()
    record.expect("'Clear' appears after choosing a platform")
    record.expect(f"After Clear: dropdown 'All platforms', {total} devices again, 'Clear' hidden")

    devices.select_platform("iOS")
    filtered = devices.count_from_label()
    expect(devices.clear_link).to_be_visible()
    record.actual(f"Filtered to iOS: {filtered} devices, 'Clear' visible")

    devices.clear_filters()

    expect(logged_in_page).to_have_url(f"{ui['base_url']}/")
    expect(devices.platform_select).to_have_value("")
    assert devices.count_from_label() == total
    expect(devices.clear_link).to_have_count(0)
    record.actual(f"After Clear: dropdown 'All platforms', {devices.count_from_label()} devices, 'Clear' hidden")
