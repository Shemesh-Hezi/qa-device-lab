"""Shared pytest fixtures.

Every test gets a brand-new in-memory database, so tests never depend on each
other, on run order, or on leftover data. Nothing touches data/lab.db.
"""
import os

# Must be set before the app is imported
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SEED_DEMO_DATA"] = "false"
os.environ["APP_ENV"] = "test"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from tests import allure_support
from tests.factories import make_user

PASSWORD = "Secret123"


def pytest_addoption(parser):
    """Options for the LIVE suites (tests/ui and tests/be), which test a running app.
    Usually passed by run_tests.py (--ui / --be)."""
    g = parser.getgroup("live", "QA Device Lab live tests (UI = Playwright, BE = REST API over HTTP)")
    g.addoption("--run-ui", action="store_true", help="run the UI tests (need a running app)")
    g.addoption("--run-be", action="store_true", help="run the BE tests (need a running app)")
    g.addoption("--app-url", default="http://127.0.0.1:8000", help="app URL to test")
    g.addoption("--app-user", default="hezi-qa", help="app user to log in with")
    g.addoption("--app-password", default="hezi123", help="that user's password")
    g.addoption("--app-admin-user", default="admin", help="admin user, for admin-only actions")
    g.addoption("--app-admin-password", default="admin123", help="the admin's password")
    g.addoption("--ui-browser", default="chromium", choices=["chromium", "firefox", "webkit"])
    g.addoption("--ui-headed", action="store_true", help="show the browser window")
    g.addoption("--ui-slowmo", type=int, default=0, help="slow every browser action by N ms")
    g.addoption("--test-report", default="Reports/test-report.html", help="where to write the HTML report")


@pytest.fixture
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine) -> Session:
    """A session for arranging data and checking the DB directly."""
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()


@pytest.fixture
def app_with_db(engine):
    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _get_db():
        s = TestSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    yield app
    app.dependency_overrides.clear()


def _client_for(app_, user=None) -> TestClient:
    c = TestClient(app_)
    if user is not None:
        r = c.post("/auth/login", json={"username": user.username, "password": PASSWORD})
        assert r.status_code == 200, r.text
        c.headers["Authorization"] = f"Bearer {r.json()['token']}"
        c.cookies.clear()          # prove the Bearer header alone is enough
    return c


# ---- users ----
@pytest.fixture
def tester(db):
    return make_user(db, "hezi-qa", PASSWORD)


@pytest.fixture
def tester2(db):
    return make_user(db, "dana-qa", PASSWORD)


@pytest.fixture
def admin(db):
    return make_user(db, "admin", PASSWORD, role="admin")


# ---- HTTP clients ----
@pytest.fixture
def anon_client(app_with_db):
    return _client_for(app_with_db)


@pytest.fixture
def client(app_with_db, tester):
    """Logged in as `hezi-qa` (tester)."""
    return _client_for(app_with_db, tester)


@pytest.fixture
def client2(app_with_db, tester2):
    """Logged in as `dana-qa` (a second tester)."""
    return _client_for(app_with_db, tester2)


@pytest.fixture
def admin_client(app_with_db, admin):
    return _client_for(app_with_db, admin)


@pytest.hookimpl(optionalhook=True)
def pytest_html_report_title(report):
    """Title of the HTML test report (only used when pytest-html is installed)."""
    report.title = "QA Device Lab · Test report"


# =============================================================================
# Live suites (tests/ui, tests/be): skipping, per-test records and the HTML report
# =============================================================================
import base64  # noqa: E402
import getpass  # noqa: E402
import platform  # noqa: E402
import time  # noqa: E402
from datetime import datetime  # noqa: E402

from tests.reporting import TestRecord, write_report  # noqa: E402

_RECORDS = pytest.StashKey[list]()
_RUN_INFO = pytest.StashKey[dict]()
_REC = pytest.StashKey[TestRecord]()


def _suite_of(item) -> str | None:
    path = item.nodeid.replace("\\", "/")
    return "ui" if path.startswith("tests/ui/") else "be" if path.startswith("tests/be/") else None


