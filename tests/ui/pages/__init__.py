"""Page Objects: each class knows one page's locators and actions.
Tests use these, so a UI change is fixed in one place, not in every test."""
from tests.ui.pages.device_page import DevicePage
from tests.ui.pages.devices_page import STATUS_LABELS, DeviceForm, DevicesPage
from tests.ui.pages.login_page import LoginPage

__all__ = ["STATUS_LABELS", "DeviceForm", "DevicePage", "DevicesPage", "LoginPage"]
