"""Fixtures for the Playwright UI tests (browser, pages, login).

Skipping, per-test records and the HTML report are shared with the BE suite and live in
tests/conftest.py. Normally you start the UI tests with:  python run_tests.py --ui
"""
import pytest
from playwright.sync_api import Page, expect, sync_playwright

from tests.conftest import run_state

expect.set_options(timeout=7_000)       # how long expect(...) waits for the page


@pytest.fixture(scope="session")
def ui(pytestconfig):
    """Run settings from the command line (see run_tests.py)."""
    return {
        "base_url": pytestconfig.getoption("--app-url").rstrip("/"),
        "user": pytestconfig.getoption("--app-user"),
        "password": pytestconfig.getoption("--app-password"),
        "browser": pytestconfig.getoption("--ui-browser"),
        "headed": pytestconfig.getoption("--ui-headed"),
        "slowmo": pytestconfig.getoption("--ui-slowmo"),
    }


@pytest.fixture(scope="session")
def browser(ui, pytestconfig):
    with sync_playwright() as p:
        b = getattr(p, ui["browser"]).launch(headless=not ui["headed"], slow_mo=ui["slowmo"])
        run_state(pytestconfig)[1]["browser"] = (f"{ui['browser'].capitalize()} {b.version}"
                                                 f"{' (headed)' if ui['headed'] else ' (headless)'}")
        yield b
        b.close()


@pytest.fixture
def page(browser, ui) -> Page:
    """A fresh browser context per test: no cookies or state shared between tests."""
    context = browser.new_context(base_url=ui["base_url"], viewport={"width": 1366, "height": 860})
    pg = context.new_page()
    yield pg
    context.close()


@pytest.fixture
def logged_in_page(page, ui) -> Page:
    """A page already logged in as the configured user (logs in through the API: fast)."""
    r = page.context.request.post("/auth/login", data={"username": ui["user"], "password": ui["password"]})
    assert r.ok, f"Could not log in as {ui['user']}: HTTP {r.status} {r.text()}"
    page.goto("/")
    return page