def _live_run(config) -> bool:
    return config.getoption("--run-ui") or config.getoption("--run-be")


def run_state(config) -> tuple[list, dict]:
    if _RUN_INFO not in config.stash:
        config.stash[_RECORDS] = []
        config.stash[_RUN_INFO] = {"started": datetime.now(), "t0": time.monotonic(),
                                   "run_by": getpass.getuser(),
                                   "machine": f"{platform.system()} {platform.release()}",
                                   "browser": "not started"}
    return config.stash[_RECORDS], config.stash[_RUN_INFO]


def pytest_collection_modifyitems(config, items):
    run_state(config)
    for item in items:
        allure_support.set_title(item)
        suite = _suite_of(item)
        if suite is None:
            continue
        item.add_marker(getattr(pytest.mark, suite))
        if not config.getoption(f"--run-{suite}"):
            reason = f"{suite.upper()} live test: run with  python run_tests.py --{suite}"
            item.add_marker(pytest.mark.skip(reason=reason))


def _title_of(item) -> str:
    """First line of the test's docstring; {placeholders} are filled from parametrize values."""
    doc = (item.function.__doc__ or item.name).strip().splitlines()[0]
    params = getattr(getattr(item, "callspec", None), "params", {})
    try:
        return doc.format(**params)
    except (KeyError, IndexError):
        return doc


def _record_for(item) -> TestRecord:
    return item.stash.setdefault(_REC, TestRecord(nodeid=item.nodeid, suite=_suite_of(item) or "",
                                                  title=_title_of(item)))


@pytest.fixture(autouse=True)
def allure_labels(request):
    """Every test gets its Allure title, suite tree, feature and BR tags (no-op without --alluredir)."""
    allure_support.labels(request.node)


@pytest.fixture
def record(request) -> TestRecord:
    """Each live test fills in what it expects and what it saw; this becomes one row of the report.

        record.expect("HTTP 200 and every device is Available")
        record.actual("HTTP 200, 5 devices, all Available")
        record.note("GET /devices?status=available")
    """
    return _record_for(request.node)


def _short_error(excinfo) -> str:
    if excinfo is None:
        return ""
    text = str(excinfo.value).strip()
    for marker in ("Call log:", "\n\n", "\nassert ", "\n+ where"):
        text = text.split(marker)[0]
    return text.strip()[:600]


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    suite = _suite_of(item)
    if suite is None or not item.config.getoption(f"--run-{suite}"):
        return
    rec = _record_for(item)
    rec.duration += rep.duration
    if rep.when == "call" or (rep.when == "setup" and rep.outcome != "passed"):
        rec.status = {"passed": "Passed", "failed": "Failed", "skipped": "Skipped"}[rep.outcome]
        if rep.failed:
            rec.error = _short_error(call.excinfo)
            pg = item.funcargs.get("logged_in_page") or item.funcargs.get("page")
            if pg is not None:
                try:
                    rec.screenshot = base64.b64encode(pg.screenshot()).decode()
                except Exception:   # the page may already be gone
                    pass
        if rep.when == "setup" and rep.failed:
            rec.note("Failed during setup, before the test steps ran (see Actual). "
                     "Common causes: app not running at the URL, or wrong --user / --password")
    if rep.when == "teardown":
        run_state(item.config)[0].append(rec)


def pytest_sessionfinish(session, exitstatus):
    if not _live_run(session.config):
        return
    records, info = run_state(session.config)
    info["duration"] = time.monotonic() - info["t0"]
    info["base_url"] = session.config.getoption("--app-url")
    info["app_user"] = (f"{session.config.getoption('--app-user')} (tester), "
                        f"{session.config.getoption('--app-admin-user')} (admin)")
    session.config._live_report_path = write_report(session.config.getoption("--test-report"), records, info)


def pytest_terminal_summary(terminalreporter, config):
    path = getattr(config, "_live_report_path", None)
    if path:
        terminalreporter.write_sep("-", f"Test report: {path}")
