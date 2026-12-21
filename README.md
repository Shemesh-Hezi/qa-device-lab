# QA Device Lab

[![CI](https://github.com/Shemesh-Hezi/qa-device-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Shemesh-Hezi/qa-device-lab/actions/workflows/ci.yml)

**🌐 Project site:** https://shemesh-hezi.github.io/qa-device-lab/  
**▶️ Live app:** https://qa-device-lab.onrender.com (demo logins: `admin / admin123` (admin), `hezi-qa / hezi123`, `dana-qa / dana123` (testers); first load can take ~1 minute)  
**🧪 Reports:** [Allure run history (all 294 tests)](https://shemesh-hezi.github.io/qa-device-lab/allure/) · [live UI + API run](https://shemesh-hezi.github.io/qa-device-lab/report/live.html) · [coverage](https://shemesh-hezi.github.io/qa-device-lab/coverage/)

A web app and REST API for checking out, booking and tracking a QA team's shared test devices.
It's a portfolio project: the app gives a real domain with real rules, and the **test suite** is the main thing being shown:
**294 automated tests in three layers** (221 API & business-rule tests, 34 live REST API tests, 39 Playwright UI tests), **92% coverage**, every business rule tested by ID ([traceability matrix](docs/traceability.md)).

![Devices page](docs/img/devices.png)

**Phase 1 (this version):** device catalog (FR-1), check-out and return (FR-3), bookings with a live "Booked" status (FR-4), web UI (FR-7), simple login.
**Added since:** Admin / tester roles (BR-10), Download CSV scoped by role (FR-2, BR-11), Allure reports, performance test, CI pipeline (GitHub Actions), Audit Report scoped by role (FR-5, BR-12).
**Phase 2:** JWT login, Docker.

## Run it (Windows, PowerShell)

```powershell
cd "QA Device Lab"
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

- App: http://127.0.0.1:8000 (demo users: `admin / admin123` (admin), `hezi-qa / hezi123`, `dana-qa / dana123` (testers))
- API docs (Swagger): http://127.0.0.1:8000/docs

The SQLite database is created at `data/lab.db` and filled with demo data on first start.
To start fresh, stop the server and delete `data/lab.db`.

## Run the tests

```powershell
python -m pytest                                  # everything
python -m pytest -m rules -v                      # only business-rule tests
python -m pytest -m api -v                        # only API tests
python -m pytest --html=Reports/be-report.html --self-contained-html
python -m pytest --cov=app --cov-report=html:Reports/coverage   # coverage in Reports/coverage/index.html
ruff check .                                      # lint
```

Every test gets a fresh in-memory database, so tests are independent and leave no data behind.

## Live tests: UI (Playwright) and BE (REST API)

Two suites that test a **running app** (local or the live demo), started by hand with `run_tests.py`.
They are skipped in a normal `pytest` run.

- **UI** (`tests/ui/`, 32 tests): login, search, status tabs, summary cards, platform filter, Clear, add device, admin vs tester (greyed-out buttons with the "Admin feature" tooltip, edit, delete with Yes / No, retire), Download CSV for admin and tester. Page Objects in `tests/ui/pages/`.
- **BE** (`tests/be/`, 28 tests): REST calls over HTTP, like Postman: get all / one device, add (201), missing mandatory fields (422),
  filter by status and platform, delete (200), duplicate device (409), and roles: a tester gets 403 on add / delete / retire
  but can edit and mark broken; the admin can add, delete and retire; Download CSV scope per role. Every device a BE test adds is removed again.

```powershell
pip install -r requirements-dev.txt
python -m playwright install chromium            # once: downloads the browser (UI tests only)

# start the app in one terminal:  uvicorn app.main:app --reload
python run_tests.py --ui                         # UI tests
python run_tests.py --be                         # BE tests
python run_tests.py --be --ui                    # both, one after the other (BE first), one report
python run_tests.py --ui --headed --slowmo 400   # watch the browser
python run_tests.py --ui -k login                # only the login tests
python run_tests.py --be --base-url https://qa-device-lab.onrender.com   # against the live demo
python run_tests.py --be --ui --allure           # also build an Allure report
python run_tests.py --unit --be --ui --allure    # all 294 tests in one Allure report
python run_tests.py --be --ui -k csv             # only the CSV tests
python run_tests.py --help                       # all options
```

Each run writes `Reports/<suite>-report_<date-time>.html` and opens it in your browser when the run finishes:
a summary (number of tests, date/time, who ran it, browser, results per suite), then a drill-down section per suite
(test description, expected, actual, result, comment), with a screenshot for every failed UI test.
Note: the UI "add device + Save" test adds a real device named `UI Test …`.

**Allure report (optional, `--allure`).** Builds `Reports/allure-report/index.html` next to the usual report and opens it:
tests grouped Unit / BE / UI → feature (Login, Device catalog, Roles & permissions, Download CSV …), readable titles,
business-rule tags (BR-1 … BR-12), and on every test page the same Expected / Actual / Comment as the custom report.
Labels and steps come from `tests/allure_support.py`. One-time setup (Allure 3, needs Node.js, not Java):

```powershell
pip install -r requirements-dev.txt     # includes allure-pytest
npm install -g allure                   # the Allure command-line tool (Node.js LTS from https://nodejs.org)
allure --version                        # should print 3.x
```

Each report shows the run details at the top (date, suites, who ran it, machine, tested URL, users, browser),
and on every test its **pass / fail criteria** (the expectations for BE / UI tests, the `assert` checks for unit tests)
with the actual result. **History:** every run is added to `Reports/allure-history.jsonl`, so each report has trend charts
and a History tab per test; every run is also kept in `Reports/allure-runs/<date-time>/`, and
`Reports/allure-runs/index.html` lists all runs (date, suites, passed / failed, pass rate) with a link to each.
Settings are in `allurerc.mjs`. Without the Allure tool the run still works; it prints the install command instead.

`run_tests.py` options:

| Option | What it does |
|---|---|
| `--unit` / `--be` / `--ui` | which suites to run, any combination (`--unit` needs no server) |
| `--base-url URL` | the app to test (default `http://127.0.0.1:8000`) |
| `--user` / `--password` | tester login (default `hezi-qa` / `hezi123`) |
| `--admin-user` / `--admin-password` | admin login for admin-only tests (default `admin` / `admin123`) |
| `--browser chromium\|firefox\|webkit` | UI browser (default chromium) |
| `--headed`, `--slowmo MS` | show the browser, slow it down |
| `-k EXPR` | only tests whose name matches, e.g. `-k login` |
| `--report FILE` | where to write the HTML report |
| `--allure` | also build the Allure report |
| `--publish` | put the newest 5 Allure runs (`docs/allure`) and the BE + UI report (`docs/report/live.html`) on the site; alone: publish existing runs |
| `--no-open` | don't open the reports when done |

## Project layout

```text
app/
  main.py            FastAPI app, routers, startup
  config.py          settings from env / .env
  database.py        engine, session, get_db
  clock.py           "now" in UTC (tests can freeze time)
  errors.py          domain errors -> one JSON error format
  security.py        password hashing, session tokens, get_current_user
  models/            SQLAlchemy tables: users, sessions, devices, checkouts, bookings, audit_events
  schemas/           Pydantic request/response models (the API contract)
  services/          business rules live here, and only here
    audit_report.py  audit trail: records every change, filters by role and dates, builds the HTML Audit Report
  routers/           HTTP endpoints (API) + ui.py (web pages)
  templates/, static/  web UI
scripts/
  seed.py            demo data
  build_test_catalog.py   the "Every test, by suite" list on the site
  ci_restore_allure.py    CI: brings back the Allure history from the site
tests/
  conftest.py        fixtures: fresh DB per test, logged-in clients
  factories.py       make_device(), make_checkout(), make_booking() ...
  api/               endpoint tests
  rules/             one section per business rule (BR-1 .. BR-12)
  ui/                live Playwright UI tests + Page Objects
  be/                live REST API tests over HTTP
  reporting.py       HTML report for the live suites
run_tests.py         test runner: --unit, --be, --ui (+ --allure, --publish)
allurerc.mjs         Allure report settings
PerformanceTest/     perf_test.py: backend performance test (CRUD load, PASS / FAIL / INVALID)
.github/workflows/ci.yml   CI pipeline: lint + all tests + reports + publish the site
docs/                project site (GitHub Pages): index.html, screenshots, test + coverage reports, traceability.md
render.yaml          live demo on Render (auto-deploy off)
```

## API (Phase 1)

| Method | Path | What it does |
| --- | --- | --- |
| POST | /auth/login | Log in; returns a token and sets a `session` cookie |
| POST | /auth/logout | End the session |
| GET | /auth/me | Who am I |
| GET | /devices | List with `status` (incl. `booked`), `platform`, `q`, `include_retired`, `page`, `page_size`, `sort` |
| POST | /devices | Add a device |
| GET / PATCH | /devices/{id} | Read / edit a device |
| DELETE | /devices/{id} | Delete a device that was never used (BR-9); otherwise 409, retire it instead |
| POST | /devices/{id}/status | Mark broken, mark fixed (`available`) or retire |
| POST | /devices/{id}/checkout | Check out with a `due_at` |
| POST | /devices/{id}/return | Return (`ok` or `broken` + note) |
| GET | /devices/{id}/bookings | Upcoming bookings for a device |
| POST | /bookings | Book a time slot |
| DELETE | /bookings/{id} | Cancel a booking |
| GET | /bookings/me | My upcoming bookings |
| GET | /me/devices | Devices checked out to me |
| GET | /audit/events | Audit events as JSON: `date_from`, `date_to` (YYYY-MM-DD, default yesterday → today), `tz`. Admin: all users; tester: only his own (BR-12) |
| GET | /audit/report | The same as an HTML Audit Report, newest first (opened by the **Audit Report** button) |
| GET | /health | Health check (no login) |

Send the token as `Authorization: Bearer <token>` (Postman, tests) or rely on the cookie (browser).

Every error has the same shape:

```json
{ "error": { "code": "HOLD_LIMIT_REACHED", "message": "You already hold 3 devices; the limit is 3",
             "rule": "BR-2", "details": { "held": 3, "limit": 3 } } }
```

## Business rules

| ID | Rule | Error |
| --- | --- | --- |
| BR-1 | Only an Available device can be checked out | 409 DEVICE_NOT_AVAILABLE |
| BR-2 | A tester can hold at most 3 devices | 409 HOLD_LIMIT_REACHED |
| BR-3 | Only the holder (or admin) can return a device | 403 NOT_HOLDER |
| BR-4 | Broken / retired devices can't be checked out or booked | 409 DEVICE_NOT_AVAILABLE |
| BR-5 | Bookings on a device can't overlap (touching edges are fine) | 409 BOOKING_OVERLAP |
| BR-6 | Valid times: end after start, no start or due date in the past (a booking start up to 5 min ago is accepted and moved to "now") | 422 |
| BR-7 | A loan past its due date is flagged overdue | `is_overdue: true` |
| BR-8 | Serial numbers are unique (case-insensitive) | 409 DUPLICATE_SERIAL |
| FR-4 | During someone else's booked slot, only they can check the device out | 409 DEVICE_BOOKED |
| BR-9 | Only a device with no check-outs or bookings can be deleted | 409 DEVICE_HAS_HISTORY |
| BR-4 | Marking a device broken or retired cancels its running and future bookings | – |
| BR-10 | Only an admin can add, delete or retire a device | 403 ADMIN_ONLY |
| BR-11 | Download CSV: admin gets every device, a tester only those he holds or has booked | rows filtered |
| BR-12 | Audit Report: admin sees every user's events, a tester only his own; valid dates, To not before From, no future dates, at most 366 days | 422 INVALID_DATE_RANGE |

## Device statuses

| Status | Meaning |
| --- | --- |
| available | In the lab, free to check out (the API also returns `next_booking_by` / `next_booking_at` when a booking is coming) |
| booked | Free in the lab, but someone's booking slot is running now; only they can check it out. **Computed** from bookings (the DB stores `available`), so it starts and ends with the clock and needs no background job |
| checked_out | Someone has it (wins over booked) |
| broken | Can't be used or booked until marked fixed |
| retired | Final; kept for history |

## Tech

Python 3.12 · FastAPI · SQLAlchemy 2 · SQLite · Pydantic v2 · Jinja2 · pytest · freezegun · ruff

## CI pipeline (GitHub Actions)

`.github/workflows/ci.yml` runs on every push to `main`, on pull requests, and by hand (Actions tab → CI → Run workflow):

1. lint: `ruff check .`
2. start the app on the runner with a fresh database and wait for `/health`
3. `scripts/ci_restore_allure.py`: download the Allure history and recent runs from the site, so trends continue
4. all tests: `python run_tests.py --unit --be --ui --allure --publish` (221 unit + 34 BE + 39 UI) with coverage
5. reports into `docs/`: Allure run history, BE + UI report, coverage, test catalog
6. reports and server log attached to the run (30 days), also when it fails
7. **only if every test passed**: publish `docs/` to GitHub Pages

It never deploys the app: Render stays a manual step. A red run means the site is not updated; open the run on the
Actions tab, download `test-reports-run-<n>` and open the Allure report inside to see what failed.

## Publishing

- **Project site** (GitHub Pages, source: *GitHub Actions*): published by the CI pipeline after every green run of `main`.
  Nothing to commit by hand. Locally you can still build the same reports:
  ```powershell
  python run_tests.py --unit --be --ui --allure --publish     # Allure history + BE/UI report into docs/ (app running)
  python -m pytest tests/api tests/rules --cov=app --cov-report=html:docs/coverage
  python scripts/build_test_catalog.py                         # the "Every test, by suite" list
  ```
- **Live app** (Render, `render.yaml`): auto-deploy is off. To update it, push, then press **Manual Deploy** in the Render dashboard.
