import re

from playwright.sync_api import Page

# Status value in the URL/API  ->  text on the badge in the table
STATUS_LABELS = {
    "available": "Available",
    "booked": "Booked",
    "checked_out": "Checked out",
    "broken": "Broken",
    "retired": "Retired",
}


class DevicesPage:
    """The Devices list: summary cards, search, status tabs, platform filter, table."""

    def __init__(self, page: Page, base_url: str):
        self.page = page
        self.base_url = base_url
        self.search_box = page.get_by_test_id("search")
        self.platform_select = page.get_by_test_id("platform-filter")
        self.clear_link = page.get_by_test_id("clear-filters")
        self.result_count = page.get_by_test_id("result-count")
        self.rows = page.get_by_test_id("device-row")
        self.empty_state = page.get_by_test_id("empty-state")
        self.new_device_button = page.get_by_test_id("new-device")

    def open(self, query: str = "") -> "DevicesPage":
        self.page.goto(f"{self.base_url}/{('?' + query) if query else ''}")
        return self

    # ---- actions ----
    def search(self, text: str) -> None:
        self.search_box.fill(text)
        self.search_box.press("Enter")
        self.page.wait_for_load_state()

    def click_status_tab(self, status: str) -> None:
        """status: '' for All, or available / booked / checked_out / broken / retired."""
        self.page.get_by_test_id(f"tab-{status or 'all'}").click()
        self.page.wait_for_load_state()

    def click_summary_card(self, card: str) -> None:
        """card: available / booked / checked-out / overdue / broken / retired."""
        self.page.get_by_test_id(f"stat-{card}").click()
        self.page.wait_for_load_state()

    def select_platform(self, platform: str) -> None:
        """platform: 'iOS', 'Android', or '' for all. The page reloads on change."""
        with self.page.expect_navigation():
            self.platform_select.select_option(platform)

    def clear_filters(self) -> None:
        self.clear_link.click()
        self.page.wait_for_load_state()

    # ---- admin-only controls ----
    def delete_button(self, device_name: str):
        row = self.page.get_by_test_id("device-row").filter(has_text=device_name)
        return row.get_by_test_id("delete-device")

    def tooltip_of(self, button) -> str:
        """The tooltip text shown on hover (the wrapper span carries it in data-tip)."""
        return button.locator("xpath=..").get_attribute("data-tip") or ""

    def confirm_dialog(self):
        return self.page.get_by_test_id("confirm-modal")

    def open_new_device_form(self) -> "DeviceForm":
        self.new_device_button.click()
        form = DeviceForm(self.page)
        form.modal.wait_for(state="visible")
        return form

    # ---- reading the page ----
    def summary_card_value(self, card: str) -> int:
        return int(self.page.get_by_test_id(f"stat-{card}").locator(".value").inner_text())

    def count_from_label(self) -> int:
        """'12 devices' -> 12 (the total across all pages)."""
        return int(re.match(r"\d+", self.result_count.inner_text()).group())

    def row_count(self) -> int:
        return self.rows.count()

    def row_statuses(self) -> list[str]:
        return [r.get_by_test_id("status-badge").inner_text().strip() for r in self.rows.all()]

    def row_names(self) -> list[str]:
        return [r.get_by_test_id("device-name").inner_text().strip() for r in self.rows.all()]

    def row_texts(self) -> list[str]:
        return [r.inner_text() for r in self.rows.all()]

    def row_os_cells(self) -> list[str]:
        """The OS column, e.g. 'iOS 18.1' or 'Android 14'."""
        return [r.get_by_test_id("device-os").inner_text().strip() for r in self.rows.all()]

    def overdue_badges(self) -> int:
        return self.page.get_by_test_id("overdue-badge").count()

    def has_more_pages(self) -> bool:
        return int(self.page.get_by_test_id("pager").get_attribute("data-pages")) > 1


class DeviceForm:
    """The 'New device' modal."""

    def __init__(self, page: Page):
        self.page = page
        self.modal = page.get_by_test_id("device-modal")
        self.save_button = page.get_by_test_id("device-save")
        self.cancel_button = page.get_by_test_id("device-cancel")

    def fill(self, data: dict) -> None:
        self.page.get_by_test_id("field-name").fill(data["name"])
        self.page.get_by_test_id("field-model").fill(data["model"])
        self.page.get_by_test_id("field-platform").select_option(data["platform"])
        self.page.get_by_test_id("field-os").fill(data["os_version"])
        self.page.get_by_test_id("field-serial").fill(data["serial_number"])
        self.page.get_by_test_id("field-location").fill(data.get("location", ""))
        self.page.get_by_test_id("field-notes").fill(data.get("notes", ""))

    def save(self) -> None:
        self.save_button.click()

    def cancel(self) -> None:
        self.cancel_button.click()
