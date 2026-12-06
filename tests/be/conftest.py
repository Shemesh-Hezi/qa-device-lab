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
    }


@pytest.fixture(scope="session")
def api(be) -> httpx.Client:
    """An HTTP client already logged in (Bearer token), shared by all BE tests."""
    with httpx.Client(base_url=be["base_url"], timeout=60) as client:   # 60s: a sleeping free server wakes slowly
        r = client.post("/auth/login", json={"username": be["user"], "password": be["password"]})
        assert r.status_code == 200, f"Could not log in as {be['user']}: HTTP {r.status_code} {r.text}"
        client.headers["Authorization"] = f"Bearer {r.json()['token']}"
        yield client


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
def cleanup(api):
    """Collects ids of devices a test created and deletes them afterwards, even if the test failed."""
    created: list[int] = []
    yield created
    for device_id in created:
        api.delete(f"/devices/{device_id}")
