"""Login, logout and access to protected endpoints."""
import pytest
from freezegun import freeze_time

from tests.factories import make_user

pytestmark = pytest.mark.api


def test_login_returns_token_user_and_cookie(anon_client, tester):
    r = anon_client.post("/auth/login", json={"username": "hezi-qa", "password": "Secret123"})
    assert r.status_code == 200
    body = r.json()
    assert body["token"] and body["token_type"] == "bearer"
    assert body["expires_in"] > 0
    assert body["user"] == {"id": tester.id, "username": "hezi-qa", "role": "tester"}
    assert "session" in r.cookies


def test_cookie_from_login_is_enough_to_call_the_api(anon_client, tester):
    anon_client.post("/auth/login", json={"username": "hezi-qa", "password": "Secret123"})
    assert anon_client.get("/auth/me").json()["username"] == "hezi-qa"


@pytest.mark.parametrize("username, password", [
    ("hezi-qa", "wrong-password"),
    ("nobody", "Secret123"),
    ("HEZI", "Secret123"),            # usernames are case-sensitive
])
def test_bad_credentials_get_the_same_401(anon_client, tester, username, password):
    r = anon_client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert r.json()["error"]["message"] == "Wrong username or password"


def test_inactive_user_cannot_log_in(anon_client, db):
    make_user(db, "gone", "Secret123", is_active=False)
    r = anon_client.post("/auth/login", json={"username": "gone", "password": "Secret123"})
    assert r.status_code == 401


@pytest.mark.parametrize("payload", [{}, {"username": "hezi-qa"}, {"username": "", "password": "x"}])
def test_login_validation(anon_client, payload):
    r = anon_client.post("/auth/login", json=payload)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("method, url", [
    ("GET", "/devices"), ("POST", "/devices"), ("GET", "/devices/1"), ("PATCH", "/devices/1"),
    ("DELETE", "/devices/1"), ("POST", "/devices/1/checkout"), ("POST", "/devices/1/return"),
    ("POST", "/devices/1/status"),
    ("POST", "/bookings"), ("DELETE", "/bookings/1"), ("GET", "/bookings/me"), ("GET", "/me/devices"),
    ("GET", "/auth/me"),
])
def test_protected_endpoints_need_login(anon_client, method, url):
    r = anon_client.request(method, url, json={})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_garbage_token_is_rejected(anon_client):
    r = anon_client.get("/devices", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401


def test_logout_kills_the_token(client):
    assert client.get("/auth/me").status_code == 200
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_session_expires(anon_client, tester):
    with freeze_time("2030-01-01 10:00:00") as clock:
        token = anon_client.post("/auth/login", json={"username": "hezi-qa", "password": "Secret123"}).json()["token"]
        anon_client.cookies.clear()
        headers = {"Authorization": f"Bearer {token}"}
        assert anon_client.get("/auth/me", headers=headers).status_code == 200
        clock.tick(12 * 3600 + 1)        # default SESSION_HOURS = 12
        assert anon_client.get("/auth/me", headers=headers).status_code == 401


def test_health_is_public(anon_client):
    assert anon_client.get("/health").json() == {"status": "ok"}
