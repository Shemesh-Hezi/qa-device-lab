from playwright.sync_api import Page


class DevicePage:
    """A single device's page: /devices/{id}/view."""

    def __init__(self, page: Page):
        self.page = page
        self.title = page.get_by_test_id("device-title")
        self.status_badge = page.get_by_test_id("status-badge")
        self.serial = page.get_by_test_id("detail-serial")
        self.toast_ok = page.locator("#toast[data-testid='toast-ok']")
