"""UI tests: login page.

Each test checks two things: what the user sees, and that the app really did
(or did not) log the user in, by asking the API who is logged in (/auth/me).
"""
import uuid

from playwright.sync_api import expect

from tests.ui.pages import LoginPage

ERROR_TEXT = "Wrong username or password"


def _who_is_logged_in(page) -> str | None:
    """Ask the app who this browser is logged in as. None = not logged in."""
    r = page.context.request.get("/auth/me")
    return r.json()["username"] if r.ok else None


# ------------------------------------------------------------------------------
# TEST 1: Login with a username that doesn't exist
# Steps:    open /login, type an unknown username + a valid password, click Log in
# Expected: error "Wrong username or password", user stays on /login, NOT logged in
# ------------------------------------------------------------------------------
def test_login_with_wrong_username_shows_error_and_stays_logged_out(page, ui, record):
    """Login with a wrong username shows an error and does not log the user in"""
    record.expect(f"Error message: '{ERROR_TEXT}'")
    record.expect("Still on the login page")
    record.expect("Not logged in (API /auth/me returns 401; opening / goes back to /login)")

    wrong_user = f"nobody_{uuid.uuid4().hex[:6]}"
    login = LoginPage(page, ui["base_url"]).open()
    login.login(wrong_user, ui["password"])

    expect(login.error).to_have_text(ERROR_TEXT)
    record.actual(f"Error message shown: '{login.error.inner_text()}'")

    expect(page).to_have_url(f"{ui['base_url']}/login")
    record.actual(f"Page URL: {page.url}")

    assert _who_is_logged_in(page) is None
    page.goto("/")
    expect(page).to_have_url(f"{ui['base_url']}/login")
    record.actual("Not logged in: /auth/me = 401, and / redirected back to /login")
    record.note(f"Username used: {wrong_user}")


# ------------------------------------------------------------------------------
# TEST 2: Login with a real username but the wrong password
# Steps:    open /login, type the valid username + a wrong password, click Log in
# Expected: the SAME error as a wrong username (don't reveal which part was wrong),
#           user stays on /login, NOT logged in
# ------------------------------------------------------------------------------
def test_login_with_wrong_password_shows_error_and_stays_logged_out(page, ui, record):
    """Login with a wrong password shows an error and does not log the user in"""
    record.expect(f"Error message: '{ERROR_TEXT}' (same as for a wrong username)")
    record.expect("Still on the login page")
    record.expect("Not logged in")

    login = LoginPage(page, ui["base_url"]).open()
    login.login(ui["user"], "definitely-not-the-password")

    expect(login.error).to_have_text(ERROR_TEXT)
    record.actual(f"Error message shown: '{login.error.inner_text()}'")

    expect(page).to_have_url(f"{ui['base_url']}/login")
    record.actual(f"Page URL: {page.url}")

    assert _who_is_logged_in(page) is None
    record.actual("Not logged in: /auth/me = 401")
    record.note("Same message for wrong user and wrong password, so attackers can't find valid usernames")


# ------------------------------------------------------------------------------
# TEST 3: Successful login
# Steps:    open /login, type valid username + password, click Log in
# Expected: lands on the Devices page, the top bar shows the username,
#           and the app confirms the user is logged in
# ------------------------------------------------------------------------------
def test_login_with_valid_credentials_opens_devices_page(page, ui, record):
    """Login with a valid username and password logs the user in"""
    record.expect("Redirected to the Devices page (/)")
    record.expect(f"Top bar shows the user '{ui['user']}'")
    record.expect(f"Logged in as '{ui['user']}' (API /auth/me)")

    login = LoginPage(page, ui["base_url"]).open()
    login.login(ui["user"], ui["password"])

    expect(page).to_have_url(f"{ui['base_url']}/")
    expect(page.get_by_role("heading", name="Devices")).to_be_visible()
    record.actual(f"Page URL: {page.url}, heading 'Devices' visible")

    expect(page.get_by_test_id("current-user")).to_have_text(ui["user"])
    record.actual(f"Top bar user: '{page.get_by_test_id('current-user').inner_text()}'")

    assert _who_is_logged_in(page) == ui["user"]
    record.actual(f"/auth/me says: {ui['user']}")
