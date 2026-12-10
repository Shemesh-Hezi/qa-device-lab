"""Fixtures for the BE tests: REST API calls over HTTP to a RUNNING app (like Postman).

Skipping, per-test records and the HTML report are shared with the UI suite and live in
tests/conftest.py. Normally you start the BE tests with:  python run_tests.py --be
"""
import uuid

import httpx
import pytest


@pytest.fixture(scope="session")
def be(pytestconfig):
    """Run settings from the command line (see run_tests.py)."""
    return {
        "base_url": pytestconfig.getoption("--app-url").rstrip("/"),
        "user": pytestconfig.getoption("--app-user"),
        "password": pytestconfig.getoption("--app-password"),
        "admin_user": pytestconfig.getoption("--app-admin-user"),
        "admin_password": pytestconfig.getoption("--app-admin-password"),
    }


def _logged_in_client(base_url: str, username: str, password: str) -> httpx.Client:
    client = httpx.Client(base_url=base_url, timeout=60)     # 60s: a sleeping free server wakes slowly
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, f"Could not log in as {username}: HTTP {r.status_code} {r.text}"
    client.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return client


@pytest.fixture(scope="session")
def api(be) -> httpx.Client:
    """HTTP client logged in as the TESTER (--user, default hezi-qa), shared by all BE tests."""
    client = _logged_in_client(be["base_url"], be["user"], be["password"])
    yield client
    client.close()


@pytest.fixture(scope="session")
def admin_api(be) -> httpx.Client:
    """HTTP client logged in as the ADMIN (--admin-user, default admin): for add / delete / retire."""
    client = _logged_in_client(be["base_url"], be["admin_user"], be["admin_password"])
    yield client
    client.close()


@pytest.fixture
def new_device_payload() -> dict:
    """A valid new device with a unique serial, so tests never clash with existing data."""
    tag = uuid.uuid4().hex[:6].upper()
    return {
        "name": f"BE Test Phone {tag}",
        "model": "Google Pixel 9",
        "platform": "Android",
        "os_version": "15",
        "serial_number": f"BE-{tag}",
        "location": "BE test shelf",
        "notes": "Created by the BE API tests",
    }


@pytest.fixture
def cleanup(admin_api):
    """Collects ids of devices a test created and removes them afterwards (as admin), even if the test failed.

    A device that was checked out or booked can't be deleted (BR-9), so it is retired instead.
    """
    created: list[int] = []
    yield created
    for device_id in created:
        if admin_api.delete(f"/devices/{device_id}").status_code == 409:
            admin_api.post(f"/devices/{device_id}/status", json={"status": "retired"})
